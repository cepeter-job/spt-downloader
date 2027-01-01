"""Build GUI Windows dengan resource terbatas dan verifikasi runtime executable."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from spt_desktop.runtime import WORKER_FILES, UV_VERSION, PYTHON_PROFILES, python_version
from spt_desktop.windows import ProcessJob
from spt_desktop.ui_copy import copy_text
from spt_desktop.build_info import UPSTREAM_UPDATE_MARKER, is_valid_build_info, read_build_info

ROOT=Path(__file__).resolve().parent
BUILD_DATA = WORKER_FILES + ('LICENSE', 'build-info.json')
UPSTREAM_REPOSITORY = 'cepeter-job/spt-downloader'


def build_command(root,output,uv_binary,*,update_marker=None):
    root,output=Path(root),Path(output)
    command=[sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile',
             '--windowed','--noupx','--name','SPTDownloader',
             '--distpath',str(output),'--workpath',str(output/'_build'),
             '--specpath',str(output/'_spec')]
    for name in BUILD_DATA:
        parent=str(Path(name).parent)
        command.extend(['--add-data',str(root/name)+';'+parent])
    if update_marker is not None:
        command.extend(['--add-data', str(update_marker) + ';.'])
    command.extend(['--add-binary',str(uv_binary)+';tools'])
    command.extend(['--collect-data', 'qt_material'])
    for name in ('playwright','openpyxl','pytest','uv','tkinter'):
        command.extend(['--exclude-module',name])
    command.append(str(root/'spt_qt.py'))
    return command


def validate_report(data, python_profile='production'):
    """Validate a historical Tk report without loading Tk."""
    expected = python_version(python_profile)
    diagnostic = data.get('diagnostics')
    if not (type(diagnostic) is dict and type(diagnostic.get('schema')) is int
            and diagnostic.get('schema') == 1 and diagnostic.get('safe_logging') is True
            and data.get('ok') is True and data.get('frozen') is True and data.get('uv_bundled') is True
            and data.get('bits') == 64 and data.get('python') == expected
            and data.get('python_implementation') == 'CPython' and data.get('free_threaded') is False
            and all(re.fullmatch(r'\d+\.\d+\.\d+', str(data.get(name, ''))) for name in ('tcl', 'tk'))
            and data.get('worker_python') == python_version()
            and data.get('worker_resources') == list(WORKER_FILES)
            and data.get('credential_check_controls') is False
            and isinstance(data.get('gui_controls'), list)
            and not {'Cek login', 'Batalkan cek'}.intersection(data['gui_controls'])
            and {copy_text('settings.widget.simpan'),copy_text('settings.delete'),
                 copy_text('settings.widget.tutup')}.issubset(data['gui_controls'])
            and data.get('automatic_login_controls') == {
                'origin_selector_present':False,'credential_origin':'satu','account_forwarded':True}
            and data.get('personal_use_labels') == [copy_text('app.subtitle')]
            and data.get('bugreport_footer') == {
                'text':copy_text('app.bugreport'),'bottom_right':True}
            and data.get('ui_text') == {
                'title':copy_text('app.title'),
                'background':copy_text('settings.background.label'),
                'results':copy_text('results.location_hint')}
            and data.get('credentials_accessed') is False and data.get('live_scrape') is False):
        raise RuntimeError('Packaged application self-test failed')
    sorting = data.get('selection_sorting_control')
    expected_orders = [
        ['synthetic-badan-two', 'synthetic-badan-one', 'synthetic-21', 'synthetic-unifikasi',
         'synthetic-ppn-normal', 'synthetic-ppn-one', 'synthetic-ppn-two',
         '::synthetic {return}; [literal] / id', 'synthetic-ppn-feb'],
        ['synthetic-ppn-normal', 'synthetic-ppn-one', 'synthetic-ppn-two',
         '::synthetic {return}; [literal] / id', 'synthetic-ppn-feb',
         'synthetic-unifikasi', 'synthetic-21', 'synthetic-badan-two', 'synthetic-badan-one']]
    if not (type(sorting) is dict
            and sorting.get('hierarchy') == ['type', 'year', 'month', 'model']
            and sorting.get('directions') == [copy_text('selection.table.type') + ' ▲',
                                              copy_text('selection.table.type') + ' ▼']
            and sorting.get('default_ordered_ids') == expected_orders[0]
            and sorting.get('ordered_ids') == expected_orders
            and sorting.get('selection_preserved') is True
            and sorting.get('confirmed_ids') == [
                '::synthetic {return}; [literal] / id', 'synthetic-badan-two']):
        raise RuntimeError('Packaged application sorting self-test failed')


def validate_qt_report(data, python_profile='production'):
    expected = {
        'ok': True, 'frozen': True, 'uv_bundled': True, 'bits': 64,
        'python': python_version(python_profile), 'python_implementation': 'CPython',
        'free_threaded': False, 'credentials_accessed': False, 'live_scrape': False,
        'frontend': 'qt-widgets', 'platform': 'windows', 'selection_sorting': True,
        'worker_python': python_version(), 'worker_resources': list(WORKER_FILES),
    }
    checks = data.get('checks')
    diagnostic = data.get('diagnostics')
    qt = data.get('qt')
    if (any(type(data.get(key)) is not type(value) or data[key] != value
            for key, value in expected.items())
            or not is_valid_build_info(data.get('build_info'))
            or type(data.get('upstream_update_channel', False)) is not bool
            or not isinstance(qt, str) or not re.fullmatch(r'6\.\d+\.\d+', qt)
            or any(data.get(binding) != qt for binding in ('pyside6', 'shiboken6'))
            or not isinstance(checks, dict)
            or set(checks) != {'layout_b_wide', 'layout_b_compact', 'stop_visible',
                               'material_theme'}
            or any(value is not True for value in checks.values())
            or not isinstance(diagnostic, dict) or type(diagnostic.get('schema')) is not int
            or diagnostic['schema'] != 1 or diagnostic.get('safe_logging') is not True):
        raise RuntimeError('Packaged Qt self-test failed')


def prepare_build(python_profile):
    expected = python_version(python_profile)
    if (sys.platform != 'win32' or struct.calcsize('P') != 8
            or platform.python_implementation() != 'CPython'
            or tuple(sys.version_info[:3]) != tuple(int(v) for v in expected.split('.'))
            or sysconfig.get_config_var('Py_GIL_DISABLED')):
        raise RuntimeError(f'Build requires Windows CPython {expected} x64 with GIL.')
    if importlib.metadata.version('uv')!=UV_VERSION:
        raise RuntimeError('Build uv version differs from the application pin.')
    import uv
    uv_binary=Path(uv.find_uv_bin())
    version=subprocess.run([str(uv_binary),'--version'],capture_output=True,text=True,check=True,timeout=15)
    if not version.stdout.startswith('uv '+UV_VERSION+' '):raise RuntimeError('Bundled uv binary version mismatch')
    for name in BUILD_DATA:
        if not (ROOT/name).is_file():raise FileNotFoundError('Missing allowed build resource: '+name)
    if read_build_info(ROOT) is None:
        raise RuntimeError('Build requires valid immutable build-info.json metadata.')
    # Compile reviewed presentation resources before PyInstaller.
    from scripts.compile_ui_copy import generate
    from spt_desktop.ui_style import load_workspace_styles

    generate()
    workspace_style, compact_style = load_workspace_styles()
    (ROOT / 'spt_desktop' / '_ui_style_generated.py').write_text(
        '"""Generated at build time from the workspace QSS files. Do not edit."""\n'
        f'WORKSPACE = {workspace_style!r}\nWORKSPACE_COMPACT = {compact_style!r}\n',
        encoding='utf-8',
    )
    return uv_binary


def exercise_executable(executable, report):
    report.unlink(missing_ok=True)
    with ProcessJob() as owned:
        process=owned.spawn([str(executable),'--self-test','--report',str(report)])
        try:
            code=process.wait(timeout=60)
            if code:raise subprocess.CalledProcessError(code,process.args)
        finally:
            owned.close()
            process.wait(timeout=10)
    return json.loads(report.read_text(encoding='utf-8'))


def replay_executable(folder, report, python_profile):
    expected = json.loads((folder / 'build-selftest.json').read_text(encoding='utf-8'))
    observed = exercise_executable(folder / 'SPTDownloader.exe', report)
    validate_qt_report(observed, python_profile)
    if {**observed, 'build_profile': python_profile} != expected:
        raise RuntimeError('Downloaded executable did not reproduce its frozen Qt report.')


def compare_source_report(path, frozen):
    source = json.loads(path.read_text(encoding='utf-8'))
    expected = {**frozen, 'frozen': False, 'uv_bundled': source.get('uv_bundled')}
    if 'upstream_update_channel' in expected:
        expected['upstream_update_channel'] = False
    if (frozen.get('frozen') is not True or frozen.get('uv_bundled') is not True
            or source.get('frozen') is not False or type(source.get('uv_bundled')) is not bool
            or ('upstream_update_channel' in expected and source.get('upstream_update_channel') is not False)
            or source != expected):
        raise RuntimeError('The source and frozen Qt self-test reports do not match.')


def application_source_url(commit):
    repository = os.environ.get('GITHUB_REPOSITORY', '')
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repository) or repository.endswith(('/.', '/..')):
        repository = UPSTREAM_REPOSITORY
    return f'https://github.com/{repository}/tree/{commit}'


def build(output, python_profile='production', *, source_report=None):
    from scripts.ci_artifact import trusted_main_push

    uv_binary = prepare_build(python_profile)
    expected = python_version(python_profile)
    identity = read_build_info(ROOT)
    if identity is None:
        raise RuntimeError('Build identity changed before packaging.')
    upstream_channel = (os.environ.get('GITHUB_ACTIONS') == 'true'
                        and os.environ.get('GITHUB_REPOSITORY') == UPSTREAM_REPOSITORY
                        and trusted_main_push())
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='spt-build-channel-') as resources:
        marker = None
        if upstream_channel:
            marker = Path(resources) / UPSTREAM_UPDATE_MARKER
            marker.write_bytes(identity['commit'].encode('ascii'))
        subprocess.run(build_command(ROOT,output,uv_binary,update_marker=marker),cwd=ROOT,check=True)
    executable=output/'SPTDownloader.exe'
    if not executable.is_file():raise FileNotFoundError('PyInstaller did not create the executable')
    report=output/'build-selftest.json'
    data=exercise_executable(executable, report)
    validate_qt_report(data, python_profile)
    if data['build_info'] != identity or read_build_info(ROOT) != identity:
        raise RuntimeError('Frozen Qt self-test belongs to another build.')
    if data.get('upstream_update_channel') is not upstream_channel:
        raise RuntimeError('Frozen Qt update channel differs from the build configuration.')
    if source_report is not None:
        compare_source_report(source_report, data)
    data['build_profile'] = python_profile
    report.write_text(json.dumps(data, indent=2), encoding='utf-8')
    shutil.copy2(ROOT/'LICENSE',output/'LICENSE.txt')
    shutil.copy2(ROOT/'build-info.json',output/'build-info.json')
    (output/'README.txt').write_text(
        'SPT Downloader — Windows 10/11 x64\n'
        'Jalankan SPTDownloader.exe tanpa hak administrator. Python, Qt dan uv sudah disertakan.\n'
        f"Application source: {application_source_url(data['build_info']['commit'])}\n"
        f"Qt, PySide6 Essentials and Shiboken {data['qt']}: GPL-3.0 distribution, see LICENSE.txt.\n"
        'Corresponding source code and third-party notices:\n'
        f"https://download.qt.io/official_releases/qt/{data['qt'].rsplit('.', 1)[0]}/{data['qt']}/single/"
        f"qt-everywhere-src-{data['qt']}.tar.xz\n"
        f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{data['qt']}-src/"
        f"pyside-setup-everywhere-src-{data['qt']}.tar.xz\n"
        'https://doc.qt.io/qt-6/licenses-used-in-qt.html\n\n'
        f'Runtime GUI: CPython {expected} x64; profil build: {python_profile}.\n'
        f'Persiapan worker memasang CPython managed {python_version()} x64 di LocalAppData\\SPTDownloader.\n'
        'Dependency worker memakai lock SHA-256 yang disertakan; Python sistem dan registry tidak diubah.\n'
        'Persiapan pertama memerlukan internet; ekspor membutuhkan akses intranet yang sah dan Edge/Chrome.\n'
        'Masukkan akun/sandi melalui Pengaturan; sandi disimpan di Windows Credential Manager.\n'
        'Pilih entri kasus dan tahun pajak dari Kasus Saya, lalu pilih Download SPT.\n'
        'Setelah inventaris, pilih SPT lalu klik Sedot SPT terpilih. Tidak ada pilihan otomatis.\n'
        'Untuk riwayat pembayaran, pilih Unduh MPN pada lingkup yang sama. Status Download SPT tidak mencakup MPN.\n'
        'Hasil pembayaran ditulis ke MPN_<tahun>.xlsx; verifikasi statusnya pada pekerjaan Unduh MPN.\n'
        'resume.xlsx diperbarui setelah verifikasi lingkup SPT; file hasil yang sudah ada memerlukan konfirmasi penggantian.\n'
        'Periksa folder dan daftar file pada konfirmasi; file yang disetujui diganti sesuai pilihan saat ini.\n'
        'Jangan ganti mempertahankan file lama. Workbook masa lain tetap tersimpan; resume.xlsx mengindeks seluruh workbook dalam folder yang scope-nya terverifikasi.\n'
        'Selesaikan CAPTCHA/MFA dan halaman login yang belum dikenali secara manual di browser aplikasi.\n'
        'Stop mempertahankan checkpoint PARTIAL lokal; hanya proses browser milik aplikasi yang ditutup.\n'
        'Hasil SPT dan MPN memakai folder tahun pajak terverifikasi, biasanya Downloads\\NPWP - NAMA WP\\TAHUN PAJAK.\n'
        'Gunakan Folder hasil untuk membuka folder saat tombolnya tersedia. Simpan semua Excel bersama.\n'
        '100% berarti COMPLETE terverifikasi untuk pilihan yang dikonfirmasi. Pekerjaan parsial, terhalang, atau dibatalkan tidak dinyatakan berhasil.\n'
        'Diagnostik lokal: Pengaturan > Buka folder log. INFO default; SPT_LOG_LEVEL=DEBUG menambah detail tanpa data pajak.\n'
        'Executable belum bertanda tangan. Verifikasi build/sumber GitHub; jangan nonaktifkan Defender atau TLS.\n',
        encoding='utf-8')
    print('Built and self-tested:',executable)
    return executable


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=ROOT/'dist')
    parser.add_argument('--python-profile', choices=tuple(PYTHON_PROFILES), default='production',
                        help='Profil build terverifikasi; kandidat belum mengubah default worker.')
    parser.add_argument('--replay-report', type=Path)
    parser.add_argument('--source-report', type=Path)
    args=parser.parse_args(argv)
    if args.replay_report is None:
        build(args.output, args.python_profile, source_report=args.source_report)
    else:
        if args.source_report is not None:
            parser.error('--source-report is only available when building')
        replay_executable(args.output, args.replay_report, args.python_profile)


if __name__=='__main__':main()
