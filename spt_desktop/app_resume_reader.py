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
import tkinter as tk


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

    def _schedule_resume_reap(self):
        """Keep reaping retiring read threads until none remain or Tk dies."""
        if getattr(self, '_disposed', False):
            return
        if getattr(self, '_resume_reap_after', None) is not None:
            return

        def tick():
            self._resume_reap_after = None
            if getattr(self, '_disposed', False):
                return
            self._reap_resume_reads()
            if getattr(self, '_resume_read_threads', []) and not getattr(self, '_disposed', False):
                try:
                    self._resume_reap_after = self.root.after(200, tick)
                except tk.TclError:
                    self._resume_reap_after = None

        try:
            self._resume_reap_after = self.root.after(200, tick)
        except tk.TclError:
            self._resume_reap_after = None

    def _cancel_resume_read(self):
        """Cancel an in-flight resume read and track it for retirement.

        The owned worker tree is reaped by the controller's collector when
        the read observes the event. The app background thread is tracked and
        reaped non-blockingly; it exits after the collector retires the owned
        worker and stdout reader thread.
        """
        self._reap_resume_reads()
        current = getattr(self, '_resume_read_thread', None)
        cancelled = False
        if self._resume_read_cancel is not None:
            cancelled = True
            self._resume_read_cancel.set()
            self._resume_read_cancel = None
            poll_after = getattr(self, '_resume_poll_after', None)
            if poll_after is not None:
                try:
                    self.root.after_cancel(poll_after)
                except tk.TclError:
                    # Tk may already be gone or the callback has fired; cancellation is best-effort.
                    pass
                self._resume_poll_after = None
            if current is not None and current.is_alive():
                retiring = getattr(self, '_resume_read_threads', None)
                if retiring is None:
                    retiring = []
                    self._resume_read_threads = retiring
                retiring.append(current)
            self._schedule_resume_reap()
        self._resume_read_thread = None
        return cancelled

    def _dispose_resume_reads(self):
        """Cancel reads, stop Tk callbacks and release scope traces on disposal."""
        self._cancel_resume_read()
        for attribute in ('_resume_reap_after', '_resume_poll_after'):
            after_id = getattr(self, attribute, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    # The callback already ran or Tk is tearing down; disposal clears the id anyway.
                    pass
                setattr(self, attribute, None)
        self._remove_resume_scope_traces()

    def _validated_resume_scope(self):
        npwp = self.npwp.get().strip()
        year = self.year.get().strip()
        if not re.fullmatch(r'[0-9]{16}', npwp) or not re.fullmatch(r'[0-9]{4}', year):
            raise ValueError('NPWP atau tahun pajak belum lengkap untuk membaca resume.')
        if self.controller.active:
            raise ValueError('Saran dari data belum dapat dijalankan sekarang.')
        return npwp, year

    def _prepare_resume_read_start(self):
        self._ensure_resume_scope_traces()
        self._cancel_resume_read()
        if any(thread.is_alive() for thread in getattr(self, '_resume_read_threads', [])):
            raise ValueError('Pembacaan resume sebelumnya masih dihentikan; coba lagi setelah selesai.')
        retirement_failed = getattr(self, '_resume_retirement_failed', None)
        if retirement_failed is not None and retirement_failed.is_set():
            raise ValueError('Pembacaan resume sebelumnya belum selesai dihentikan; mulai ulang aplikasi jika masalah berlanjut.')
        return getattr(self, '_resume_scope_generation', 0)

    def _start_resume_read(self, receive):
        """Start one bounded read-only resume read off the Tk thread.

        Validates the operator scope synchronously, then runs the owned
        worker on a daemon thread and delivers exactly one outcome to
        ``receive`` on the Tk thread: ``(npwp, year, rows, year_basis)`` on
        success or ``(npwp, year, None, None)`` after any failure. Returns
        ``(npwp, year, scope_generation)`` when started; raises ValueError for an invalid
        scope or a busy controller. A newer read, the editor's Stop/close
        paths or disposal cancel and reap the previous one, and its outcome
        is discarded as stale.
        """
        npwp, year = self._validated_resume_scope()
        scope_generation = self._prepare_resume_read_start()
        cancelled = threading.Event()
        self._resume_read_cancel = cancelled
        poll_generation = getattr(self, '_resume_poll_generation', 0) + 1
        self._resume_poll_generation = poll_generation
        work = queue.Queue(maxsize=1)

        def read():
            try:
                rows, year_basis = self.controller.read_resume_rows(
                    npwp, year, cancelled=cancelled.is_set)
                work.put((npwp, year, rows, year_basis))
            except (OSError, ValueError, RuntimeError) as error:
                if getattr(error, 'resume_retirement_failed', False):
                    failed = getattr(self, '_resume_retirement_failed', None)
                    if failed is None:
                        failed = threading.Event()
                        self._resume_retirement_failed = failed
                    failed.set()
                # An explicit failure outcome: the editor reports the suggest
                # error instead of silently treating it as a stale arrival.
                work.put((npwp, year, None, None))

        def poll():
            if getattr(self, '_resume_poll_generation', 0) != poll_generation:
                return  # Stale callback from a cancelled/superseded read.
            self._resume_poll_after = None
            self._reap_resume_reads()
            if self._disposed or self._resume_read_cancel is not cancelled:
                return  # Superseded by a newer read or disposed: discard.
            try:
                outcome = work.get_nowait()
            except queue.Empty:
                # Disposal/supersession returned above; this callback is stale-safe.
                self._resume_poll_after = self.root.after(100, poll)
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
        self._resume_poll_after = self.root.after(100, poll)
        return npwp, year, scope_generation

    def _ensure_resume_scope_traces(self):
        """Track main-window NPWP/year writes, including restore-after-change."""
        if getattr(self, '_resume_scope_traces', False):
            return
        self._resume_scope_generation = 0
        tokens = []
        for variable in (self.npwp, self.year):
            token = variable.trace_add('write', self._on_resume_scope_changed)
            tokens.append((variable, token))
        self._resume_scope_trace_tokens = tokens
        self._resume_scope_traces = True

    def _remove_resume_scope_traces(self):
        for variable, token in getattr(self, '_resume_scope_trace_tokens', []):
            try:
                variable.trace_remove('write', token)
            except (tk.TclError, AttributeError):
                # Teardown can invalidate Tk variables or trace tokens; reset token state below.
                pass
        self._resume_scope_trace_tokens = []
        self._resume_scope_traces = False

    def _on_resume_scope_changed(self, *_args):
        self._resume_scope_generation = getattr(self, '_resume_scope_generation', 0) + 1

    def _resume_scope(self):
        """Return the main-window operator scope and its monotonic generation."""
        return (self.npwp.get().strip(), self.year.get().strip(),
                getattr(self, '_resume_scope_generation', 0))
