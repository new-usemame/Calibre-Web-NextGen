# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from flask_babel import lazy_gettext as N_

from cps.services import library_jobs
from cps.services.worker import CalibreTask, STAT_CANCELLED, STAT_ENDED


class _LibraryJobTask(CalibreTask):
    """Surface a scheduled run of a library-wide job in the Tasks UI.

    Starts, follows and cancels the run through the same service as the admin
    pages, so a scheduled run that fires while another is active is refused
    rather than breaking the active one (#3097).
    """

    job = None

    def run(self, worker_thread):
        run = self.job.start()
        if run is None:
            self._handleError(f"{self.name} is already running; this run was not started.")
            return

        while True:
            finished = run.done.wait(0.5)
            if self.stat in (STAT_CANCELLED, STAT_ENDED):
                # Only the run this task started, never one started from the page since.
                self.job.cancel(run)
                return
            if finished:
                break
            progress = self.job.status()['progress']
            if progress['total'] > 0:
                # Cap below 1 until the run ends, so the bar does not show done early.
                self.progress = min(0.99, max(self.progress, progress['current'] / progress['total']))

        if run.outcome == library_jobs.FINISHED:
            self._handleSuccess()
        else:
            self._handleError(f"{self.name} could not complete. Check its log and retry.")

    @property
    def is_cancellable(self):
        return True


class TaskConvertLibraryRun(_LibraryJobTask):
    job = library_jobs.convert_library

    def __init__(self):
        super().__init__(N_("Convert Library – full run"))

    @property
    def name(self):
        return N_("Convert Library")


class TaskEpubFixerRun(_LibraryJobTask):
    job = library_jobs.epub_fixer

    def __init__(self):
        super().__init__(N_("EPUB Fixer – full run"))

    @property
    def name(self):
        return N_("EPUB Fixer")
