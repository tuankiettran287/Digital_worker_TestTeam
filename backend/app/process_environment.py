"""Service-only email/operator credentials do not belong in DW subprocesses."""
import os


def child_environment():
    return {key:value for key,value in os.environ.items()
            if not key.upper().startswith(('DW_GMAIL_','DW_MAIL_','DW_OPERATOR_'))}
