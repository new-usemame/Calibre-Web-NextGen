# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import smtplib
import ssl
import threading
import socket
import mimetypes

from io import StringIO
from email.message import EmailMessage
from email.utils import formatdate, parseaddr, make_msgid
from email.generator import Generator
from flask_babel import lazy_gettext as N_

from cps.services.worker import CalibreTask
from cps.services import gmail
from cps.services.mail_error import compose_smtp_error_text
from cps.embed_helper import do_calibre_export
from cps import logger, config
from cps import gdriveutils
from cps.string_helper import strip_whitespaces
import uuid

log = logger.create()

CHUNKSIZE = 8192


# Class for sending email with ability to get current progress
class EmailBase:

    transferSize = 0
    progress = 0

    def data(self, msg):
        self.transferSize = len(msg)
        (code, resp) = smtplib.SMTP.data(self, msg)
        self.progress = 0
        return (code, resp)

    signing_in = False

    def auth(self, *args, **kwargs):
        # AUTH LOGIN and CRAM-MD5 send the password on lines of its own, which
        # nothing in the text gives away.
        self.signing_in = True
        try:
            return super().auth(*args, **kwargs)
        finally:
            self.signing_in = False

    def send(self, strg):
        """Send `strg' to the server."""
        if self.signing_in:
            log.debug("send: <sign-in details>")
        else:
            log.debug_no_auth('send: {}'.format(strg[:300]))
        if hasattr(self, 'sock') and self.sock:
            try:
                if self.transferSize:
                    lock = threading.Lock()
                    lock.acquire()
                    self.transferSize = len(strg)
                    lock.release()
                    for i in range(0, self.transferSize, CHUNKSIZE):
                        if isinstance(strg, bytes):
                            self.sock.send((strg[i:i + CHUNKSIZE]))
                        else:
                            self.sock.send((strg[i:i + CHUNKSIZE]).encode('utf-8'))
                        lock.acquire()
                        self.progress = i
                        lock.release()
                else:
                    self.sock.sendall(strg.encode('utf-8'))
            except socket.error:
                self.close()
                raise smtplib.SMTPServerDisconnected('Server not connected')
        else:
            raise smtplib.SMTPServerDisconnected('please run connect() first')

    @classmethod
    def _print_debug(cls, *args):
        log.debug(args)

    def getTransferStatus(self):
        if self.transferSize:
            lock2 = threading.Lock()
            lock2.acquire()
            value = int((float(self.progress) / float(self.transferSize))*100)
            lock2.release()
            return value / 100
        else:
            return 1


# Class for sending email with ability to get current progress, derived from emailbase class
class Email(EmailBase, smtplib.SMTP):

    def __init__(self, *args, **kwargs):
        smtplib.SMTP.__init__(self, *args, **kwargs)


# Class for sending ssl encrypted email with ability to get current progress, , derived from emailbase class
class EmailSSL(EmailBase, smtplib.SMTP_SSL):

    def __init__(self, *args, **kwargs):
        smtplib.SMTP_SSL.__init__(self, *args, **kwargs)


class TaskEmail(CalibreTask):
    def __init__(self, subject, filepath, attachment, settings, recipient, task_message, text, id=0, internal=False,
                 html=None, cover_user_id=None, attachment_name=None):
        super(TaskEmail, self).__init__(task_message)
        self.subject = subject
        self.attachment = attachment
        self.attachment_name = attachment_name or attachment
        self.settings = settings
        self.filepath = filepath
        self.recipient = recipient
        self.text = text
        # Fork #225: optional HTML alternative. When set, the message becomes
        # multipart/alternative (text/plain + text/html) so HTML-capable mail
        # clients render the rich body while plain-text clients fall back to
        # ``text``. Defaults to None so every existing caller (send-to-eReader,
        # registration, test mail) is unchanged single-part text/plain.
        self.html = html
        self.asyncSMTP = None
        self.book_id = id
        self.cover_user_id = cover_user_id
        self.results = dict()

    # from calibre code:
    # https://github.com/kovidgoyal/calibre/blob/731ccd92a99868de3e2738f65949f19768d9104c/src/calibre/utils/smtp.py#L60
    def get_msgid_domain(self):
        try:
            # Parse out the address from the From line, and then the domain from that
            from_email = parseaddr(self.settings["mail_from"])[1]
            msgid_domain = strip_whitespaces(from_email.partition('@')[2])
            # This can sometimes sneak through parseaddr if the input is malformed
            msgid_domain = strip_whitespaces(msgid_domain.rstrip('>'))
        except Exception:
            msgid_domain = ''
        return msgid_domain or 'calibre-web.com'

    def prepare_message(self):
        message = EmailMessage()
        # message = MIMEMultipart()
        message['From'] = self.settings["mail_from"]
        message['To'] = self.recipient
        message['Subject'] = self.subject
        message['Date'] = formatdate(localtime=True)
        message['Message-ID'] = make_msgid(domain=self.get_msgid_domain())
        message.set_content(str(self.text), cte="base64")   # as text, so that it names its charset
        # Fork #225: add the HTML alternative before any attachment so the
        # resulting structure is multipart/alternative (then nested under
        # multipart/mixed if an attachment is also present).
        if self.html:
            message.add_alternative(self.html, subtype="html")
        if self.attachment:
            data = self._get_attachment(self.filepath, self.attachment)
            if data:
                # Set mimetype
                content_type, encoding = mimetypes.guess_type(self.attachment)
                if content_type is None or encoding is not None:
                    content_type = 'application/octet-stream'
                main_type, sub_type = content_type.split('/', 1)
                message.add_attachment(data, maintype=main_type, subtype=sub_type, filename=self.attachment_name)
            else:
                self._handleError("Attachment not found")
                return
        return message

    def run(self, worker_thread):
        try:
            # create MIME message
            msg = self.prepare_message()
            if not msg:
                return
            if self.settings['mail_server_type'] == 0:
                self.send_standard_email(msg)
            else:
                self.send_gmail_email(msg)
        except MemoryError as e:
            log.error_or_exception(e, stacklevel=3)
            self._handleError('MemoryError sending e-mail: {}'.format(str(e)))
        except (smtplib.SMTPException, smtplib.SMTPAuthenticationError) as e:
            log.error_or_exception(e, stacklevel=3)
            text = compose_smtp_error_text(e)
            self._handleError('Smtplib Error sending e-mail: {}'.format(text))
        except (socket.error) as e:
            log.error_or_exception(e, stacklevel=3)
            self._handleError('Socket Error sending e-mail: {}'.format(e.strerror))
        except Exception as ex:
            log.error_or_exception(ex, stacklevel=3)
            self._handleError('Error sending e-mail: {}'.format(ex))

    def send_standard_email(self, msg):
        use_ssl = int(self.settings.get('mail_use_ssl', 0))
        timeout = 600  # set timeout to 5mins
        use_unverified_context = os.getenv("SMTP_ALLOW_UNVERIFIED_SSL", "false").strip().lower() in ("1", "true", "yes", "on")

        # on python3 debugoutput is caught with overwritten _print_debug function
        log.debug("Start sending e-mail")
        if use_ssl == 2:
            context = ssl.create_default_context()
            if use_unverified_context:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            self.asyncSMTP = EmailSSL(self.settings["mail_server"], self.settings["mail_port"],
                                       timeout=timeout, context=context)
        else:
            self.asyncSMTP = Email(self.settings["mail_server"], self.settings["mail_port"], timeout=timeout)

        # link to logginglevel
        if logger.is_debug_enabled():
            self.asyncSMTP.set_debuglevel(1)
        if use_ssl == 1:
            context = ssl.create_default_context()
            if use_unverified_context:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            self.asyncSMTP.starttls(context=context)
        if self.settings["mail_password_e"]:
            self.asyncSMTP.login(str(self.settings["mail_login"]), str(self.settings["mail_password_e"]))

        # Convert message to something to send
        fp = StringIO()
        gen = Generator(fp, mangle_from_=False)
        gen.flatten(msg)

        self.asyncSMTP.sendmail(self.settings["mail_from"], self.recipient, fp.getvalue())
        self.asyncSMTP.quit()
        self._handleSuccess()
        log.debug("E-mail send successfully")

    def send_gmail_email(self, message):
        gmail.send_messsage(self.settings.get('mail_gmail_token', None), message)
        self._handleSuccess()

    @property
    def progress(self):
        if self.asyncSMTP is not None:
            return self.asyncSMTP.getTransferStatus()
        else:
            return self._progress

    @progress.setter
    def progress(self, x):
        """This gets explicitly set when handle(Success|Error) are called. In this case, remove the SMTP connection"""
        if x == 1:
            self.asyncSMTP = None
            self._progress = x

    def _register_kosync_checksum(self, file_path, book_format, attachment_name):
        """Register the sync fingerprint of the file we are about to email.

        KOReader identifies a book by hashing the file it holds. The download
        path already registers the exact file it serves; this path registered
        nothing, so a book delivered by "Send to Reader" was a file the server
        had never hashed. The device's progress push arrived carrying a
        checksum nothing matched, the position was stored orphaned, and it
        never appeared in the library — logged as `No book found for checksum`
        (#627). Users whose main workflow is emailing books to a reader had
        sync that silently did nothing.

        Two digests are registered and the distinction matters. The CONTENT
        digest covers the bytes actually attached, which with metadata
        embedding turned on are NOT the library file's bytes. The FILENAME
        digest covers the attachment name the recipient sees — deliberately
        not this file's basename, which for a staged export is a temp name no
        device will ever know.

        Gated on is_koreader_sync_enabled(): without sync the checksum table
        is never created and every write raises "no such table" (CWA #1183).
        Never fatal — failing to register a sync hint must not cost the user
        the email itself.
        """
        try:
            from cps.progress_syncing import calculate_and_store_checksum
            from cps.progress_syncing.settings import is_koreader_sync_enabled

            if not is_koreader_sync_enabled():
                return
            calculate_and_store_checksum(
                book_id=self.book_id,
                book_format=(book_format or "").upper(),
                file_path=file_path,
                # The MIME name may keep ":" (#2650), but a reader's storage
                # cannot hold it, so match on the name the device can store.
                filename_for_matching=(attachment_name or "").replace(":", "_") or None,
            )
        except Exception as ex:
            log.error("Failed to register KOReader checksum for emailed book %s: %s",
                      self.book_id, ex)

    def _personal_cover_copy(self, datafile, extension):
        """Return the sender's personal-cover copy of ``datafile``, or None.

        The cover choice is read through a session of this task's own: this
        runs on WorkerThread, and a lookup through ``ub.session`` (which web
        requests share) fails while a request is committing, silently
        e-mailing the library cover instead.
        """
        if self.cover_user_id is None:
            return None
        from cps import ub
        from cps.services import user_cover
        with ub.owned_session() as app_session:
            return user_cover.materialize_delivery_copy(
                self.cover_user_id, self.book_id, datafile, extension, session=app_session)

    def _get_attachment(self, book_path, filename):
        """Get file as MIMEBase message"""
        calibre_path = config.get_book_path()
        extension = os.path.splitext(filename)[1][1:]
        if config.config_use_google_drive:
            df = gdriveutils.getFileFromEbooksFolder(book_path, filename)
            if df:
                datafile = os.path.join(calibre_path, book_path, filename)
                if not os.path.exists(os.path.join(calibre_path, book_path)):
                    os.makedirs(os.path.join(calibre_path, book_path))
                df.GetContentFile(datafile)
            else:
                return None
            if config.config_binariesdir and config.config_embed_metadata:
                data_path, data_file = do_calibre_export(self.book_id, extension)
                if data_path and data_file and os.path.isfile(os.path.join(data_path, data_file + "." + extension)):
                    datafile = os.path.join(data_path, data_file + "." + extension)
                else:
                    log.warning('Metadata export produced no file, sending without embedded metadata')
            source_datafile = datafile
            personal_copy = None
            try:
                personal_copy = self._personal_cover_copy(datafile, extension)
                if personal_copy is not None:
                    datafile = os.path.join(
                        personal_copy[0], personal_copy[1] + "." + extension)
            except Exception as ex:
                log.warning("Could not prepare personal-cover email attachment: %s", ex)
            self._register_kosync_checksum(datafile, extension, self.attachment_name)
            with open(datafile, 'rb') as file_:
                data = file_.read()
            if personal_copy is not None:
                os.remove(datafile)
            os.remove(source_datafile)
        else:
            library_datafile = os.path.join(calibre_path, book_path, filename)
            datafile = library_datafile
            try:
                if config.config_binariesdir and config.config_embed_metadata:
                    data_path, data_file = do_calibre_export(self.book_id, extension)
                    if data_path and data_file:
                        export_file = os.path.join(data_path, data_file + "." + extension)
                        if os.path.isfile(export_file):
                            datafile = export_file
                        else:
                            log.warning('Metadata export produced no file, sending without embedded metadata')
                source_datafile = datafile
                personal_copy = None
                try:
                    personal_copy = self._personal_cover_copy(datafile, extension)
                    if personal_copy is not None:
                        datafile = os.path.join(
                            personal_copy[0], personal_copy[1] + "." + extension)
                except Exception as ex:
                    log.warning("Could not prepare personal-cover email attachment: %s", ex)
                self._register_kosync_checksum(datafile, extension, self.attachment_name)
                with open(datafile, 'rb') as file_:
                    data = file_.read()
                if personal_copy is not None:
                    os.remove(datafile)
                if source_datafile != library_datafile:
                    os.remove(source_datafile)
            except IOError as e:
                log.error_or_exception(e, stacklevel=3)
                log.error('The requested file could not be read. Maybe wrong permissions?')
                return None
        return data

    @property
    def name(self):
        return N_("E-mail")

    @property
    def is_cancellable(self):
        return False

    def __str__(self):
        return "E-mail {}, {}".format(self.name, self.subject)
