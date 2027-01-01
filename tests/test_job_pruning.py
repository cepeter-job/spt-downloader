"""Only sealed, byte-verified COMPLETE jobs are eligible for automatic pruning."""
import json
import os

import pytest

from spt_desktop import job_pruning as prune


def _job(root, number, *, complete, sealed=False, final=None):
    job_id = f'{number:032x}'
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    saved = {'complete': complete, 'npwp': 'SYNTHETIC', 'year': 2025,
             'year_basis': 'period', 'records': []}
    (folder / 'run.json').write_text(json.dumps(saved), encoding='utf-8')
    (folder / 'source.txt').write_bytes(b'SYNTHETIC PRIVATE SOURCE')
    if sealed:
        assert final is not None
        size, digest = prune._hash_file(final / 'resume.xlsx')
        count, tree = prune._tree_digest(folder, deadline=float('inf'))
        claim = {'schema': 1, 'job_id': job_id,
                 'run_sha256': prune._hash_file(folder / 'run.json')[1],
                 'tree_entries': count, 'tree_sha256': tree,
                 'output': str(final),
                 'files': {'resume.xlsx': [size, digest]}}
        (folder / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    return folder


def _root(tmp_path, monkeypatch):
    root = tmp_path / 'workspace'
    downloads = tmp_path / 'Downloads'
    (root / 'jobs').mkdir(parents=True)
    (downloads / 'synthetic-run').mkdir(parents=True)
    (downloads / 'synthetic-run' / 'resume.xlsx').write_bytes(b'SYNTHETIC PUBLISHED WORKBOOK')
    monkeypatch.setattr(prune, '_windows', lambda: True)
    monkeypatch.setattr('spt_desktop.paths.downloads_folder', lambda: downloads)
    return root, downloads, downloads / 'synthetic-run'


@pytest.mark.parametrize('count', [0, 1, 10, 100])
def test_retention_limit_is_explicit_and_bounded(count):
    assert prune.validate_keep_jobs(count) == count


@pytest.mark.parametrize('count', [-1, 101, True, False, '10', 1.5, None])
def test_invalid_retention_limit_never_authorizes_deletion(count):
    with pytest.raises(ValueError):
        prune.validate_keep_jobs(count)


def test_keep_recent_including_partial_and_prune_only_older_sealed_complete(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    oldest = _job(root, 1, complete=True, sealed=True, final=published)
    unsealed = _job(root, 2, complete=True)
    incomplete = _job(root, 3, complete=False)
    latest = _job(root, 4, complete=True, sealed=True, final=published)
    for ordinal, path in enumerate((oldest, unsealed, incomplete, latest), 1):
        stamp = 1_700_000_000 + ordinal
        os.utime(path, (stamp, stamp))
    assert prune.prune_published_jobs(root, downloads, 1, exclude=latest.name) == 1
    assert not oldest.exists()
    assert unsealed.is_dir() and incomplete.is_dir() and latest.is_dir()
    assert (published / 'resume.xlsx').is_file()
    assert prune.prune_published_jobs(root, downloads, 0) == 0


@pytest.mark.parametrize('defect', ['changed-run', 'changed-output', 'extra-source', 'symlink', 'recovery-notice'])
def test_changed_source_or_publication_is_never_pruned(tmp_path, monkeypatch, defect):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=False)
    if defect == 'changed-run':
        (old / 'run.json').write_text('{"complete": false}')
    elif defect == 'changed-output':
        (published / 'resume.xlsx').write_bytes(b'SYNTHETIC MODIFICATION')
    elif defect == 'extra-source':
        (old / 'new.txt').write_bytes(b'NEW SOURCE')
    elif defect == 'symlink':
        try:
            (old / 'external.txt').symlink_to(published / 'resume.xlsx')
        except (OSError, NotImplementedError):
            pytest.skip('Symlink privileges unavailable')
    else:
        (old / 'publication-recovery-test.json').write_text('{}')
    assert prune.prune_published_jobs(root, downloads, 1) == 0
    assert old.exists() and newest.exists()


def test_recovery_sibling_disables_pruning_for_all_jobs(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    _job(root, 2, complete=False)
    (root / 'jobs' / '.spt-publish-test').mkdir()
    assert prune.prune_published_jobs(root, downloads, 1) == 0
    assert old.exists()


def test_no_prune_while_ten_runs_fit_retention(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    created = [_job(root, i, complete=True, sealed=True, final=published) for i in range(1, 11)]
    assert prune.prune_published_jobs(root, downloads) == 0
    assert all(folder.exists() for folder in created)


def test_legacy_unsealed_job_stays_even_if_empty_or_old(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True)
    _job(root, 2, complete=True, sealed=True, final=published)
    assert prune.prune_published_jobs(root, downloads, 1) == 0
    assert old.exists()


def test_seal_requires_verified_complete_job_and_published_outputs(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run = json.loads((folder / 'run.json').read_text())
    monkeypatch.setattr('spt_desktop.paths.downloads_folder', lambda: downloads)
    monkeypatch.setattr(prune, '_windows', lambda: True)
    monkeypatch.setattr('spt_desktop.output._selected', lambda value: (['resume.xlsx'], {}))
    assert prune.seal_completed_job(root, folder.name, run, published, downloads)
    assert (folder / prune.SEAL).is_file()
    assert not prune.seal_completed_job(root, folder.name, {**run, 'complete': False}, published, downloads)
    assert not prune.seal_completed_job(root, 'bad-id', run, published, downloads)


def test_foreign_output_or_traversing_receipt_cannot_authorize_cleanup(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    _job(root, 2, complete=False)
    receipt = old / prune.SEAL
    data = json.loads(receipt.read_text())
    data['files'] = {'../resume.xlsx': data['files']['resume.xlsx']}
    receipt.write_text(json.dumps(data))
    assert prune.prune_published_jobs(root, downloads, 1) == 0
    assert old.is_dir()
    data['files'] = {'resume.xlsx': [len(b'foreign'), 'b'*64]}
    data['output'] = str(tmp_path / 'foreign')
    receipt.write_text(json.dumps(data))
    assert prune.prune_published_jobs(root, downloads, 1) == 0
    assert old.is_dir()


def test_saved_preference_defaults_and_rejects_invalid_retention(tmp_path):
    from spt_desktop.desktop_preferences import load_preferences, save_preferences
    assert load_preferences(tmp_path)['keep_jobs'] == 30
    for count in (0, 5, 100):
        save_preferences(tmp_path, {'keep_jobs': count})
        assert load_preferences(tmp_path)['keep_jobs'] == count
    for invalid in (-1, 101, '10', True):
        with pytest.raises(ValueError):
            save_preferences(tmp_path, {'keep_jobs': invalid})
    assert load_preferences(tmp_path)['keep_jobs'] == 100


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows share-denial regression')
def test_native_windows_keeps_all_published_handles_through_private_deletion(tmp_path, monkeypatch):
    """A replacement/write at the precise deletion boundary must be denied."""
    from spt_desktop import profile_lifecycle

    root, downloads, published = _root(tmp_path, monkeypatch)
    second = published / 'attachment.pdf'
    second.write_bytes(b'SYNTHETIC SECOND PUBLISHED SOURCE')
    old = _job(root, 1, complete=True, sealed=True, final=published)
    receipt_file = old / prune.SEAL
    receipt = json.loads(receipt_file.read_text())
    receipt['files']['attachment.pdf'] = list(prune._hash_file(second))
    receipt_file.write_text(json.dumps(receipt))
    newest = _job(root, 2, complete=False)
    old_time = 1_700_000_000
    os.utime(old, (old_time, old_time))
    os.utime(newest, (old_time + 1, old_time + 1))

    original_remove = profile_lifecycle._remove_tree
    observed = []

    def attempt_concurrent_mutations(*args, **kwargs):
        # The verified source inventory is passed as a keyword-only argument.
        # This runs AFTER _eligible has verified every output and immediately
        # BEFORE the first irreversible private-job deletion.
        assert old.is_dir()
        for target in (published / 'resume.xlsx', second):
            with pytest.raises(OSError):
                with target.open('r+b') as writer:
                    writer.write(b'MODIFIED')
            replacement = target.parent / ('replacement-' + target.name)
            replacement.write_bytes(b'REPLACEMENT MUST REMAIN SEPARATE')
            with pytest.raises(OSError):
                os.replace(replacement, target)
            assert replacement.is_file()
            observed.append(target.name)
        return original_remove(*args, **kwargs)

    monkeypatch.setattr(profile_lifecycle, '_remove_tree', attempt_concurrent_mutations)
    assert prune.prune_published_jobs(root, downloads, keep=1) == 1
    assert set(observed) == {'resume.xlsx', 'attachment.pdf'}
    assert not old.exists()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'
    assert second.read_bytes() == b'SYNTHETIC SECOND PUBLISHED SOURCE'


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows share-denial regression')
def test_native_windows_active_writer_blocks_prune_and_preserves_source(tmp_path, monkeypatch):
    """A pre-existing writer must prevent exclusive output custody."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=False)
    old_time = 1_700_000_000
    os.utime(old, (old_time, old_time))
    os.utime(newest, (old_time + 1, old_time + 1))
    with (published / 'resume.xlsx').open('r+b'):
        assert prune.prune_published_jobs(root, downloads, keep=1) == 0
        assert old.exists()
    # After the real writer closes, the original sealed COMPLETE job is
    # eligible again. The failed first attempt performed no destructive step.
    assert prune.prune_published_jobs(root, downloads, keep=1) == 1
    assert not old.exists()


def test_manual_preview_is_read_only_and_retains_ten_of_twelve(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    jobs = [_job(root, i, complete=True, sealed=True, final=published)
            for i in range(1, 13)]
    for index, job in enumerate(jobs):
        os.utime(job, (1_700_000_000 + index, 1_700_000_000 + index))
    original = (published / 'resume.xlsx').read_bytes()
    estimate = prune.preview_published_jobs(root, downloads, keep=10)
    assert estimate['eligible_jobs'] == 2
    assert estimate['estimated_bytes'] >= 2 * len(b'SYNTHETIC PRIVATE SOURCE')
    assert all(job.is_dir() for job in jobs)  # Preview cannot remove anything.
    assert prune.prune_published_jobs(root, downloads, keep=10) == 2
    assert all(not job.exists() for job in jobs[:2])
    assert all(job.is_dir() for job in jobs[2:])
    assert (published / 'resume.xlsx').read_bytes() == original


def test_manual_preview_respects_saved_count_and_excluded_job(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    middle = _job(root, 2, complete=True, sealed=True, final=published)
    newest = _job(root, 3, complete=False)
    for index, job in enumerate((old, middle, newest)):
        os.utime(job, (1_700_000_000 + index, 1_700_000_000 + index))
    assert prune.preview_published_jobs(root, downloads, keep=1)['eligible_jobs'] == 2
    assert prune.preview_published_jobs(
        root, downloads, keep=1, exclude=old.name)['eligible_jobs'] == 1
    assert prune.preview_published_jobs(root, downloads, keep=10)['eligible_jobs'] == 0
    assert prune.preview_published_jobs(root, downloads, keep=0)['eligible_jobs'] == 0
    assert old.is_dir() and middle.is_dir() and newest.is_dir()


def test_manual_preview_does_not_authorize_deletion_after_evidence_change(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    _job(root, 2, complete=False)
    assert prune.preview_published_jobs(root, downloads, keep=1)['eligible_jobs'] == 1
    (old / 'source.txt').write_bytes(b'CHANGED AFTER PREVIEW')
    assert prune.prune_published_jobs(root, downloads, keep=1) == 0
    assert old.is_dir()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


def test_manual_preview_fail_closed_on_recovery_and_links(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    _job(root, 2, complete=False)
    (root / 'jobs' / '.spt-publish-recovery').mkdir()
    with pytest.raises(ValueError, match='recovery'):
        prune.preview_published_jobs(root, downloads, keep=1)
    (root / 'jobs' / '.spt-publish-recovery').rmdir()
    try:
        (old / 'source-link').symlink_to(published / 'resume.xlsx')
    except (OSError, NotImplementedError):
        pytest.skip('Symlink unavailable')
    assert prune.preview_published_jobs(root, downloads, keep=1)['eligible_jobs'] == 0


def test_manual_preview_and_background_prune_are_serialized(tmp_path, monkeypatch):
    import threading

    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newest, (1_700_000_001, 1_700_000_001))
    entered = threading.Event()
    released = threading.Event()
    original = prune._eligible

    def stalled(*args, **kwargs):
        entered.set()
        assert released.wait(10), 'Synthetic preview must be released'
        return original(*args, **kwargs)

    monkeypatch.setattr(prune, '_eligible', stalled)
    observed = {}
    preview = threading.Thread(target=lambda: observed.setdefault(
        'preview', prune.preview_published_jobs(root, downloads, keep=1)))
    delete = threading.Thread(target=lambda: observed.setdefault(
        'deleted', prune.prune_published_jobs(root, downloads, keep=1)))
    preview.start()
    try:
        assert entered.wait(10)
        delete.start()
        assert old.is_dir()
    finally:
        released.set()
        preview.join(15)
        if delete.ident is not None:
            delete.join(15)
    assert not preview.is_alive() and not delete.is_alive()
    assert observed['preview']['eligible_jobs'] == 1
    assert observed['deleted'] == 1
    assert newest.is_dir() and not old.exists()


def test_preview_only_authorizes_exact_verified_ids_and_ignores_later_eligibility(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    skipped = _job(root, 1, complete=True, sealed=True, final=published)
    approved = _job(root, 2, complete=True, sealed=True, final=published)
    recent = _job(root, 3, complete=False)
    for index, job in enumerate((skipped, approved, recent)):
        os.utime(job, (1_700_000_000 + index, 1_700_000_000 + index))
    original = prune._eligible

    def fail_first_during_preview(job, *args, **kwargs):
        if job == skipped and kwargs.get('preview_bytes') is not None:
            raise TimeoutError('synthetic preview-only timeout')
        return original(job, *args, **kwargs)

    monkeypatch.setattr(prune, '_eligible', fail_first_during_preview)
    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['eligible_jobs'] == 1
    assert preview['scan_complete'] is False
    assert preview['candidate_ids'] == (approved.name,)
    # The skipped job now passes checks, but can NEVER expand a confirmation.
    assert prune.prune_published_jobs(root, downloads, keep=1,
                                      allowed_ids=preview['candidate_ids']) == 1
    assert skipped.is_dir() and recent.is_dir() and not approved.exists()
    assert (published / 'resume.xlsx').is_file()


def test_missing_legacy_seal_does_not_make_entire_preview_incomplete(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    legacy = _job(root, 1, complete=True)
    sealed = _job(root, 2, complete=True, sealed=True, final=published)
    _job(root, 3, complete=False)
    for index, job in enumerate((legacy, sealed)):
        os.utime(job, (1_700_000_000 + index, 1_700_000_000 + index))
    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] is True
    assert preview['candidate_ids'] == (sealed.name,)
    assert legacy.exists()


@pytest.mark.parametrize('ids', [
    ('../escape',), ('ABC',), (None,), ('a' * 32, 'a' * 32),
    ['a' * 32], 'a' * 32,
])
def test_untrusted_candidate_sets_fail_closed(tmp_path, monkeypatch, ids):
    root, downloads, _ = _root(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='approved prune'):
        prune.prune_published_jobs(root, downloads, keep=1, allowed_ids=ids)


def test_source_guard_is_held_before_eligibility_and_until_removal(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    recent = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(recent, (1_700_000_001, 1_700_000_001))
    original_guard = prune.DirectoryGuard
    original_eligible = prune._eligible
    from spt_desktop import profile_lifecycle
    original_remove = profile_lifecycle._remove_tree
    guards, checks = [], []

    class ObservedGuard(original_guard):
        def __enter__(self):
            guards.append(self)
            return super().__enter__()

        def __exit__(self, *exc):
            try:
                return super().__exit__(*exc)
            finally:
                guards.remove(self)

    def require_guard(*args, **kwargs):
        assert any(old in guard._entries for guard in guards)
        checks.append('verify')
        return original_eligible(*args, **kwargs)

    def require_guard_for_delete(*args, **kwargs):
        assert any(old in guard._entries for guard in guards)
        assert checks == ['verify']
        return original_remove(*args, **kwargs)

    monkeypatch.setattr(prune, 'DirectoryGuard', ObservedGuard)
    monkeypatch.setattr(prune, '_eligible', require_guard)
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', require_guard_for_delete)
    assert prune.prune_published_jobs(root, downloads, keep=1) == 1
    assert not guards and not old.exists()


@pytest.mark.skipif(os.name != 'nt', reason='Win32 native directory identity lease')
def test_win32_source_directory_cannot_be_replaced_during_verification(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    recent = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(recent, (1_700_000_001, 1_700_000_001))
    original = prune._eligible

    def try_replace(job, *args, **kwargs):
        replacement = job.with_name(job.name + '-renamed')
        with pytest.raises(OSError):
            os.replace(job, replacement)
        assert job.exists()
        return original(job, *args, **kwargs)

    monkeypatch.setattr(prune, '_eligible', try_replace)
    assert prune.prune_published_jobs(root, downloads, keep=1) == 1
    assert not old.exists() and recent.is_dir()


def test_source_and_published_file_hashing_respects_chunk_deadline(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    source = root / 'hash-synthetic.bin'
    source.write_bytes(b'X' * (3 * 1024 * 1024))
    real_clock = prune.time.monotonic

    def force_midstream_expiration(func):
        ticks = iter([0.1 * n for n in range(1, 100)])
        monkeypatch.setattr(prune.time, 'monotonic', lambda: next(ticks))
        try:
            with pytest.raises(TimeoutError):
                func()
        finally:
            monkeypatch.setattr(prune.time, 'monotonic', real_clock)

    force_midstream_expiration(lambda: prune._hash_file(source, deadline=0.35))
    with source.open('rb') as stream:
        force_midstream_expiration(
            lambda: prune._hash_held_output(stream, deadline=0.35))
    assert source.read_bytes() == b'X' * (3 * 1024 * 1024)


def test_crash_mid_prune_is_fail_closed_on_restart_and_preserves_downloads(
        tmp_path, monkeypatch):
    from spt_desktop import profile_lifecycle
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    recent = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(recent, (1_700_000_001, 1_700_000_001))
    real_remove = profile_lifecycle._remove_tree

    def interrupted_remove(*args, **kwargs):
        (old / 'source.txt').unlink()
        raise OSError('synthetic interruption after initial deletion')

    monkeypatch.setattr(profile_lifecycle, '_remove_tree', interrupted_remove)
    assert prune.prune_published_jobs(root, downloads, keep=1) == 0
    assert old.is_dir() and recent.is_dir()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', real_remove)
    # A restart cannot treat the now-broken seal as authorization.
    assert prune.prune_published_jobs(root, downloads, keep=1) == 0
    assert old.is_dir()


def test_preview_space_accounting_is_exact_for_unmodified_synthetic_tree(
        tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    recent = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(recent, (1_700_000_001, 1_700_000_001))
    expected = sum(path.stat().st_size for path in old.rglob('*') if path.is_file())
    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] is True
    assert preview['estimated_bytes'] == expected
    assert old.is_dir()  # preview must not change the file count or bytes
    assert prune.prune_published_jobs(
        root, downloads, keep=1, allowed_ids=preview['candidate_ids']) == 1
    assert recent.is_dir()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


def test_pruning_diagnostics_allow_only_bounded_aggregate_numbers():
    from spt_desktop import diagnostics
    assert {'jobs.prune_preview', 'jobs.manual_pruned'} <= diagnostics.EVENTS
    clean = diagnostics._safe_fields({
        'count': 2, 'estimated_bytes': 1048576,
        'candidate_ids': ('a' * 32,), 'npwp': 'SYNTHETIC_PRIVATE_ID',
        'path': 'SECRET'})
    assert clean == {'count': 2, 'estimated_bytes': 1048576}
    assert 'estimated_bytes' not in diagnostics._safe_fields(
        {'estimated_bytes': (1 << 50) + 1})


def test_late_recovery_marker_after_source_hash_aborts_without_deleting_anything(
        tmp_path, monkeypatch):
    """A marker inserted while validating published outputs was never sealed."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    latest = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(latest, (1_700_000_001, 1_700_000_001))
    original = prune._hash_held_output
    marker = old / 'publication-recovery-late.json'
    seen = []

    def inject_after_source_validation(stream, *, deadline=None):
        marker.write_text('{"synthetic": true}', encoding='utf-8')
        seen.append(True)
        return original(stream, deadline=deadline)

    monkeypatch.setattr(prune, '_hash_held_output', inject_after_source_validation)
    result = prune.prune_published_jobs(root, downloads, keep=1, report=True)
    assert seen and result == {'removed': 0, 'incomplete': True}
    assert marker.exists()
    assert (old / prune.SEAL).is_file()
    assert (old / 'source.txt').read_bytes() == b'SYNTHETIC PRIVATE SOURCE'
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


def test_marker_added_after_deletion_inventory_is_never_deleted(
        tmp_path, monkeypatch):
    """Only enumerated, previously sealed files may be touched during cleanup."""
    from spt_desktop import profile_lifecycle
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newer = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_001, 1_700_000_001))
    original = profile_lifecycle._tree
    marker = old / 'publication-recovery-after-scan'

    def inject_after_enumeration(*args, **kwargs):
        directories, files = original(*args, **kwargs)
        marker.write_text('SYNTHETIC RECOVERY IN PROGRESS', encoding='utf-8')
        return directories, files

    monkeypatch.setattr(profile_lifecycle, '_tree', inject_after_enumeration)
    result = prune.prune_published_jobs(root, downloads, keep=1, report=True)
    assert result == {'removed': 0, 'incomplete': True}
    assert marker.read_text(encoding='utf-8') == 'SYNTHETIC RECOVERY IN PROGRESS'
    assert old.is_dir() and newer.is_dir()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


def test_interrupted_prune_reports_incomplete_and_restart_cannot_repeat_delete(
        tmp_path, monkeypatch):
    from spt_desktop import profile_lifecycle
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newer = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_001, 1_700_000_001))
    original = profile_lifecycle._remove_tree

    def interrupt_after_one_unlink(*args, **kwargs):
        (old / 'source.txt').unlink()
        raise OSError('Synthetic partial prune after first unlink')

    monkeypatch.setattr(profile_lifecycle, '_remove_tree', interrupt_after_one_unlink)
    result = prune.prune_published_jobs(root, downloads, keep=1, report=True)
    assert result == {'removed': 0, 'incomplete': True}
    assert old.is_dir() and newer.is_dir()
    # The partial deletion removed a file the seal still claims. That is a
    # damaged sealed job, not an ordinary pre-seal one: the restart must refuse
    # it as a genuine integrity failure and must never re-delete from the stale
    # snapshot. Pin the mtimes so the damaged job stays a candidate rather than
    # drifting into the protected newest-N set on its new directory mtime.
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_001, 1_700_000_001))
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', original)
    restarted = prune.prune_published_jobs(root, downloads, keep=1, report=True)
    assert restarted == {'removed': 0, 'incomplete': True}
    assert old.is_dir()
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


@pytest.mark.parametrize('mutation', ('invalid-json-replacement', 'same-bytes-replacement'))
def test_replaced_seal_during_published_output_verification_never_authorizes_deletion(
        tmp_path, monkeypatch, mutation):
    """Regression: an old valid seal cannot authorize deleting a later seal."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newest, (1_700_000_001, 1_700_000_001))
    receipt = old / prune.SEAL
    first = receipt.read_bytes()
    original = prune._hash_held_output
    touched = []

    def replace_after_valid_seal_was_parsed(stream, *, deadline=None):
        if not touched:
            touched.append(True)
            if mutation == 'invalid-json-replacement':
                altered = dict(json.loads(first))
                altered['schema'] = 999  # Cannot authorize any pruning.
                receipt.write_text(json.dumps(altered), encoding='utf-8')
            else:
                replacement = old / 'replacement-seal-tmp'
                replacement.write_bytes(first)
                os.replace(replacement, receipt)
                assert receipt.read_bytes() == first  # Same bytes, new identity.
        return original(stream, deadline=deadline)

    monkeypatch.setattr(prune, '_hash_held_output',
                        replace_after_valid_seal_was_parsed)
    outcome = prune.prune_published_jobs(root, downloads, keep=1, report=True)
    assert touched and outcome == {'removed': 0, 'incomplete': True}
    assert receipt.is_file() and old.is_dir() and newest.is_dir()
    assert (old / 'run.json').is_file()
    assert (old / 'source.txt').read_bytes() == b'SYNTHETIC PRIVATE SOURCE'
    assert (published / 'resume.xlsx').read_bytes() == b'SYNTHETIC PUBLISHED WORKBOOK'


def test_original_seal_bytes_are_the_fingerprint_used_for_deletion(
        tmp_path, monkeypatch):
    """Changed seal metadata with the same shape is still not deletion authority."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=False)
    os.utime(old, (1_700_000_000, 1_700_000_000))
    os.utime(newest, (1_700_000_001, 1_700_000_001))
    receipt = old / prune.SEAL
    original = prune._hash_held_output

    def swap_valid_json_fields(stream, *, deadline=None):
        claim = json.loads(receipt.read_text(encoding='utf-8'))
        claim['run_sha256'] = '0' * 64
        receipt.write_text(json.dumps(claim), encoding='utf-8')
        return original(stream, deadline=deadline)

    monkeypatch.setattr(prune, '_hash_held_output', swap_valid_json_fields)
    assert prune.prune_published_jobs(root, downloads, keep=1, report=True) == {
        'removed': 0, 'incomplete': True}
    assert old.is_dir() and newest.is_dir()
    assert (published / 'resume.xlsx').is_file()


def test_prune_attempt_logs_zero_result_reason(tmp_path, monkeypatch):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    _job(root, 1, complete=True, sealed=True, final=published)
    with diagnostics.session(tmp_path, 'gui'):
        assert prune.prune_published_jobs(root, downloads, keep=1) == 0
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert len(rows) == 1
    assert rows[0]['removed'] == 0 and rows[0]['eligible'] == 0
    assert rows[0]['reason'] == 'no_candidates'


def test_manual_empty_approval_still_logs_prune_attempt(tmp_path, monkeypatch):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    _job(root, 1, complete=True, sealed=True, final=published)
    with diagnostics.session(tmp_path, 'gui'):
        assert prune.prune_published_jobs(
            root, downloads, keep=1, allowed_ids=(), report=True) == {
                'removed': 0, 'incomplete': False}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert len(rows) == 1 and rows[0]['reason'] == 'no_candidates'


def test_unverifiable_candidates_are_not_reported_as_a_verification_failure(tmp_path, monkeypatch):
    """Old jobs with no seal, or whose output is gone, are normal housekeeping.

    They must not be labelled ``verification_failed``: that enum is for a run
    that was actually cut short, and mislabelling it sends an operator looking
    for corruption that does not exist.
    """
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    sealed = _job(root, 1, complete=True, sealed=True, final=published)
    unsealed = _job(root, 2, complete=True, sealed=False)
    newest = _job(root, 3, complete=True, sealed=True, final=published)
    for index, folder in enumerate((sealed, unsealed, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    # The sealed candidate verifies and is removed; the pre-seal one is skipped
    # as normal housekeeping rather than counted as a failure.
    assert result == {'removed': 1, 'incomplete': False}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert len(rows) == 1
    assert rows[0]['removed'] == 1
    assert rows[0]['reason'] == 'removed'
    assert rows[0]['no_seal'] == 1 and rows[0]['output_gone'] == 0


def test_a_run_with_nothing_verifiable_reports_no_eligible_candidates(tmp_path, monkeypatch):
    """Zero verified and zero removed is reported honestly, not as a failure."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    first = _job(root, 1, complete=True, sealed=False)
    second = _job(root, 2, complete=True, sealed=False)
    newest = _job(root, 3, complete=True, sealed=True, final=published)
    for index, folder in enumerate((first, second, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': False}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert len(rows) == 1
    assert rows[0]['removed'] == 0
    assert rows[0]['eligible'] == 0
    assert rows[0]['reason'] == 'no_eligible_candidates'
    assert rows[0]['no_seal'] == 2 and rows[0]['output_gone'] == 0


def test_a_real_interruption_still_reports_verification_failed(tmp_path, monkeypatch):
    """The failure enum is not lost: an interrupted run must still say so."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 3, complete=True, sealed=True, final=published)
    for index, folder in enumerate((old, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))

    def exploding(job, *args, **kwargs):
        raise OSError('synthetic interruption')

    monkeypatch.setattr(prune, '_eligible', exploding)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert len(rows) == 1
    assert rows[0]['reason'] == 'verification_failed'


def test_sealed_job_with_missing_output_is_pruned_after_verification(tmp_path, monkeypatch):
    """A verified seal whose published output was removed by hand still prunes.

    The seal contract, run fingerprint, source-tree digest and output-path
    safety are all revalidated first; only then is the private job (the
    output itself is already gone) eligible for automatic deletion.
    """
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    # The operator removed the published output by hand.
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 1, 'incomplete': False}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'removed'
    assert rows[0]['removed'] == 1 and rows[0]['eligible'] == 1
    assert rows[0]['output_gone'] == 1 and rows[0]['no_seal'] == 0
    assert not orphan.exists()
    assert newest.is_dir()


def test_modified_published_workbook_reports_verification_failure(tmp_path, monkeypatch):
    """A present output whose bytes changed is a genuine integrity refusal."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    (published / 'resume.xlsx').write_bytes(b'TAMPERED PUBLISHED WORKBOOK')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_modified_source_tree_reports_verification_failure(tmp_path, monkeypatch):
    """A changed job tree is a genuine integrity refusal, not absence."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    (damaged / 'source.txt').write_bytes(b'CHANGED PRIVATE SOURCE')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_mixed_deletion_and_integrity_refusal_keeps_failure_precedence(tmp_path, monkeypatch):
    """One good deletion must not hide one bad refusal."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    good = _job(root, 1, complete=True, sealed=True, final=published)
    bad = _job(root, 2, complete=True, sealed=True, final=published)
    newest = _job(root, 3, complete=True, sealed=True, final=published)
    for index, folder in enumerate((good, bad, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    (bad / 'source.txt').write_bytes(b'CHANGED PRIVATE SOURCE')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 1, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['removed'] == 1
    assert rows[0]['reason'] == 'verification_failed'
    assert bad.is_dir(), 'the refused candidate must survive'


def test_invalid_seal_is_not_treated_as_ordinary_absence(tmp_path, monkeypatch):
    """A malformed seal is refused loudly, never skipped as a pre-seal job."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    (damaged / prune.SEAL).write_text('{not json', encoding='utf-8')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_approved_candidate_that_vanishes_after_preview_stays_incomplete(tmp_path, monkeypatch):
    """A manual approval whose job disappeared must not report success."""
    from spt_desktop import diagnostics

    root, downloads, published = _root(tmp_path, monkeypatch)
    gone = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((gone, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    approved = (gone.name,)
    import shutil
    shutil.rmtree(gone)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1,
                                            allowed_ids=approved, report=True)

    assert result == {'removed': 0, 'incomplete': True}


def test_invalid_seal_schema_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """A malformed seal is refused even when its output is also gone."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['schema'] = 999
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_wrong_job_identity_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """A seal naming another job is refused even when its output is gone."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['job_id'] = 'f' * 32
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'


def test_escaping_output_path_with_missing_target_is_a_failure(tmp_path, monkeypatch):
    """An output path that escapes Downloads is refused, never skipped."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['output'] = str(downloads / '..' / 'outside' / 'run')
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'


def test_damaged_source_tree_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """A damaged tree alongside a missing output is not an expected skip."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    (damaged / 'source.txt').write_bytes(b'CHANGED PRIVATE SOURCE')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'


def test_preview_and_execution_agree_on_a_missing_output(tmp_path, monkeypatch):
    """Preview counts a verified missing output as eligible, never as partial."""
    from spt_desktop import diagnostics

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        preview = prune.preview_published_jobs(root, downloads, keep=1)
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert preview['scan_complete'] is True, 'verified missing output is not a partial scan'
    assert preview['eligible_jobs'] == 1
    assert preview['candidate_ids'] == (orphan.name,)
    assert preview['estimated_bytes'] > 0
    assert result == {'removed': 1, 'incomplete': False}
    assert not orphan.exists()


def test_vanished_approved_candidate_reports_verification_failed(tmp_path, monkeypatch):
    """The diagnostic reason must agree with the incomplete result."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    gone = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((gone, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    approved = (gone.name,)
    import shutil
    shutil.rmtree(gone)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1,
                                            allowed_ids=approved, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'


def test_invalid_file_claims_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """A malformed file claim is refused even when its output is also gone."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['files'] = {'resume.xlsx': [1, 'not-a-64-hex-digest']}
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_incorrect_run_hash_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """A run hash that does not match run.json is refused, not skipped."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['run_sha256'] = '0' * 64
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_incomplete_run_with_missing_output_is_a_failure(tmp_path, monkeypatch):
    """An incomplete run.json is refused even when its output is gone."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    run = json.loads((damaged / 'run.json').read_text(encoding='utf-8'))
    run['complete'] = False
    (damaged / 'run.json').write_text(json.dumps(run), encoding='utf-8')
    # Re-pin the seal to the modified run.json and tree so the ONLY remaining
    # defect is the incomplete run; otherwise the stale tree digest masks it.
    count, tree = prune._tree_digest(damaged, deadline=float('inf'))[:2]
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['run_sha256'] = prune._hash_file(damaged / 'run.json')[1]
    claim['tree_entries'] = count
    claim['tree_sha256'] = tree
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_seal_replaced_during_absence_classification_is_a_failure(tmp_path, monkeypatch):
    """A seal swapped while hashing the tree must not be declared absent."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    original_tree = prune._tree_digest
    swapped = []

    def swap_seal_while_hashing(job, *args, **kwargs):
        if not swapped:
            swapped.append(True)
            seal = job / prune.SEAL
            data = json.loads(seal.read_text(encoding='utf-8'))
            data['tree_sha256'] = 'f' * 64
            seal.write_text(json.dumps(data), encoding='utf-8')
        return original_tree(job, *args, **kwargs)

    monkeypatch.setattr(prune, '_tree_digest', swap_seal_while_hashing)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert orphan.is_dir()


def test_reader_exception_during_classification_is_contained(tmp_path, monkeypatch):
    """A RecursionError from the metadata reader must not escape cleanup."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    old = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((old, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))

    def exploding(*args, **kwargs):
        raise RecursionError('synthetic reader recursion')

    monkeypatch.setattr(prune, '_read_json_fingerprinted', exploding)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert old.is_dir() and newest.is_dir()


def test_inaccessible_seal_makes_preview_incomplete(tmp_path, monkeypatch):
    """An inaccessible seal must not yield a confirmable complete preview."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    good = _job(root, 1, complete=True, sealed=True, final=published)
    locked = _job(root, 2, complete=True, sealed=True, final=published)
    _job(root, 3, complete=False)
    for index, folder in enumerate((good, locked), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    real = prune._read_json_fingerprinted

    def deny_locked(path, *args, **kwargs):
        if path.name == prune.SEAL and path.parent == locked:
            raise PermissionError('synthetic seal lock')
        return real(path, *args, **kwargs)

    monkeypatch.setattr(prune, '_read_json_fingerprinted', deny_locked)

    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] is False, 'inaccessible evidence is not a full scan'
    assert preview['candidate_ids'] == (good.name,)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 1, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert not good.exists() and locked.is_dir()


def test_seal_vanishing_after_inspection_is_refused(tmp_path, monkeypatch):
    """A seal that disappears after its initial inspection is not absence."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    real = prune._read_json_fingerprinted

    def vanish(path, *args, **kwargs):
        # The initial _plain() inspection still sees the seal; only the
        # fingerprinted read reports it gone.
        if path.name == prune.SEAL and path.parent == orphan:
            raise FileNotFoundError('synthetic vanished seal')
        return real(path, *args, **kwargs)

    monkeypatch.setattr(prune, '_read_json_fingerprinted', vanish)

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert orphan.is_dir()


def test_negative_file_size_with_missing_output_is_refused(tmp_path, monkeypatch):
    """An impossible negative file size is malformed evidence, not absence."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    claim['files'] = {'resume.xlsx': [-1, 'a' * 64]}
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_missing_output_beneath_redirected_ancestry_is_refused(tmp_path, monkeypatch):
    """A missing output under a redirected parent is refused, not skipped."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    real_dir = downloads / 'real'
    real_dir.mkdir()
    link = downloads / 'link'
    try:
        os.symlink(real_dir, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('Directory symlink/junction privileges unavailable')

    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((orphan / prune.SEAL).read_text(encoding='utf-8'))
    claim['output'] = str(link / 'run')
    (orphan / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert orphan.is_dir()


def test_parent_traversal_output_with_existing_parent_is_refused(tmp_path, monkeypatch):
    """A '..' output whose parent exists is refused, not treated as absent."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    damaged = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((damaged, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((damaged / prune.SEAL).read_text(encoding='utf-8'))
    # The '..' parent (tmp_path) exists, so only an explicit traversal check
    # refuses this; the lexical containment check alone would not.
    claim['output'] = str(downloads / '..' / 'missing')
    (damaged / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert damaged.is_dir()


def test_disappearing_seal_blocks_preview(tmp_path, monkeypatch):
    """A seal that vanishes during preview must not yield a complete scan."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    good = _job(root, 1, complete=True, sealed=True, final=published)
    orphan = _job(root, 2, complete=True, sealed=True, final=published)
    _job(root, 3, complete=False)
    for index, folder in enumerate((good, orphan), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    real = prune._read_json_fingerprinted

    def vanish(path, *args, **kwargs):
        if path.name == prune.SEAL and path.parent == orphan:
            raise FileNotFoundError('synthetic vanished seal')
        return real(path, *args, **kwargs)

    monkeypatch.setattr(prune, '_read_json_fingerprinted', vanish)

    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] is False, 'vanished evidence is not a full scan'
    assert preview['candidate_ids'] == (good.name,)


def test_entirely_missing_output_subtree_is_pruned_after_verification(tmp_path, monkeypatch):
    """A wholly-removed output subtree prunes after full seal verification."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    claim = json.loads((orphan / prune.SEAL).read_text(encoding='utf-8'))
    # The whole category subtree is gone, not just the final output folder.
    claim['output'] = str(downloads / 'missing-category' / 'run')
    (orphan / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')

    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 1, 'incomplete': False}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'removed'
    assert rows[0]['output_gone'] == 1 and rows[0]['no_seal'] == 0
    assert not orphan.exists()


def test_eligible_refuses_redirected_downloads_root(tmp_path, monkeypatch):
    """_eligible must validate the Downloads root itself, not only descendants."""
    import time
    from contextlib import ExitStack
    from pathlib import Path

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()
    real_plain = prune._plain

    def redirected_root(path, *args, **kwargs):
        # Simulate a redirected or non-directory Downloads root: the root
        # itself fails physical directory validation.
        if path == downloads:
            raise ValueError('synthetic redirected/non-directory Downloads root')
        return real_plain(path, *args, **kwargs)

    monkeypatch.setattr(prune, '_plain', redirected_root)

    with ExitStack() as outputs:
        outcome = prune._eligible(orphan, Path(downloads),
                                  deadline=time.monotonic() + 60,
                                  outputs=outputs, guard=prune.DirectoryGuard())
    assert outcome == prune._REFUSED


@pytest.mark.parametrize('defect,reason', [
    ('ineligible', 'ineligible'),
    ('run-not-object', 'run_not_object'),
    ('run-mismatch', 'run_mismatch'),
    ('run-too-large', 'run_metadata_too_large'),
    ('run-malformed', 'run_metadata_malformed'),
    ('run-structural-budget', 'run_metadata_budget'),
    ('recovery-present', 'recovery_present'),
    ('downloads-mismatch', 'downloads_mismatch'),
    ('no-published', 'no_published_files'),
    ('target-escape', 'target_escape'),
    ('missing-resume', 'missing_resume'),
])
def test_seal_refusal_records_fixed_reason(tmp_path, monkeypatch, defect, reason):
    """A refused seal is diagnosed once, with a fixed reason and no paths or IDs."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
    run_arg, final_arg, downloads_arg = run, published, downloads
    if defect == 'ineligible':
        run_arg = {**run, 'complete': False}
    elif defect == 'run-not-object':
        (folder / 'run.json').write_text('[1, 2]', encoding='utf-8')
    elif defect == 'run-mismatch':
        run_arg = {**run, 'npwp': 'OTHER-SYNTHETIC'}
    elif defect == 'run-too-large':
        with (folder / 'run.json').open('wb') as stream:
            stream.truncate(prune._MAX_RUN_BYTES + 1)
    elif defect == 'run-malformed':
        (folder / 'run.json').write_text('{"private":"SYNTHETIC",', encoding='utf-8')
    elif defect == 'run-structural-budget':
        (folder / 'run.json').write_text('[' * 130 + '0' + ']' * 130, encoding='utf-8')
    elif defect == 'recovery-present':
        (folder / 'publication-recovery-test.json').write_text('{}', encoding='utf-8')
    elif defect == 'downloads-mismatch':
        downloads_arg = tmp_path / 'elsewhere'
    elif defect == 'no-published':
        monkeypatch.setattr('spt_desktop.output._selected', lambda value: ([], {}))
    elif defect == 'target-escape':
        # coretax.output_path itself raises on an escaping name, so the
        # defensive relative-to refusal is unreachable with the real
        # resolver; stub it to return a target outside the final folder.
        monkeypatch.setattr('spt_desktop.output._selected',
                            lambda value: (['resume.xlsx'], {}))
        monkeypatch.setattr('coretax.output_path',
                            lambda final, name: final.parent / 'escape.xlsx')
    elif defect == 'missing-resume':
        final_arg = downloads / 'no-resume'
        final_arg.mkdir()
        (final_arg / 'other.xlsx').write_bytes(b'SYNTHETIC OTHER WORKBOOK')
        monkeypatch.setattr('spt_desktop.output._selected',
                            lambda value: (['other.xlsx'], {}))

    with diagnostics.session(tmp_path, 'gui'):
        assert not prune.seal_completed_job(
            root, folder.name, run_arg, final_arg, downloads_arg)

    rows = [row for row in records(tmp_path) if row['event'] == 'jobs.seal_failed']
    assert len(rows) == 1
    assert rows[0]['reason'] == reason
    assert rows[0]['level'] == 'WARNING'
    assert 'SYNTHETIC' not in json.dumps(rows[0])
    assert str(tmp_path) not in json.dumps(rows[0])
    assert not (folder / prune.SEAL).exists()


def test_seal_internal_error_records_error_type_and_returns_false(tmp_path, monkeypatch):
    """An unexpected seal failure is diagnosed, never propagated to the export."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
    (folder / 'run.json').unlink()

    with diagnostics.session(tmp_path, 'gui'):
        assert not prune.seal_completed_job(root, folder.name, run, published, downloads)

    rows = [row for row in records(tmp_path) if row['event'] == 'jobs.seal_failed']
    assert len(rows) == 1
    assert rows[0]['reason'] == 'error'
    assert rows[0]['error']['type'] == 'FileNotFoundError'
    assert not (folder / prune.SEAL).exists()


def test_successful_seal_records_no_failure(tmp_path, monkeypatch):
    """A sealed job emits no seal-failure diagnostic."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
    monkeypatch.setattr('spt_desktop.output._selected', lambda value: (['resume.xlsx'], {}))

    with diagnostics.session(tmp_path, 'gui'):
        assert prune.seal_completed_job(root, folder.name, run, published, downloads)

    assert (folder / prune.SEAL).is_file()
    assert [row for row in records(tmp_path)
            if row['event'] == 'jobs.seal_failed'] == []


def test_output_recreated_during_hashing_is_refused(tmp_path, monkeypatch):
    """An output recreated mid-verification must fail closed, never delete."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()
    real_tree_digest = prune._tree_digest

    def recreate_during_hashing(*args, **kwargs):
        result = real_tree_digest(*args, **kwargs)
        published.mkdir(parents=True)
        (published / 'resume.xlsx').write_bytes(b'SYNTHETIC RESTORED WORKBOOK')
        return result

    monkeypatch.setattr(prune, '_tree_digest', recreate_during_hashing)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert rows[0]['output_gone'] == 0 and rows[0]['eligible'] == 0
    assert orphan.is_dir()
    assert (published / 'resume.xlsx').is_file()


@pytest.mark.skipif(os.name != 'nt', reason='Win32 native directory identity lease')
def test_output_ancestry_cannot_be_replaced_during_hashing(tmp_path, monkeypatch):
    """Existing output ancestors are pinned, so they cannot be swapped mid-check."""
    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    category = downloads / 'category'
    category.mkdir()
    claim = json.loads((orphan / prune.SEAL).read_text(encoding='utf-8'))
    claim['output'] = str(category / 'run')
    (orphan / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    moved = downloads / 'category-moved'
    real_tree_digest = prune._tree_digest
    replacement = []

    def try_replace_ancestor(*args, **kwargs):
        result = real_tree_digest(*args, **kwargs)
        try:
            os.replace(category, moved)
        except OSError:
            replacement.append(False)
        else:
            replacement.append(True)
        return result

    monkeypatch.setattr(prune, '_tree_digest', try_replace_ancestor)
    assert prune.prune_published_jobs(root, downloads, keep=1) == 1
    assert replacement == [False], 'pinned ancestry must block replacement on Windows'
    assert not orphan.exists() and newest.is_dir() and category.is_dir()


def test_manual_confirmation_deletes_only_preview_approved_output_gone_job(
        tmp_path, monkeypatch):
    """allowed_ids from preview bounds execution; newly eligible stays untouched."""
    root, downloads, _published = _root(tmp_path, monkeypatch)
    approved_final = downloads / 'run-approved'
    approved_final.mkdir()
    (approved_final / 'resume.xlsx').write_bytes(b'SYNTHETIC APPROVED WORKBOOK')
    unapproved_final = downloads / 'run-unapproved'
    unapproved_final.mkdir()
    (unapproved_final / 'resume.xlsx').write_bytes(b'SYNTHETIC UNAPPROVED WORKBOOK')
    approved = _job(root, 1, complete=True, sealed=True, final=approved_final)
    unapproved = _job(root, 2, complete=True, sealed=True, final=unapproved_final)
    newest = _job(root, 3, complete=False)
    for index, folder in enumerate((approved, unapproved, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    # Approved job: output removed by hand. Unapproved job: present but
    # tampered, so the preview cannot approve it yet.
    (approved_final / 'resume.xlsx').unlink()
    approved_final.rmdir()
    (unapproved_final / 'resume.xlsx').write_bytes(b'SYNTHETIC TAMPERED WORKBOOK')

    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] is True
    assert preview['candidate_ids'] == (approved.name,)

    # The unapproved job becomes eligible only after the preview.
    (unapproved_final / 'resume.xlsx').write_bytes(b'SYNTHETIC UNAPPROVED WORKBOOK')
    result = prune.prune_published_jobs(
        root, downloads, keep=1, allowed_ids=preview['candidate_ids'], report=True)

    assert result == {'removed': 1, 'incomplete': False}
    assert not approved.exists()
    assert unapproved.is_dir()


def test_output_gone_counter_counts_verification_not_removal(tmp_path, monkeypatch):
    """output_gone is incremented at verification; a failed removal still counts."""
    from spt_desktop import diagnostics
    from test_diagnostics import records
    from spt_desktop import profile_lifecycle

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()

    def failing_remove(*args, **kwargs):
        raise OSError('synthetic removal failure')

    monkeypatch.setattr(profile_lifecycle, '_remove_tree', failing_remove)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert rows[0]['removed'] == 0
    assert rows[0]['eligible'] == 1 and rows[0]['output_gone'] == 1
    assert orphan.is_dir()


def test_output_restored_during_verified_removal_hashing_is_refused(tmp_path, monkeypatch):
    """Restoration during _remove_tree's second hash pass refuses before mutation."""
    from spt_desktop import diagnostics, profile_lifecycle
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()
    real_hash = prune._hash_file
    real_remove = profile_lifecycle._remove_tree
    state = {'removing': False, 'restored': False}

    def hash_with_restoration(path, *, deadline=None):
        if state['removing'] and not state['restored']:
            state['restored'] = True
            published.mkdir(parents=True)
            (published / 'resume.xlsx').write_bytes(b'SYNTHETIC RESTORED WORKBOOK')
        return real_hash(path, deadline=deadline)

    def remove_wrapper(*args, **kwargs):
        state['removing'] = True
        return real_remove(*args, **kwargs)

    monkeypatch.setattr(prune, '_hash_file', hash_with_restoration)
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', remove_wrapper)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert state['restored']
    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert rows[0]['output_gone'] == 1 and rows[0]['removed'] == 0
    assert orphan.is_dir()
    assert (orphan / 'source.txt').is_file()
    assert (orphan / prune.SEAL).is_file()


def test_redirected_ancestor_introduced_during_verified_removal_is_refused(
        tmp_path, monkeypatch):
    """A junction created mid-removal where an ancestor was missing refuses."""
    from spt_desktop import diagnostics, profile_lifecycle
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    category = downloads / 'category'
    real_dir = downloads / 'real-category'
    real_dir.mkdir()
    claim = json.loads((orphan / prune.SEAL).read_text(encoding='utf-8'))
    claim['output'] = str(category / 'run')
    (orphan / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
    probe = downloads / 'probe-link'
    try:
        os.symlink(real_dir, probe, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('Directory symlink/junction privileges unavailable')
    probe.unlink()
    real_hash = prune._hash_file
    real_remove = profile_lifecycle._remove_tree
    state = {'removing': False, 'introduced': False}

    def hash_with_junction(path, *, deadline=None):
        if state['removing'] and not state['introduced']:
            state['introduced'] = True
            os.symlink(real_dir, category, target_is_directory=True)
        return real_hash(path, deadline=deadline)

    def remove_wrapper(*args, **kwargs):
        state['removing'] = True
        return real_remove(*args, **kwargs)

    monkeypatch.setattr(prune, '_hash_file', hash_with_junction)
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', remove_wrapper)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert state['introduced']
    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert orphan.is_dir()
    assert (orphan / 'source.txt').is_file()
    assert (orphan / prune.SEAL).is_file()


def test_revalidate_missing_output_refuses_changed_or_outside_declaration(tmp_path, monkeypatch):
    """The boundary check is bound to the captured seal fingerprint and output.

    Driven directly: through the full prune path an outside declaration is
    already refused by _eligible, and a changed declaration is refused by
    the verified-inventory comparison, so both sub-conditions are only
    reachable at this seam after those earlier checks.
    """
    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True, sealed=True, final=published)
    _data, fingerprint = prune._read_json_fingerprinted(
        folder / prune.SEAL, deadline=float('inf'))
    claim = json.loads((folder / prune.SEAL).read_text(encoding='utf-8'))
    claim['output'] = str(tmp_path / 'outside' / 'run')
    (folder / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')

    with prune.DirectoryGuard() as guard:
        with pytest.raises(ValueError):
            prune._revalidate_missing_output(
                folder, downloads, guard=guard,
                expected_output=published, expected_seal=fingerprint)

    # A captured path outside Downloads refuses even with the genuine seal.
    other = _job(root, 2, complete=True, sealed=True, final=published)
    _other_data, other_fingerprint = prune._read_json_fingerprinted(
        other / prune.SEAL, deadline=float('inf'))
    with prune.DirectoryGuard() as guard:
        with pytest.raises(ValueError):
            prune._revalidate_missing_output(
                other, downloads, guard=guard,
                expected_output=tmp_path / 'outside' / 'run',
                expected_seal=other_fingerprint)


def test_seal_replaced_at_deletion_boundary_refuses_before_mutation(tmp_path, monkeypatch):
    """A seal swapped after the inventory comparison cannot redirect the check."""
    from spt_desktop import diagnostics, profile_lifecycle
    from test_diagnostics import records

    root, downloads, published = _root(tmp_path, monkeypatch)
    orphan = _job(root, 1, complete=True, sealed=True, final=published)
    newest = _job(root, 2, complete=True, sealed=True, final=published)
    for index, folder in enumerate((orphan, newest), 1):
        stamp = 1_700_000_000 + index
        os.utime(folder, (stamp, stamp))
    for item in sorted(published.iterdir()):
        item.unlink()
    published.rmdir()
    real_fingerprinted = prune._read_json_fingerprinted
    real_remove = profile_lifecycle._remove_tree
    state = {'removing': False, 'replaced': False}

    def fingerprinted_with_replacement(path, *args, **kwargs):
        # First fingerprinted seal read after removal starts is the boundary
        # check itself, i.e. after _remove_tree's inventory comparison.
        if state['removing'] and not state['replaced'] and path.name == prune.SEAL:
            state['replaced'] = True
            claim = json.loads((orphan / prune.SEAL).read_text(encoding='utf-8'))
            claim['output'] = str(downloads / 'replacement-run')
            (orphan / prune.SEAL).write_text(json.dumps(claim), encoding='utf-8')
            published.mkdir(parents=True)
            (published / 'resume.xlsx').write_bytes(b'SYNTHETIC RESTORED WORKBOOK')
        return real_fingerprinted(path, *args, **kwargs)

    def remove_wrapper(*args, **kwargs):
        state['removing'] = True
        return real_remove(*args, **kwargs)

    monkeypatch.setattr(prune, '_read_json_fingerprinted', fingerprinted_with_replacement)
    monkeypatch.setattr(profile_lifecycle, '_remove_tree', remove_wrapper)
    with diagnostics.session(tmp_path, 'gui'):
        result = prune.prune_published_jobs(root, downloads, keep=1, report=True)

    assert state['replaced']
    assert result == {'removed': 0, 'incomplete': True}
    rows = [row for row in records(tmp_path)
            if row['event'] == 'jobs.prune_attempt']
    assert rows[0]['reason'] == 'verification_failed'
    assert rows[0]['output_gone'] == 1 and rows[0]['removed'] == 0
    assert orphan.is_dir()
    assert (orphan / 'source.txt').is_file()
    assert (orphan / prune.SEAL).is_file()


def test_sealing_refuses_run_replacement_after_read(tmp_path, monkeypatch):
    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run_path = folder / 'run.json'
    run = json.loads(run_path.read_text(encoding='utf-8'))
    monkeypatch.setattr('spt_desktop.output._selected', lambda value: (['resume.xlsx'], {}))
    original = prune._tree_digest

    def replace_before_hash(*args, **kwargs):
        replacement = folder / 'replacement.json'
        replacement.write_bytes(run_path.read_bytes())
        replacement.replace(run_path)
        return original(*args, **kwargs)

    monkeypatch.setattr(prune, '_tree_digest', replace_before_hash)
    assert not prune.seal_completed_job(root, folder.name, run, published, downloads)
    assert not (folder / prune.SEAL).exists()


def test_run_reader_rechecks_deadline_after_json_parse(tmp_path, monkeypatch):
    run_path = tmp_path / 'run.json'
    run_path.write_text('{"complete": true}', encoding='utf-8')
    clock = [0]
    monkeypatch.setattr(prune.time, 'monotonic', lambda: clock[0])
    original = prune.parse_run_metadata

    def slow_parse(*args, **kwargs):
        result = original(*args, **kwargs)
        clock[0] = 2
        return result

    monkeypatch.setattr(prune, 'parse_run_metadata', slow_parse)
    with pytest.raises(TimeoutError):
        prune._read_run_metadata(run_path, deadline=1)


def test_candidate_large_run_metadata_budget(tmp_path, monkeypatch):
    """Realistic-size synthetic regression; detailed RSS is in dedicated CI."""
    import time

    from spt_desktop import job_maintenance as maintenance

    root, downloads, published = _root(tmp_path, monkeypatch)
    folder = _job(root, 1, complete=True)
    run_path = folder / 'run.json'
    run = json.loads(run_path.read_text(encoding='utf-8'))
    entry = json.dumps({
        'source_path': 'synthetic.detail.fields.amount',
        'destination': 'SYNTHETIC',
        'primary_sequence': 123,
        'value': 123456,
        'retained': {'type': 'number', 'evidence': 'x' * 320},
    }).encode('ascii')
    with run_path.open('wb') as stream:
        stream.write(json.dumps(run).encode('ascii')[:-1])
        stream.write(b', "projection_ledger": [')
        count = (80 * 1024 * 1024) // (len(entry) + 1)
        for index in range(count):
            if index:
                stream.write(b',')
            stream.write(entry)
        stream.write(b']}')
    assert 79 * 1024 * 1024 <= run_path.stat().st_size <= 81 * 1024 * 1024
    parsed, fingerprint = prune._read_run_metadata(
        run_path, deadline=time.monotonic() + 60)
    assert parsed == {key: run[key] for key in ('complete', 'npwp', 'year', 'year_basis')}
    assert fingerprint[-1] == prune._hash_file(run_path)[1]
    monkeypatch.setattr('spt_desktop.output._selected', lambda value: (['resume.xlsx'], {}))
    assert prune.seal_completed_job(root, folder.name, run, published, downloads)
    assert maintenance._classification(folder, time.monotonic() + 60) == 'COMPLETE'
    newest = _job(root, 2, complete=False)
    os.utime(folder, (1_700_000_001, 1_700_000_001))
    os.utime(newest, (1_700_000_002, 1_700_000_002))
    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] and preview['candidate_ids'] == (folder.name,)
    (published / 'resume.xlsx').unlink()
    published.rmdir()
    preview = prune.preview_published_jobs(root, downloads, keep=1)
    assert preview['scan_complete'] and preview['candidate_ids'] == (folder.name,)
    assert folder.is_dir() and newest.is_dir()



@pytest.mark.parametrize('stale_claim', [False, True])
def test_repeat_publication_refreshes_only_verified_cleanup_claims(tmp_path, monkeypatch, stale_claim):
    from copy import deepcopy

    import coretax
    from spt_desktop import output
    from support_runs import fixture_run

    root = tmp_path / 'workspace'
    downloads = tmp_path / 'Downloads'
    first_id, second_id = '1' * 32, '2' * 32
    first = root / 'jobs' / first_id
    second = root / 'jobs' / second_id
    original = fixture_run()
    original['complete'] = True
    monkeypatch.setattr(prune, '_windows', lambda: True)
    monkeypatch.setattr('spt_desktop.paths.downloads_folder', lambda: downloads)
    coretax.save_output(original, first)
    final = output.publish_workbooks(original, first, downloads, first_id)
    assert prune.seal_completed_job(root, first_id, original, final, downloads)
    seal_path = first / prune.SEAL
    old_seal = json.loads(seal_path.read_text(encoding='utf-8'))
    if stale_claim:
        old_seal['files']['resume.xlsx'][1] = '0' * 64
        seal_path.write_text(json.dumps(old_seal), encoding='utf-8')
    second_run = deepcopy(original)
    second_run['records'][0]['sections'][0]['fields'][0]['value'] = 'REPLACED SYNTHETIC'
    coretax.save_output(second_run, second)

    snapshot = output.existing_outputs(second_run, downloads)
    assert output.publish_workbooks(second_run, second, downloads, second_id,
                                    overwrite=True, expected_outputs=snapshot) == final
    new_seal = json.loads((first / prune.SEAL).read_text(encoding='utf-8'))
    if stale_claim:
        assert new_seal['files']['resume.xlsx'] == old_seal['files']['resume.xlsx']
    else:
        assert new_seal['files'] != old_seal['files']
    assert {key: value for key, value in new_seal.items() if key != 'files'} == {
        key: value for key, value in old_seal.items() if key != 'files'
    }
    for ordinal, path in enumerate((first, second)):
        os.utime(path, (1_700_000_000 + ordinal,) * 2)
    published = {name: (final / name).read_bytes() for name in new_seal['files']}
    assert prune.prune_published_jobs(root, downloads, 1, exclude=second_id) == int(not stale_claim)
    assert first.exists() is stale_claim and second.is_dir()
    assert {name: (final / name).read_bytes() for name in published} == published
