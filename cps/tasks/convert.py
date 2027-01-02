# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import glob
import tempfile
import zipfile
from shutil import copyfile, copyfileobj
from markupsafe import escape
from time import time
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError
from flask_babel import lazy_gettext as N_

from cps.services.worker import CalibreTask
from cps import content_server
from ..calibre_library_target import calibredb_command
from cps import db
from cps import ub
from cps import logger, config, constants
from cps.subproc_wrapper import process_open, stream_process_output
from flask_babel import gettext as _
from cps.file_helper import get_temp_dir
from cps.services.kepub_package_normalizer import (
    count_fragment_anchored_toc_targets,
    normalize_kepub_package,
)

from cps.tasks.mail import TaskEmail
from cps import gdriveutils, helper
from cps.constants import SUPPORTED_CALIBRE_BINARIES
from cps.services import comic_page_order, pdf_scan
from cps.string_helper import strip_whitespaces

log = logger.create()


def _log_fragment_anchored_toc(book, path):
    count = count_fragment_anchored_toc_targets(path)
    if count:
        log.warning(
            "KEPUB for book '%s' (id %d) has %d fragment-anchored TOC targets; "
            "Kobo highlights in this book may not appear on the device",
            book.title, book.id, count,
        )
    return count


def _valid_archive(path, book_format):
    """Return whether an EPUB-family conversion target is a readable archive."""
    if book_format.upper() not in ("EPUB", "EPUB3", "KEPUB"):
        return True
    try:
        with zipfile.ZipFile(path) as archive:
            return bool(archive.infolist()) and archive.testzip() is None
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile):
        return False

current_milli_time = lambda: int(round(time() * 1000))


class TaskConvert(CalibreTask):
    def __init__(self, file_path, book_id, task_message, settings, ereader_mail,
                 user=None, cover_user_id=None):
        super(TaskConvert, self).__init__(task_message)
        self.worker_thread = None
        self.file_path = file_path
        self.book_id = book_id
        self.title = ""
        self.settings = settings
        self.ereader_mail = ereader_mail
        self.user = user
        self.cover_user_id = cover_user_id

        self.results = dict()

    def run(self, worker_thread):
        self.worker_thread = worker_thread
        if config.config_use_google_drive:
            worker_db = db.CalibreDB(expire_on_commit=False, init=True)
            cur_book = worker_db.get_book(self.book_id)
            self.title = cur_book.title
            data = worker_db.get_book_format(self.book_id, self.settings['old_book_format'])
            df = gdriveutils.getFileFromEbooksFolder(cur_book.path,
                                                     data.name + "." + self.settings['old_book_format'].lower())
            df_cover = gdriveutils.getFileFromEbooksFolder(cur_book.path, "cover.jpg")
            if df:
                datafile_cover = None
                datafile = os.path.join(config.get_book_path(),
                                        cur_book.path,
                                        data.name + "." + self.settings['old_book_format'].lower())
                if df_cover:
                    datafile_cover = os.path.join(config.get_book_path(),
                                                  cur_book.path, "cover.jpg")
                if not os.path.exists(os.path.join(config.get_book_path(), cur_book.path)):
                    os.makedirs(os.path.join(config.get_book_path(), cur_book.path))
                df.GetContentFile(datafile)
                if df_cover:
                    df_cover.GetContentFile(datafile_cover)
                worker_db.session.close()
            else:
                # ToDo Include cover in error handling
                error_message = _("%(format)s not found on Google Drive: %(fn)s",
                                  format=self.settings['old_book_format'],
                                  fn=data.name + "." + self.settings['old_book_format'].lower())
                worker_db.session.close()
                return self._handleError(error_message)

        filename = self._convert_ebook_format()
        if config.config_use_google_drive:
            os.remove(self.file_path + '.' + self.settings['old_book_format'].lower())
            if df_cover:
                os.remove(os.path.join(config.config_calibre_dir, cur_book.path, "cover.jpg"))

        if filename:
            if config.config_use_google_drive:
                # Upload files to gdrive
                gdriveutils.updateGdriveCalibreFromLocal()
                self._handleSuccess()
            if self.ereader_mail:
                # if we're sending to E-Reader after converting, create a one-off task and run it immediately
                # todo: figure out how to incorporate this into the progress
                try:
                    EmailText = N_(u"%(book)s send to E-Reader", book=escape(self.title))                    
                    for email in self.ereader_mail.split(','):
                        email = strip_whitespaces(email)
                        worker_thread.add(self.user, TaskEmail(self.settings['subject'],
                                                               self.results["path"],
                                                               filename,
                                                               self.settings,
                                                               email,
                                                               EmailText,
                                                               self.settings['body'],
                                                               id=self.book_id,
                                                               internal=True,
                                                               cover_user_id=self.cover_user_id,
                                                               attachment_name=self.settings.get("attachment_name"))
                                          )
                except Exception as ex:
                    return self._handleError(str(ex))

    def _convert_ebook_format(self):
        error_message = None
        local_db = db.CalibreDB(expire_on_commit=False, init=True)
        file_path = self.file_path
        book_id = self.book_id
        format_old_ext = '.' + self.settings['old_book_format'].lower()
        format_new_ext = '.' + self.settings['new_book_format'].lower()

        # check to see if destination format already exists - or if book is in database
        # if it does - mark the conversion task as complete and return a success
        # this will allow to send to E-Reader workflow to continue to work
        target_path = file_path + format_new_ext
        target_on_disk = os.path.isfile(target_path)
        target_is_valid = target_on_disk and _valid_archive(
            target_path, self.settings['new_book_format'])
        if target_on_disk and not target_is_valid:
            log.warning("Book id %d has an invalid %s on disk; conversion will replace it",
                        book_id, format_new_ext)

        if target_is_valid or local_db.get_book_format(
                self.book_id, self.settings['new_book_format']):
            log.info("Book id %d already converted to %s", book_id, format_new_ext)
            cur_book = local_db.get_book(book_id)
            self.title = cur_book.title
            self.results['path'] = cur_book.path
            self.results['title'] = self.title
            new_format = local_db.session.query(db.Data).filter(db.Data.book == book_id)\
                .filter(db.Data.format == self.settings['new_book_format'].upper()).one_or_none()
            if not new_format:
                new_format = db.Data(name=os.path.basename(file_path),
                                     book_format=self.settings['new_book_format'].upper(),
                                     book=book_id, uncompressed_size=os.path.getsize(file_path + format_new_ext))
                try:
                    local_db.session.merge(new_format)
                    if self.settings['new_book_format'].upper() in [
                            'KEPUB', 'EPUB', 'EPUB3']:
                        # Recovery adopted a Kobo-visible file that existed on
                        # disk without a Data row; mirror the ordinary
                        # conversion path's cursor provenance update below.
                        helper.mark_book_format_materialised(
                            cur_book, self.settings['new_book_format'])
                    local_db.session.commit()
                except SQLAlchemyError as e:
                    local_db.session.rollback()
                    log.error("Database error: %s", e)
                    local_db.session.close()
                    self._handleError(N_("Oops! Database Error: %(error)s.", error=e))
                    return
                self._handleSuccess()
                local_db.session.close()
                return os.path.basename(file_path + format_new_ext)
        else:
            log.info("Book id %d has no %s yet; starting conversion.",
                     book_id,
                     format_new_ext)

        if config.config_kepubifypath and format_old_ext == '.epub' and format_new_ext == '.kepub':
            check, error_message = self._convert_kepubify(file_path,
                                                          format_old_ext,
                                                          format_new_ext)
        else:
            # check if calibre converter-executable is existing
            if not os.path.exists(config.config_converterpath):
                self._handleError(N_("Calibre ebook-convert %(tool)s not found", tool=config.config_converterpath))
                return
            has_cover = local_db.get_book(book_id).has_cover
            check, error_message = self._convert_calibre(file_path, format_old_ext, format_new_ext, has_cover)

        if check == 0:
            cur_book = local_db.get_book(book_id)
            if os.path.isfile(file_path + format_new_ext):
                if self.settings['new_book_format'].upper() == 'KEPUB':
                    _log_fragment_anchored_toc(cur_book, file_path + format_new_ext)
                new_format = local_db.session.query(db.Data).filter(db.Data.book == book_id) \
                    .filter(db.Data.format == self.settings['new_book_format'].upper()).one_or_none()
                if not new_format:
                    new_format = db.Data(name=cur_book.data[0].name,
                                         book_format=self.settings['new_book_format'].upper(),
                                         book=book_id, uncompressed_size=os.path.getsize(file_path + format_new_ext))
                    try:
                        local_db.session.merge(new_format)
                        if self.settings['new_book_format'].upper() in ['KEPUB', 'EPUB', 'EPUB3']:
                            # A derived sibling format (EPUB -> KEPUB) must not
                            # advance the Kobo entitlement clock: the device
                            # already holds these bytes (see helper docstring).
                            helper.mark_book_format_materialised(
                                cur_book, self.settings['new_book_format'])
                        local_db.session.commit()
                    except SQLAlchemyError as e:
                        local_db.session.rollback()
                        log.error("Database error: %s", e)
                        local_db.session.close()
                        self._handleError(error_message)
                        return
                self.results['path'] = cur_book.path
                self.title = cur_book.title
                self.results['title'] = self.title
                # #1110: the start of a conversion was logged but its success
                # was not, so a finished conversion looked like a stalled one.
                log.info("Book id %d converted from %s to %s.",
                         book_id, format_old_ext, format_new_ext)
                if not config.config_use_google_drive:
                    self._handleSuccess()
                return os.path.basename(file_path + format_new_ext)
            else:
                error_message = N_('%(format)s format not found on disk', format=format_new_ext.upper())
        local_db.session.close()
        log.info("ebook converter failed with error while converting book")
        if not error_message:
            error_message = N_('Ebook converter failed with unknown error')
        else:
            log.error(error_message)
        self._handleError(error_message)
        return

    def _book_has_annotations(self):
        """True when any user holds a highlight or note against this book.

        Conversion targets a book already in the library, so this task can be
        asked to regenerate the KEPUB of something that has been read and
        highlighted. Splitting renames spine documents; every stored annotation
        is anchored to the document it was made in (Kobo `ContentID`, web-reader
        `cfi_range`, KOReader position), so renaming strands them. Normalization
        never renames anything, which is why only the split is withheld.

        Uses `ub.init_db_thread()` rather than the global `ub.session`: this runs
        on a worker thread, and the global session belongs to the web request
        (see cps/tasks/annotation_sync.py).

        Fails CLOSED. If the annotation store cannot be read this reports True and
        the package is merely normalized -- the behaviour before splitting
        existed, which is the safe side.
        """
        session = None
        try:
            session = ub.init_db_thread()
            return session.query(ub.Annotation).filter(
                ub.Annotation.book_id == self.book_id).first() is not None
        except Exception:
            log.exception(
                "Could not check annotations for book %s; not splitting its KEPUB",
                self.book_id)
            return True
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass

    def _convert_kepubify(self, file_path, format_old_ext, format_new_ext):
        # Only ever a copy made here. When the export fails, `filename` is the
        # library's own file, and removing that deleted the user's book.
        exported_copy = None
        if config.config_embed_metadata and config.config_binariesdir:
            tmp_dir, temp_file_name = helper.do_calibre_export(self.book_id, format_old_ext[1:])
            if tmp_dir and temp_file_name:
                filename = exported_copy = os.path.join(tmp_dir, temp_file_name + format_old_ext)
                temp_file_path = tmp_dir
            else:
                # Embed failed or timed out — convert the original file instead of crashing the task
                log.warning('Metadata export failed, converting without embedded metadata')
                filename = file_path + format_old_ext
                temp_file_path = os.path.dirname(file_path)
        else:
            filename = file_path + format_old_ext
            temp_file_path = os.path.dirname(file_path)
        quotes = [1, 3]
        command = [config.config_kepubifypath, filename, '-o', temp_file_path, '-i']
        try:
            p = process_open(command, quotes)
        except OSError as e:
            return 1, N_("Kepubify-converter failed: %(error)s", error=e)
        self.progress = 0.01

        def _log_kepubify_line(line):
            if isinstance(line, bytes):
                line = line.decode('utf-8', errors="ignore")
            line = line.strip('\r\n')
            if line:
                log.debug(line)

        # Same pipe-pair hazard as the ebook-convert path (#1110): this used to
        # read stdout to EOF and never drain stderr at all, so a chatty kepubify
        # could wedge the task. Draining stderr also gives us an error to report.
        kepubify_traceback = stream_process_output(p, _log_kepubify_line)

        # process returncode
        check = p.returncode
        if check != 0:
            for ele in kepubify_traceback:
                if isinstance(ele, bytes):
                    ele = ele.decode('utf-8', errors="ignore")
                log.debug(ele.strip('\r\n'))

        # move file
        if check == 0:
            converted_file = glob.glob(glob.escape(os.path.splitext(filename)[0]) + "*.kepub.epub")
            if len(converted_file) == 1:
                destination = file_path + format_new_ext
                temp_fd, temp_destination = tempfile.mkstemp(
                    dir=os.path.dirname(destination),
                    prefix="." + os.path.basename(destination) + ".",
                    suffix=".tmp")
                os.close(temp_fd)
                try:
                    copyfile(converted_file[0], temp_destination)
                    # Split only newly generated packages. Existing-library
                    # repair deliberately keeps the normalizer's default-off
                    # split policy because changing spine filenames can orphan
                    # annotations already stored on a Kobo.
                    # None means normalization or splitting could not process
                    # this package.
                    # Continue with the un-normalized KEPUB rather than failing the
                    # conversion: an un-normalized KEPUB is exactly what we ship
                    # today, whereas withholding it drops the user back to EPUB
                    # delivery, where a Kobo cannot save highlights at all
                    # (upstream calibre-web #1484). The normalizer already logs a
                    # warning, leaves the archive untouched, and _valid_archive
                    # below still rejects a genuinely corrupt one.
                    # `destination` is still the OLD package at this point —
                    # os.replace below is what swaps it — so it can be asked
                    # whether it was already split. Same rule as the upload path
                    # (F-bbd10e): an annotated book may be re-split only when the
                    # stored package was already split, because piece naming is
                    # deterministic and a re-split then reproduces the very names
                    # its annotations are anchored to.
                    from cps.services.kepub_spine_splitter import (
                        package_was_split_by_us,
                    )

                    may_split = not self._book_has_annotations() or (
                        os.path.exists(destination)
                        and package_was_split_by_us(destination))
                    normalize_kepub_package(
                        temp_destination, split_chapters=may_split)
                    if not _valid_archive(temp_destination, format_new_ext[1:]):
                        return 1, N_("Kepubify produced an invalid KEPUB archive")
                    os.replace(temp_destination, destination)
                finally:
                    if os.path.exists(temp_destination):
                        os.unlink(temp_destination)
                    try:
                        os.unlink(converted_file[0])
                    except OSError:
                        pass
            else:
                if exported_copy and os.path.isfile(exported_copy):
                    try:
                        os.remove(exported_copy)
                    except OSError:
                        pass
                return 1, N_("Converted file not found or more than one file in folder %(folder)s",
                             folder=os.path.dirname(file_path))

        if exported_copy and os.path.isfile(exported_copy):
            try:
                os.remove(exported_copy)
            except OSError:
                pass
        return check, None

    def _convert_calibre(self, file_path, format_old_ext, format_new_ext, has_cover):
        source = file_path + format_old_ext
        if format_old_ext.lower() in comic_page_order.COMIC_EXTENSIONS:
            with comic_page_order.prepared_comic_input(
                source,
                temp_parent=get_temp_dir(),
                rar_executable=getattr(config, "config_rarfile_location", None),
            ) as prepared_source:
                return self._run_calibre(prepared_source, file_path, format_new_ext, has_cover)
        if format_old_ext.lower() != '.pdf':
            return self._run_calibre(source, file_path, format_new_ext, has_cover)
        text_copy = os.path.join(get_temp_dir(), "text_" + str(uuid4()) + ".pdf")
        try:
            verdict = pdf_scan.check(source, text_copy)
            if verdict == pdf_scan.NO_TEXT:
                return 1, N_("This PDF is a scan without text, and its page images are too large to convert.")
            if verdict == pdf_scan.TEXT_ONLY:
                log.info("Book %s is a scan with very large page images, converting only its text", self.book_id)
                source = text_copy
            return self._run_calibre(source, file_path, format_new_ext, has_cover)
        finally:
            if os.path.exists(text_copy):
                os.remove(text_copy)

    def _run_calibre(self, source, file_path, format_new_ext, has_cover):
        path_tmp_opf = None
        try:
            # path_tmp_opf = self._embed_metadata()
            if config.config_embed_metadata:
                tmp_dir = get_temp_dir()
                calibredb_binarypath = os.path.join(config.config_binariesdir, SUPPORTED_CALIBRE_BINARIES["calibredb"])
                my_env = os.environ.copy()
                if config.config_calibre_split:
                    my_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(config.config_calibre_dir, "metadata.db")
                    library_path = config.config_calibre_split_dir
                else:
                    library_path = config.config_calibre_dir

                with content_server.ownership.operation(constants.CONFIG_DIR):
                    target = content_server.library_target()
                    opf_command = ([calibredb_binarypath, 'show_metadata', '--as-opf', str(self.book_id)]
                                   + (target.args or ['--with-library', library_path]))
                    p = process_open(calibredb_command(opf_command, target), env=my_env, newlines=False, stdin_payload=target.stdin)
                    lines = list()
                    calibre_traceback = stream_process_output(p, lines.append)
                check = p.returncode
                if check == 0:
                    path_tmp_opf = os.path.join(tmp_dir, "metadata_" + str(uuid4()) + ".opf")
                    with open(path_tmp_opf, 'wb') as fd:
                        fd.write(b''.join(lines))
                else:
                    # The probe runs with newlines=False, so these are bytes.
                    # Comparing them against str silently raised TypeError here
                    # and buried the real reason the metadata export failed.
                    error_message = ""
                    for ele in calibre_traceback:
                        if isinstance(ele, bytes):
                            ele = ele.decode('utf-8', errors="ignore")
                        ele = ele.strip('\r\n')
                        if ele and not ele.startswith('Traceback') and not ele.startswith('  File'):
                            error_message = N_("Calibre failed with error: %(error)s", error=ele)
                    return check, error_message
            quotes = [1, 2]
            quotes_index = 3
            command = [config.config_converterpath, source,
                       (file_path + format_new_ext)]
            if config.config_embed_metadata:
                quotes.append(4)
                quotes_index = 5
                command.extend(['--from-opf', path_tmp_opf])
                if has_cover:
                    quotes.append(6)
                    command.extend(['--cover', os.path.join(os.path.dirname(file_path), 'cover.jpg')])
                    quotes_index = 7
            if config.config_calibre:
                parameters = re.findall(r"(--[\w-]+)(?:(\s(?:(\".+\")|(?:.+?)))(?:\s|$))?",
                                        config.config_calibre, re.IGNORECASE | re.UNICODE)
                if parameters:
                    for param in parameters:
                        command.append(strip_whitespaces(param[0]))
                        quotes_index += 1
                        if param[1] != "":
                            parsed = strip_whitespaces(param[1]).strip("\"")
                            command.append(parsed)
                            quotes.append(quotes_index)
                            quotes_index += 1
            # #724: route the converter at the user's Calibre config dir so
            # input-format plugins (KFX Input, etc.) load. Without this,
            # ebook-convert inherits HOME=/root/.config/calibre — not writable by
            # the abc service user — so Calibre silently falls back to a throwaway
            # temp config dir with no plugins registered and dies with
            # "No plugin to handle input format: kfx". Mirrors embed_helper's
            # do_calibre_export, which already sets HOME=/config +
            # CALIBRE_CONFIG_DIRECTORY=/config/.config/calibre when the opt-in
            # CWA_CALIBRE_USER_PLUGINS feature is enabled (no-op when disabled).
            from cps.services import calibre_user_plugins
            convert_env = calibre_user_plugins.apply_to_env(os.environ.copy())
            p = process_open(command, quotes, convert_env, newlines=False)
        except OSError as e:
            return 1, N_("Ebook-converter failed: %(error)s", error=e)

        def _handle_stdout_line(nextline):
            if isinstance(nextline, bytes):
                nextline = nextline.decode('utf-8', errors="ignore").strip('\r\n')
            if nextline:
                log.debug(nextline)
            # parse progress string from calibre-converter
            progress = re.search(r"(\d+)%\s.*", nextline)
            if progress:
                self.progress = int(progress.group(1)) / 100
                if config.config_use_google_drive:
                    self.progress *= 0.9

        # Drain both pipes together. Reading stderr only after the child
        # exits deadlocks on chatty converters, notably PDF input (#1110).
        calibre_traceback = stream_process_output(p, _handle_stdout_line)

        # process returncode
        check = p.returncode
        error_message = ""
        for ele in calibre_traceback:
            ele = ele.decode('utf-8', errors="ignore").strip('\n')
            log.debug(ele)
            if not ele.startswith('Traceback') and not ele.startswith('  File'):
                error_message = N_("Calibre failed with error: %(error)s", error=ele)
        return check, error_message

    @property
    def name(self):
        return N_("Convert")

    def __str__(self):
        if self.ereader_mail:
            return "Convert Book {} and mail it to {}".format(self.book_id, self.ereader_mail)
        else:
            return "Convert Book {}".format(self.book_id)

    @property
    def is_cancellable(self):
        return False
