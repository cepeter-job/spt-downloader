"""Only reviewed search field names and bounded counts may enter logs."""
import json

from spt_desktop import diagnostics, faktur


def test_search_shape_diagnostics_never_persist_values_or_unknown_names(tmp_path):
    body = ('thpj=2025&masa=01&faktur=1&pkpm=1&status=2&npwp=SYNTHETIC_PRIVATE'
            '&kasus=SYNTHETIC_CASE&status=2&PRIVATE_UNKNOWN_KEY=SYNTHETIC_SECRET&')
    with diagnostics.session(tmp_path, 'worker') as log:
        faktur._record_search_shape(body, 'application/x-www-form-urlencoded; charset=UTF-8')
        assert log.flush()
    rows = [json.loads(line) for path in (tmp_path / 'logs').glob('diag-*.jsonl')
            for line in path.read_text(encoding='utf-8').splitlines()]
    event = next(row for row in rows if row['event'] == 'faktur.search_shape')
    assert event['faktur_post_encoding'] == 'form'
    assert event['faktur_post_fields'] == 9
    assert event['faktur_post_unknown'] == 1
    assert event['faktur_post_empty_segments'] == 1
    assert event['faktur_post_status'] == 2
    assert event['faktur_post_npwp'] == 1
    assert event['faktur_post_kasus'] == 1
    assert 'SYNTHETIC_PRIVATE' not in json.dumps(rows)
    assert 'SYNTHETIC_SECRET' not in json.dumps(rows)
    assert 'SYNTHETIC_CASE' not in json.dumps(rows)
    assert 'PRIVATE_UNKNOWN_KEY' not in json.dumps(rows)


def test_search_shape_handles_malformed_and_non_form_bodies(monkeypatch):
    events = []
    monkeypatch.setattr(diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    faktur._record_search_shape('npwp=x&bad&%6dasa=01', 'application/x-www-form-urlencoded')
    assert events[-1][1]['faktur_post_missing_equals'] == 1
    assert events[-1][1]['faktur_post_masa'] == 1
    faktur._record_search_shape('{"npwp":"PRIVATE"}', 'application/json')
    assert events[-1][1] == {'faktur_post_encoding': 'json'}
    faktur._record_search_shape('x' * 8193, 'application/x-www-form-urlencoded')
    assert events[-1][1] == {'faktur_post_encoding': 'form', 'faktur_post_shape_status': 'too_large'}
