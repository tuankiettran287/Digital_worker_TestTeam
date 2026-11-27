"""Outbound provider boundary. Gmail pilot and explicit local MIME spool."""

from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import format_datetime
import hashlib
import os
from pathlib import Path
import re
import smtplib
import ssl
from tempfile import NamedTemporaryFile
from app.paths import workspace_path


_GMAIL_HOST = 'smtp.gmail.com'
_MESSAGE_ID = re.compile(r'<[A-Za-z0-9._-]+@[A-Za-z0-9.-]+>')
_DATA_UNCERTAIN = 'Chưa rõ Gmail đã nhận DATA hay chưa; cần đối soát trước khi gửi lại.'


class MailUnavailable(RuntimeError):
    pass


class MailUncertain(RuntimeError):
    pass


class MailDeliveryError(RuntimeError):
    def __init__(self,message,*,retryable=False):
        super().__init__(message)
        self.retryable=retryable


def validate_email(value):
    if not isinstance(value, str):
        raise ValueError('Địa chỉ email không hợp lệ.')
    value = value.strip(' \t')
    if (len(value)>254 or not value.isascii() or
            not re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}",value) or
            '..' in value or value.startswith('.') or '.@' in value):
        raise ValueError('Địa chỉ email cần là một mailbox hợp lệ, không kèm tên hiển thị.')
    local,domain=value.rsplit('@',1)
    if len(local)>64 or any(
        not part or len(part)>63 or part.startswith('-') or part.endswith('-') for part in domain.split('.')
    ):
        raise ValueError('Địa chỉ email không hợp lệ.')
    return local+'@'+domain.lower()


@dataclass(frozen=True)
class MailConfig:
    mode:str='disabled'
    sender:str=''
    username:str=''
    password:str=field(default='',repr=False)
    security:str='starttls'
    timeout:int=20
    spool_directory:Path=Path('.dw-mail-spool')
    host:str=_GMAIL_HOST
    mcp_token_file:Path | None=field(default=None,repr=False)
    mcp_ledger_directory:Path=Path('data/gmail-mcp-ledger')

    def mcp_configuration_error(self):
        if self.mode != 'gmail_mcp':
            return ''
        try:
            if self.sender and self.mcp_token_file and self.mcp_token_file.is_file():
                return ''
        except OSError:
            pass
        return 'Cần cấu hình tài khoản gửi và tệp OAuth cho Gmail MCP.'

    @property
    def port(self):
        return 465 if self.security=='ssl' else 587

    @classmethod
    def from_env(cls,env=None):
        env=os.environ if env is None else env
        mode=env.get('DW_MAIL_MODE','disabled').strip().lower()
        if mode not in ('disabled','spool','gmail','gmail_mcp'):
            raise ValueError('DW_MAIL_MODE cần là disabled, spool, gmail hoặc gmail_mcp.')
        if mode=='disabled':
            return cls()
        try:
            timeout=int(env.get('DW_MAIL_TIMEOUT_SECONDS','20'))
        except ValueError:
            raise ValueError('Timeout mail không hợp lệ.') from None
        if not 1<=timeout<=30:
            raise ValueError('Timeout mail cần từ1 đến30 giây.')
        if mode=='gmail_mcp':
            sender=env.get('DW_MAIL_FROM','')
            token_path=env.get('DW_GMAIL_MCP_TOKEN_FILE','').strip()
            ledger=env.get('DW_GMAIL_MCP_LEDGER_DIR') or Path(env.get('DW_DATA_DIR') or 'data') / 'gmail-mcp-ledger'
            return cls(mode=mode, sender=validate_email(sender) if sender else '', timeout=timeout,
                       mcp_token_file=workspace_path(token_path) if token_path else None,
                       mcp_ledger_directory=workspace_path(ledger))
        sender=validate_email(env.get('DW_MAIL_FROM',''))
        username = ''
        password = ''
        security=env.get('DW_MAIL_SECURITY','starttls').strip().lower()
        if security not in ('starttls','ssl'):
            raise ValueError('Mail chỉ hỗ trợ STARTTLS hoặc TLS.')
        if mode=='gmail':
            username=validate_email(env.get('DW_GMAIL_USER',''))
            password=env.get('DW_GMAIL_APP_PASSWORD','').replace(' ','')
            if username.casefold()!=sender.casefold() or not password or any(not 33<=ord(c)<=126 for c in password):
                raise ValueError('Cần Gmail gửi và App Password hợp lệ; sender phải cùng tài khoản.')
        return cls(mode,sender,username,password,security,timeout,workspace_path(env.get('DW_MAIL_SPOOL_DIR','data/mail-spool')))


def _validate_message_id(message_id):
    if not isinstance(message_id, str) or len(message_id)>254 or not _MESSAGE_ID.fullmatch(message_id):
        raise ValueError('Message-ID không hợp lệ.')


def build_message(sender,recipient,subject,body,message_id,*,date: datetime | None = None):
    sender = validate_email(sender)
    recipient = validate_email(recipient)
    if not isinstance(subject,str) or not subject.strip() or len(subject)>200 or any(ord(c)<32 or ord(c)==127 for c in subject):
        raise ValueError('Tiêu đề email không hợp lệ.')
    if not isinstance(body,str) or len(body.encode('utf-8'))>131072:
        raise ValueError('Nội dung email quá lớn hoặc không hợp lệ.')
    _validate_message_id(message_id)
    message=EmailMessage(policy=SMTP_POLICY)
    message['From']=sender
    message['To']=recipient
    message['Subject']=subject
    message['Message-ID']=message_id
    if date is not None:
        message['Date'] = format_datetime(date)
    message.set_content(body, cte='quoted-printable')
    return message


class MailTransport:
    def __init__(self,config):
        self.config=config

    def _wire_message(self,message,recipient):
        cfg = self.config
        recipient = validate_email(recipient)
        sender = validate_email(cfg.sender)
        if (message.get_all('From') != [sender] or message.get_all('To') != [recipient]
                or any(key.lower() in ('cc', 'bcc') or key.lower().startswith('resent-') for key in message.keys())):
            raise ValueError('Envelope và header mail không khớp.')
        ids = message.get_all('Message-ID', [])
        if len(ids) != 1:
            raise ValueError('Cần đúng một Message-ID.')
        message_id = str(ids[0])
        _validate_message_id(message_id)
        raw = message.as_bytes(policy=SMTP_POLICY.clone(cte_type='7bit'))
        return sender, recipient, message_id, raw

    def send(self,message,recipient,*,before_data=None):
        cfg = self.config
        if cfg.mode not in ('gmail', 'spool', 'gmail_mcp'):
            raise MailUnavailable('Chưa bật gửi email.')
        if cfg.mode == 'gmail_mcp' and cfg.mcp_configuration_error():
            raise MailUnavailable('Cần cấu hình tài khoản gửi và tệp OAuth cho Gmail MCP.')
        sender, recipient, message_id, raw = self._wire_message(message, recipient)
        if cfg.mode == 'spool':
            path = self._spool(message_id, raw, before_data)
            return {'status': 'spooled', 'message_id': message_id, 'path': str(path)}
        if cfg.mode == 'gmail_mcp':
            from app.gmail_mcp_transport import send
            return send(cfg, raw, sender, recipient, message_id, before_data)
        self._send_gmail(sender, recipient, raw, before_data)
        return {'status': 'accepted', 'message_id': message_id}

    def receipt(self, message, recipient):
        if self.config.mode != 'gmail_mcp' or not self.config.mcp_token_file:
            raise MailUnavailable('Chỉ Gmail MCP hỗ trợ đối soát bằng sổ gửi.')
        from app.gmail_mcp_transport import get_receipt
        sender, recipient, message_id, raw = self._wire_message(message, recipient)
        return get_receipt(self.config, raw, sender, recipient, message_id)

    def _spool(self, message_id, raw, before_data):
        directory = self.config.spool_directory
        path = directory / (hashlib.sha256(message_id.encode()).hexdigest() + '.eml')
        temporary = None
        try:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                if path.exists():
                    self._verify_spool(path, raw)
                else:
                    with NamedTemporaryFile(dir=directory, prefix='.mail-', delete=False) as output:
                        temporary = Path(output.name)
                        output.write(raw)
                        output.flush()
                        os.fsync(output.fileno())
            except OSError:
                raise MailDeliveryError('Không ghi được file spool.', retryable=True) from None

            if before_data is not None:
                before_data()
            if temporary is not None:
                try:
                    try:
                        # Publish completed bytes without replacing another attempt's file.
                        os.link(temporary, path)
                    except FileExistsError:
                        self._verify_spool(path, raw)
                except OSError:
                    raise MailDeliveryError('Không xuất được file spool.', retryable=True) from None
            return path
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink()

    @staticmethod
    def _verify_spool(path, raw):
        if path.read_bytes() != raw:
            raise MailDeliveryError('Spool cùng Message-ID có nội dung khác.')

    def _send_gmail(self, sender, recipient, raw, before_data):
        cfg = self.config
        if cfg.host != _GMAIL_HOST or cfg.security not in ('starttls', 'ssl'):
            raise MailUnavailable('Cấu hình Gmail SMTP không hợp lệ.')
        client = None
        try:
            try:
                context = ssl.create_default_context()
                if cfg.security == 'ssl':
                    client = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=cfg.timeout, context=context)
                else:
                    client = smtplib.SMTP(cfg.host, cfg.port, timeout=cfg.timeout)
                    client.ehlo()
                    client.starttls(context=context)
                client.ehlo()
                client.login(cfg.username, cfg.password)
                self._check_envelope(client.mail(sender), (250,))
                self._check_envelope(client.rcpt(recipient), (250, 251, 252))
            except smtplib.SMTPAuthenticationError:
                raise MailDeliveryError('Gmail từ chối xác thực; kiểm tra cấu hình App Password.') from None
            except (ssl.SSLError, smtplib.SMTPNotSupportedError):
                raise MailDeliveryError('Không thể thiết lập TLS hoặc xác thực Gmail.') from None
            except smtplib.SMTPResponseException as error:
                raise MailDeliveryError('SMTP từ chối kết nối hoặc thiết lập phiên.', retryable=400<=error.smtp_code<500) from None
            except OSError:
                raise MailDeliveryError('Chưa gửi DATA; không kết nối được Gmail.', retryable=True) from None

            if before_data is not None:
                before_data()
            self._send_data(client, raw)
        finally:
            if client is not None:
                with suppress(OSError):
                    client.close()

    @staticmethod
    def _check_envelope(reply, accepted_codes):
        code, _ = reply
        if code not in accepted_codes:
            raise MailDeliveryError('SMTP từ chối envelope.', retryable=400<=code<500)

    @staticmethod
    def _send_data(client, raw):
        try:
            code, _ = client.data(raw)
        except smtplib.SMTPDataError as error:
            if 400 <= error.smtp_code < 600:
                raise MailDeliveryError('SMTP từ chối DATA.', retryable=error.smtp_code<500) from None
            raise MailUncertain(_DATA_UNCERTAIN) from None
        except Exception:
            raise MailUncertain(_DATA_UNCERTAIN) from None
        if code == 250:
            return
        if 400 <= code < 600:
            raise MailDeliveryError('SMTP từ chối DATA.', retryable=code<500)
        raise MailUncertain(_DATA_UNCERTAIN)
