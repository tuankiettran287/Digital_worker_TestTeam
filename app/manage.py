"""Local account administration. Tokens are shown once to the operator."""

import argparse
import os
import secrets
import sqlite3
from pathlib import Path

from app.store import DomainError, Store


def main():
    parser = argparse.ArgumentParser(description='Digital Worker local account management')
    parser.add_argument('command', choices=['add-user', 'reset-token'])
    parser.add_argument('--id', required=True)
    parser.add_argument('--name')
    parser.add_argument('--roles', default='assigner,validator')
    parser.add_argument('--projects', default='*', help='Comma-separated project IDs, or * for every project')
    args = parser.parse_args()
    directory = Path(os.getenv('DW_DATA_DIR', Path(__file__).resolve().parent.parent / 'data'))
    store = Store(directory / 'digital-worker.sqlite3')
    token = secrets.token_urlsafe(32)
    try:
        if args.command == 'add-user':
            if not args.name:
                parser.error('--name is required for add-user')
            store.add_user(args.id, args.name, args.roles.split(','), args.projects.split(','), token)
        else:
            from app.store import digest
            with store.transaction() as db:
                if not db.execute('SELECT id FROM users WHERE id=?', (args.id,)).fetchone():
                    parser.error('User does not exist')
                db.execute('UPDATE users SET token_hash=? WHERE id=?', (digest(token), args.id))
                db.execute('DELETE FROM sessions WHERE user_id=?', (args.id,))
        print('Login token for ' + args.id + '. Save it privately.\n' + token)
    except (DomainError, sqlite3.IntegrityError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
