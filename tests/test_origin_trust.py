"""Accepted/rejected URL matrix for the shared Coretax origin trust gate.

The single implementation is ``coretax_portal_request.trusted_origin``.
``coretax_browser`` and ``coretax_json`` keep thin ORIGIN-binding wrappers so
the synthetic browser tests can patch each module's ``ORIGIN`` global; that
late-bound seam is exercised by the existing financial/browser capture tests
on CI. This module stays Playwright-free so the matrix runs in every shard.
"""
import pytest

from coretax_portal_request import CORETAX_ORIGIN, trusted_origin

PROD = CORETAX_ORIGIN


@pytest.mark.parametrize('url', [
    PROD + '/',
    PROD + '/returnsheets/id-ID/taxpayer-search',
    PROD + ':443/returnsheets/id-ID/x',
    'https://coretax.intranet.pajak.go.id',
])
def test_trusted_origins_accepted(url):
    assert trusted_origin(url) is True


@pytest.mark.parametrize('url', [
    'http://coretax.intranet.pajak.go.id/',
    'https://evil.example.com/',
    'https://coretax.intranet.pajak.go.id.evil.com/',
    'https://evilcoretax.intranet.pajak.go.id/',
    'https://coretax.intranet.pajak.go.id:8443/',
    'https://user@coretax.intranet.pajak.go.id/',
    'https://user:pass@coretax.intranet.pajak.go.id/',
    'https://coretax.intranet.pajak.go.id@evil.com/',
    ' https://coretax.intranet.pajak.go.id/',
    'https://coretax.intranet.pajak.go.id/ ',
    '',
])
def test_untrusted_origins_rejected(url):
    assert trusted_origin(url) is False


@pytest.mark.parametrize('value', [
    None,
    123,
    ['https://coretax.intranet.pajak.go.id/'],
])
def test_non_string_values_rejected(value):
    assert trusted_origin(value) is False


def test_backslash_and_internal_control_characters_rejected():
    # Built with chr() so the source literal does not carry the escapes under test.
    backslash = chr(92)
    newline = chr(10)
    assert trusted_origin(PROD + backslash + '@evil.com/') is False
    # Internal (not leading/trailing) control char survives strip(); hits the ord() guard.
    assert trusted_origin(PROD + '/return' + newline + 'sheets') is False


def test_expected_origin_parameter_binds_the_module_origin():
    synthetic = 'https://coretax.synthetic.invalid'
    assert trusted_origin(synthetic + '/returnsheets/x', expected_origin=synthetic) is True
    # Default policy is the production origin, so a synthetic host is rejected
    # unless a consuming wrapper passes its own (possibly patched) ORIGIN.
    assert trusted_origin(synthetic + '/returnsheets/x') is False
    assert trusted_origin(PROD + '/x', expected_origin=synthetic) is False
