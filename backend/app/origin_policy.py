"""Exact public origin configuration for same-origin development proxies."""

import re
from urllib.parse import urlsplit


_LOCAL_HOSTS = ('localhost', '127.0.0.1', 'testserver')


def _origin(value, *, configuration=False):
    if not value or '?' in value or '#' in value or any(ord(char) <= 32 or ord(char) >= 127 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme not in ('http', 'https') or not host or port is not None and not 1 <= port <= 65535
                or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or parsed.path not in (('', '/') if configuration else ('',))
                or len(host) > 253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                         for label in host.split('.'))):
            return None
        return parsed.scheme, host, port if port is not None else (443 if parsed.scheme == 'https' else 80)
    except ValueError:
        return None


class OriginPolicy:
    def __init__(self, public_origin=''):
        value = public_origin.strip()
        self.public = _origin(value, configuration=True) if value else None
        if value and not self.public:
            raise ValueError('DW_PUBLIC_ORIGIN cần đúng một origin http/https, không có wildcard, userinfo, path hoặc query.')
        self.allowed_hosts = list(_LOCAL_HOSTS)
        if self.public and self.public[1] not in self.allowed_hosts:
            self.allowed_hosts.append(self.public[1])

    def allows(self, request):
        raw = request.headers.get('origin')
        if raw is None:
            return True  # CLI/integration clients use their normal authentication.
        origin = _origin(raw)
        if not origin:
            return False
        target = _origin(f'{request.url.scheme}://{request.url.netloc}')
        if origin == target or self.public and origin == self.public:
            return True
        # Dev Tunnels rewrites Origin to HTTP localhost, while Uvicorn applies the
        # proxy's HTTPS scheme. Bind this exception to the configured public host,
        # the exact internal authority/port and HTTPS forwarding; never a wildcard.
        return bool(self.public and target and self.public[0] == target[0] == 'https'
                    and target[1] in ('localhost', '127.0.0.1')
                    and origin == ('http', target[1], target[2])
                    and request.headers.get('x-forwarded-proto') == 'https'
                    and _origin('https://' + request.headers.get('x-forwarded-host', '')) == self.public)
