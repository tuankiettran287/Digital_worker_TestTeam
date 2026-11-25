"""Offline Gmail send authorization and verified Google account identity."""

import json
import os
from pathlib import Path
import re
import secrets
from tempfile import mkstemp
from threading import Lock
from time import monotonic

import httpx

from app.mail_transport import MailDeliveryError, MailUnavailable, MailUncertain, validate_email


TOKEN_URI = 'https://oauth2.googleapis.com/token'
USERINFO_URI = 'https://openidconnect.googleapis.com/v1/userinfo'
SEND_URI = 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send'
SCOPES = ('openid', 'email', 'https://www.googleapis.com/auth/gmail.send')
_TOKEN_FIELDS = frozenset(('version', 'sender', 'subject', 'client_id', 'client_secret', 'refresh_token',
                           'token_uri', 'scopes'))
_AUTH_ERROR = 'Chưa xác thực được tài khoản Gmail đã cấu hình.'
_API_ID = re.compile(r'[A-Za-z0-9_-]{1,256}')


def validate_scopes(scopes):
    if isinstance(scopes, str):
        scopes = scopes.split()
    if not isinstance(scopes, (tuple, list)) or any(not isinstance(scope, str) for scope in scopes):
        raise ValueError('Phạm vi OAuth không hợp lệ.')
    canonical = {'email' if scope == 'https://www.googleapis.com/auth/userinfo.email' else scope
                 for scope in scopes}
    if canonical != set(SCOPES):
        raise ValueError('OAuth cần đúng phạm vi openid, email và gmail.send.')


def _credential(value, maximum=4096):
    if not isinstance(value, str) or not re.fullmatch(r'[!-~]{1,' + str(maximum) + '}', value):
        raise ValueError('Thông tin OAuth không hợp lệ.')
    return value


def _validate_token(data):
    if (not isinstance(data, dict) or set(data) != _TOKEN_FIELDS or type(data['version']) is not int
            or data['version'] != 1 or data['token_uri'] != TOKEN_URI):
        raise ValueError('File OAuth Gmail không hợp lệ.')
    validate_scopes(data['scopes'])
    for key in ('client_id', 'client_secret', 'refresh_token', 'subject'):
        _credential(data[key], 255 if key == 'subject' else 4096)
    return {**data, 'sender': validate_email(data['sender']).casefold(), 'scopes': list(SCOPES)}


def _read_token(path):
    if not path.is_file() or path.stat().st_size > 32768:
        raise ValueError('File OAuth Gmail không hợp lệ.')
    if os.name != 'nt' and path.stat().st_mode & 0o077:
        raise ValueError('File OAuth Gmail cần quyền riêng tư.')
    return _validate_token(json.loads(path.read_text(encoding='utf-8')))


def _open_private_windows(path):
    """Create a fresh file with protected NTFS permissions before writing credentials."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('descriptor', ctypes.c_void_p), ('inherit', wintypes.BOOL)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    security = ctypes.WinDLL('advapi32', use_last_error=True)
    volume = ctypes.create_unicode_buffer(32768)
    flags = wintypes.DWORD()
    if not kernel.GetVolumePathNameW(str(path.parent), volume, len(volume)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.GetVolumeInformationW(volume, None, 0, None, None, ctypes.byref(flags), None, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    if not flags.value & 0x00000008:  # FILE_PERSISTENT_ACLS
        raise OSError('Microsoft filesystem permissions are required for the OAuth token.')

    descriptor = ctypes.c_void_p()
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    convert.restype = wintypes.BOOL
    if not convert('D:P(A;;FA;;;OW)(A;;FA;;;SY)', 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(SecurityAttributes),
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    free = kernel.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        handle = create(str(path), 0x40000000, 0, ctypes.byref(attributes), 1, 0x80, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        free(descriptor)
    try:
        return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        raise


def write_token(path, data):
    """Atomically replace the refresh credential with an owner-private file."""
    data = _validate_token(data)
    path = Path(path).absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        temporary = path.parent / ('.gmail-token-' + secrets.token_hex(16))
        fd = _open_private_windows(temporary)
    else:
        fd, name = mkstemp(prefix='.gmail-token-', dir=path.parent)
        temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            if os.name != 'nt':
                os.fchmod(output.fileno(), 0o600)
            json.dump(data, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def http_client(timeout, *, transport=None):
    return httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False, transport=transport)


def google_identity(client, token):
    """Return the genuinely verified primary address and stable Google subject."""
    try:
        response = client.get(USERINFO_URI, headers={'Authorization': 'Bearer ' + _credential(token)})
        if response.status_code != 200:
            raise ValueError
        data = response.json()
        if data['email_verified'] is not True:
            raise ValueError
        return validate_email(data['email']).casefold(), _credential(data['sub'], 255)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise MailUnavailable(_AUTH_ERROR) from None


class GmailAuthorization:
    def __init__(self, token_file: Path, timeout: int = 20, *, transport=None):
        self.token_file = Path(token_file)
        self.timeout = timeout
        self.transport = transport
        self._lock = Lock()
        self._identity = None
        self._token = ''
        self._expiry = 0
        self._last_config = None

    def _access_token(self, client, config):
        if self._last_config == config and monotonic() < self._expiry:
            return self._token
        try:
            response = client.post(TOKEN_URI, data={'grant_type': 'refresh_token',
                                   **{key: config[key] for key in ('client_id', 'client_secret', 'refresh_token')}})
            if response.status_code != 200:
                raise ValueError
            data = response.json()
            if data['token_type'].casefold() != 'bearer':
                raise ValueError
            if 'scope' in data:
                validate_scopes(data['scope'])
            lifetime = data['expires_in']
            if type(lifetime) is not int or lifetime <= 0:
                raise ValueError
            token = _credential(data['access_token'])
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError):
            raise MailUnavailable(_AUTH_ERROR) from None
        self._token = token
        self._last_config = config
        self._expiry = monotonic() + max(0, min(lifetime, 3600) - 30)
        return token

    def _verified(self, client):
        try:
            config = _read_token(self.token_file)
        except (OSError, ValueError, TypeError):
            raise MailUnavailable(_AUTH_ERROR) from None
        expected = (config['sender'], config['subject'])
        if self._identity is not None and self._identity != expected:
            raise MailUnavailable(_AUTH_ERROR)
        token = self._access_token(client, config)
        if google_identity(client, token) != expected:
            raise MailUnavailable(_AUTH_ERROR)
        self._identity = expected
        return expected[0], token

    def status(self):
        with self._lock, http_client(self.timeout, transport=self.transport) as client:
            sender, _ = self._verified(client)
            return {'ready': True, 'sender': sender}

    def send(self, raw):
        if not isinstance(raw, str) or not raw:
            raise MailDeliveryError('Gmail cần nội dung MIME hợp lệ.')
        with self._lock, http_client(self.timeout, transport=self.transport) as client:
            _, token = self._verified(client)
            try:
                response = client.post(SEND_URI, headers={'Authorization': 'Bearer ' + token}, json={'raw': raw})
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                raise MailDeliveryError('Kết nối Gmail chưa mở.', retryable=True) from None
            except httpx.HTTPError:
                raise MailUncertain('Chưa rõ Gmail đã chấp nhận thư. Cần đối soát.') from None
            status = response.status_code
            if 400 <= status < 500 and status != 408:
                retryable = status in (401, 429)
                if status == 403:
                    try:
                        errors = response.json()['error']['errors']
                        retryable = any(item.get('reason') in ('rateLimitExceeded', 'userRateLimitExceeded')
                                        for item in errors)
                    except (ValueError, TypeError, KeyError, AttributeError):
                        pass
                if status == 401:
                    self._expiry = 0
                raise MailDeliveryError('Gmail đã từ chối yêu cầu gửi thư.', retryable=retryable)
            if 200 <= status < 300:
                try:
                    data = response.json()
                    message_id = data['id']
                    if isinstance(message_id, str) and _API_ID.fullmatch(message_id):
                        result = {'id': message_id}
                        thread_id = data.get('threadId')
                        if isinstance(thread_id, str) and _API_ID.fullmatch(thread_id):
                            result['threadId'] = thread_id
                        return result
                except (ValueError, TypeError, KeyError):
                    pass
            raise MailUncertain('Chưa rõ Gmail đã chấp nhận thư. Cần đối soát.')
