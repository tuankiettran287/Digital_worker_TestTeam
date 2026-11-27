"""Authorize and reconcile the local send-only Gmail MCP integration."""

import argparse
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import re

from google_auth_oauthlib.flow import InstalledAppFlow

from app.connectors import redact
from app.gmail_oauth import (GmailAuthorization, SCOPES, TOKEN_URI, google_identity, http_client,
                            validate_scopes, write_token)
from app.mail_transport import MailConfig, MailUnavailable, validate_email
from app.service import load_environment, use_utf8_stdio


_GOOGLE_AUTH_URIS = ('https://accounts.google.com/o/oauth2/auth', 'https://accounts.google.com/o/oauth2/v2/auth')
_REQUEST_SCOPES = tuple('https://www.googleapis.com/auth/userinfo.email' if scope == 'email' else scope
                        for scope in SCOPES)


def read_client(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 32768:
        raise ValueError('Cần file Desktop OAuth client.')
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or set(data) != {'installed'} or not isinstance(data['installed'], dict):
        raise ValueError('Cần file Desktop OAuth client.')
    installed = data['installed']
    if installed.get('auth_uri') not in _GOOGLE_AUTH_URIS or installed.get('token_uri') != TOKEN_URI:
        raise ValueError('OAuth endpoint không hợp lệ.')
    client_id, client_secret = installed.get('client_id'), installed.get('client_secret')
    if (not isinstance(client_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_.-]{1,220}\.apps\.googleusercontent\.com', client_id)
            or not isinstance(client_secret, str) or not re.fullmatch(r'[!-~]{1,4096}', client_secret)):
        raise ValueError('Thông tin Desktop OAuth client không hợp lệ.')
    return {'installed': {'client_id': client_id, 'client_secret': client_secret,
                          'auth_uri': installed['auth_uri'], 'token_uri': TOKEN_URI}}


def installed_flow(config, timeout):
    class BoundedFlow(InstalledAppFlow):
        def fetch_token(self, **kwargs):
            return super().fetch_token(timeout=timeout, include_client_id=True, **kwargs)

    def restrict_request(url, headers, options):
        if url != TOKEN_URI:
            raise ValueError('OAuth endpoint không hợp lệ.')
        return url, headers, {**options, 'allow_redirects': False}

    def require_success(response):
        if response.status_code != 200:
            raise ValueError('Google chưa chấp nhận yêu cầu cấp OAuth token.')
        return response

    flow = BoundedFlow.from_client_config(config, scopes=_REQUEST_SCOPES, autogenerate_code_verifier=True)
    flow.oauth2session.trust_env = False
    flow.oauth2session.register_compliance_hook('access_token_request', restrict_request)
    flow.oauth2session.register_compliance_hook('access_token_response', require_success)
    return flow


@contextmanager
def _quiet_oauth():
    loggers = [logging.getLogger(name) for name in ('google_auth_oauthlib', 'oauthlib', 'requests_oauthlib',
                                                   'urllib3', 'httpx', 'httpcore')]
    levels = [logger.level for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.CRITICAL + 1)
        yield
    finally:
        for logger, level in zip(loggers, levels):
            logger.setLevel(level)


def authorize(args):
    config = read_client(args.client_file)
    path = Path(args.token_file)
    if (path.is_symlink() or (path.exists() and not path.is_file())
            or path.resolve() == Path(args.client_file).resolve()):
        raise ValueError('Cần đường dẫn token riêng.')
    expected_sender = args.sender or os.getenv('DW_MAIL_FROM', '')
    if expected_sender:
        expected_sender = validate_email(expected_sender).casefold()
    with _quiet_oauth():
        flow = installed_flow(config, 20)
        try:
            credentials = flow.run_local_server(
                host='127.0.0.1', port=0, timeout_seconds=180,
                authorization_prompt_message=None, success_message='Return to the Digital Worker terminal.',
                open_browser=True, access_type='offline', prompt='consent', include_granted_scopes='false',
                **({'login_hint': expected_sender} if expected_sender else {}),
            )
        except Exception:
            raise MailUnavailable('Không hoàn tất được bước cấp quyền OAuth Gmail.') from None
    if not credentials.refresh_token:
        raise MailUnavailable('Gmail chưa cấp thông tin OAuth chạy nền.')
    if credentials.granted_scopes is not None:
        validate_scopes(credentials.granted_scopes)
    with http_client(20) as client:
        sender, subject = google_identity(client, credentials.token)
    if expected_sender and expected_sender != sender:
        raise MailUnavailable('Tài khoản OAuth chưa khớp với địa chỉ gửi đã cấu hình.')
    installed = config['installed']
    write_token(path, {'version': 1, 'sender': sender, 'subject': subject, 'scopes': list(SCOPES),
                       'client_id': installed['client_id'], 'client_secret': installed['client_secret'],
                       'refresh_token': credentials.refresh_token, 'token_uri': TOKEN_URI})
    return {'ready': True, 'sender': sender}


def current_config(*, require_token=True):
    config = MailConfig.from_env({**os.environ, 'DW_MAIL_MODE': 'gmail_mcp'})
    if not config.sender or not config.mcp_token_file or (require_token and config.mcp_configuration_error()):
        raise MailUnavailable('Cần cấu hình địa chỉ gửi và file OAuth Gmail MCP.')
    return config


def check():
    config = current_config()
    status = GmailAuthorization(config.mcp_token_file, config.timeout).status()
    if status['sender'].casefold() != config.sender.casefold():
        raise MailUnavailable('Tài khoản OAuth chưa khớp với địa chỉ gửi đã cấu hình.')
    return status


def resolve(args):
    from app.gmail_mcp_server import GmailSendService

    config = current_config(require_token=False)
    if not args.note.strip():
        raise ValueError('Cần ghi chú đối soát.')
    service = GmailSendService(config.sender, config.mcp_token_file, config.mcp_ledger_directory, config.timeout)
    service.resolve(args.message_id, redact(args.note), confirmed_not_sent=args.confirmed_not_sent,
                    gmail_message_id=args.gmail_message_id or '')
    return {'resolved': True, 'disposition': 'not_sent' if args.confirmed_not_sent else 'accepted'}


def main(argv=None):
    if argv is None:
        use_utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='command', required=True)
    setup = subparsers.add_parser('authorize', help='Open Google authorization once for a desktop OAuth client.')
    setup.add_argument('--client-file', required=True)
    setup.add_argument('--token-file', required=True)
    setup.add_argument('--sender')
    subparsers.add_parser('check', help='Check the configured OAuth mailbox without sending.')
    reconciliation = subparsers.add_parser('resolve', help='Record an administrator’s Gmail outcome reconciliation.')
    reconciliation.add_argument('--message-id', required=True)
    reconciliation.add_argument('--note', required=True)
    outcome = reconciliation.add_mutually_exclusive_group(required=True)
    outcome.add_argument('--confirmed-not-sent', action='store_true')
    outcome.add_argument('--gmail-message-id')
    args = parser.parse_args(argv)
    try:
        load_environment()
        if args.command == 'authorize':
            result = authorize(args)
        elif args.command == 'check':
            result = check()
        else:
            result = resolve(args)
    except KeyboardInterrupt:
        print(json.dumps({'ready': False, 'error': 'Đã dừng thiết lập Gmail MCP.'}, ensure_ascii=False))
        return 1
    except (OSError, TypeError, ValueError, RuntimeError):
        print(json.dumps({'ready': False, 'error': 'Chưa hoàn tất được thao tác Gmail MCP. Kiểm tra cấu hình và ghi chú.'},
                         ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
