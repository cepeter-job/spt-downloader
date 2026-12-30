import pytest

from spt_desktop.workspace_scope import WorkspaceSelection


NPWP = '0000000000000001'
FIRST = [NPWP, 'Synthetic WP', 'CASE-1', 'Synthetic step']
SECOND = [NPWP, 'Synthetic WP', '2024, 2025', 'CASE-2', 'Synthetic step']


def test_distinct_cases_and_explicit_year_from_partial_inventory():
    state = WorkspaceSelection().with_cases({'partial': True, 'rows': [FIRST, SECOND]})
    assert state.partial is True
    assert [case.case_number for case in state.cases] == ['CASE-1', 'CASE-2']
    assert state.cases[-1].suggested_years == ('2024', '2025')
    assert state.scope is None
    with pytest.raises(ValueError):
        state.select('CASE-2', '')
    selected = state.select('CASE-2', '2025')
    assert (selected.scope.npwp, selected.scope.year, selected.scope.case_number) == (NPWP, '2025', 'CASE-2')
    assert selected.partial is True


def test_account_change_and_case_invalidation_clear_scope():
    selected = WorkspaceSelection().with_cases({'partial': False, 'rows': [FIRST]}).select('CASE-1', '2025')
    assert selected.account_changed() == WorkspaceSelection()
    assert selected.with_cases({'partial': False, 'rows': []}).scope is None


def test_scope_cannot_change_during_an_active_job_or_use_an_unverified_case():
    state = WorkspaceSelection().with_cases({'partial': False, 'rows': [FIRST]})
    with pytest.raises(RuntimeError):
        state.select('CASE-1', '2025', active=True)
    with pytest.raises(RuntimeError):
        state.with_cases({'partial': True, 'rows': []}, active=True)
    with pytest.raises(RuntimeError):
        state.account_changed(active=True)
    with pytest.raises(ValueError):
        state.select('CASE-2', '2025')
    with pytest.raises(ValueError):
        state.with_cases({'partial': False, 'rows': [FIRST, FIRST]})
