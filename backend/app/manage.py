"""Local account administration. Tokens are shown once to the operator."""

import argparse
import getpass
import os
import secrets
import sqlite3
import warnings
from pathlib import Path

from app.store import DomainError, Store
from app.paths import configured_data_directory


def main():
    parser = argparse.ArgumentParser(description='Digital Worker local account management')
    parser.add_argument('command', choices=['add-user', 'reset-token', 'set-password', 'reset-password'])
    parser.add_argument('--id', required=True)
    parser.add_argument('--name')
    parser.add_argument('--login-name', help='Case-insensitive username, independent of the stable account ID')
    parser.add_argument('--roles', default='assigner,validator')
    parser.add_argument('--projects', default='*', help='Comma-separated project IDs, or * for every project')
    args = parser.parse_args()
    directory = configured_data_directory()
    store = Store(directory / 'digital-worker.sqlite3')
    try:
        if args.command in ('set-password', 'reset-password'):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('error', getpass.GetPassWarning)
                    password = getpass.getpass('New password (12–128 characters): ')
                    confirmation = getpass.getpass('Confirm new password: ')
            except (EOFError, KeyboardInterrupt):
                parser.error('Password entry cancelled')
            except getpass.GetPassWarning:
                parser.error('A secure interactive terminal is required for password entry')
            if password != confirmation:
                parser.error('Passwords do not match')
            store.set_password(args.id, password, username=args.login_name)
            print('Password updated; previous browser sessions have been signed out.')
            return
        token = secrets.token_urlsafe(32)
        if args.command == 'add-user':
            if not args.name:
                parser.error('--name is required for add-user')
            store.add_user(args.id, args.name, args.roles.split(','), args.projects.split(','), token, username=args.login_name)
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
