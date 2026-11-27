"""Bounded, salted password hashing using the standard-library adaptive KDF."""

import hashlib
import hmac
import re
import secrets


ITERATIONS = 600_000
MIN_LENGTH = 12
MAX_LENGTH = 128
_DUMMY_SALT = secrets.token_bytes(16)
_DUMMY_DIGEST = secrets.token_bytes(32)
_USERNAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._@+\-]{0,63}\Z')


def validate_password(value):
    if not isinstance(value, str) or not MIN_LENGTH <= len(value) <= MAX_LENGTH:
        raise ValueError('Mật khẩu phải có từ 12 đến 128 ký tự.')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('Mật khẩu không hợp lệ.') from None
    return value


def username_key(value):
    if not isinstance(value, str) or not _USERNAME.fullmatch(value):
        raise ValueError('Tên đăng nhập phải có 1–64 ký tự chữ, số, dấu chấm, @, +, - hoặc _.')
    return value.casefold()


def hash_password(value):
    value = validate_password(value)
    salt = secrets.token_bytes(16)
    result = hashlib.pbkdf2_hmac('sha256', value.encode('utf-8'), salt, ITERATIONS)
    return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${result.hex()}'


def verify_password(value, encoded):
    """Run the same KDF for absent or malformed hashes; never truncate passwords."""
    valid = True
    try:
        validate_password(value)
        method, rounds, salt, expected = encoded.split('$')
        rounds = int(rounds)
        salt, expected = bytes.fromhex(salt), bytes.fromhex(expected)
        if method != 'pbkdf2_sha256' or not ITERATIONS <= rounds <= 2_000_000 or len(salt) < 16 or len(expected) != 32:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        valid = False
        rounds, salt, expected = ITERATIONS, _DUMMY_SALT, _DUMMY_DIGEST
    # Bad direct callers still get a bounded dummy KDF, never an encoding error.
    try:
        raw = value.encode('utf-8') if isinstance(value, str) and len(value) <= MAX_LENGTH else b''
    except UnicodeEncodeError:
        raw = b''
    result = hashlib.pbkdf2_hmac('sha256', raw, salt, rounds)
    return hmac.compare_digest(result, expected) and valid
