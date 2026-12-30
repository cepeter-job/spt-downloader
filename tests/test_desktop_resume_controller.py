"""Controller start_resume launches the worker against a saved job checkpoint."""
import json

import pytest


def _identity(folder):
    return {'folder': [1, folder.stat().st_ino],
            'inventory_sha256': '0' * 64,
            'selection_sha256': '1' * 64,
            'npwp': '0000000000000001', 'year': 2025,
            'year_basis': 'period', 'detail_source': 'json-first',
            'selected_ids_sha256': '2' * 64}


def _checkpoint(root, job_id='synthetic-job-1'):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    (folder / 'inventory.json').write_text('{}', encoding='utf-8')
    (folder / 'selection.json').write_text('{}', encoding='utf-8')
    return folder


def test_start_resume_launches_worker_with_bound_payload(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    folder = _checkpoint(tmp_path)
    identity = _identity(folder)
    instance = jobs.JobController(tmp_path, lambda event: None)
    launches = []

    def start(arguments, browser, headless, operation):
        launches.append((arguments, browser, headless, operation))
        return 'synthetic-new-job'

    monkeypatch.setattr(instance, '_start_worker', start)
    assert instance.start_resume('synthetic-job-1',
                                 source_identity=identity) == 'synthetic-new-job'
    payload = json.dumps({'job_id': 'synthetic-job-1', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    assert launches == [(['--resume-job', payload], 'msedge', True, 'export')]
    assert instance.start_resume('synthetic-job-1', 'chrome', False,
                                 account='synthetic-account',
                                 source_identity=identity) == 'synthetic-new-job'
    assert launches[-1] == (['--resume-job', payload, '--account', 'synthetic-account'],
                            'chrome', False, 'export')


def test_parse_event_binds_fresh_origin_attest():
    from spt_desktop import controller as jobs

    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'json-first',
                'selected_ids_sha256': '2' * 64}
    line = json.dumps({'job_id': 'job-1', 'type': 'resume_attest',
                       'stage': 'selection', 'percent': 30,
                       'resume_identity': identity}, separators=(',', ':'))
    assert jobs.parse_event(line, 'job-1', operation='export') is not None
    bad = json.dumps({'job_id': 'job-1', 'type': 'resume_attest',
                      'stage': 'selection', 'percent': 30,
                      'resume_identity': {'folder': [1, 2]}},
                     separators=(',', ':'))
    assert jobs.parse_event(bad, 'job-1', operation='export') is None


def test_start_resume_requires_bound_identity(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker',
                        lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1')
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1', source_identity={'folder': [1, 2]})
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1', source_identity='identity')


@pytest.mark.parametrize('bad_id', ['', 'a' * 65, '../escape', 'bad id', 'bad/id', 'job.json', None, 7])
def test_start_resume_rejects_bad_job_id(tmp_path, monkeypatch, bad_id):
    from spt_desktop import controller as jobs

    folder = _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError):
        instance.start_resume(bad_id, source_identity=_identity(folder))


def test_start_resume_rejects_absent_checkpoint_folder(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'json-first',
                'selected_ids_sha256': '2' * 64}
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1', source_identity=identity)


@pytest.mark.parametrize('present', [(), ('inventory.json',), ('selection.json',)])
def test_start_resume_rejects_missing_checkpoint_folder(tmp_path, monkeypatch, present):
    from spt_desktop import controller as jobs

    folder = tmp_path / 'jobs' / 'synthetic-job-1'
    folder.mkdir(parents=True)
    for name in present:
        (folder / name).write_text('{}', encoding='utf-8')
    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1', source_identity=_identity(folder))


def test_start_resume_rejects_while_active(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    folder = _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    instance.active = True
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(RuntimeError, match='Pekerjaan masih berjalan.'):
        instance.start_resume('synthetic-job-1', source_identity=_identity(folder))


def test_start_resume_validates_browser_and_account(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    folder = _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError, match='Browser'):
        instance.start_resume('synthetic-job-1', 'firefox',
                              source_identity=_identity(folder))
    for bad_account in ('   ', 'a' * 257, 'bad\0account', 7):
        with pytest.raises(ValueError, match='Akun'):
            instance.start_resume('synthetic-job-1', account=bad_account,
                                  source_identity=_identity(folder))
