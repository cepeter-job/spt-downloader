"""Credential tests mock native storage; they never read real saved accounts."""
import ctypes
import importlib
import importlib.util
import pytest

ORIGIN = 'https://satu.intranet.pajak.go.id'
OTHER = 'https://coretax.intranet.pajak.go.id'


def module():
    assert importlib.util.find_spec('spt_desktop'), 'Desktop credential package is not implemented'
    return importlib.import_module('spt_desktop.credentials')


@pytest.fixture
def vault(monkeypatch):
    if importlib.util.find_spec('spt_desktop') is None:
        return None
    credentials = module()
    values = {}
    monkeypatch.setattr(credentials, '_write_credential',
                        lambda target, username, blob: values.__setitem__(target, (username, blob)))
    def read(target, *, read_blob=True):
        saved = values.get(target)
        if saved is None or read_blob:
            return saved
        return saved[0], b''

    monkeypatch.setattr(credentials, '_read_credential', read)
    monkeypatch.setattr(credentials, '_delete_credential', lambda target: values.pop(target, None))
    return credentials


def test_read_credential_zeroes_native_blob_before_free(monkeypatch):
    credentials = module()
    blob = (ctypes.c_ubyte * 4)(*b'abcd')
    credential = credentials._Credential()
    credential.UserName = 'synthetic-user'
    credential.CredentialBlobSize = 4
    credential.CredentialBlob = blob
    freed_blobs = []

    class FakeApi:
        def CredReadW(self, target, kind, flags, out):
            out._obj.contents = credential
            return 1

        def CredFree(self, pointer):
            freed_blobs.append(bytes(blob))

    monkeypatch.setattr(credentials, '_api', lambda: FakeApi())
    username, data = credentials._read_credential('SPTDownloader:login:' + ORIGIN)
    assert username == 'synthetic-user'
    assert data == b'abcd'
    assert freed_blobs == [b'\x00\x00\x00\x00']
    assert bytes(blob) == b'\x00\x00\x00\x00'


def test_read_credential_releases_blob_when_zeroing_fails(monkeypatch):
    credentials = module()
    blob = (ctypes.c_ubyte * 4)(*b'abcd')
    credential = credentials._Credential()
    credential.UserName = 'synthetic-user'
    credential.CredentialBlobSize = 4
    credential.CredentialBlob = blob
    freed = []
    zero_calls = []

    class FakeApi:
        def CredReadW(self, target, kind, flags, out):
            out._obj.contents = credential
            return 1

        def CredFree(self, pointer):
            freed.append(pointer)

    def fail_memset(destination, value, count):
        zero_calls.append((destination, value, count))
        raise RuntimeError('synthetic wipe failure')

    monkeypatch.setattr(credentials, '_api', lambda: FakeApi())
    monkeypatch.setattr(credentials.ctypes, 'memset', fail_memset)
    username, data = credentials._read_credential('SPTDownloader:login:' + ORIGIN)
    assert username == 'synthetic-user'
    assert data == b'abcd'
    assert len(zero_calls) == 1
    assert zero_calls[0][1:] == (0, 4)
    assert len(freed) == 1


def test_saved_login_round_trips_without_reading_unrelated_origins(vault):
    assert vault is not None, 'Desktop credential implementation is missing'
    vault.save_login(ORIGIN, 'synthetic-user', 'synthetic-password-日本')
    login = vault.read_login(ORIGIN)
    assert login.identifier == 'synthetic-user'
    assert login.password == 'synthetic-password-日本'
    assert vault.read_login(OTHER) is None
    assert 'synthetic-password' not in repr(login)


def test_removing_application_login_is_idempotent(vault):
    assert vault is not None, 'Desktop credential implementation is missing'
    vault.save_login(ORIGIN, 'synthetic-user', 'synthetic-password')
    vault.delete_login(ORIGIN)
    vault.delete_login(ORIGIN)
    assert vault.read_login(ORIGIN) is None


def test_appportal_username_reuses_the_legacy_slot_without_its_password(vault):
    target = 'SPTDownloader:login:https://appportal.intranet.pajak.go.id'
    vault.save_login(ORIGIN, 'satu-user', 'satu-password')
    vault._write_credential(target, 'legacy-portal-user', b'\xff')
    assert vault.read_appportal_username() == 'legacy-portal-user'
    assert vault.APPPORTAL_ORIGIN not in vault.ALLOWED_ORIGINS

    vault.save_appportal_username('portal-user')
    assert vault.read_appportal_username() == 'portal-user'
    username, blob = vault._read_credential(target)
    assert username == 'portal-user'
    assert blob == b''
    vault.delete_appportal_username()
    assert vault.read_appportal_username() is None
    assert vault.read_login(ORIGIN).password == 'satu-password'


@pytest.mark.parametrize('origin', [
    'http://satu.intranet.pajak.go.id',
    'https://satu.intranet.pajak.go.id.evil.test',
    'https://satu.intranet.pajak.go.id/login',
    'https://user@satu.intranet.pajak.go.id',
    'https://appportal.intranet.pajak.go.id',
    'https://example.test',
])
def test_credential_binding_rejects_nonexact_origin(vault, origin):
    assert vault is not None, 'Desktop credential implementation is missing'
    for operation in [lambda: vault.save_login(origin, 'synthetic-user', 'synthetic-password'),
                      lambda: vault.read_login(origin), lambda: vault.delete_login(origin)]:
        with pytest.raises(ValueError, match='origin'):
            operation()


@pytest.mark.parametrize('identifier,password', [('', 'fixture'), ('user', ''),
                                                ('user\x00tail', 'fixture'), ('user', 'fixture\x00tail'),
                                                ('user', '日本' * 2000)],
                         ids=['empty-user', 'empty-password', 'null-user', 'null-password', 'oversize-password'])
def test_invalid_credential_is_rejected_before_native_write(vault, identifier, password):
    assert vault is not None, 'Desktop credential implementation is missing'
    with pytest.raises(ValueError):
        vault.save_login(ORIGIN, identifier, password)
    assert vault.read_login(ORIGIN) is None
