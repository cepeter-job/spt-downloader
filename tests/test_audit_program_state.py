"""Headless coverage of the Audit Program editor state machine.

The machine replaces the previously repeated
``load_active or catalog_recovery or editor_dialog_open`` guards. The
combination tests enumerate every (phase, recovery, live-loaded, dialog-open,
selection) state and assert each control and action outcome reproduces the
old guard logic exactly.
"""

import itertools

import pytest

from spt_desktop.audit_program_state import ACTIONS, CONTROLS, AuditProgramEditorState, Phase


PHASES = (Phase.IDLE, Phase.LOADING, Phase.POSTING, Phase.SYNCING)


def old_control_enabled(control, *, phase, recovery, live_loaded, dialog_open, selected):
    """The guard logic as it behaved before the state machine existed."""
    load_active = phase is not Phase.IDLE
    if control == 'stop':
        return load_active
    if control == 'load':
        return not load_active
    if control in ('case_inputs', 'notebook', 'tables', 'notes'):
        return not load_active
    if control == 'paper_list':
        # Deliberate APG-16 deviation: the old widget was hard-disabled at
        # creation and never enabled; the machine now applies the loading
        # guard, so the list is enabled whenever no worker runs. The lock
        # itself was the APG-02 finding.
        return not load_active
    if control == 'save':
        return not load_active and live_loaded
    if control == 'post':
        return not load_active and live_loaded and not recovery
    if control in ('edit_position', 'remove_position', 'edit_uraian',
                   'bulk_position', 'duplicate_position',
                   'edit_document', 'remove_document'):
        return not load_active and not recovery and selected
    # template, load_template, sync, suggest, add_position, import_csv,
    # add_document: locked by the recovery lock, free otherwise.
    return not load_active and not recovery


def old_action_allowed(action, *, phase, recovery, live_loaded, dialog_open):
    load_active = phase is not Phase.IDLE
    if action == 'stop':
        return load_active
    if action == 'load_live':
        return not load_active and not dialog_open
    if action == 'save_draft':
        return live_loaded and not load_active and not dialog_open
    if action == 'post':
        return live_loaded and not load_active and not recovery and not dialog_open
    return not load_active and not recovery and not dialog_open


def machine(phase, recovery, live_loaded, dialog_open):
    state = AuditProgramEditorState()
    if phase is Phase.LOADING:
        state.begin_load()
    elif phase is Phase.POSTING:
        state.begin_post()
    elif phase is Phase.SYNCING:
        state.begin_sync()
    if recovery:
        state.enter_recovery()
    state.set_live_loaded(live_loaded)
    state.set_dialog_open(dialog_open)
    return state


@pytest.mark.parametrize('phase,recovery,live_loaded,dialog_open,selected', list(itertools.product(
    PHASES, (False, True), (False, True), (False, True), (False, True))))
def test_control_states_reproduce_the_previous_guards(
        phase, recovery, live_loaded, dialog_open, selected):
    state = machine(phase, recovery, live_loaded, dialog_open)
    for control in sorted(CONTROLS):
        assert state.control_enabled(control, selected=selected) == old_control_enabled(
            control, phase=phase, recovery=recovery, live_loaded=live_loaded,
            dialog_open=dialog_open, selected=selected), control


@pytest.mark.parametrize('phase,recovery,live_loaded,dialog_open', list(itertools.product(
    PHASES, (False, True), (False, True), (False, True))))
def test_action_permissions_reproduce_the_previous_guards(
        phase, recovery, live_loaded, dialog_open):
    state = machine(phase, recovery, live_loaded, dialog_open)
    for action in sorted(ACTIONS):
        assert state.action_allowed(action) == old_action_allowed(
            action, phase=phase, recovery=recovery, live_loaded=live_loaded,
            dialog_open=dialog_open), action


def test_dialog_open_never_changes_widget_states():
    idle = machine(Phase.IDLE, False, True, False)
    with_dialog = machine(Phase.IDLE, False, True, True)
    for control in sorted(CONTROLS):
        assert (with_dialog.control_enabled(control, selected=True)
                == idle.control_enabled(control, selected=True))


def test_phase_transitions_follow_the_previous_busy_flag():
    state = AuditProgramEditorState()
    assert state.phase is Phase.IDLE and not state.busy
    state.begin_load()
    assert state.phase is Phase.LOADING and state.busy
    state.end_phase()
    assert state.phase is Phase.IDLE and not state.busy
    state.begin_post()
    assert state.phase is Phase.POSTING and state.busy
    state.end_phase()
    state.begin_sync()
    assert state.phase is Phase.SYNCING and state.busy
    state.end_phase()
    assert not state.busy


def test_recovery_survives_a_refused_load_and_exits_on_commit():
    state = AuditProgramEditorState()
    state.enter_recovery()
    assert state.recovery
    state.begin_load()
    assert state.recovery and state.busy
    state.end_phase()
    assert state.recovery
    state.exit_recovery()
    assert not state.recovery


def test_unknown_control_or_action_is_refused():
    state = AuditProgramEditorState()
    with pytest.raises(ValueError, match='control'):
        state.control_enabled('synthetic')
    with pytest.raises(ValueError, match='action'):
        state.action_allowed('synthetic')
