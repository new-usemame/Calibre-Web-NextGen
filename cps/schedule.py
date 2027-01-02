# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import datetime
import os
import re
import threading
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from markupsafe import escape

from . import config, constants, logger
from .services.background_scheduler import BackgroundScheduler, CronTrigger, IntervalTrigger, use_APScheduler, DateTrigger
from .tasks.database import TaskReconnectDatabase, TaskCleanArchivedBooks
from .tasks.clean import TaskClean
from .tasks.thumbnail import TaskGenerateCoverThumbnails, TaskGenerateSeriesThumbnails, TaskClearCoverThumbnailCache
from .tasks.thumbnail_migration import check_and_migrate_thumbnails
from .services.worker import WorkerThread
from .tasks.metadata_backup import TaskBackupMetadata
from .tasks.auto_hardcover_id import TaskAutoHardcoverID

log = logger.create()
_hardcover_schedule_lock = threading.Lock()

DEFAULT_HARDCOVER_AUTO_FETCH_SCHEDULE = 'weekly'
HARDCOVER_AUTO_FETCH_SCHEDULES = frozenset({
    'never',
    '15min',
    '30min',
    '1hour',
    '2hours',
    '4hours',
    '6hours',
    '12hours',
    'daily',
    'weekly',
    'monthly',
})


def resolve_hardcover_auto_fetch_schedule(stored_value):
    """Return the schedule the crawler will use for a persisted value."""
    if stored_value in HARDCOVER_AUTO_FETCH_SCHEDULES:
        return stored_value
    return DEFAULT_HARDCOVER_AUTO_FETCH_SCHEDULE


def reconcile_hardcover_configuration():
    """Migrate the former two enable flags and maintain a rollback mirror."""
    try:
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB

        db = CWA_DB()
        cwa_settings = db.get_cwa_settings()
        effective = config.reconcile_hardcover_sync(
            bool(cwa_settings.get('hardcover_auto_fetch_enabled', False))
        )
        # The old column is no longer runtime truth, but mirroring the
        # canonical persisted value keeps a downgrade operational. An env
        # override is intentionally not copied into either database.
        db.execute_write(
            "UPDATE cwa_settings SET hardcover_auto_fetch_enabled = ?",
            (1 if bool(getattr(config, 'config_hardcover_sync', False)) else 0,),
        )
        return effective, cwa_settings
    except (Exception, SystemExit):
        log.exception("Unable to reconcile Hardcover configuration")
        # CWA_DB historically raises SystemExit on a connection failure.
        # Keep the app.db setting usable, but signal that CWA-backed schedule
        # details and the downgrade mirror were unavailable.
        return config.hardcover_sync_enabled(), None

def get_scheduled_tasks(reconnect=True):
    tasks = list()
    # Reconnect Calibre database (metadata.db) based on config.schedule_reconnect
    if reconnect:
        tasks.append([lambda: TaskReconnectDatabase(), 'reconnect', False])

    # Delete temp folder
    tasks.append([lambda: TaskClean(), 'delete temp', True])

    # Generate metadata.opf file for each changed book
    if config.schedule_metadata_backup:
        tasks.append([lambda: TaskBackupMetadata("en"), 'backup metadata', False])

    # Generate all missing book cover thumbnails
    if config.schedule_generate_book_covers:
        tasks.append([lambda: TaskClearCoverThumbnailCache(0), 'delete superfluous book covers', True])
        tasks.append([lambda: TaskGenerateCoverThumbnails(), 'generate book covers', False])

    # Generate all missing series thumbnails
    if config.schedule_generate_series_covers:
        tasks.append([lambda: TaskGenerateSeriesThumbnails(), 'generate book covers', False])

    return tasks


def end_scheduled_tasks():
    worker = WorkerThread.get_instance()
    for __, __, __, task, __ in worker.tasks:
        if task.scheduled and task.is_cancellable:
            worker.end_task(task.id)


ACQUISITION_JOB_ID = 'cwng-acquisition-drain'


def scheduler_running():
    # A status GET must not start a scheduler just by constructing its wrapper.
    instance = BackgroundScheduler._instance
    return bool(use_APScheduler and instance is not None and getattr(instance.scheduler, 'state', None) == 1)


def acquisition_scheduler_available():
    try:
        if not scheduler_running():
            return False
        instance = BackgroundScheduler._instance
        return any(job.id == ACQUISITION_JOB_ID and job.next_run_time is not None for job in instance.get_jobs())
    except Exception:
        return False


def _drain_acquisition_jobs():
    from .services.acquisition.runtime import drain_acquisition_jobs
    drain_acquisition_jobs()


def register_acquisition_task(scheduler=None):
    from . import ub
    from .services.acquisition.admission import instance_enabled
    scheduler = scheduler or BackgroundScheduler._instance
    if not use_APScheduler or not scheduler:
        return
    scheduler.remove_job(ACQUISITION_JOB_ID)
    scheduler.remove_job('cwng-acquisition-wishes')
    if instance_enabled(ub.app_DB_path):
        from .services.acquisition.wishes import look_again
        scheduler.schedule(func=look_again, trigger=IntervalTrigger(minutes=5),
            name='Search for requested books', job_id='cwng-acquisition-wishes',
            max_instances=1, coalesce=True)
        scheduler.schedule(func=_drain_acquisition_jobs, trigger=IntervalTrigger(seconds=5),
            name='acquisition import queue', job_id=ACQUISITION_JOB_ID,
            max_instances=1, coalesce=True)


def register_new_from_authors(scheduler=None):
    from .services import new_from_authors
    scheduler = scheduler or BackgroundScheduler._instance
    if not use_APScheduler or not scheduler:
        return
    job_id = 'cwng-new-from-authors'
    scheduler.remove_job(job_id)
    if config.config_new_from_authors:
        first = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=1)
        scheduler.schedule(func=new_from_authors.refresh, trigger=IntervalTrigger(hours=1, start_date=first),
                           name='New books by authors in the library', job_id=job_id,
                           max_instances=1, coalesce=True)


def register_scheduled_tasks(reconnect=True):
    # Reconcile even when APScheduler is unavailable, then reuse the result so
    # normal startup performs one CWA DB read/mirror write rather than two.
    hardcover_configuration = reconcile_hardcover_configuration()
    scheduler = BackgroundScheduler()

    if scheduler:
        # Remove the recurring jobs. Those with one date, such as a book waiting
        # to be sent, aren't planned here and would be lost until a restart.
        for job in scheduler.get_jobs():
            if not isinstance(job.trigger, DateTrigger):
                scheduler.remove_job(job.id)

        start = config.schedule_start_time
        duration = config.schedule_duration

        # Register scheduled tasks
        timezone_info = datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo
        scheduler.schedule_tasks(tasks=get_scheduled_tasks(reconnect), trigger=CronTrigger(hour=start,
                                                   timezone=timezone_info))
        _schedule_duplicate_scan(scheduler, timezone_info)
        end_time = calclulate_end_time(start, duration)
        scheduler.schedule(func=end_scheduled_tasks, trigger=CronTrigger(hour=end_time.hour, minute=end_time.minute,
                                                                         timezone=timezone_info),
                           name="end scheduled task")

        _schedule_hardcover_auto_fetch(
            scheduler, timezone_info, configuration=hardcover_configuration
        )
        _schedule_archived_book_cleanup(scheduler, timezone_info)
        register_acquisition_task(scheduler)
        register_new_from_authors(scheduler)

        # Kick-off tasks, if they should currently be running
        if should_task_be_running(start, duration):
            scheduler.schedule_tasks_immediately(tasks=get_scheduled_tasks(reconnect))


def register_startup_tasks():
    scheduler = BackgroundScheduler()

    if scheduler:
        start = config.schedule_start_time
        duration = config.schedule_duration

        # Run thumbnail migration on startup (one-time operation)
        try:
            check_and_migrate_thumbnails()
        except Exception as ex:
            # Don't let migration failures stop the application
            pass

        # Rehydrate scheduled auto-send jobs from cwa.db (if any)
        try:
            from cps.cwa_db_loader import load_cwa_db
            CWA_DB = load_cwa_db().CWA_DB
            from .tasks.auto_send import TaskAutoSend
            from .services.worker import WorkerThread
            from datetime import datetime, timezone

            db = CWA_DB()
            delay_minutes = int(db.cwa_settings.get('auto_send_delay_minutes', 0) or 0)
            pending = db.scheduled_get_pending_autosend()
            for row in pending:
                try:
                    # Parse UTC run time, convert to local naive for DateTrigger
                    run_at_utc = datetime.fromisoformat(row['run_at_utc'].replace('Z', '+00:00'))
                    run_at_local = run_at_utc.astimezone().replace(tzinfo=None)
                    username = row.get('username') or 'System'
                    title = row.get('title') or 'Book'
                    book_id = int(row['book_id']) if row.get('book_id') is not None else None
                    user_id = int(row['user_id']) if row.get('user_id') is not None else None
                    schedule_id = int(row['id'])

                    def _rehydrate_enqueue(uid=user_id, bid=book_id, u=username, t=title, sid=schedule_id):
                        # Mark dispatched and enqueue the task only if state moved from scheduled
                        should_enqueue = False
                        try:
                            should_enqueue = bool(CWA_DB().scheduled_mark_dispatched(int(sid)))
                        except Exception:
                            pass
                        if should_enqueue and bid is not None and uid is not None:
                            WorkerThread.add(u, TaskAutoSend(f"Auto-sending '{escape(t)}' to user's eReader(s)", bid, uid, delay_minutes), hidden=False)

                    job = scheduler.schedule(func=_rehydrate_enqueue, trigger=DateTrigger(run_date=run_at_local), name=f"rehydrated auto-send {schedule_id}")
                    try:
                        if job is not None:
                            db.scheduled_update_job_id(schedule_id, str(job.id))
                    except Exception:
                        pass
                except Exception:
                    # Never break startup on rehydration issues
                    pass
        except Exception:
            # If scripts not available or table missing, skip
            pass

        # Rehydrate other scheduled ops (convert_library, epub_fixer)
        try:
            from cps.cwa_db_loader import load_cwa_db
            CWA_DB = load_cwa_db().CWA_DB
            from datetime import datetime
            # the wrapper tasks start their job through cps.services.library_jobs
            from .tasks.ops import TaskConvertLibraryRun, TaskEpubFixerRun

            db = CWA_DB()
            for job_type in ('convert_library', 'epub_fixer'):
                try:
                    rows = db.scheduled_get_pending_by_type(job_type)
                except Exception:
                    rows = []
                for row in rows:
                    try:
                        run_at_utc = datetime.fromisoformat(row['run_at_utc'].replace('Z', '+00:00'))
                        run_at_local = run_at_utc.astimezone().replace(tzinfo=None)
                        schedule_id = int(row['id'])
                        username = row.get('username') or 'System'

                        def _rehydrate_trigger(sid=schedule_id, jt=job_type, u=username):
                            should_run = False
                            try:
                                should_run = bool(CWA_DB().scheduled_mark_dispatched(int(sid)))
                            except Exception:
                                pass
                            if not should_run:
                                return
                            if jt == 'convert_library':
                                WorkerThread.add(u, TaskConvertLibraryRun(), hidden=False)
                            elif jt == 'epub_fixer':
                                WorkerThread.add(u, TaskEpubFixerRun(), hidden=False)

                        job = scheduler.schedule(func=_rehydrate_trigger, trigger=DateTrigger(run_date=run_at_local), name=f"rehydrated {job_type} {schedule_id}")
                        try:
                            if job is not None:
                                db.scheduled_update_job_id(schedule_id, str(job.id))
                        except Exception:
                            pass
                    except Exception:
                        pass
        except Exception:
            pass

        # Run scheduled tasks immediately for development and testing
        # Ignore tasks that should currently be running, as these will be added when registering scheduled tasks
        if constants.APP_MODE in ['development', 'test'] and not should_task_be_running(start, duration):
            scheduler.schedule_tasks_immediately(tasks=get_scheduled_tasks(False))
        else:
            scheduler.schedule_tasks_immediately(tasks=[[lambda: TaskClean(), 'delete temp', True]])


def _local_zone():
    """The zone, DST rules included, whose wall clock the scheduled hours follow."""
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        try:
            with open("/etc/localtime", "rb") as zone_file:
                return ZoneInfo.from_file(zone_file)
        except (OSError, ValueError):
            pass
    else:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    # A TZ the zone database doesn't name (a POSIX rule string): today's offset.
    return datetime.datetime.now().astimezone().tzinfo


def local_zone_name():
    """What to call that zone, for example "Europe/Paris" or "CET"."""
    zone = _local_zone()
    return getattr(zone, "key", None) or datetime.datetime.now(zone).tzname()


def schedule_window_active(now, start, duration):
    """Whether the daily task window contains ``now``.

    The window opens every day at ``start`` o'clock in the zone ``now`` carries
    and stays open for ``duration`` minutes of real time, so one that opened
    yesterday evening is still open after midnight, and one that spans a DST
    change is no shorter or longer than on other days. An opening hour the
    clocks skip opens when they resume; one they repeat opens the first time.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry its time zone")
    instant = now.astimezone(datetime.timezone.utc)
    length = datetime.timedelta(minutes=duration)
    for days_back in range(duration // (24 * 60) + 2):
        day = now.date() - datetime.timedelta(days=days_back)
        opened = datetime.datetime.combine(day, datetime.time(start), tzinfo=now.tzinfo)
        opened = opened.astimezone(datetime.timezone.utc)
        if opened <= instant < opened + length:
            return True
    return False


def should_task_be_running(start, duration):
    return schedule_window_active(datetime.datetime.now(_local_zone()), start, duration)


def calclulate_end_time(start, duration):
    start_time = datetime.datetime.now().replace(hour=start, minute=0)
    return start_time + datetime.timedelta(hours=duration // 60, minutes=duration % 60)


def cron_trigger(text, timezone=None):
    """The trigger for a crontab line; ValueError when it isn't one.

    APScheduler counts weekdays from Monday, crontab from Sunday, so numbers are
    given to it as names.
    """
    fields = text.split()
    if len(fields) == 5:
        fields[4] = ",".join(_cron_weekdays(part) for part in fields[4].split(","))
    return CronTrigger.from_crontab(" ".join(fields), timezone=timezone)


def _cron_weekdays(part):
    match = re.fullmatch(r"(?:(\d)(?:-(\d))?|\*(?=/))(?:/([1-9]))?", part)
    if not match:
        return part  # a lone *, a name, or something APScheduler refuses
    first, last, step = match.groups()
    start = int(first or 0)
    end = int(last) if last else 6 if step else start
    if not start <= end <= 7:
        raise ValueError(f"No such weekdays: {part}")
    names = ("sun", "mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return ",".join(names[day] for day in range(start, end + 1, int(step or 1)))


def get_next_duplicate_scan_run(settings):
    """When the scheduled duplicate scan runs next, or None without a valid schedule."""
    cron_expr = (settings.get('duplicate_scan_cron') or '').strip()
    if not settings.get('duplicate_scan_enabled', 0) or not cron_expr:
        return None
    try:
        now = datetime.datetime.now().astimezone()
        next_run = cron_trigger(cron_expr, now.tzinfo).get_next_fire_time(None, now)
    except ValueError:
        return None
    return next_run.isoformat() if next_run else None


def _schedule_duplicate_scan(scheduler, timezone_info):
    """Schedule background duplicate scan based on CWA settings."""
    try:
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB
        from .tasks.duplicate_scan import TaskDuplicateScan

        db = CWA_DB()
        enabled = bool(db.cwa_settings.get('duplicate_scan_enabled', 0))
        cron_expr = (db.cwa_settings.get('duplicate_scan_cron') or '').strip()

        if not enabled:
            return

        if cron_expr:
            trigger = cron_trigger(cron_expr, timezone_info)
        else:
            # manual/after_import handled elsewhere
            return

        scheduler.schedule_task(lambda: TaskDuplicateScan(full_scan=True, trigger_type='scheduled'),
                                user='System', trigger=trigger, name='duplicate scan', hidden=False)
    except Exception:
        # Scheduling is best-effort; never block startup
        log.exception("Could not schedule the duplicate scan")


def _schedule_hardcover_auto_fetch(scheduler, timezone_info, configuration=None):
    """Schedule background Hardcover auto-fetch from the unified setting."""
    try:
        enabled, cwa_settings = (
            configuration
            if configuration is not None
            else reconcile_hardcover_configuration()
        )
        token_available = bool(config.resolved_hardcover_token())
        token_source = config.hardcover_token_source()

        if enabled:
            log.info("Hardcover sync is enabled via %s", config.hardcover_sync_source())
        else:
            log.info("Hardcover sync is disabled via %s", config.hardcover_sync_source())
        if token_available:
            log.info("Hardcover token is configured via %s", token_source)
        else:
            log.info("Hardcover token is not configured")

        if cwa_settings is None:
            log.warning(
                "Hardcover auto-fetch was not scheduled because CWA settings "
                "are unavailable"
            )
            return

        stored_schedule_type = cwa_settings.get(
            'hardcover_auto_fetch_schedule',
            DEFAULT_HARDCOVER_AUTO_FETCH_SCHEDULE,
        )
        schedule_type = resolve_hardcover_auto_fetch_schedule(stored_schedule_type)
        if schedule_type == 'never':
            log.info("Hardcover auto-fetch is off by configuration")
            return
        if stored_schedule_type != schedule_type:
            log.warning(
                "Unrecognized Hardcover auto-fetch schedule %r; falling back to %s",
                stored_schedule_type,
                schedule_type,
            )

        if not enabled or not token_available:
            return

        schedule_day = cwa_settings.get('hardcover_auto_fetch_schedule_day', 'sunday')
        schedule_hour = int(cwa_settings.get('hardcover_auto_fetch_schedule_hour', 2))
        min_confidence = float(cwa_settings.get('hardcover_auto_fetch_min_confidence', 0.85))
        batch_size = int(cwa_settings.get('hardcover_auto_fetch_batch_size', 50))
        rate_limit = float(cwa_settings.get('hardcover_auto_fetch_rate_limit', 5.0))
        
        # Create lambda that returns task instance with configured settings
        task_lambda = lambda: TaskAutoHardcoverID(
            min_confidence=min_confidence,
            batch_size=batch_size,
            rate_limit_delay=rate_limit
        )
        
        # Map day names to APScheduler format
        day_map = {
            'monday': 'mon', 'tuesday': 'tue', 'wednesday': 'wed',
            'thursday': 'thu', 'friday': 'fri', 'saturday': 'sat', 'sunday': 'sun'
        }
        
        # Determine trigger based on schedule type
        trigger = None
        name = "hardcover auto-fetch"
        
        if schedule_type == '15min':
            trigger = IntervalTrigger(minutes=15, timezone=timezone_info)
        elif schedule_type == '30min':
            trigger = IntervalTrigger(minutes=30, timezone=timezone_info)
        elif schedule_type == '1hour':
            trigger = IntervalTrigger(hours=1, timezone=timezone_info)
        elif schedule_type == '2hours':
            trigger = IntervalTrigger(hours=2, timezone=timezone_info)
        elif schedule_type == '4hours':
            trigger = IntervalTrigger(hours=4, timezone=timezone_info)
        elif schedule_type == '6hours':
            trigger = IntervalTrigger(hours=6, timezone=timezone_info)
        elif schedule_type == '12hours':
            trigger = IntervalTrigger(hours=12, timezone=timezone_info)
        elif schedule_type == 'daily':
            trigger = CronTrigger(hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'weekly':
            day_abbr = day_map.get(schedule_day.lower(), 'sun')
            trigger = CronTrigger(day_of_week=day_abbr, hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'monthly':
            # For monthly, schedule_day contains day of month (1-28)
            try:
                day_of_month = int(schedule_day) if str(schedule_day).isdigit() else 1
                day_of_month = max(1, min(28, day_of_month))  # Clamp to 1-28
            except (ValueError, TypeError):
                day_of_month = 1
            trigger = CronTrigger(day=day_of_month, hour=schedule_hour, minute=0, timezone=timezone_info)
        
        if trigger:
            scheduler.schedule_task(task_lambda, user='System', trigger=trigger, name=name, hidden=False)
    except Exception:
        # Scheduling is best-effort; never block startup, but it must be
        # diagnosable (#899).
        log.exception("Unable to schedule Hardcover auto-fetch")


def refresh_hardcover_auto_fetch():
    """Replace only Hardcover's recurring job, preserving one-shot jobs."""
    with _hardcover_schedule_lock:
        scheduler = BackgroundScheduler()
        if not scheduler:
            return

        for job in scheduler.get_jobs():
            if getattr(job, "name", None) == "hardcover auto-fetch":
                scheduler.remove_job(job.id)

        timezone_info = datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo
        _schedule_hardcover_auto_fetch(scheduler, timezone_info)


def refresh_recurring_jobs():
    """Plan the jobs whose schedule is a CWA setting anew, after one changed."""
    scheduler = BackgroundScheduler()
    if not scheduler:
        return
    for job in scheduler.get_jobs():
        if getattr(job, "name", None) in ("duplicate scan", ARCHIVED_CLEANUP_JOB):
            scheduler.remove_job(job.id)
    timezone_info = datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo
    _schedule_duplicate_scan(scheduler, timezone_info)
    _schedule_archived_book_cleanup(scheduler, timezone_info)
    refresh_hardcover_auto_fetch()


ARCHIVED_CLEANUP_JOB = 'clean archived book references'


def _schedule_archived_book_cleanup(scheduler, timezone_info):
    """Schedule cleanup for stale archived_book entries (default 03:00 local)."""
    try:
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB

        db = CWA_DB()
        cwa_settings = db.get_cwa_settings()

        enabled = bool(cwa_settings.get('archived_cleanup_enabled', True))
        if not enabled:
            return

        schedule_type = (cwa_settings.get('archived_cleanup_schedule') or 'daily').strip().lower()
        schedule_day = (cwa_settings.get('archived_cleanup_schedule_day') or 'sunday')
        schedule_hour = int(cwa_settings.get('archived_cleanup_schedule_hour', 3))

        day_map = {
            'monday': 'mon', 'tuesday': 'tue', 'wednesday': 'wed',
            'thursday': 'thu', 'friday': 'fri', 'saturday': 'sat', 'sunday': 'sun'
        }

        trigger = None
        name = ARCHIVED_CLEANUP_JOB

        if schedule_type == '15min':
            trigger = IntervalTrigger(minutes=15, timezone=timezone_info)
        elif schedule_type == '30min':
            trigger = IntervalTrigger(minutes=30, timezone=timezone_info)
        elif schedule_type == '1hour':
            trigger = IntervalTrigger(hours=1, timezone=timezone_info)
        elif schedule_type == '2hours':
            trigger = IntervalTrigger(hours=2, timezone=timezone_info)
        elif schedule_type == '4hours':
            trigger = IntervalTrigger(hours=4, timezone=timezone_info)
        elif schedule_type == '6hours':
            trigger = IntervalTrigger(hours=6, timezone=timezone_info)
        elif schedule_type == '12hours':
            trigger = IntervalTrigger(hours=12, timezone=timezone_info)
        elif schedule_type == 'daily':
            trigger = CronTrigger(hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'weekly':
            day_abbr = day_map.get(str(schedule_day).lower(), 'sun')
            trigger = CronTrigger(day_of_week=day_abbr, hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'monthly':
            try:
                day_of_month = int(schedule_day) if str(schedule_day).isdigit() else 1
                day_of_month = max(1, min(28, day_of_month))
            except (ValueError, TypeError):
                day_of_month = 1
            trigger = CronTrigger(day=day_of_month, hour=schedule_hour, minute=0, timezone=timezone_info)

        if trigger:
            scheduler.schedule_task(lambda: TaskCleanArchivedBooks(), user='System',
                                    trigger=trigger, name=name, hidden=True)
    except Exception:
        # Scheduling is best-effort; never block startup
        pass

