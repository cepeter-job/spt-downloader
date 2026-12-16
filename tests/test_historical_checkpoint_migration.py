"""Synthetic tests: retired pins, full legacy ledger reconstruction, transaction safety."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from coretax_build_pins import (_HISTORICAL_CORPORATE_V1, historical_corporate_replay,
                                load_build_pins, resolve_role_url, role_for_url)
from coretax_json import UNIFIKASI_REFERENCE_URL
from coretax_masa_projection import _evidence
from coretax_unifikasi_json import REFERENCE_TYPES, project_references
from scripts import migrate_legacy_checkpoint as migration


class HistoricalPins(unittest.TestCase):
    def test_exact_v1_tuple_is_scoped_and_restored_even_on_interrupt(self):
        capture = {'version': 1, 'corporate_reference_providers': {
            'kind': 'corporate-reference-providers-v1', 'builds': dict(_HISTORICAL_CORPORATE_V1)}}
        before = load_build_pins()
        with self.assertRaises(KeyboardInterrupt), historical_corporate_replay(capture):
            for url, digest in _HISTORICAL_CORPORATE_V1.items():
                self.assertEqual(load_build_pins()[url], digest)
                self.assertEqual(resolve_role_url(role_for_url(url), 'other'), url)
            raise KeyboardInterrupt
        self.assertEqual(load_build_pins(), before)
        capture['corporate_reference_providers']['builds'][next(iter(_HISTORICAL_CORPORATE_V1))] = '0' * 64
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


if __name__ == '__main__':
    unittest.main()
