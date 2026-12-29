# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What happens to books by itself: the classic "CWA Settings" and "Scheduled
Tasks" pages for the new UI (#584, admin only).

``_sections()`` describes the settings (see ``settings_fields``). Saving builds the
whole form the classic page would send, from what is stored plus the changes, and
hands it to the function behind that page, so both store a setting the same way.

Not repeated here: folder names as tags (Library and display), and the blurred
backgrounds of the classic interface.
"""
import json

from flask import jsonify
from flask_babel import gettext as _
from markupsafe import Markup

from . import api_v1
from .. import config, constants, cwa_functions, schedule
from ..admin import save_scheduled_tasks, scheduled_task_choices
from ..config_sql import _Settings
from ..cwa_db_loader import load_cwa_db
from ..services import ereader_scope
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin
from .settings_fields import Fields, changed_values

SCHEDULED_TASK_SWITCHES = ("schedule_generate_book_covers", "schedule_generate_series_covers",
                           "schedule_metadata_backup", "schedule_reconnect")
SCHEDULED_TASK_SETTINGS = ("schedule_start_time", "schedule_duration", *SCHEDULED_TASK_SWITCHES)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
AT_A_TIME = ["daily", "weekly", "monthly"]

# One field of the page for a group of switches: its key, and the start of their names.
SWITCH_GROUPS = {"metadata_fields": "auto_metadata_update_", "duplicate_criteria": "duplicate_detection_"}


def _plain(text):
    """A text of the classic page without its markup and line breaks."""
    return str(Markup(text).striptags())


def _limits(key):
    return cwa_functions.NUMBER_LIMITS[key]


def _in_folder(text, folder):
    return f"{text} {constants.processed_books_dir()}/{folder}"


def _schedule_fields(fields, settings, name, options, when):
    """When something runs: how often, and the day and hour if that needs one."""
    key = f"{name}_schedule"
    at = when + [[key, AT_A_TIME]]
    day = str(settings.get(f"{key}_day") or "")
    return [
        fields.choice(key, *options, [
            ("15min", _("Every 15 Minutes")), ("30min", _("Every 30 Minutes")), ("1hour", _("Every Hour")),
            ("2hours", _("Every 2 Hours")), ("4hours", _("Every 4 Hours")), ("6hours", _("Every 6 Hours")),
            ("12hours", _("Every 12 Hours")), ("daily", _("Daily at Specific Time")),
            ("weekly", _("Weekly on Specific Day")), ("monthly", _("Monthly on Specific Day")),
        ], when=when),
        fields.choice(f"{key}_day", _("Day of Week:"), zip(WEEKDAYS, (
            _("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday"))),
                      value=day if day in WEEKDAYS else "sunday", when=when + [[key, "weekly"]]),
        fields.number(f"{key}_monthday", _("Day of Month:"), 1, 28,
                      value=int(day) if day.isdigit() else 1, when=when + [[key, "monthly"]]),
        fields.choice(f"{key}_hour", _("Time of Day:"), [(hour, f"{hour:02d}:00") for hour in range(24)],
                      _("(Server timezone: %(tz)s)", tz=schedule.local_zone_name()), when=at),
    ]


def _new_books(fields):
    formats = [(fmt, fmt.upper()) for fmt in cwa_functions.IGNORABLE_FORMATS]
    return {"key": "new-books", "title": _("New books"), "fields": [
        fields.choice("auto_ingest_automerge", _("When a new book is already in the library"), [
            ("ignore", _("Discards duplicate import, keeps library copy")),
            ("overwrite", _("Overwrites library copy with newly imported file")),
            ("new_record", _("Creates a duplicate record, keeping both copies")),
        ]),
        fields.several("auto_ingest_ignored_formats", _("NextGen Auto-Ingest - Ignored Formats"), formats,
                       _("The formats selected here will be ignored by NextGen's Auto-Ingest feature, meaning files in these formats won't be added to the library by NextGen during the ingest process")),
        fields.text("auto_ingest_extra_formats", _("Extra file extensions"),
                    _("Files with these extensions are imported from the ingest folder exactly as they are and are never converted. Separate them with commas, for example: physical, print. Without a Calibre plugin that can read the format, the title comes from the file name. To upload these files in the browser too, add the extensions to Allowed Upload Fileformats in the Basic Configuration.")),
        fields.switch("auto_ingest_unpack_archives", _("Import the books inside ZIP, RAR and 7Z files"),
                      _("Every book in an archive in the ingest folder is imported by itself, as if you had put it there unpacked. The archive is then removed. One that holds no book, has a password or is split over several files goes to the failed folder.")),
        fields.several("auto_ingest_filename_formats", _("Take the title and author from the file name"), formats,
                       _("For files in these formats, the file name is used instead of the title and author stored in the file. PDFs often carry a wrong title. An ISBN in the name is kept too. What the name doesn't say is still read from the file.")),
        fields.choice("auto_ingest_filename_order", _("How those files are named"), [
            ("title_author", _("Title - Author")), ("author_title", _("Author - Title")),
        ]),
        fields.switch("comic_flatten_comicinfo", _("Move a misplaced ComicInfo.xml to the archive root on ingest"),
                      _("The ComicInfo.xml standard requires the file to sit at the root of the archive; comicapi (and every other reader we're aware of) only looks there. Some real-world .cbz releases package it one folder down instead, so their title/series/author/publisher never get picked up. When enabled, ingest rewrites a copy of the archive with ComicInfo.xml moved to the root before it's imported — only when it's present but misplaced, never touching an already-correct file. Zip-based archives (.cbz) only; .cbr/.cb7/.cbt are not zip containers and are left as-is. Your original download is never modified, only the copy that gets imported.")),
        fields.number("auto_send_delay_minutes", _("Auto-Send Delay for New Books"), *_limits("auto_send_delay_minutes"),
                      _("Delay (in minutes) before automatically sending newly ingested books to eReaders. This allows time for metadata fetching and other processing to complete before sending. Only applies to users who have enabled auto-send in their profile.")),
        fields.number("ingest_timeout_minutes", _("Ingest Processing Timeout"), *_limits("ingest_timeout_minutes"),
                      _("Maximum time (in minutes) to allow for processing a single book before timing out. Files that timeout are moved to the failed backup folder for investigation.")),
        fields.number("ingest_stale_temp_minutes", _("Stale temp age (minutes):"), *_limits("ingest_stale_temp_minutes"),
                      _("Ignored temporary upload files (.uploading, .part, etc.) can be cleaned after a set age. Setting either value to 0 disables cleanup. Changes apply on the next cleanup cycle.")),
        fields.number("ingest_stale_temp_interval", _("Stale temp cleanup interval (seconds):"), *_limits("ingest_stale_temp_interval")),
    ]}


def _conversion(fields):
    on = [["auto_convert", True]]
    formats = [(fmt, fmt.upper()) for fmt in cwa_functions.IGNORABLE_FORMATS]
    return {"key": "conversion", "title": _("Conversion"), "fields": [
        fields.switch("auto_convert", _("Enable NextGen Auto-Convert")),
        fields.choice("auto_convert_target_format", _("Choose a target format:"),
                      [(fmt, fmt.upper()) for fmt in cwa_functions.TARGET_FORMATS],
                      _("When the Auto-Convert feature is active, all ingested books will be automatically converted to the format chosen here (except those formats selected in the ignore list below)"), when=on),
        fields.several("auto_convert_ignored_formats", _("NextGen Auto-Convert - Ignored Formats"), formats,
                       _("The formats selected here will be ignored by NextGen's Auto-Conversion feature when it's active, meaning they will be imported as is."), when=on),
        fields.several("auto_convert_retained_formats", _("NextGen Auto-Convert - Retained Formats"), formats,
                       _('The formats selected here will always be added to the library, even after they have been converted to the target format. However, if the format is in the "NextGen Auto-Ingest - Ignored Formats" list, it will not be imported. Note that the target format is always retained.'), when=on),
    ]}


def _book_files(fields):
    enforce = [["auto_metadata_enforcement", True]]
    fixer = [["kindle_epub_fixer", True]]
    return {"key": "book-files", "title": _("Book files"), "fields": [
        fields.switch("auto_metadata_enforcement", _plain(_("Enable NextGen Automatic Cover & Metadata Enforcement Service")),
                      _plain(_("On by default, when active, whenever the Metadata and/or Cover Image is edited in the Web UI, the NextGen Metadata Enforcement service \n        will then apply those changes the ebook files themselves. Normally in Stock CW or when this setting is disabled, the changes made \n        are only applied to what you see in the Web UI, not the ebook files themselves. This feature currently only supports files in EPUB \n        or AZW3 format."))),
        fields.switch("cover_keep_aspect_ratio", _("Preserve cover aspect ratio in EPUBs"),
                      _("When the enforcement service writes a new cover into an EPUB, its cover page keeps the image's proportions instead of stretching it to fill the screen. This matches Calibre's own 'Preserve cover aspect ratio' option. Applies to covers written from now on; KEPUB files are not changed."), when=enforce),
        fields.switch("kindle_epub_fixer", _("Enable NextGen Kindle EPUB Fixer"),
                      _plain(_("When active, the encoding among other attributes of all EPUB files processed by NextGen will be checked and fixed to ensure maximum \n        compatibility with Amazon's Send-to-Kindle Service. This feature is particularly useful for users who frequently send EPUB files to their Kindle devices and have experienced issues with \n        file rejections or formatting problems."))),
        fields.switch("kindle_epub_fixer_aggressive", _("Enable Aggressive EPUB Fixer Mode (riskier)"),
                      _("Aggressive mode applies more invasive fixes and will attempt lower-confidence encoding conversions. Safe mode is recommended for most libraries."), when=fixer),
    ]}


def _provider_ranking():
    """The options and the value of the provider list, as the classic page shows them."""
    from ..search_metadata import (_get_global_provider_enabled_map, _get_provider_hierarchy, _hierarchy_sort_key,
                                   cl, metadata_provider_enabled, ORDER_OPT_IN_METADATA_PROVIDERS)
    order = _get_provider_hierarchy()
    chosen = _get_global_provider_enabled_map()
    sort_key = _hierarchy_sort_key(order)
    providers = sorted(cl, key=lambda provider: sort_key(provider.__id__, provider.__name__))

    def is_on(name):
        # New books use a provider that needs opting in only when the order names it.
        if name in ORDER_OPT_IN_METADATA_PROVIDERS and name not in order:
            return False
        return bool(chosen.get(name, metadata_provider_enabled(name, {}, order)))

    return ([(provider.__id__, provider.__name__) for provider in providers],
            [[provider.__id__, is_on(provider.__id__)] for provider in providers])


def _book_information(fields, settings):
    on = [["auto_metadata_fetch_enabled", True]]
    providers, ranking = _provider_ranking()
    parts = [("title", _("Title")), ("authors", _("Authors")), ("description", _("Description")),
             ("publisher", _("Publisher")), ("tags", _("Tags/Genres")), ("series", _("Series")),
             ("rating", _("Rating")), ("published_date", _("Publication Date")),
             ("identifiers", _("Identifiers (ISBN, etc.)")), ("cover", _("Cover Image"))]
    return {"key": "book-information", "title": _("Book information"), "fields": [
        fields.switch("auto_metadata_fetch_enabled", _("Enable Automatic Metadata Fetching for New Books"),
                      _("When active, NextGen will automatically attempt to fetch and apply metadata (title, author, description, cover, etc.) for newly ingested books using the configured metadata provider hierarchy. This helps improve the quality of book information, especially for books with poor or missing metadata.")),
        fields.switch("auto_metadata_smart_application", _("Enable Smart Metadata Application"),
                      _("When enabled, fetched metadata only fills in what a book is missing (for example an empty description, a missing series or cover) and adds new tags, but never replaces data the book already has. When disabled, fetched metadata will replace existing data as-is from the preferred provider."), when=on),
        fields.several("metadata_fields", _("Metadata Fields to Update"), parts,
                       _("Select which metadata fields should be updated when auto-fetching. Unchecked fields will never be modified during automatic metadata fetching, preserving your existing data."),
                       value=_switched_on(settings, "metadata_fields", parts), when=on),
        fields.ranking("metadata_providers", _("Metadata Providers"), providers,
                       _("New books are looked up at these providers from top to bottom. Drag a provider to move it. Untick one to stop using it, also when you fetch metadata for a book yourself. It keeps its place in the list."),
                       value=ranking, switchable=True),
        fields.number("cover_download_max_mb", _("Cover File Max Size (MB):"), *_limits("cover_download_max_mb"),
                      _("Limits the maximum size of cover images downloaded from metadata providers or URLs to prevent slow or stalled saves.")),
    ]}


def _hardcover(fields, settings):
    options = _schedule_fields(fields, settings, "hardcover_auto_fetch", (_("Run Schedule:"),), [])
    how_often = options[0]
    how_often["options"].insert(0, {"value": "never", "label": _("Never (auto-fetch off)")})
    how_often["value"] = schedule.resolve_hardcover_auto_fetch_schedule(settings.get("hardcover_auto_fetch_schedule"))
    how_often["help"] = _("Automatically search Hardcover for books without Hardcover IDs. High-confidence matches are applied automatically; low-confidence matches are queued for manual review.")
    if not config.resolved_hardcover_token():
        how_often["locked"] = _("Add a Hardcover API key in Basic settings first.")
        return {"key": "hardcover", "title": "Hardcover", "fields": [how_often]}
    if not config.hardcover_sync_enabled():
        how_often["help"] += " " + _("Hardcover sync is disabled, so auto-fetch, reading-progress sync, and annotation sync are off.")
    on = [["hardcover_auto_fetch_schedule", [option["value"] for option in how_often["options"] if option["value"] != "never"]]]
    return {"key": "hardcover", "title": "Hardcover", "fields": options + [
        fields.number("hardcover_auto_fetch_min_confidence", _("Minimum Confidence Threshold:"), *_limits("hardcover_auto_fetch_min_confidence"),
                      _("Matches with confidence scores above this threshold are automatically applied. Lower scores are queued for manual review. Higher values = fewer auto-matches but higher accuracy."), step=0.001, when=on),
        fields.number("hardcover_auto_fetch_batch_size", _("Batch Size:"), *_limits("hardcover_auto_fetch_batch_size"),
                      _("Number of books to process in each scheduled run. Smaller batches reduce API load; larger batches process your library faster."), when=on),
        fields.number("hardcover_auto_fetch_rate_limit", _("Rate Limit Delay (seconds):"), *_limits("hardcover_auto_fetch_rate_limit"),
                      _("Delay between API requests to Hardcover. Prevents rate limiting and protects your API key. Uses exponential backoff on errors."), step=0.1, when=on),
    ]}


def _e_readers(fields):
    koreader = ereader_scope.koreader_library_on()
    help_text = _("When enabled, marked smart shelves reach your Kobo as collections. Enable Kobo Sync in Basic Configuration too.")
    if koreader:
        help_text += " " + _("KOReader also receives marked smart shelves in its library.")
    return {"key": "e-readers", "title": _("E-readers"), "fields": [
        fields.switch("koreader_sync_enabled", _("Enable KOReader Sync (NextGen Plugin)"),
                      _("When enabled, NextGen exposes the /kosync endpoints and stores KOReader-compatible checksums in metadata.db for progress syncing. Requires the KOReader plugin on your device.")
                      + " " + _("Note: Enabling this starts a checksum backfill service at startup which can temporarily lock metadata.db. To stop a running backfill, restart the container after disabling.")),
        fields.switch("config_kobo_sync_magic_shelves",
                      _("Sync smart shelves to e-readers (Kobo and KOReader)") if koreader else _("Sync smart shelves to Kobo"),
                      help_text, value=config.config_kobo_sync_magic_shelves),
    ]}


def _duplicates(fields, settings):
    on = [["duplicate_detection_enabled", True]]
    scans = on + [["duplicate_scan_enabled", True]]
    resolves = on + [["duplicate_auto_resolve_enabled", True]]
    criteria = [("title", _("Title")), ("author", _("Author")), ("language", _("Language")),
                ("series", _("Series")), ("publisher", _("Publisher")), ("format", _("Format"))]
    ranks = _format_ranks(settings)
    formats = sorted(ranks, key=ranks.get, reverse=True)
    next_run = cwa_functions.get_next_duplicate_scan_run(settings)
    return {"key": "duplicates", "title": _("Duplicates"), "fields": [
        fields.switch("duplicate_detection_enabled", _("Enable Duplicate Detection"),
                      _("Enable or disable the duplicate detection system. When disabled, duplicate scanning will not run and no notifications will be shown.")),
        fields.several("duplicate_criteria", _("NextGen Duplicate Detection Criteria"), criteria,
                       _("Configure which metadata fields are used to determine if books are duplicates. Books must match ALL selected criteria to be considered duplicates.")
                       + " " + _("At least one criterion must be selected. Title and Author are recommended as core criteria."),
                       value=_switched_on(settings, "duplicate_criteria", criteria), required=True, when=on),
        fields.switch("duplicate_notifications_enabled", _("Enable Duplicate Notifications"),
                      _("Show popup notifications when unresolved duplicates are detected. Admins and users with edit rights will see a badge on the Duplicates sidebar button and a notification popup when they login."), when=on),
        fields.switch("duplicate_scan_enabled", _("Enable automatic duplicate scans"),
                      _("Configure background duplicate scans. These run automatically without blocking the UI."), when=on),
        fields.choice("duplicate_scan_frequency", _("After import scans"), [
            ("after_import", _("Run after each import (debounced)")), ("manual", _("Manual only"))], when=scans),
        fields.number("duplicate_scan_debounce_seconds", _("After import debounce (seconds)"), *_limits("duplicate_scan_debounce_seconds"),
                      _("Wait this many seconds after the last import before starting a background scan."),
                      when=scans + [["duplicate_scan_frequency", "after_import"]]),
        fields.text("duplicate_scan_cron", _("Scheduled scans (cron expression)"),
                    _("Leave blank to disable scheduled scans. Example:") + " 0 3 * * *"
                    + (f". {_('Next scheduled scan:')} {next_run[:16].replace('T', ' ')}" if next_run else ""),
                    placeholder="0 3 * * *", when=scans),
        fields.choice("duplicate_scan_method", _("Duplicate Detection Method"), [
            ("hybrid", _("Hybrid (SQL prefilter + Python validation)")),
            ("python", _("Python only (slowest, most robust)")),
            ("sql", _("Legacy SQL only (experimental)")),
        ], _("Hybrid mode uses a fast SQL pre-filter to narrow candidates, then applies the robust Python logic for final results."), when=on),
        fields.switch("duplicate_auto_resolve_enabled", _("Enable Automatic Duplicate Resolution"),
                      _("This will automatically delete books based on the strategy below. Original files will be backed up to")
                      + f" {constants.processed_books_dir()}/", when=on),
        fields.choice("duplicate_auto_resolve_strategy", _("Auto-Resolution Strategy"), [
            ("newest", f"{_('Keep Newest')} - {_('Delete older copies, keep the most recently added book')}"),
            ("oldest", f"{_('Keep Oldest')} - {_('Delete newer copies, keep the earliest added')}"),
            ("merge", f"{_('Merge Formats')} - {_('Merge formats into the newest book, delete the rest')}"),
            ("highest_quality_format", f"{_('Keep Highest Quality Format')} - {_('Prefer formats based on your Duplicate Format Priority Ranking')}"),
            ("most_metadata", f"{_('Keep Most Metadata')} - {_('Keep book with most complete information')}"),
            ("largest_file_size", f"{_('Keep Largest File Size')} - {_('Keep book with largest total file size')}"),
        ], when=resolves),
        fields.ranking("duplicate_format_priority", _("Duplicate Format Priority Ranking"), [(fmt, fmt) for fmt in formats],
                       _('When resolving duplicates with "Highest Quality Format" strategy, books with higher-ranked formats will be kept. Lower priority formats will be deleted.'),
                       value=[[fmt, True] for fmt in formats],
                       when=resolves + [["duplicate_auto_resolve_strategy", "highest_quality_format"]]),
        fields.number("duplicate_auto_resolve_cooldown_minutes", _("Cooldown Period (minutes)"), *_limits("duplicate_auto_resolve_cooldown_minutes"),
                      _("Minimum time between automatic resolutions (0 to disable). Prevents rapid-fire deletions during batch imports."), when=resolves),
    ]}


def _backups(fields):
    return {"key": "backups", "title": _("Automatic Backup Settings"), "fields": [
        fields.switch("auto_backup_imports", _("Enable NextGen Import Auto-Backup"),
                      _in_folder(_("When active, a copy of all imported files will be stored in"), "imported")),
        fields.switch("auto_backup_conversions", _("Enable NextGen Conversion Auto-Backup"),
                      _in_folder(_("When active, the originals of ingested files that undergo conversion will be stored in"), "converted")),
        fields.switch("auto_backup_epub_fixes", _("Enable NextGen EPUB Fixer Auto-Backup"),
                      _in_folder(_("When active, the originals of EPUBs processed by the NextGen Kindle EPUB Fixer service will be stored in"), "fixed_originals")),
        fields.switch("auto_zip_backups", _("Enable NextGen Auto-Zip Backups"),
                      _("When active, just before midnight each day, the cwa-auto-zipper service will make zip archives of all the backed up converted, imported and failed files from that day. This helps keep the backup subdirectories organised and minimises disk space usage.")),
    ]}


def _scheduled_tasks(fields, settings):
    start_times, durations = scheduled_task_choices()
    return {"key": "scheduled-tasks", "title": _("Scheduled tasks"), "fields": [
        fields.choice("schedule_start_time", _("Start Time"), start_times),
        fields.choice("schedule_duration", _("Maximum Duration"), durations),
        fields.switch("schedule_generate_book_covers", _("Scheduled Thumbnail Refresh"),
                      _("Automatically refresh all thumbnails during scheduled maintenance. Thumbnails are always generated on-demand regardless of this setting.")),
        fields.switch("schedule_reconnect", _("Reconnect Calibre Database")),
        fields.switch("schedule_metadata_backup", _("Generate Metadata Backup Files")),
        fields.switch("archived_cleanup_enabled", _("Enable Archived Book Cleanup"),
                      _("Removes stale archived book references in app.db when the book no longer exists in the Calibre library. Helps keep archived counts accurate.")),
        *_schedule_fields(fields, settings, "archived_cleanup", (_("Cleanup Schedule:"),), [["archived_cleanup_enabled", True]]),
    ]}


def _notices(fields):
    return {"key": "notices", "title": _("Notices"), "fields": [
        fields.switch("cwa_update_notifications", _("Enable NextGen Update Notifications"),
                      _("When active, you will receive notifications in the Web UI when a new version of NextGen is released")),
        fields.switch("contribute_translations_notifications", _("Enable Contribute Translations Notifications"),
                      _("When disabled, you will no longer receive notifications in the Web UI when using a language other than English if the translations for your chosen language are not complete.")),
    ]}


def _sections(settings):
    def read(key):
        return getattr(config, key, None) if key in SCHEDULED_TASK_SETTINGS else settings.get(key)

    fields = Fields(read)
    return [
        _new_books(fields), _conversion(fields), _book_files(fields), _book_information(fields, settings),
        _duplicates(fields, settings), _e_readers(fields), _hardcover(fields, settings), _backups(fields),
        _scheduled_tasks(fields, settings), _notices(fields),
    ]


def _switched_on(settings, group, options):
    return [name for name, _label in options if settings.get(SWITCH_GROUPS[group] + name)]


def _format_ranks(settings):
    try:
        ranks = json.loads(settings.get("duplicate_format_priority") or "{}")
    except ValueError:
        ranks = {}
    return ranks if isinstance(ranks, dict) else {}


def _schedule_day(settings, changes, name):
    """The one column for the day holds a weekday or a day of the month."""
    key = f"{name}_schedule"
    stored = str(settings.get(f"{key}_day") or "")
    how_often = changes.get(key, settings.get(key))
    if how_often == "monthly":
        return str(changes.get(f"{key}_monthday", stored if stored.isdigit() else 1))
    if how_often == "weekly":
        return changes.get(f"{key}_day", stored if stored in WEEKDAYS else "sunday")
    return stored


def _whole_form(settings, changes, sections):
    """What the classic page would send with these changes made."""
    form = {}

    def put(key, value):
        if key in cwa_functions.FORMAT_LIST_PREFIXES:
            prefix = cwa_functions.FORMAT_LIST_PREFIXES[key]
            for fmt in cwa_functions.IGNORABLE_FORMATS:
                put(prefix + fmt, fmt in value)
        elif isinstance(value, bool):
            form.pop(key, None)
            if value:
                form[key] = "on"
        elif value is not None:
            form[key] = str(value)

    for key, value in settings.items():
        # The folder labels have a page of their own; left out, they stay as they are.
        if not key.startswith("auto_ingest_folder_label_"):
            put(key, value)
    put("config_kobo_sync_magic_shelves", bool(config.config_kobo_sync_magic_shelves))

    options = {field["key"]: field.get("options", ()) for section in sections for field in section["fields"]}
    for key, value in changes.items():
        if key in SWITCH_GROUPS:
            for option in options[key]:
                put(SWITCH_GROUPS[key] + option["value"], option["value"] in value)
        elif key == "metadata_providers":
            put("metadata_provider_hierarchy", json.dumps([name for name, _on in value]))
            put("metadata_providers_enabled", json.dumps(dict(value)))
        elif key == "duplicate_format_priority":
            step = 100 // len(value)
            put(key, json.dumps({fmt: 100 - place * step for place, (fmt, _on) in enumerate(value)}))
        elif not key.endswith("_schedule_monthday"):
            put(key, value)
    for name in ("archived_cleanup", "hardcover_auto_fetch"):
        put(f"{name}_schedule_day", _schedule_day(settings, changes, name))
    return form


def _save_tasks(changes):
    form = {key: getattr(config, key) for key in SCHEDULED_TASK_SETTINGS} | changes
    for key in SCHEDULED_TASK_SWITCHES:
        form[key] = "on" if form[key] else ""
    return save_scheduled_tasks(form)


@api_v1.route("/admin/automation")
@login_required_if_no_ano
def admin_automation_settings():
    guard = _require_admin()
    if guard:
        return guard
    return jsonify({"sections": _sections(load_cwa_db().CWA_DB().cwa_settings)})


@api_v1.route("/admin/automation", methods=["POST"])
@login_required_if_no_ano
def admin_save_automation_settings():
    """Save the settings in ``values``; the ones left out stay as they are."""
    guard = _require_admin()
    if guard:
        return guard
    cwa_db = load_cwa_db().CWA_DB()
    settings = cwa_db.cwa_settings
    sections = _sections(settings)
    changes, error = changed_values(sections)
    if error:
        return error
    if changes.get("duplicate_scan_cron") and not _is_cron(changes["duplicate_scan_cron"]):
        return _err("invalid_value", _("Check the value of “%(name)s”", name=_("Scheduled scans (cron expression)")), 400)
    tasks = {key: changes.pop(key) for key in SCHEDULED_TASK_SETTINGS if key in changes}
    problems = _save_tasks(tasks) if tasks else []
    if problems:
        return _err("not_saved", problems[0], 400)
    notes = cwa_functions.save_cwa_settings(_whole_form(settings, changes, sections), cwa_db) if changes else []
    return jsonify({"sections": _sections(load_cwa_db().CWA_DB().cwa_settings), "notes": notes})


@api_v1.route("/admin/automation/reset", methods=["POST"])
@login_required_if_no_ano
def admin_reset_automation_settings():
    """Every setting of the page back to its default."""
    guard = _require_admin()
    if guard:
        return guard
    defaults = {key: _Settings.__table__.columns[key].default.arg
                for key in (*SCHEDULED_TASK_SETTINGS, "config_kobo_sync_magic_shelves")}
    config.config_kobo_sync_magic_shelves = defaults.pop("config_kobo_sync_magic_shelves")
    problems = _save_tasks(defaults)
    if problems:
        return _err("not_saved", problems[0], 400)
    cwa_functions.reset_cwa_settings()
    return jsonify({"sections": _sections(load_cwa_db().CWA_DB().cwa_settings)})


def _is_cron(text):
    try:
        schedule.cron_trigger(text)
    except ValueError:
        return False
    return True
