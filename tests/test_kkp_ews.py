import io
from pathlib import Path
from zipfile import ZipFile

import pytest
import xlrd

from spt_desktop.kkp_ews import (
    EwsCase, EwsRefused, collect_ews, plan_ews_downloads,
)

CASE_UUID = '11111111-2222-4333-8444-555555555555'
CASE_ID = '0123456789abcdef01234567'
URL = f'https://ews.intranet.pajak.go.id/mycase/{CASE_UUID}?caseId={CASE_ID}'
BADAN = '=Audit Résumé + A&B.xlsm'
PPH21 = 'KKP PPh 21 (01).xlsm'


def _case(rows, *, case_uuid=CASE_UUID):
    return {'result': {'caseID': case_uuid, 'excelfiles': {'ewsfiles': rows}}}


def _row(tax, name):
    return {'ewsTypeName': tax, 'originFile': name}


def _book():
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('[Content_Types].xml',
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Override PartName="/xl/workbook.xml" '
                         'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/></Types>')
        archive.writestr('xl/workbook.xml', '<workbook/>')
    return output.getvalue()


def test_case_link_binds_only_the_reviewed_host_and_path():
    scope = EwsCase.parse(URL)
    assert scope.case_uuid == CASE_UUID
    assert scope.detail_path == f'/api/v1/detail-assignment/{CASE_ID}'
    for wrong in (URL.replace('https:', 'http:'), URL.replace('/mycase/', '/myarchived/'),
                  URL + '&caseId=' + CASE_ID, URL.replace('ews.intranet', 'ews.intranet.invalid'),
                  URL + '#fragment'):
        with pytest.raises(EwsRefused):
            EwsCase.parse(wrong)


def test_inventory_preserves_literal_names_and_expected_tax_folders():
    rows, missing = plan_ews_downloads(EwsCase.parse(URL), _case([
        _row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21),
        _row('PPN', 'Unrelated.xlsm'), _row('PPh Pasal 21', None),
    ]))
    assert [(row.filename, row.folder, row.tax) for row in rows] == [
        (BADAN, 'SPT Badan', 'PPh Badan'), (PPH21, 'SPT PPh 21', 'PPh Pasal 21'),
    ]
    assert missing == 1


@pytest.mark.parametrize('bad', ['../escape.xlsm', 'NUL.xlsm', 'asset.xlsm:stream',
                                 'asset.xlms', 'original.xlsm '])
def test_preflight_refuses_paths_or_extensions_that_require_renaming(bad):
    with pytest.raises(EwsRefused):
        plan_ews_downloads(EwsCase.parse(URL), _case([_row('PPh Badan', bad)]))


def test_preflight_refuses_wrong_case_and_case_insensitive_path_collision():
    case = EwsCase.parse(URL)
    with pytest.raises(EwsRefused):
        plan_ews_downloads(case, _case([], case_uuid='aaaaaaaa-1111-4222-8333-444444444444'))
    with pytest.raises(EwsRefused):
        plan_ews_downloads(case, _case([
            _row('PPh Pasal 21', 'one.xlsm'), _row('PPh Pasal 21', 'ONE.xlsm'),
        ]))


@pytest.mark.parametrize('bad_body', [None, b'{"error":"session"}'])
def test_publication_verifies_macro_package_and_round_trips_real_xls(tmp_path, bad_body):
    case = EwsCase.parse(URL)
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    original = _book()

    def save_download(name, path):
        payload = original if name == BADAN else bad_body
        if payload is None:
            raise EwsRefused('download')
        path.write_bytes(payload)

    folder, saved, total = collect_ews(
        case, inventory, save_download, tmp_path, 'a' * 32, lambda: None,
        lambda done, count, verified: None,
    )
    assert isinstance(folder, Path)
    assert (saved, total) == (1, 2)
    assert folder.parts[-2:] == ('KKP-EWS-' + 'a' * 32, 'KKP')
    assert (folder / 'SPT Badan' / BADAN).read_bytes() == original
    assert list((folder / 'SPT PPh 21').iterdir()) == []
    monitor = xlrd.open_workbook(str(folder / 'monitor.xls'))
    assert monitor.biff_version == 80
    sheet = monitor.sheet_by_index(0)
    assert [sheet.row_values(i) for i in range(sheet.nrows)] == [
        ['no', 'file name', 'Jenis Pajak'], [1, BADAN, 'PPh Badan'],
    ]
    assert sheet.cell(1, 1).ctype == xlrd.XL_CELL_TEXT
