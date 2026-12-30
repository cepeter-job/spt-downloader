"""GUI tests never start a live scraper or read saved credentials."""
import errno
import importlib
import importlib.util
import json
from pathlib import Path
import threading
import tkinter as tk
import pytest


def module(name):
    assert importlib.util.find_spec('spt_desktop.'+name), f'{name} is not implemented'
    return importlib.import_module('spt_desktop.'+name)


@pytest.mark.parametrize('npwp,year',[('0000000000000001','2025'),('0000000000000002','1900')])
def test_gui_accepts_exact_scope_without_normalizing(npwp,year):
    assert module('controller').validate_job_scope(npwp,year)==(npwp,int(year))


@pytest.mark.parametrize('npwp,year',[(' 0000000000000001','2025'),('0000000000000001','2025 '),
    ('0000000000000001','1800'),('0000000000000001','２０２５'),('00.000.000.0-001.000','2025')])
def test_gui_rejects_malformed_literals(npwp,year):
    with pytest.raises(ValueError):module('controller').validate_job_scope(npwp,year)


def test_stale_malformed_and_false_success_events_are_rejected():
    parse=module('controller').parse_event
    assert parse('not JSON','job') is None
    assert parse(json.dumps({'job_id':'old-job','type':'progress','percent':30}),'job') is None
    assert parse(json.dumps({'job_id':'job','type':'terminal','status':'PARTIAL','percent':100}),'job') is None
    assert parse(json.dumps({'job_id':'job','type':'progress','percent':True}),'job') is None
    event={'job_id':'job','type':'progress','stage':'details','percent':40,'message':'Synthetic progress'}
    assert parse(json.dumps(event),'job')==event


def test_simple_window_controls_and_partial_progress_are_real_tkinter(tmp_path):
    app=module('app')
    root=tk.Tk();root.withdraw()
    try:
        class SyntheticController:
            active=False
            operation='export'
            job_id=None
            def start(self,*args, detail_source='dom'):
                self.active=True;self.job_id='synthetic-view-job';return self.job_id
            def poll(self):return self.active
            def close(self):self.active=False
        ctl=SyntheticController()
        window=app.App(root,tmp_path,controller=ctl)
        root.update_idletasks()
        assert window.npwp.get()==''
        assert not window.start_button.instate(['disabled'])
        assert window.stop_button.instate(['disabled'])
        assert window.open_button.instate(['disabled'])
        window.npwp.set('0000000000000001');window.year.set('2025');window.start()
        window.on_event({'job_id':ctl.job_id,'type':'progress','stage':'details','percent':42,'message':'Synthetic progress'})
        root.update_idletasks()
        assert window.percent.get()=='42%'
        assert int(window.bar['value'])==42
        ctl.active=False
        window.on_event({'job_id':ctl.job_id,'type':'terminal','status':'PARTIAL','percent':99,'output':None,'message':'Synthetic PARTIAL'})
        root.update_idletasks()
        assert window.percent.get()=='99%'
        assert window.open_button.instate(['disabled'])
    finally:
        root.destroy()
        del window
        import gc
        gc.collect()  # Tk variable destruction belongs to this UI test thread.


def test_settings_preferences_never_accept_password_fields(tmp_path):
    app=module('app')
    app.save_preferences(tmp_path,{'browser':'msedge','headless':True,'login_origin':'https://satu.intranet.pajak.go.id','identifier':'SYNTHETIC_ACCOUNT','password':'SYNTHETIC_SECRET','token':'SYNTHETIC_TOKEN'})
    text=(tmp_path/'preferences.json').read_text()
    assert 'SYNTHETIC_SECRET' not in text and 'SYNTHETIC_TOKEN' not in text
    assert 'password' not in text and 'token' not in text
    assert app.load_preferences(tmp_path)['browser']=='msedge'


def test_storage_folder_persists_and_can_reset_to_downloads(tmp_path):
    app = module('app')
    paths = module('paths')
    private = tmp_path / 'workspace'
    destination = tmp_path / 'Output folder'
    destination.mkdir()

    assert app.load_preferences(private)['storage_folder'] == ''
    assert paths.configured_storage_folder(private) is None
    app.save_preferences(private, {'storage_folder': str(destination)})
    assert app.load_preferences(private)['storage_folder'] == str(destination)
    assert paths.configured_storage_folder(private) == destination
    with pytest.raises(paths.StorageFolderError):
        paths.validate_storage_folder(str(private), private)
    with pytest.raises(paths.StorageFolderError):
        paths.validate_storage_folder(str(private.parent), private)

    destination.rmdir()
    with pytest.raises(ValueError, match='Folder penyimpanan'):
        paths.configured_storage_folder(private)
    app.save_preferences(private, {'storage_folder': ''})
    assert paths.configured_storage_folder(private) is None


def test_storage_folder_failure_logs_only_sanitized_diagnostics(tmp_path):
    diagnostics = module('diagnostics')
    paths = module('paths')
    destination = tmp_path / 'SYNTHETIC_PRIVATE_STORAGE'

    def denied_downloads():
        raise PermissionError(errno.EACCES, 'SYNTHETIC_PRIVATE_ERROR', str(destination))

    with diagnostics.session(tmp_path, 'gui', level='WARNING') as log:
        with pytest.raises(paths.StorageFolderError, match='Folder penyimpanan') as failure:
            paths.snapshot_storage_folder(tmp_path / 'workspace', denied_downloads)
        assert log is not None and log.flush()

    assert 'SYNTHETIC_PRIVATE' not in str(failure.value)
    text = '\n'.join(path.read_text(encoding='utf-8')
                     for path in (tmp_path / 'logs').glob('diag-gui-*.jsonl'))
    assert 'SYNTHETIC_PRIVATE' not in text
    rows = [json.loads(line) for line in text.splitlines()]
    refusal, = (row for row in rows if row.get('reason') == 'storage_folder_unavailable')
    assert refusal['event'] == 'operation.failed'
    assert refusal['error']['type'] == 'PermissionError'
    assert refusal['error']['errno'] == errno.EACCES


@pytest.fixture
def controlled_worker(tmp_path,monkeypatch,request):
    import io,time,sys
    controller=module('controller')
    state={}
    # Synthetic hostile parent variables must never reach the worker/driver.
    for name, value in {
        'DEBUG': 'pw:api', 'PWDEBUG': 'console',
        'NODE_OPTIONS': '--require SYNTHETIC_PRELOAD.js',
        'NODE_PATH': 'SYNTHETIC_UNOWNED_MODULES',
        'PLAYWRIGHT_BROWSERS_PATH': 'SYNTHETIC_BROWSER_OVERRIDE',
        'PYTHONPATH': 'SYNTHETIC_PYTHON_OVERRIDE',
        'PYTHONINSPECT': '1',
        'NODE_TLS_REJECT_UNAUTHORIZED': '0',
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.invalid:8080')
    monkeypatch.setenv('SSL_CERT_FILE', str(tmp_path / 'synthetic-corporate-ca.pem'))
    downloads=tmp_path/'Downloads'
    workspace = tmp_path / 'workspace'
    custom = getattr(request, 'param', False)
    destination = tmp_path / 'Custom storage' if custom else downloads
    final=destination/'SYNTHETIC_RESULT';final.mkdir(parents=True)
    if custom:
        module('app').save_preferences(workspace, {'storage_folder': str(destination)})
    (final/'resume.xlsx').write_bytes(b'SYNTHETIC TRANSPORT FIXTURE ONLY, NOT AN EXCEL EXPORT')
    monkeypatch.setattr(controller,'downloads_folder',lambda:downloads)
    monkeypatch.setattr(controller,'ensure_runtime',lambda *a:Path(sys.executable))
    monkeypatch.setattr(controller,'worker_source',lambda root:tmp_path)
    class Child:
        returncode=None
        stdin=io.StringIO()
        stderr=io.StringIO('SYNTHETIC_SECRET_STDERR_MUST_NOT_LEAK')
        def poll(self):return self.returncode
    child=Child()
    class Job:
        def spawn(self,argv,**kwargs):
            state['argv']=argv
            state['env_keys']=set(kwargs['env'])
            state['env_safe']={name:kwargs['env'].get(name) for name in
                               ('HTTPS_PROXY','SSL_CERT_FILE','PYTHONBREAKPOINT','PYTHONNOUSERSITE')}
            job_id=argv[argv.index('--job-id')+1]
            event={'job_id':job_id,'type':'terminal','stage':'finished','status':'COMPLETE',
                   'percent':100,'output':str(final),'message':'Synthetic transport complete'}
            child.stdout=io.StringIO(json.dumps(event)+'\n')
            return child
        def close(self):
            state['closed']=True
            if child.returncode is None:child.returncode=1
    monkeypatch.setattr(controller,'ProcessJob',Job)
    events=[]
    main_thread=threading.get_ident()
    def on_event(event):
        assert threading.get_ident()==main_thread
        if event['type']=='terminal':assert state['closed']
        events.append(event)
    ctl=controller.JobController(workspace,on_event)
    ctl.start('0000000000000001','2025')
    deadline=time.monotonic()+2
    while ctl.process is None and time.monotonic()<deadline:
        ctl.poll();time.sleep(0.001)
    assert ctl.process is child
    yield ctl,child,state,events
    ctl.close()


def test_mpn_scoped_only_launch_is_explicit(tmp_path, monkeypatch):
    controller = module('controller').JobController(tmp_path, lambda _event: None)
    starts = []
    monkeypatch.setattr(controller, '_start_worker',
                        lambda arguments, *_: starts.append(arguments))
    with pytest.raises(ValueError, match='Unduh MPN'):
        controller.start('0000000000000001', '2025', mpn_scoped_only=True)
    controller.start('0000000000000001', '2025', mpn_only=True)
    controller.start('0000000000000001', '2025', mpn_only=True, mpn_scoped_only=True)
    assert starts[0][-1:] == ['--mpn-only']
    assert starts[1] == [*starts[0], '--mpn-scoped-only']


def test_complete_is_held_until_exit_and_owned_cleanup(controlled_worker):
    import time
    ctl,child,state,events=controlled_worker
    with pytest.raises(RuntimeError,match='berjalan'):ctl.start('0000000000000002','2025')
    for _ in range(5):ctl.poll();time.sleep(0.001)
    assert not any(e['type']=='terminal' for e in events)
    assert ctl.active
    assert json.loads(child.stdin.getvalue().splitlines()[0])['command']=='start'
    child.returncode=0
    finish_controller(ctl)
    assert not ctl.active and state['closed']
    assert events[-1]['status']=='COMPLETE' and events[-1]['percent']==100
    assert 'SYNTHETIC_SECRET_STDERR_MUST_NOT_LEAK' not in str(events)
    assert '--npwp' in state['argv'] and 'password' not in str(state['argv'])


@pytest.mark.parametrize('controlled_worker', [True], indirect=True)
def test_custom_storage_root_stays_with_the_authorized_job(controlled_worker):
    ctl, child, state, events = controlled_worker
    ctl._prepare_thread.join(2)
    packet = json.loads(child.stdin.getvalue().splitlines()[0])
    destination = ctl.root.parent / 'Custom storage'
    assert packet['storage_folder']['path'] == str(destination)
    assert packet['storage_folder']['identities']
    assert str(destination) not in state['argv']
    module('app').save_preferences(ctl.root, {'storage_folder': ''})
    child.returncode = 0
    finish_controller(ctl)
    assert events[-1]['status'] == 'COMPLETE'
    assert Path(events[-1]['output']).parent == destination


@pytest.mark.parametrize('controlled_worker', [True], indirect=True)
def test_replaced_storage_root_cannot_finish_complete(controlled_worker):
    ctl, child, _, events = controlled_worker
    ctl._prepare_thread.join(2)
    destination = ctl.root.parent / 'Custom storage'
    destination.rename(destination.with_name('Moved'))
    result = destination / 'SYNTHETIC_RESULT'
    result.mkdir(parents=True)
    (result / 'resume.xlsx').touch()
    child.returncode = 0
    finish_controller(ctl)
    assert events[-1]['status'] == 'ERROR'
    assert events[-1]['output'] is None
    assert events[-1]['message_code'] == 'controller.output_invalid'


def test_default_job_uses_pinned_downloads_after_known_folder_changes(controlled_worker, monkeypatch):
    ctl, child, _, events = controlled_worker
    ctl._prepare_thread.join(2)
    other = ctl.root.parent / 'New Downloads'
    other.mkdir()
    monkeypatch.setattr(module('controller'), 'downloads_folder', lambda: other)
    child.returncode = 0
    finish_controller(ctl)
    assert events[-1]['status'] == 'COMPLETE'
    assert Path(events[-1]['output']).parent == ctl.root.parent / 'Downloads'


def test_start_frame_bounds_utf8_and_keeps_long_upload_path():
    controller = module('controller')
    storage = {'path': 'C:\\' + '界' * 1000, 'identities': [[1, 2]]}
    upload = {'folder': 'C:\\' + '界' * 4093, 'account': 'SYNTHETIC'}
    frame = controller._encode_start_frame(controller._worker_start_item(
        'a' * 32, upload, storage, cancelled=False))
    assert len(frame.encode('utf-8')) > 8192
    assert json.loads(frame)['payload'] == upload
    with pytest.raises(controller.StartFrameError, match='terlalu panjang'):
        controller._encode_start_frame({'payload': '界' * controller.START_FRAME_LIMIT})


def test_stop_precedence_and_fifteen_second_forced_owned_cleanup(controlled_worker,monkeypatch):
    ctl,child,state,events=controlled_worker
    controller=module('controller')
    clock=[100.0]
    monkeypatch.setattr(controller.time,'monotonic',lambda:clock[0])
    ctl.stop()
    assert json.loads(child.stdin.getvalue().splitlines()[-1])['command']=='stop'
    clock[0]=116.0
    finish_controller(ctl)
    assert not ctl.active and state['closed']
    assert events[-1]['status']=='CANCELLED' and events[-1]['percent']<100


def test_worker_exit_zero_alone_is_not_success(controlled_worker):
    ctl,child,state,events=controlled_worker
    child.returncode=1
    finish_controller(ctl)
    assert events[-1]['status']=='ERROR' and events[-1]['percent']<100


@pytest.mark.parametrize('flag, expected', [
    ('1', True), ('0', False), ('true', False), (None, False)])
def test_gui_worker_spawn_logs_exact_host_cpu_environment(
        tmp_path, monkeypatch, flag, expected):
    import io
    from types import SimpleNamespace

    controller = module('controller')
    d = module('diagnostics')
    if flag is None:
        monkeypatch.delenv('SPT_DIAG_HOST_CPU', raising=False)
    else:
        monkeypatch.setenv('SPT_DIAG_HOST_CPU', flag)
    monkeypatch.setattr(controller, 'reap_profiles', lambda root: None)
    monkeypatch.setattr(controller, 'ensure_runtime', lambda *args: tmp_path / 'python.exe')
    monkeypatch.setattr(controller, 'worker_source', lambda root: tmp_path)
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    monkeypatch.setattr(controller, 'downloads_folder', lambda: downloads)
    spawned = threading.Event()
    flags = []

    class FakeJob:
        def spawn(self, argv, **kwargs):
            # Read only the exact allowlisted opt-in, never the full environment.
            flags.append(kwargs['env'].get('SPT_DIAG_HOST_CPU') == '1')
            spawned.set()
            return SimpleNamespace(stdin=io.StringIO(),
                                   stdout=io.StringIO(),
                                   stderr=io.StringIO(),
                                   poll=lambda: 0)

        def close(self):
            pass

    monkeypatch.setattr(controller, 'ProcessJob', FakeJob)
    with d.session(tmp_path / 'gui', 'gui') as log:
        ctl = controller.JobController(tmp_path / 'workspace', lambda event: None)
        try:
            ctl.start('0000000000000001', '2025')
            assert spawned.wait(5)
            ctl._prepare_thread.join(timeout=5)
            assert not ctl._prepare_thread.is_alive()
            assert log.flush()
        finally:
            ctl.close()
    rows = [json.loads(line)
            for path in (tmp_path / 'gui' / 'logs').glob('diag-gui-*.jsonl')
            for line in path.read_text(encoding='utf-8').splitlines()]
    start = next(row for row in rows if row['event'] == 'session.started')
    spawn = next(row for row in rows if row['event'] == 'worker.spawned')
    assert start['table_host_cpu_gui_start_enabled'] is expected
    assert spawn['table_host_cpu_gui_at_spawn'] is expected
    assert spawn['table_host_cpu_worker_env_enabled'] is expected
    assert flags == [expected]
    assert all('SPT_DIAG_HOST_CPU' not in row for row in rows)
    assert all('table_host_cpu_enabled' not in row for row in rows)


def test_worker_cannot_inherit_credential_logging_debug_flags(controlled_worker):
    ctl,child,state,events=controlled_worker
    blocked={'DEBUG','PWDEBUG','NODE_OPTIONS','NODE_PATH','PLAYWRIGHT_BROWSERS_PATH',
             'PYTHONPATH','PYTHONINSPECT','NODE_TLS_REJECT_UNAUTHORIZED'}
    assert blocked.isdisjoint(state['env_keys'])
    assert state['env_safe']=={
        'HTTPS_PROXY':'http://proxy.invalid:8080',
        'SSL_CERT_FILE':str(ctl.root.parent/'synthetic-corporate-ca.pem'),
        'PYTHONBREAKPOINT':'0','PYTHONNOUSERSITE':'1'}


def finish_controller(ctl):
    import time
    for _ in range(200):
        ctl.poll()
        if not ctl.active:return
        time.sleep(0.001)
    raise AssertionError('Synthetic controller did not reach an idle terminal state')
