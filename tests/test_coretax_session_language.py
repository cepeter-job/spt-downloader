"""Synthetic session-language refusals; no account settings or live access."""
from types import SimpleNamespace

import pytest
from playwright.sync_api import TimeoutError as BrowserTimeout

import coretax_browser as driver
from spt_desktop import auth
from support_isolated_browser import browser as browser, isolated_context
from test_json_inventory import synthetic_listing_browser


@pytest.mark.parametrize('language', ['en', 'en-US', 'en-GB'])
def test_foreign_search_route_is_not_indonesian(language):
    page = SimpleNamespace(url=driver.SEARCH_URL.replace('/id-ID/', f'/{language}/'))
    with pytest.raises(driver.CoretaxLanguageMismatch):
        driver.require_indonesian_search_route(page)


def test_language_gate_does_not_authorize_foreign_origin():
    page = SimpleNamespace(url='https://example.invalid/returnsheets/en-US/taxpayer-search')
    with pytest.raises(RuntimeError) as error:
        driver.require_indonesian_search_route(page)
    assert not isinstance(error.value, driver.CoretaxLanguageMismatch)


def test_explicit_indonesian_search_route():
    driver.require_indonesian_search_route(SimpleNamespace(url=driver.SEARCH_URL))


@pytest.mark.parametrize('path', ['/home/id-ID/', '/home/en-US/', '/home/en-GB/', '/home/en/'])
def test_localized_home_is_only_a_navigation_hint(path):
    calls = []
    page = SimpleNamespace(url=auth.CORETAX_ORIGIN + path,
                           goto=lambda url, **kwargs: calls.append(url))
    assert auth._open_search_from_home(page, lambda: None)
    assert calls == [driver.SEARCH_URL]


@pytest.mark.parametrize('options', [
    {'search_redirect': True},
    {'search_language': 'en-US'},
    {'submitted_link': 'wrong_label'},
])
def test_incompatible_portal_does_not_certify_inventory(browser, monkeypatch, tmp_path, options):
    with synthetic_listing_browser(browser, monkeypatch, **options) as (page, metrics):
        with pytest.raises(driver.CoretaxLanguageMismatch):
            driver.collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path)
    assert metrics['submitted_api_requests'] == metrics['detail_actions'] == 0
    assert metrics['unregistered_requests'] == 0
    assert not (tmp_path / 'inventory.json').exists()


def test_indonesian_route_with_existing_browser_locale_uses_original_contract(browser, monkeypatch, tmp_path):
    with synthetic_listing_browser(browser, monkeypatch) as (page, metrics):
        run = driver.collect_inventory(page, '0000000000000001', 2024, 'period', tmp_path)
    assert run['inventory_complete'], run['errors']
    assert len(run['records']) == 2
    assert all(row['source_status'] == 'SPT Dilaporkan' for row in run['records'])
    assert metrics['detail_actions'] == metrics['unregistered_requests'] == 0

@pytest.mark.parametrize('label', ['Pilih', 'Select', None])
def test_late_selection_distinguishes_english_from_absent_control(browser, label):
    # All navigation is intercepted; the synthetic button only records a click.
    with isolated_context(browser) as context:
        page = context.new_page()
        # Give delayed synthetic controls renderer scheduling headroom on
        # loaded Windows runners; the missing-control case stays bounded.
        page.set_default_timeout(1000 if label is None else 5000)
        context.route('**/*', lambda route: route.fulfill(
            body='<table><tbody><tr><td></td></tr></tbody></table>', content_type='text/html')
            if route.request.url == driver.SEARCH_URL else route.abort())
        # Fixture navigation has its own budget, separate from control lookup.
        page.goto(driver.SEARCH_URL, timeout=15000, wait_until='domcontentloaded')
        if label is not None:
            page.evaluate("""label => setTimeout(() => {
                const button = document.createElement('button');
                button.textContent = label;
                button.onclick = () => window.selectionClicked = true;
                document.querySelector('td').append(button);
            }, 200)""", label)
        # Stop immediately after dispatch in the ID case, before list binding.
        class Selected(Exception):
            pass

        def wait(_):
            raise Selected()

        observer = SimpleNamespace(sequence=0, wait=wait)
        row = page.locator('tr')
        expected = Selected if label == 'Pilih' else driver.CoretaxLanguageMismatch if label == 'Select' else BrowserTimeout
        with pytest.raises(expected):
            driver._bind_submitted_taxpayer(page, row, observer, None)
        assert page.evaluate('window.selectionClicked === true') is (label == 'Pilih')
