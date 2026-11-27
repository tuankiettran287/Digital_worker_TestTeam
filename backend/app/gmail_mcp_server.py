"""Send-only Gmail MCP server for the Digital Worker service."""

import base64
import binascii
from contextlib import closing
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
import hashlib
import os
from pathlib import Path
import re
import sqlite3
from typing import Literal, NotRequired, TypedDict
from uuid import uuid4

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from app.mail_transport import MailDeliveryError, MailUnavailable, validate_email


_PROTOCOL = 'dw-gmail-send-v1'
_MAX_MIME_BYTES = 512 * 1024
_MAX_RAW_LENGTH = ((_MAX_MIME_BYTES + 2) // 3) * 4
_MESSAGE_ID = re.compile(r'<[A-Za-z0-9._-]+@[A-Za-z0-9.-]+>')
_PROVIDER_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
_MIME_HEADERS = {
    'from', 'to', 'subject', 'date', 'message-id',
    'mime-version', 'content-type', 'content-transfer-encoding',
}


class _StatusResponse(TypedDict):
    ready: bool
    sender: str
    protocol: Literal['dw-gmail-send-v1']


class _DeliveryResponse(TypedDict):
    status: Literal['accepted', 'not_found', 'rejected', 'unavailable', 'uncertain']
    retryable: NotRequired[bool]
    message_id: NotRequired[str]
    sender: NotRequired[str]
    recipient: NotRequired[str]
    gmail_message_id: NotRequired[str]
    thread_id: NotRequired[str]


def _valid_message_id(value):
    return isinstance(value, str) and len(value) <= 254 and _MESSAGE_ID.fullmatch(value) is not None


def _valid_provider_id(value):
    return isinstance(value, str) and _PROVIDER_ID.fullmatch(value) is not None


def _send_result(status, message_id=None, *, retryable=False):
    result = {'status': status, 'retryable': retryable}
    if message_id is not None:
        result['message_id'] = message_id
    return result


def _fingerprint(raw, sender, recipient, message_id):
    if not isinstance(raw, str) or len(raw) > _MAX_RAW_LENGTH or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', raw):
        raise ValueError('MIME mã hóa không hợp lệ.')
    try:
        wire = base64.b64decode(raw + '=' * (-len(raw) % 4), altchars=b'-_', validate=True)
    except binascii.Error:
        raise ValueError('MIME mã hóa không hợp lệ.') from None
    canonical = base64.urlsafe_b64encode(wire).decode('ascii')
    if raw not in (canonical, canonical.rstrip('=')) or len(wire) > _MAX_MIME_BYTES:
        raise ValueError('MIME mã hóa không hợp lệ.')
    if b'\x00' in wire or b'\r' in wire.replace(b'\r\n', b''):
        raise ValueError('Ký tự trong MIME không hợp lệ.')

    message = BytesParser(policy=policy.default).parsebytes(wire, headersonly=True)
    headers = [name.lower() for name in message.keys()]
    if (set(headers) - _MIME_HEADERS or len(headers) != len(set(headers))
            or message.get_content_type() != 'text/plain'):
        raise ValueError('Chỉ hỗ trợ một thư văn bản thuần tới một người nhận.')
    if any(byte < 32 and byte not in (9, 10, 13) or byte == 127
           for byte in wire.partition(b'\n\n')[0].partition(b'\r\n\r\n')[0]):
        raise ValueError('Ký tự trong header không hợp lệ.')
    if (message.get_all('From') != [sender] or message.get_all('To') != [recipient]
            or message.get_all('Message-ID') != [message_id]):
        raise ValueError('MIME không khớp địa chỉ hoặc Message-ID.')
    if any(value.defects for value in message.values()):
        raise ValueError('Header MIME không hợp lệ.')
    message.get_content()
    if message.defects:
        raise ValueError('Nội dung MIME không hợp lệ.')
    binding = b'\x00'.join((sender.encode('ascii'), recipient.encode('ascii'), wire))
    return hashlib.sha256(binding).hexdigest()


class GmailSendService:
    def __init__(self, sender: str, token_file: Path, ledger_directory: Path, timeout: int = 20, provider=None):
        self.sender = validate_email(sender)
        if not 1 <= timeout <= 30:
            raise ValueError('Timeout Gmail MCP phải từ 1 đến 30 giây.')
        if provider is None:
            from app.gmail_oauth import GmailAuthorization

            provider = GmailAuthorization(token_file, timeout)
        self.provider = provider
        ledger_directory = Path(ledger_directory)
        ledger_directory.mkdir(parents=True, exist_ok=True)
        self._ledger = ledger_directory / 'gmail-send.sqlite3'
        with self._connect() as database:
            database.executescript('''
                CREATE TABLE IF NOT EXISTS gmail_sends (
                    message_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                    sender TEXT NOT NULL, recipient TEXT NOT NULL, state TEXT NOT NULL,
                    claim TEXT NOT NULL DEFAULT '', gmail_message_id TEXT NOT NULL DEFAULT '',
                    thread_id TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS gmail_send_resolutions (
                    message_id TEXT NOT NULL, note TEXT NOT NULL, decision TEXT NOT NULL,
                    gmail_message_id TEXT NOT NULL, recorded_at TEXT NOT NULL
                );
            ''')

    def _connect(self):
        database = sqlite3.connect(self._ledger, timeout=1)
        database.row_factory = sqlite3.Row
        return closing(database)

    def status(self) -> _StatusResponse:
        try:
            result = self.provider.status()
            ready = result.get('ready') is True and validate_email(result.get('sender')).casefold() == self.sender.casefold()
        except Exception:
            ready = False
        return {'ready': ready, 'sender': self.sender if ready else '', 'protocol': _PROTOCOL}

    def send(self, raw: str, sender: str, recipient: str, message_id: str) -> _DeliveryResponse:
        if not _valid_message_id(message_id):
            return _send_result('rejected')
        try:
            recipient, fingerprint = self._validate_request(raw, sender, recipient, message_id)
        except Exception:
            return _send_result('rejected', message_id)

        try:
            with self._connect() as database:
                prior = self._existing_result(
                    self._read(database, message_id), message_id, fingerprint, allow_retry_rebind=True,
                )
            if prior is not None:
                return prior
            if not self.status()['ready']:
                return _send_result('unavailable', message_id)
            claim, prior = self._claim(message_id, fingerprint, recipient)
        except sqlite3.Error:
            return _send_result('rejected', message_id, retryable=True)
        if prior is not None:
            return prior
        try:
            return self._send_claim(raw, message_id, fingerprint, claim)
        except sqlite3.Error:
            # The Gmail POST might have happened before the ledger write failed.
            return _send_result('uncertain', message_id)

    def receipt(self, raw: str, sender: str, recipient: str, message_id: str) -> _DeliveryResponse:
        if not _valid_message_id(message_id):
            return _send_result('rejected')
        try:
            _, fingerprint = self._validate_request(raw, sender, recipient, message_id)
        except Exception:
            return _send_result('rejected', message_id)
        try:
            with self._connect() as database:
                result = self._existing_result(self._read(database, message_id), message_id, fingerprint)
        except sqlite3.Error:
            return _send_result('uncertain', message_id)
        return result or _send_result('not_found', message_id)

    def _validate_request(self, raw, sender, recipient, message_id):
        sender = validate_email(sender)
        recipient = validate_email(recipient)
        if sender != self.sender:
            raise ValueError('Địa chỉ gửi không khớp cấu hình.')
        return recipient, _fingerprint(raw, sender, recipient, message_id)

    def _claim(self, message_id, fingerprint, recipient):
        with self._connect() as database, database:
            database.execute('BEGIN IMMEDIATE')
            prior = self._existing_result(
                self._read(database, message_id), message_id, fingerprint, allow_retry_rebind=True,
            )
            if prior is not None:
                return None, prior
            claim = uuid4().hex
            database.execute('''
                INSERT INTO gmail_sends (message_id, fingerprint, sender, recipient, state, claim)
                VALUES (?, ?, ?, ?, 'intent', ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    fingerprint = excluded.fingerprint, recipient = excluded.recipient,
                    state = 'intent', claim = excluded.claim
                WHERE gmail_sends.state = 'retry_allowed' AND gmail_sends.sender = excluded.sender
            ''', (message_id, fingerprint, self.sender, recipient, claim))
            return claim, None

    def _send_claim(self, raw, message_id, fingerprint, claim):
        with self._connect() as database, database:
            # Hold the writer reservation during POST so reconciliation cannot
            # release an active attempt. The committed intent survives a crash.
            database.execute('BEGIN IMMEDIATE')
            row = self._read(database, message_id)
            if row is None or row['state'] != 'intent' or row['claim'] != claim:
                return self._existing_result(row, message_id, fingerprint) or _send_result('uncertain', message_id)
            state, result, gmail_id, thread_id = self._send_to_provider(raw, row)
            database.execute('''
                UPDATE gmail_sends SET state = ?, claim = '', gmail_message_id = ?, thread_id = ?
                WHERE message_id = ?
            ''', (state, gmail_id, thread_id, message_id))
            return result

    def _send_to_provider(self, raw, row):
        message_id = row['message_id']
        try:
            response = self.provider.send(raw)
            gmail_id = response.get('id')
            if _valid_provider_id(gmail_id):
                thread_id = response.get('threadId')
                thread_id = thread_id if _valid_provider_id(thread_id) else ''
                return 'accepted', self._receipt(row, gmail_id, thread_id), gmail_id, thread_id
        except MailUnavailable:
            return 'retry_allowed', _send_result('unavailable', message_id), '', ''
        except MailDeliveryError as error:
            return 'retry_allowed', _send_result('rejected', message_id, retryable=error.retryable is True), '', ''
        except Exception:
            pass
        return 'uncertain', _send_result('uncertain', message_id), '', ''

    @staticmethod
    def _read(database, message_id):
        return database.execute('SELECT * FROM gmail_sends WHERE message_id = ?', (message_id,)).fetchone()

    def _existing_result(self, row, message_id, fingerprint, *, allow_retry_rebind=False):
        if row is None:
            return None
        if row['sender'] != self.sender:
            return _send_result('rejected', message_id)
        if allow_retry_rebind and row['state'] == 'retry_allowed':
            return None
        if row['fingerprint'] != fingerprint:
            return _send_result('rejected', message_id)
        if row['state'] == 'accepted':
            return self._receipt(row, row['gmail_message_id'], row['thread_id'])
        if row['state'] != 'retry_allowed':
            return _send_result('uncertain', message_id)
        return None

    @staticmethod
    def _receipt(row, gmail_id, thread_id=''):
        result = {
            'status': 'accepted',
            'sender': row['sender'],
            'recipient': row['recipient'],
            'message_id': row['message_id'],
            'gmail_message_id': gmail_id,
        }
        if thread_id:
            result['thread_id'] = thread_id
        return result

    def resolve(self, message_id, note, *, confirmed_not_sent=False, gmail_message_id='') -> dict:
        if (not _valid_message_id(message_id) or not isinstance(note, str)
                or not note.strip() or len(note) > 1000):
            raise ValueError('Cần Message-ID hợp lệ và ghi chú đối soát.')
        if (confirmed_not_sent is True and gmail_message_id != ''
                or confirmed_not_sent is not True and not _valid_provider_id(gmail_message_id)):
            raise ValueError('Chọn xác nhận chưa gửi hoặc cung cấp một mã Gmail đã đối soát.')
        decision = 'retry_allowed' if confirmed_not_sent is True else 'accepted'
        try:
            with self._connect() as database, database:
                database.execute('BEGIN IMMEDIATE')
                row = self._read(database, message_id)
                if row is None or row['sender'] != self.sender or row['state'] not in ('intent', 'uncertain'):
                    raise ValueError('Chỉ đối soát thư chưa rõ kết quả của tài khoản gửi đã cấu hình.')
                database.execute('''
                    UPDATE gmail_sends SET state = ?, claim = '', gmail_message_id = ?, thread_id = ''
                    WHERE message_id = ?
                ''', (decision, gmail_message_id, message_id))
                database.execute('''
                    INSERT INTO gmail_send_resolutions (message_id, note, decision, gmail_message_id, recorded_at)
                    VALUES (?, ?, ?, ?, ?)
                ''', (message_id, note.strip(), decision, gmail_message_id, datetime.now(timezone.utc).isoformat()))
        except sqlite3.Error:
            raise ValueError('Không thể khóa ledger Gmail để đối soát.') from None
        if decision == 'accepted':
            return self._receipt(row, gmail_message_id)
        return {'status': decision, 'message_id': message_id}


def create_server(service: GmailSendService) -> MCPServer:
    server = MCPServer('digital-worker-gmail', version='1', log_level='ERROR')

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True), structured_output=True)
    def gmail_status() -> _StatusResponse:
        return service.status()

    @server.tool(structured_output=True)
    def gmail_send_message(raw: str, sender: str, recipient: str, message_id: str) -> _DeliveryResponse:
        return service.send(raw, sender, recipient, message_id)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True), structured_output=True)
    def gmail_get_receipt(raw: str, sender: str, recipient: str, message_id: str) -> _DeliveryResponse:
        return service.receipt(raw, sender, recipient, message_id)

    return server


def main():
    from app.paths import workspace_path
    try:
        token_file = os.environ['DW_GMAIL_MCP_TOKEN_FILE'].strip()
        if not token_file:
            raise ValueError('Thiếu file token Gmail MCP.')
        data_directory = Path(os.environ.get('DW_DATA_DIR') or 'data')
        ledger_directory = os.environ.get('DW_GMAIL_MCP_LEDGER_DIR') or data_directory / 'gmail-mcp-ledger'
        service = GmailSendService(
            os.environ['DW_MAIL_FROM'], workspace_path(token_file), workspace_path(ledger_directory),
            int(os.environ.get('DW_MAIL_TIMEOUT_SECONDS', '20')),
        )
    except (KeyError, ValueError, OSError, MailUnavailable, sqlite3.Error):
        raise SystemExit('Cấu hình Gmail MCP không hợp lệ.') from None
    create_server(service).run(transport='stdio')


if __name__ == '__main__':
    main()
