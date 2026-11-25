"""Offline provider fixture; real production MCP tools and ledger over stdio."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.gmail_mcp_server import GmailSendService, create_server
from app.mail_transport import MailDeliveryError, MailUncertain


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', required=True)
    parser.add_argument('--outcome', choices=('accepted', 'uncertain', 'reject_once'), default='accepted')
    args = parser.parse_args()
    directory = Path(args.directory)

    class OfflineGmail:
        def status(self):
            return {'ready': True, 'sender': 'dw-synthetic@example.test'}

        def send(self, raw):
            with (directory / 'provider-calls.jsonl').open('a', encoding='utf-8') as output:
                output.write(json.dumps({'sha256': hashlib.sha256(raw.encode()).hexdigest(),
                                         'raw': raw}) + '\n')
            if args.outcome == 'uncertain':
                raise MailUncertain('Synthetic lost provider acknowledgement')
            if args.outcome == 'reject_once' and len((directory / 'provider-calls.jsonl').read_text().splitlines()) == 1:
                raise MailDeliveryError('Synthetic provider did not accept request', retryable=True)
            return {'id': hashlib.sha256(raw.encode()).hexdigest()[:16], 'threadId': 'synthetic-thread'}

    service = GmailSendService('dw-synthetic@example.test', directory / 'fake.token.json',
                               directory / 'ledger', 20, provider=OfflineGmail())
    create_server(service).run(transport='stdio')


if __name__ == '__main__':
    main()
