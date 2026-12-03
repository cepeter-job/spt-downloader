"""Worker scraper milik aplikasi; stdout hanya memuat protokol event terbatas."""
import argparse
import contextlib
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import threading
import coretax
from coretax_exporter import validate_scope
from coretax_json import validate_detail_source
from coretax_browser import (CaptureCancelled, PortalAccessBlocked, TaxpayerSearchTimeout,
                             collect_inventory, collect_details, _atomic_checkpoint)
from coretax_resume import persist_selection
from coretax_mpn import require_mpn
from coretax_transport import system_ca_manager
from coretax_mpn_browser import collect_mpn
from .auth import AuthBlocked,authenticate_owned
from .events import Progress
from . import diagnostics
from .interaction import ConsentTimeout, Requests, select_records
from .output import existing_outputs, publish_workbooks
from .paths import downloads_folder
from .profile_lifecycle import temporary_profile
from .job_pruning import seal_completed_job


def playwright_factory():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def run_job(npwp,year,root,job_id,browser,headless,emit,cancelled,*,requests=None,detail_source='dom',account=None):
    """Run one owned read-only export and emit its bounded terminal protocol.

    Validate literal scope/job identity, obtain operator selection/overwrite
    consent, capture SPT plus required MPN, verify outputs and publish under byte
    custody. Return 0 for COMPLETE, 2 PARTIAL, 4 cancellation, 3 blocked auth or
    1 failure. Diagnostics sanitize exceptions; no raw browser messages enter
    the GUI. A zero exit alone never substitutes for verified terminal output."""
    diagnostics.record('operation.started', job_id=job_id, operation='export')
    progress=Progress(job_id,emit)
    run=None
    folder=None
    def check_cancel():
        if cancelled():raise CaptureCancelled('Stop requested')
    def auth_event(kind,message):
        emit({'job_id':job_id,'type':kind,'stage':'authentication',
              'percent':progress.percent,'message':message})
    try:
        validate_detail_source(detail_source)
        if detail_source == 'json-only':
            raise ValueError('json-only is a Corporate CLI-only mode')
        if account is not None and (not isinstance(account,str) or (account and (not account.strip() or len(account)>256 or '\0' in account))):
            raise ValueError('Invalid login account')
        npwp,year=validate_scope(npwp,year)
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',job_id):raise ValueError('Invalid job identifier')
        check_cancel()
        root=Path(root)
        folder=root/'jobs'/job_id
        folder.mkdir(parents=True,exist_ok=False)
        with contextlib.ExitStack() as profiles,system_ca_manager(playwright_factory()) as playwright:
            profile=root/'profile'
            auth_options={} if account is None else {'account':account}
            if account:
                # Each named-account download needs its own verified browser identity.
                profile=profiles.enter_context(temporary_profile(root,'login-run'))
            context,page=authenticate_owned(playwright,profile,browser,headless,auth_event,check_cancel,**auth_options)
            try:
                progress.authenticated()
                run=collect_inventory(page,npwp,year,'period',folder,
                    on_progress=lambda item:progress.inventory(item['completed'],item['total'],item['scanned']),
                    check_cancel=check_cancel)
                check_cancel()
                # MPN is opt-in from the selection dialog (default off).
                # Without a dialog (empty inventory) there is no choice to
                # honor, so the required MPN behavior is preserved.
                mpn_enabled = True
                if requests is None:
                    raise RuntimeError('A private selection channel is required before detail capture')
                if run['records']:
                    inventory = {'records': [{'record_id': record['record_id'], 'meta': record['meta']}
                                              for record in run['records']]}
                    reply = requests.request('selection', inventory, progress.percent)
                    check_cancel()
                    if (not isinstance(reply, dict) or set(reply) != {'selected_ids', 'mpn'}
                            or type(reply['mpn']) is not bool):
                        raise ValueError('Invalid selection response')
                    mpn_enabled = reply['mpn']
                    run = select_records(run, reply['selected_ids'])
                    persist_selection(run, folder, detail_source=detail_source)
                if mpn_enabled:
                    require_mpn(run, detail_source)
                run['started_at']=datetime.now().astimezone().isoformat()
                verified=0
                def details_progress(data,ordinal):
                    nonlocal verified
                    # collect_details melapor sekali per urutan, termasuk checkpoint.
                    # Baca hanya detail terbaru agar total biaya progress tetap linear.
                    verified+=bool(data['records'][ordinal-1].get('capture_complete'))
                    progress.details(ordinal,len(data['records']),verified)
                if run['records']:
                    progress.details(0,len(run['records']),0)
                # Default DOM keeps its existing call contract; only the
                # explicitly selected hybrid mode adds capture options.
                source_options = {'detail_source': detail_source} if detail_source == 'json-first' else {}
                run=collect_details(page,run,folder,on_progress=details_progress,check_cancel=check_cancel,
                                    **source_options)
                if not run['records']:progress.details(0,0,0)
                check_cancel()
                if mpn_enabled:
                    progress.mpn(0, 0, 0)
                    run = collect_mpn(page, run, folder, detail_source=detail_source,
                                      on_progress=progress.mpn, check_cancel=check_cancel)
                    progress.mpn(run['mpn']['headers'], run['mpn']['headers'], len(run['mpn']['rows']))
            finally:
                context.close()
        # Browser dan driver sudah ditutup sebelum ekspor workbook dimulai;
        # COMPLETE/PARTIAL baru dikirim setelah publikasi selesai.
        check_cancel()
        coretax.save_output(run,folder)
        progress.exported()
        check_cancel()
        progress.publishing()
        downloads = downloads_folder()
        previous = existing_outputs(run, downloads)
        overwrite = False
        # The refreshed index is automatic; selected SPT/PDF bytes still need consent.
        overwrite_files = ([] if previous is None else
                           [name for name in previous['files'] if name != 'resume.xlsx'])
        if overwrite_files:
            reply = requests.request('overwrite', {'files': overwrite_files,
                                                   'folder': previous['target']}, progress.percent)
            check_cancel()
            if (not isinstance(reply, dict) or set(reply) != {'overwrite'}
                    or type(reply['overwrite']) is not bool):
                raise ValueError('Invalid overwrite response')
            if not reply['overwrite']:
                raise CaptureCancelled('Existing files were kept by user choice')
            overwrite = True
        final=publish_workbooks(run,folder,downloads,job_id,check_cancel=check_cancel,
                                overwrite=overwrite,expected_outputs=previous)
        if run['complete'] is True:
            try:
                # A private, optional seal authorizes later bounded pruning.
                # Failure leaves the capture intact; it cannot invalidate an
                # already verified and published output.
                seal_completed_job(root, job_id, run, final, downloads)
            except Exception:  # nosec B110 - Optional, private retention seal may not replace verified export status.
                pass
        progress.finished(bool(run['complete']),final)
        return 0 if run['complete'] else 2
    except CaptureCancelled as error:
        blocked = isinstance(error, PortalAccessBlocked)
        status = 'BLOCKED' if blocked else 'CANCELLED'
        diagnostics.record('operation.failed' if blocked else 'operation.cancelled',
                           job_id=job_id, error=error, status=status,
                           level='WARNING' if blocked else 'INFO')
        if run is not None and folder is not None:
            run['complete']=False
            run.setdefault('errors',[]).append({
                'object': 'Portal access' if blocked else 'Cancellation',
                'message': ('Portal access blocked; capture is PARTIAL' if blocked
                            else 'User stopped the job; capture is PARTIAL')})
            try:
                _atomic_checkpoint(folder/'run.json',run)
            except Exception as checkpoint_error:
                # Preserve the last durable checkpoint and the Stop terminal
                # even when storage is full or the aggregate is locked.
                diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                                   error=checkpoint_error, status=status)
        progress.finished(False,None,status=status,
                          message=(PortalAccessBlocked.public_message if blocked else
                                   'Dihentikan. Checkpoint lokal tetap tersedia; tidak ada hasil COMPLETE.'))
        return 3 if blocked else 4
    except ConsentTimeout as error:
        # No publication without affirmative consent. A 10-minute prompt
        # expiry is operator BLOCKED, not a failed Coretax DOM scrape.
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                           error=error, kind=error.kind, stage=error.kind, status='BLOCKED')
        message = ('Konfirmasi penggantian berkas tidak diterima dalam 10 menit. '
                   'Berkas sebelumnya tidak diganti; checkpoint lokal tetap tersedia.'
                   if error.kind == 'overwrite' else
                   'Pemilihan SPT tidak diterima dalam 10 menit. '
                   'Tidak ada SPT yang dipilih otomatis.')
        progress.finished(False, None, status='BLOCKED', message=message)
        return 3
    except AuthBlocked as error:
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING', error=error, status='BLOCKED')
        progress.finished(False,None,status='BLOCKED',message=str(error))
        return 3
    except TaxpayerSearchTimeout as error:
        diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error, status='ERROR')
        progress.finished(False,None,status='ERROR',message=error.public_message)
        return 1
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error, status='ERROR')
        # Jangan kirim trace browser/kredensial atau data pajak ke log GUI.
        progress.finished(False,None,status='ERROR',message='Ekspor terhenti. Periksa koneksi, izin Downloads, dan checkpoint lokal; tidak ada hasil COMPLETE.')
        return 1


def main(argv=None):
    parser=argparse.ArgumentParser(description='Owned read-only Coretax GUI worker')
    parser.add_argument('--npwp')
    parser.add_argument('--year')
    parser.add_argument('--account')
    parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--job-id',required=True)
    parser.add_argument('--browser',choices=['msedge','chrome'],default='msedge')
    parser.add_argument('--visible',action='store_true')
    parser.add_argument('--detail-source',choices=['dom','json-first'],default='dom')
    args=parser.parse_args(argv)
    if args.account is not None and (len(args.account)>256 or '\0' in args.account or (args.account and not args.account.strip())):
        return 1
    try:validate_scope(args.npwp,args.year)
    except ValueError:return 1
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.job_id):return 1
    return _authorized(args)


def _authorized(args):
    started,cancelled=threading.Event(),threading.Event()
    # Simpan stdout asli untuk JSON event; keluaran library dialihkan ke
    # stderr agar tidak mencemari protokol yang dibaca controller.
    output=sys.stdout
    def emit(item):
        output.write(json.dumps(item,ensure_ascii=True)+'\n');output.flush()
    def check_cancel():
        if cancelled.is_set():raise CaptureCancelled('Stop requested')
    requests = Requests(
        args.root/'jobs'/args.job_id, args.job_id, emit, check_cancel)
    def listen():
        while True:
            line=sys.stdin.readline(8193)
            if not line:
                cancelled.set();return
            if len(line)>8192:
                cancelled.set();return
            try:item=json.loads(line)
            except ValueError:continue
            if not isinstance(item,dict) or item.get('job_id')!=args.job_id:continue
            if item.get('command')=='start':started.set()
            elif item.get('command')=='stop':cancelled.set();started.set()
            elif (requests is not None and not cancelled.is_set()
                  and set(item)=={'job_id','command','request_id'}
                  and item['command'] in ('selection','overwrite')):
                requests.respond(item['command'],item['request_id'])
    threading.Thread(target=listen,daemon=True).start()
    if not started.wait(30):
        diagnostics.record('operation.failed', status='BLOCKED', level='WARNING')
        Progress(args.job_id,emit).finished(False,None,status='BLOCKED',message='Worker tidak menerima izin mulai dari GUI.')
        return 3
    # Stop/EOF sebelum izin mulai tidak boleh membuat berkas, termasuk log diagnostik.
    diagnostic_session = (contextlib.nullcontext() if cancelled.is_set() else
        diagnostics.session(diagnostics.default_root(args.root), 'worker', job_id=args.job_id))
    with diagnostic_session, contextlib.redirect_stdout(sys.stderr):
        source_options = {'detail_source': args.detail_source} if args.detail_source == 'json-first' else {}
        source_options['account']=args.account or ''
        return run_job(args.npwp,args.year,args.root,args.job_id,args.browser,not args.visible,
                       emit,cancelled.is_set,requests=requests,**source_options)


if __name__=='__main__':
    raise SystemExit(main())
