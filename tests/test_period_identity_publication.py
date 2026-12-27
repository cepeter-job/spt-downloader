"""Preserve previous synthetic exports when one ID has a new literal period."""
import json

from openpyxl import load_workbook
import pytest
import coretax
from coretax_exporter import read_workbook_proof
from spt_desktop import output
from support_runs import fixture_run
from support.support_financial_publication import CHANGED_PDF, declare_pdf
from test_financial_publication import assert_audit_targets


def one_run(period, *, captured=True):
    run = fixture_run()
    run['records'] = run['records'][:1]
    record = run['records'][0]
    record['meta']['Masa Pajak'] = period
    record['capture_complete'] = captured
    if not captured:
        record['sections'] = []
    return run


def bytes_in(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*') if p.is_file()}


@pytest.mark.parametrize('captured', [True, False])
def test_same_id_new_literal_period_refused_without_rewriting_old_files(tmp_path, captured):
    downloads = tmp_path / 'Downloads'
    previous = one_run('Januari - Desember 2025')
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', downloads, 'synthetic-old')
    original = bytes_in(old)
    new = one_run('01122025', captured=captured)
    coretax.save_output(new, tmp_path / 'new-job')
    # The stable year directory cannot hold two incompatible indexes.
    # Reject the new publication; keep the previously approved public result
    # and the entire independently verified private capture.
    private = bytes_in(tmp_path / 'new-job')
    with pytest.raises(ValueError, match='scope conflict resolution'):
        output.existing_outputs(new, downloads)
    with pytest.raises(ValueError, match='scope conflict resolution'):
        output.publish_workbooks(new, tmp_path / 'new-job', downloads, 'synthetic-new')
    assert bytes_in(old) == original
    assert bytes_in(tmp_path / 'new-job') == private
    assert list(old.parent.iterdir()) == [old]
    coretax.verify_outputs(previous, old)
    coretax.verify_outputs(new, tmp_path / 'new-job')



def test_period_identity_fallback_still_validates_retained_workbook_scope(tmp_path):
    previous = one_run('Januari - Desember 2025')
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', tmp_path / 'Downloads', 'synthetic-old')
    form = next(old.glob('SPT_Badan_*.xlsx'))
    wb = load_workbook(form)
    proof = json.loads(wb.properties.identifier)
    proof['npwp'] = '0000000000000002'
    wb.properties.identifier = json.dumps(proof)
    wb.save(form)
    wb.close()
    before = bytes_in(old)
    new = one_run('01122025')
    coretax.save_output(new, tmp_path / 'new-job')
    with pytest.raises(ValueError, match='scope|NPWP|proof'):
        output.publish_workbooks(new, tmp_path / 'new-job', tmp_path / 'Downloads', 'synthetic-new')
    assert bytes_in(old) == before


def test_period_identity_fallback_rejects_corrupted_retained_pdf(tmp_path):
    previous = one_run('Januari - Desember 2025')
    declare_pdf(previous['records'][0], tmp_path / 'old-job')
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', tmp_path / 'Downloads', 'synthetic-old')
    pdf = old / previous['records'][0]['attachments'][0]['relative_path']
    pdf.write_bytes(CHANGED_PDF)
    before = bytes_in(old)
    new = one_run('01122025')
    coretax.save_output(new, tmp_path / 'new-job')
    with pytest.raises(ValueError, match='(?i)pdf|hash|digest|financial'):
        output.publish_workbooks(new, tmp_path / 'new-job', tmp_path / 'Downloads', 'synthetic-new')
    assert bytes_in(old) == before


def test_conflicting_period_preserves_public_and_private_pdf_bytes_and_links(tmp_path):
    previous = one_run('Januari - Desember 2025')
    old_pdf = declare_pdf(previous['records'][0], tmp_path / 'old-job')
    old_bytes = old_pdf.read_bytes()
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', tmp_path / 'Downloads', 'synthetic-old')
    before = bytes_in(old)
    new = one_run('01122025')
    declare_pdf(new['records'][0], tmp_path / 'new-job', CHANGED_PDF)
    coretax.save_output(new, tmp_path / 'new-job')
    private = bytes_in(tmp_path / 'new-job')
    with pytest.raises(ValueError, match='scope conflict resolution'):
        output.publish_workbooks(new, tmp_path / 'new-job', tmp_path / 'Downloads', 'synthetic-new')
    assert bytes_in(old) == before
    assert bytes_in(tmp_path / 'new-job') == private
    for run, folder, data in [(previous, old, old_bytes), (new, tmp_path / 'new-job', CHANGED_PDF)]:
        relative = run['records'][0]['attachments'][0]['relative_path']
        assert (folder / relative).read_bytes() == data
        for name in run['output_files']:
            if name.endswith('.xlsx'):
                assert_audit_targets(folder, name, {relative: data})
        coretax.verify_outputs(run, folder)



def test_same_literal_period_still_requires_overwrite_consent(tmp_path):
    run = one_run('Januari - Desember 2025')
    coretax.save_output(run, tmp_path / 'job')
    old = output.publish_workbooks(run, tmp_path / 'job', tmp_path / 'Downloads', 'synthetic-old')
    before = bytes_in(old)
    with pytest.raises(FileExistsError, match='overwrite consent'):
        output.publish_workbooks(run, tmp_path / 'job', tmp_path / 'Downloads', 'synthetic-new')
    assert bytes_in(old) == before


def test_period_folder_fallback_does_not_accept_changed_model_for_the_same_id(tmp_path):
    previous = one_run('Januari - Desember 2025')
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', tmp_path / 'Downloads', 'synthetic-old')
    before = bytes_in(old)
    new = one_run('01122025')
    new['records'][0]['meta']['Model SPT'] = 'Pembetulan 1'
    coretax.save_output(new, tmp_path / 'new-job')
    with pytest.raises(ValueError, match='(?i)identifier|identity|model'):
        output.publish_workbooks(new, tmp_path / 'new-job', tmp_path / 'Downloads', 'synthetic-new')
    assert bytes_in(old) == before


def test_duplicate_ids_across_old_physical_workbooks_cannot_escape_into_a_new_folder(tmp_path):
    previous = one_run('Januari - Desember 2025')
    other = one_run('Juni 2025')['records'][0]
    other.update(key='synthetic-other-return', record_id='synthetic-other-return')
    previous['records'].append(other)
    downloads = tmp_path / 'Downloads'
    coretax.save_output(previous, tmp_path / 'old-job')
    old = output.publish_workbooks(previous, tmp_path / 'old-job', downloads, 'synthetic-old')
    form = old / 'SPT_Badan_Juni 2025_Normal.xlsx'
    wb = load_workbook(form)
    try:
        proof = json.loads(wb.properties.identifier)
        proof['records'][0]['record_id'] = 'badan-normal'
        wb.properties.identifier = json.dumps(proof)
        wb.save(form)
    finally:
        wb.close()
    for form in old.glob('SPT_Badan_*.xlsx'):
        wb = load_workbook(form)
        try:
            assert read_workbook_proof(wb)['records'][0]['record_id'] == 'badan-normal'
        finally:
            wb.close()
    before = bytes_in(old)
    new = one_run('01122025')
    coretax.save_output(new, tmp_path / 'new-job')
    with pytest.raises(ValueError, match='(?i)duplicate.*identifier'):
        output.existing_outputs(new, downloads)
    with pytest.raises(ValueError, match='(?i)duplicate.*identifier'):
        output.publish_workbooks(new, tmp_path / 'new-job', downloads, 'synthetic-new')
    assert bytes_in(old) == before
    assert list(old.parent.iterdir()) == [old]


def test_conflicting_canonical_snapshot_cannot_authorize_overwrite(tmp_path):
    downloads = tmp_path / 'Downloads'
    old = one_run('Januari - Desember 2025')
    coretax.save_output(old, tmp_path / 'old-job')
    published = output.publish_workbooks(old, tmp_path / 'old-job', downloads, 'synthetic-old')
    before = bytes_in(published)
    new = one_run('01122025')
    coretax.save_output(new, tmp_path / 'new-job')
    private = bytes_in(tmp_path / 'new-job')
    snapshot = output._inspect(new, downloads, published)
    assert snapshot['period_identity_conflict']
    with pytest.raises(ValueError, match='scope conflict resolution'):
        output.publish_workbooks(new, tmp_path / 'new-job', downloads, 'synthetic-new',
                                 overwrite=True, expected_outputs=snapshot)
    assert bytes_in(published) == before
    assert bytes_in(tmp_path / 'new-job') == private
