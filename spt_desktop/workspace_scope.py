"""Session-only workspace selection from verified Kasus Saya rows."""

from dataclasses import dataclass, field, replace

from .interaction import validate_my_cases_result
from .ui_state import scope_errors


@dataclass(frozen=True)
class WorkspaceCase:
    npwp: str = field(repr=False)
    name: str = field(repr=False)
    case_number: str = field(repr=False)
    workflow_step: str = field(repr=False)
    suggested_years: tuple[str, ...] = ()
    due_date: str | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class WorkScope:
    case: WorkspaceCase = field(repr=False)
    year: str

    @property
    def npwp(self):
        return self.case.npwp

    @property
    def case_number(self):
        return self.case.case_number


def _require_idle(active):
    if active:
        raise RuntimeError('Lingkup kerja tidak dapat diubah selama pekerjaan berjalan.')


def _normalize_case_row(row):
    if isinstance(row, list) and len(row) == 4:
        npwp, name, number, step = row
        return [npwp, name, '', number, step]
    return row


@dataclass(frozen=True)
class WorkspaceSelection:
    cases: tuple[WorkspaceCase, ...] = ()
    partial: bool = False
    scope: WorkScope | None = None

    def with_cases(self, result, *, active=False):
        _require_idle(active)
        if not isinstance(result, dict) or not isinstance(result.get('rows'), list):
            raise ValueError('Invalid verified case result')
        if set(result) != {'rows', 'partial'}:
            raise ValueError('Invalid verified case result')
        rows = [_normalize_case_row(row) for row in result['rows']]
        validate_my_cases_result({'rows': rows, 'partial': result['partial']})
        cases = tuple(WorkspaceCase(npwp, name, number, step, tuple(years.split(', ')) if years else (),
                                    due_date[0] if due_date else None)
                      for npwp, name, years, number, step, *due_date in rows)
        scope = None
        if self.scope is not None:
            current_case = next((case for case in cases if case == self.scope.case), None)
            if current_case is not None:
                scope = WorkScope(current_case, self.scope.year)
        return WorkspaceSelection(cases, result['partial'], scope)

    def select(self, case_number, year, *, active=False):
        _require_idle(active)
        case = next((case for case in self.cases if case.case_number == case_number), None)
        if case is None or scope_errors(case.npwp, year):
            raise ValueError('Pilih kasus terverifikasi dan tahun pajak.')
        return replace(self, scope=WorkScope(case, year))

    def account_changed(self, *, active=False):
        _require_idle(active)
        return WorkspaceSelection()
