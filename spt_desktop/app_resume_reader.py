"""Resume-read lifecycle for the Audit Program suggest action.

Split from ``app.py``'s ``_KkpWindowsMixin`` so no single mixin unit exceeds
the reviewed length ratchet. The read runs off the Tk thread: the operator
scope is validated synchronously, then one owned worker read runs on a
daemon thread and delivers exactly one outcome to ``receive`` on the Tk
thread — ``(npwp, year, rows, year_basis)`` on success or
``(npwp, year, None, None)`` after any failure, so the editor can report the
failure explicitly instead of mistaking it for a stale arrival. A newer
read, the editor's Stop/close paths or disposal cancel and reap the previous
read, and its outcome is discarded as stale.
"""
import queue
import re
import threading


class _ResumeReadMixin:
    def _reap_resume_reads(self):
        """Reap completed resume-reader threads without blocking Tk."""
        retiring = getattr(self, '_resume_read_threads', [])
        alive = []
        for thread in retiring:
            thread.join(timeout=0)
            if thread.is_alive():
                alive.append(thread)
        self._resume_read_threads = alive

    def _cancel_resume_read(self):
        """Cancel an in-flight resume read and track it for retirement.

        The owned worker tree is reaped by the controller's collector when
        the read observes the event. The app background thread is tracked and
        reaped non-blockingly; it exits after the collector retires the owned
        worker and stdout reader thread.
        """
        self._reap_resume_reads()
        current = getattr(self, '_resume_read_thread', None)
        if self._resume_read_cancel is not None:
            self._resume_read_cancel.set()
            self._resume_read_cancel = None
            if current is not None and current.is_alive():
                retiring = getattr(self, '_resume_read_threads', None)
                if retiring is None:
                    retiring = []
                    self._resume_read_threads = retiring
                retiring.append(current)
        self._resume_read_thread = None

    def _start_resume_read(self, receive):
        """Start one bounded read-only resume read off the Tk thread.

        Validates the operator scope synchronously, then runs the owned
        worker on a daemon thread and delivers exactly one outcome to
        ``receive`` on the Tk thread: ``(npwp, year, rows, year_basis)`` on
        success or ``(npwp, year, None, None)`` after any failure. Returns
        ``(npwp, year)`` when started; raises ValueError for an invalid
        scope or a busy controller. A newer read, the editor's Stop/close
        paths or disposal cancel and reap the previous one, and its outcome
        is discarded as stale.
        """
        npwp = self.npwp.get().strip()
        year = self.year.get().strip()
        if not re.fullmatch(r'[0-9]{16}', npwp) or not re.fullmatch(r'[0-9]{4}', year):
            raise ValueError('NPWP atau tahun pajak belum lengkap untuk membaca resume.')
        if self.controller.active:
            raise ValueError('Saran dari data belum dapat dijalankan sekarang.')
        self._cancel_resume_read()
        cancelled = threading.Event()
        self._resume_read_cancel = cancelled
        work = queue.Queue(maxsize=1)

        def read():
            try:
                rows, year_basis = self.controller.read_resume_rows(
                    npwp, year, cancelled=cancelled.is_set)
                work.put((npwp, year, rows, year_basis))
            except (OSError, ValueError, RuntimeError):
                # An explicit failure outcome: the editor reports the suggest
                # error instead of silently treating it as a stale arrival.
                work.put((npwp, year, None, None))

        def poll():
            self._reap_resume_reads()
            if self._disposed or self._resume_read_cancel is not cancelled:
                return  # Superseded by a newer read or disposed: discard.
            try:
                outcome = work.get_nowait()
            except queue.Empty:
                self.root.after(100, poll)
                return
            self._resume_read_cancel = None
            self._resume_read_thread = None
            self._reap_resume_reads()
            if cancelled.is_set():
                return  # Cancelled after completion; the result is stale.
            receive(*outcome)

        thread = threading.Thread(target=read, name='spt-resume-reader', daemon=True)
        self._resume_read_thread = thread
        thread.start()
        self.root.after(100, poll)
        return npwp, year

    def _resume_scope(self):
        """Return the main-window operator scope for suggestion binding."""
        return self.npwp.get().strip(), self.year.get().strip()
