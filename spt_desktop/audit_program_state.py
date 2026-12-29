"""Tk-free state machine that owns Audit Program editor enablement.

The editor window previously repeated the combined guard
``load_active or catalog_recovery or editor_dialog_open`` around every action
and re-derived button states in several mixins. This module owns that state
explicitly so every enable/disable outcome is unit-testable headless.

``Phase`` covers the busy dimension (idle, loading, posting, syncing, and a
cancellable local resume read). Catalog recovery is a state beside the phase,
not a phase replacement: a confirmed live load may run while recovery is
active and a refused load keeps recovery, so collapsing both into one enum
would lose that behavior. The editor dialog is an orthogonal flag: it never
changes widget states, it only refuses actions, exactly like the previous
repeated guard.
"""

import enum


class Phase(enum.Enum):
    """Busy phase of the Audit Program editor."""

    IDLE = 'idle'
    LOADING = 'loading'
    POSTING = 'posting'
    SYNCING = 'syncing'
    UPLOADING = 'uploading'
    RESUME_READING = 'resume_reading'


ACTIONS = frozenset({
    'load_live', 'sync_catalog', 'save_template', 'load_template', 'save_draft',
    'post', 'upload_attachment', 'delete_attachment', 'suggest', 'add_position',
    'edit_position', 'remove_position',
    'edit_uraian', 'duplicate_position',
    'add_document', 'edit_document', 'remove_document',
    'stop',
})

CONTROLS = frozenset({
    'load', 'sync', 'template', 'load_template', 'save', 'post', 'upload_attachment',
    'delete_attachment', 'stop',
    'suggest', 'add_position', 'edit_position', 'remove_position', 'edit_uraian',
    'duplicate_position',
    'add_document', 'edit_document', 'remove_document',
    'case_inputs', 'notebook', 'tables', 'notes',
})

_SELECTION_CONTROLS = frozenset({
    'edit_position', 'remove_position', 'edit_uraian',
    'duplicate_position', 'edit_document', 'remove_document',
    'delete_attachment',
})


class AuditProgramEditorState:
    """Own editor phase, catalog recovery, live provenance and dialog flag."""

    def __init__(self):
        self._phase = Phase.IDLE
        self._recovery = False
        self._mapping_recovery = False
        self._dialog_open = False
        self._live_loaded = False

    @property
    def phase(self):
        return self._phase

    @property
    def busy(self):
        return self._phase is not Phase.IDLE

    @property
    def recovery(self):
        return self._recovery

    @property
    def mapping_recovery(self):
        return self._mapping_recovery

    @property
    def dialog_open(self):
        return self._dialog_open

    @property
    def live_loaded(self):
        return self._live_loaded

    def begin_load(self):
        self._phase = Phase.LOADING

    def begin_post(self):
        self._phase = Phase.POSTING

    def begin_upload(self):
        self._phase = Phase.UPLOADING

    def begin_sync(self):
        self._phase = Phase.SYNCING

    def begin_resume_read(self):
        self._phase = Phase.RESUME_READING

    def end_phase(self):
        self._phase = Phase.IDLE

    def enter_recovery(self):
        self._recovery = True

    def exit_recovery(self):
        self._recovery = False

    def enter_mapping_recovery(self):
        self._mapping_recovery = True

    def exit_mapping_recovery(self):
        self._mapping_recovery = False

    def set_dialog_open(self, dialog_open):
        self._dialog_open = bool(dialog_open)

    def set_live_loaded(self, live_loaded):
        self._live_loaded = bool(live_loaded)

    def action_allowed(self, action):
        """Return whether the operator may run one named editor action."""
        if action not in ACTIONS:
            raise ValueError(f'Unknown editor action: {action}')
        if action == 'stop':
            return self.busy
        if action == 'load_live':
            # Recovery keeps the load available behind an explicit confirmation
            # that the window asks for before starting the worker.
            return not self.busy and not self._dialog_open
        if action == 'sync_catalog':
            # A live-load mapping refusal leaves only this read-only catalog
            # refresh available before a successful load commits.
            return (not self.busy and not self._dialog_open and (
                self._mapping_recovery or (self._live_loaded and not self._recovery)))
        if self._mapping_recovery or not self._live_loaded:
            return False
        if action == 'save_draft':
            return not self.busy and not self._dialog_open
        if action in ('post', 'upload_attachment'):
            return not self.busy and not self._recovery and not self._dialog_open
        # save_template, load_template, suggest and every row action share the
        # previous combined guard after live-load provenance.
        return not self.busy and not self._recovery and not self._dialog_open

    def control_enabled(self, control, *, selected=False):
        """Return whether one named control is enabled for the current state."""
        if control not in CONTROLS:
            raise ValueError(f'Unknown editor control: {control}')
        if control == 'stop':
            return self.busy
        if control == 'load':
            return not self.busy
        if control in ('case_inputs', 'notebook', 'tables', 'notes'):
            return not self.busy
        if control == 'sync':
            return not self.busy and (
                self._mapping_recovery or (self._live_loaded and not self._recovery))
        if self._mapping_recovery or not self._live_loaded:
            return False
        if control == 'save':
            return not self.busy
        if control in ('post', 'upload_attachment'):
            return not self.busy and not self._recovery
        if control in _SELECTION_CONTROLS:
            return not self.busy and not self._recovery and bool(selected)
        return not self.busy and not self._recovery
