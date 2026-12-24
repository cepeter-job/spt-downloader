"""Static/behavioural guards for observer gate helper and MPN UI factory name."""


def test_mpn_browser_ui_factory_does_not_shadow_ui_class():
    import coretax_mpn_browser as browser
    from coretax_mpn_ui import AccountingUI

    assert browser.open_accounting_ui is not AccountingUI
    assert not hasattr(browser, 'AccountingUI')


def test_observer_gate_records_fixed_event_and_field(monkeypatch):
    import coretax_observer_gate as gate

    records = []
    monkeypatch.setattr(gate.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    assert gate.record_gate('masa.observer_gate', 'masa_observer_gate', 'seed') is None
    assert records == [('masa.observer_gate', {'masa_observer_gate': 'seed'})]
