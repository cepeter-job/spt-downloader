"""Synthetic tests: retired pins, full legacy ledger reconstruction, transaction safety."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from coretax_build_pins import (DECEMBER_7_CORPORATE_BUILDS, historical_corporate_replay,
                                load_build_pins, resolve_role_url, role_for_url)
from coretax_json import UNIFIKASI_REFERENCE_URL
from coretax_masa_projection import _evidence
from coretax_unifikasi_json import REFERENCE_TYPES, project_references
from scripts import migrate_legacy_checkpoint as migration


class HistoricalPins(unittest.TestCase):
    def test_exact_v1_tuple_is_scoped_and_restored_even_on_interrupt(self):
        capture = {'version': 1, 'corporate_reference_providers': {
            'kind': 'corporate-reference-providers-v1', 'builds': dict(DECEMBER_7_CORPORATE_BUILDS)}}
        before = load_build_pins()
        with self.assertRaises(KeyboardInterrupt), historical_corporate_replay(capture):
            for url, digest in DECEMBER_7_CORPORATE_BUILDS.items():
                self.assertEqual(load_build_pins()[url], digest)
                self.assertEqual(resolve_role_url(role_for_url(url), 'other'), url)
            raise KeyboardInterrupt
        self.assertEqual(load_build_pins(), before)
        capture['corporate_reference_providers']['builds'][next(iter(DECEMBER_7_CORPORATE_BUILDS))] = '0' * 64
        with historical_corporate_replay(capture):
            self.assertEqual(load_build_pins(), before)


def fixture():
    payload = [{'ReferenceDataType': kind, 'Details': [
        {'Code': 'USED', 'CodeDescription': 'Used', 'ValidTo': None},
        {'Code': 'OTHER', 'CodeDescription': 'Unused', 'ValidTo': None},
    ]} for kind in REFERENCE_TYPES]
    envelope = {'Payload': payload, 'IsSuccessful': True}
    import hashlib
    event = {'sequence': 1, 'sha256': hashlib.sha256(json.dumps(envelope).encode()).hexdigest(),
             'status': 200, 'url': UNIFIKASI_REFERENCE_URL}
    entries = project_references(payload)['provenance']
    ledger = _evidence(entries, {'event': event}, ['Payload'], migration.DEST)
    other = {'path': ['TaxPeriodCode'], 'value': 'USED', 'destination': {'field': 'TaxPeriodCode'}}
    record = {'detail_source': {'capture': {'version': 1}, 'json': {
        'bindings': ledger + [other], 'events': [event]}}}
    return record, [{'context': event, 'payload': envelope}], len(ledger)


class LegacyLedger(unittest.TestCase):
    def test_compaction_preserves_used_entries_and_receipt(self):
        record, packets, count = fixture()
        before, after = migration.compact_record(record, packets)
        self.assertEqual(before, count)
        self.assertLess(after, before)
        self.assertEqual(record['detail_source']['json']['reference_catalog_receipt']['entry_count'], count)
        self.assertEqual(migration.compact_record(record, packets), (0, 0))

    def test_changed_or_missing_legacy_entry_is_refused(self):
        for defect in ('value', 'missing'):
            record, packets, _ = fixture()
            bindings = record['detail_source']['json']['bindings']
            if defect == 'value':
                bindings[0]['value'] = 'altered'
            else:
                bindings.pop(1)
            with self.assertRaises(ValueError):
                migration.compact_record(record, packets)

    def test_stream_parser_accepts_legacy_writer_and_rejects_truncation(self):
        original = {'meta': 'synthetic', 'records': [{'key': 'one'}, {'key': 'two'}], 'complete': True}
        raw = json.dumps(original, indent=2).encode()
        parts = list(migration.legacy_parts(io.BytesIO(raw)))
        self.assertEqual([v for k, v in parts if k == 'record'], original['records'])
        with self.assertRaises(ValueError):
            list(migration.legacy_parts(io.BytesIO(raw[:raw.rfind(b'  ]')])))


class AtomicMigration(unittest.TestCase):
    def run_transaction(self, failure=None, apply=True):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = root / 'jobs' / ('a' * 32)
            job.mkdir(parents=True)
            source = job / 'run.json'
            source.write_bytes(b'original checkpoint')
            backup = root / 'backups'
            def candidate(_source, target, *_args):
                target.write_bytes(b'candidate')
                if failure == 'interrupt':
                    raise KeyboardInterrupt
                if failure == 'corrupt':
                    raise ValueError('evidence changed')
                return (1, 1, 20, 5)
            with (patch.object(migration, '_MAX_RUN_BYTES', 1),
                  patch.object(migration, 'load_resume_inventory', return_value=({}, 'json-first')),
                  patch.object(migration, 'write_candidate', side_effect=candidate)):
                if failure == 'replace':
                    with patch.object(migration.os, 'replace', side_effect=OSError('blocked')):
                        with self.assertRaises(OSError):
                            migration.migrate(job, backup, apply=apply)
                elif failure:
                    with self.assertRaises(KeyboardInterrupt if failure == 'interrupt' else ValueError):
                        migration.migrate(job, backup, apply=apply)
                else:
                    migration.migrate(job, backup, apply=apply)
            self.assertEqual(source.read_bytes(), b'candidate' if apply and not failure else b'original checkpoint')
            self.assertFalse(list(job.glob('.run-migration-*')))
            self.assertFalse((job / '.run-migration.lock').exists())
            if apply and failure in (None, 'replace'):
                self.assertEqual((backup / (job.name + '.run.json.original')).read_bytes(), b'original checkpoint')

    def test_dry_run(self):
        self.run_transaction(apply=False)

    def test_atomic_replacement(self):
        self.run_transaction()

    def test_interrupt_preserves_original(self):
        self.run_transaction('interrupt')

    def test_corruption_preserves_original(self):
        self.run_transaction('corrupt')

    def test_replace_failure_preserves_original(self):
        self.run_transaction('replace')


class CandidateIntegration(unittest.TestCase):
    def test_real_candidate_writer_and_metadata_verifier(self):
        record, packets, ledger_count = fixture()
        record.update(key='synthetic', record_id='synthetic-id',
                      meta={'Jenis Pajak': 'PPh Unifikasi'})
        record['detail_source']['used'] = 'json'
        inventory = {'npwp': '0000000000000000', 'year': 2025,
                     'year_basis': 'period', 'records': [record], 'complete': True}
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            source, target = job / 'run.json', job / 'candidate.json'
            source.write_text(json.dumps(inventory, indent=2), encoding='utf-8')
            detail = {'detail_source': record['detail_source']}
            with (patch.object(migration, 'read_detail_checkpoint', return_value=detail) as read,
                  patch.object(migration, 'checkpoint_bodies', return_value=packets)):
                result = migration.write_candidate(source, target, job, inventory, 'json-first')
                self.assertEqual(result[:3], (1, 1, ledger_count))
                read.assert_called_once()
                candidate = json.loads(target.read_bytes())
                self.assertEqual(candidate['records'][0]['record_id'], record['record_id'])
                self.assertEqual(candidate['complete'], True)
                self.assertEqual(candidate['records'][0]['detail_source']['json']
                                 ['reference_catalog_receipt']['entry_count'], ledger_count)
                self.assertEqual(json.loads(source.read_bytes()), inventory)
                # Altering either identity or detail must fail before verification.
                for name, changed_inventory, changed_detail in (
                    ('identity', {**inventory, 'records': [{**record, 'key': 'other'}]}, detail),
                    ('detail', inventory, {'detail_source': {}}),
                ):
                    with patch.object(migration, 'read_detail_checkpoint', return_value=changed_detail):
                        with self.assertRaises(ValueError):
                            migration.write_candidate(source, job / name, job, changed_inventory, 'json-first')


class OperationalRefusals(unittest.TestCase):
    def test_interrupt_stops_scan_before_second_job(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('a' * 32, 'b' * 32):
                job = root / 'jobs' / name
                job.mkdir(parents=True)
                (job / 'run.json').write_bytes(b'legacy')
            with (patch.object(migration, '_MAX_RUN_BYTES', 1),
                  patch.object(migration.sys, 'argv', ['migration', str(root)]),
                  patch.object(migration, 'migrate', side_effect=KeyboardInterrupt) as migrate):
                with self.assertRaises(KeyboardInterrupt):
                    migration.main()
                migrate.assert_called_once()

    def test_invalid_root_has_fixed_privacy_safe_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'private-missing-root'
            for extra in ([], ['--job', 'a' * 32]):
                output = io.StringIO()
                with (patch.object(migration.sys, 'argv', ['migration', str(root), *extra]),
                      redirect_stdout(output)):
                    self.assertEqual(migration.main(), 2)
                self.assertEqual(output.getvalue().strip(), 'REFUSED invalid_jobs_root')

    def test_existing_marker_reports_age_and_is_not_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = root / 'jobs' / ('a' * 32)
            job.mkdir(parents=True)
            marker = job / '.run-migration.lock'
            marker.write_bytes(b'')
            with self.assertRaises(migration.MigrationRefused) as caught:
                migration.migrate(job, root / 'backups')
            self.assertEqual(caught.exception.code, 'migration_marker_present')
            self.assertGreaterEqual(caught.exception.age_seconds, 0)
            self.assertTrue(marker.exists())

    def test_existing_backup_reuse_or_refusal(self):
        for matches in (True, False):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                job = root / 'jobs' / ('a' * 32)
                job.mkdir(parents=True)
                source = job / 'run.json'
                source.write_bytes(b'original')
                backup_root = root / 'backups'
                backup_root.mkdir()
                backup = backup_root / (job.name + '.run.json.original')
                previous = b'original' if matches else b'other'
                backup.write_bytes(previous)

                def candidate(_source, target, *_args):
                    target.write_bytes(b'candidate')
                    return 1, 1, 20, 5

                with (patch.object(migration, '_MAX_RUN_BYTES', 1),
                      patch.object(migration, 'load_resume_inventory', return_value=({}, 'json-first')),
                      patch.object(migration, 'write_candidate', side_effect=candidate)):
                    if matches:
                        migration.migrate(job, backup_root, apply=True)
                    else:
                        with self.assertRaises(migration.MigrationRefused) as caught:
                            migration.migrate(job, backup_root, apply=True)
                        self.assertEqual(caught.exception.code, 'existing_backup_unverified')
                self.assertEqual(backup.read_bytes(), previous)
                self.assertEqual(source.read_bytes(), b'candidate' if matches else b'original')
                self.assertFalse((job / '.run-migration.lock').exists())


if __name__ == '__main__':
    unittest.main()
