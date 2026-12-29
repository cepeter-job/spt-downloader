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


def _case_values(row):
    if isinstance(row, list) and len(row) == 5:
        npwp, name, years, number, step = row
        if not isinstance(years, str) or len(years) > 512:
            raise ValueError('Invalid case year hints')
        candidates = tuple(years.split(', ')) if years else ()
        if any(scope_errors(npwp, year) for year in candidates):
            raise ValueError('Invalid case year hints')
        return [npwp, name, number, step], tuple(dict.fromkeys(candidates))
    return row, ()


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
        entries = [_case_values(row) for row in result['rows']]
        validate_my_cases_result({'rows': [row for row, _ in entries], 'partial': result['partial']})
        cases = tuple(WorkspaceCase(*row, years) for row, years in entries)
        scope = self.scope if self.scope and self.scope.case in cases else None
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
