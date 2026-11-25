"""Send one outbox MIME message through the bundled Gmail MCP stdio server."""

import asyncio
import base64
import os
from pathlib import Path
import re
import sys

from app.mail_transport import MailDeliveryError, MailUnavailable, MailUncertain


_TOOLS = {'gmail_status', 'gmail_send_message', 'gmail_get_receipt'}
_PROTOCOL = 'dw-gmail-send-v1'
_ROOT = Path(__file__).resolve().parents[1]


def _server_parameters(config):
    from mcp import StdioServerParameters

    # The stdio SDK also includes its documented allowlist of OS process settings.
    # Only provider configuration paths and verified mailbox are added by the host.
    environment = {key: os.environ[key] for key in ('SYSTEMROOT', 'PATH', 'TEMP', 'TMP', 'TMPDIR')
                   if key in os.environ}
    environment.update(DW_MAIL_FROM=config.sender, DW_MAIL_TIMEOUT_SECONDS=str(config.timeout),
                       DW_GMAIL_MCP_TOKEN_FILE=str(config.mcp_token_file.resolve()),
                       DW_GMAIL_MCP_LEDGER_DIR=str(config.mcp_ledger_directory.resolve()),
                       PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
    return StdioServerParameters(command=sys.executable, args=['-m', 'app.gmail_mcp_server'],
                                 cwd=_ROOT, env=environment)


def _client(parameters, timeout, error_log):
    from mcp import Client
    from mcp.client.stdio import stdio_client

    return Client(stdio_client(parameters, errlog=error_log), read_timeout_seconds=timeout,
                  input_required_max_rounds=0, cache=None)


def _payload(reply):
    if getattr(reply, 'is_error', None) is False:
        data = getattr(reply, 'structured_content', None)
        if isinstance(data, dict):
            return data
    return {}


def valid_gmail_id(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value) is not None


def _receipt(reply, sender, recipient, message_id):
    data = _payload(reply)
    status = data.get('status')
    if status == 'accepted' and (data.get('sender'), data.get('recipient'), data.get('message_id')) == (sender, recipient, message_id):
        if valid_gmail_id(data.get('gmail_message_id')):
            return {'status': 'accepted', 'message_id': message_id, 'gmail_message_id': data['gmail_message_id']}
    matches = data.get('message_id') == message_id and all(
        key not in data or data[key] == expected for key, expected in
        (('sender', sender), ('recipient', recipient)))
    if matches and isinstance(data.get('retryable'), bool):
        if status == 'unavailable':
            raise MailUnavailable('Gmail MCP chưa có quyền gửi từ tài khoản đã cấu hình.')
        if status == 'rejected':
            raise MailDeliveryError('Gmail MCP từ chối gửi thư.', retryable=data['retryable'])
    raise MailUncertain('Thiếu xác nhận của Gmail cho thư đã yêu cầu gửi; cần đối soát.')


async def _exchange(config, raw, sender, recipient, message_id, operation, before_data=None):
    callback_error = None
    requested = False
    reply = None
    arguments = {'raw': base64.urlsafe_b64encode(raw).decode('ascii'), 'sender': sender,
                 'recipient': recipient, 'message_id': message_id}
    try:
        async with asyncio.timeout(config.timeout) as deadline:
            with open(os.devnull, 'w', encoding='utf-8') as error_log:
                async with _client(_server_parameters(config), config.timeout, error_log) as client:
                    listing = await client.list_tools()
                    if (listing.next_cursor is not None or len(listing.tools) != len(_TOOLS)
                            or {tool.name for tool in listing.tools} != _TOOLS):
                        raise MailUnavailable('Bộ công cụ Gmail MCP không khớp.')
                    if operation == 'gmail_send_message':
                        status = _payload(await client.call_tool('gmail_status', {}))
                        if (status.get('ready') is not True or status.get('protocol') != _PROTOCOL
                                or status.get('sender') != sender):
                            raise MailUnavailable('Chưa xác minh tài khoản gửi Gmail MCP.')
                    if before_data is not None:
                        # Repository membership has its own bounded GitHub read.
                        # Preserve the remaining MCP I/O budget while the host
                        # performs that synchronous authoritative preflight.
                        loop = asyncio.get_running_loop()
                        remaining = deadline.when() - loop.time()
                        if remaining <= 0:
                            raise TimeoutError
                        deadline.reschedule(None)
                        try:
                            before_data()
                        except Exception as error:
                            callback_error = error
                            raise
                        finally:
                            deadline.reschedule(loop.time() + remaining)
                    requested = True
                    reply = await client.call_tool(operation, arguments)
    except (Exception, asyncio.CancelledError):
        # Task-group shutdown can wrap the application's revocation or a wire error.
        # If a structured reply already arrived, cleanup cannot undo that receipt.
        if callback_error is not None:
            raise callback_error from None
        if reply is None:
            if requested and operation == 'gmail_send_message':
                raise MailUncertain('Mất xác nhận Gmail MCP sau yêu cầu gửi; cần đối soát.') from None
            raise MailUnavailable('Không thể xác minh Gmail MCP hoặc tài khoản gửi.') from None
    return _receipt(reply, sender, recipient, message_id)


def send(config, raw, sender, recipient, message_id, before_data):
    return asyncio.run(_exchange(config, raw, sender, recipient, message_id, 'gmail_send_message', before_data))


def get_receipt(config, raw, sender, recipient, message_id):
    return asyncio.run(_exchange(config, raw, sender, recipient, message_id, 'gmail_get_receipt'))
