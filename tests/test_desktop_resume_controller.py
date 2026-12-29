"""Controller start_resume launches the worker against a saved job checkpoint."""
import pytest


def _checkpoint(root, job_id='synthetic-job-1'):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    (folder / 'inventory.json').write_text('{}', encoding='utf-8')
    (folder / 'selection.json').write_text('{}', encoding='utf-8')
    return folder


def test_start_resume_launches_worker_with_resume_flag(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    launches = []

    def start(arguments, browser, headless, operation):
        launches.append((arguments, browser, headless, operation))
        return 'synthetic-new-job'

    monkeypatch.setattr(instance, '_start_worker', start)
    assert instance.start_resume('synthetic-job-1') == 'synthetic-new-job'
    assert launches == [(['--resume-job', 'synthetic-job-1'], 'msedge', True, 'export')]
    assert instance.start_resume('synthetic-job-1', 'chrome', False,
                                 account='synthetic-account') == 'synthetic-new-job'
    assert launches[-1] == (['--resume-job', 'synthetic-job-1', '--account', 'synthetic-account'],
                            'chrome', False, 'export')


@pytest.mark.parametrize('bad_id', ['', 'a' * 65, '../escape', 'bad id', 'bad/id', 'job.json', None, 7])
def test_start_resume_rejects_bad_job_id(tmp_path, monkeypatch, bad_id):
    from spt_desktop import controller as jobs

    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError):
        instance.start_resume(bad_id)


def test_start_resume_rejects_absent_checkpoint_folder(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError):
        instance.start_resume('synthetic-job-1')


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
        instance.start_resume('synthetic-job-1')


def test_start_resume_rejects_while_active(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    instance.active = True
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(RuntimeError, match='Pekerjaan masih berjalan.'):
        instance.start_resume('synthetic-job-1')


def test_start_resume_validates_browser_and_account(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    _checkpoint(tmp_path)
    instance = jobs.JobController(tmp_path, lambda event: None)
    monkeypatch.setattr(instance, '_start_worker', lambda *args: pytest.fail('started worker'))
    with pytest.raises(ValueError, match='Browser'):
        instance.start_resume('synthetic-job-1', 'firefox')
    for bad_account in ('   ', 'a' * 257, 'bad\0account', 7):
        with pytest.raises(ValueError, match='Akun'):
            instance.start_resume('synthetic-job-1', account=bad_account)
