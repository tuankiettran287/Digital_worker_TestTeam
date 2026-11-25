"""Business input and GitHub Bug Writer report boundaries."""

import hashlib
import json
import re


OPERATION_ID = r"[A-Za-z0-9_.-]{1,128}"
REPORT_MARKER = "<!-- digital-worker:normalized-bug:"
_OWNED_REPORT = re.compile(
    rf"\n\n{re.escape(REPORT_MARKER)}v1:(?P<operation>{OPERATION_ID}) -->\n"
    rf"(?:(?!{re.escape(REPORT_MARKER)})[\s\S])*?"
    rf"\n{re.escape(REPORT_MARKER)}end:(?P=operation) -->"
    r"(?=\r?\n|\Z)"
)


def owned_report(body, operation_id):
    """Return the exact report block for a publication operation, if present."""
    for match in _OWNED_REPORT.finditer(body):
        if match["operation"] == operation_id:
            return match[0]
    return None


def source_body(body):
    """Remove complete Bug Writer blocks and keep original notes verbatim."""
    return _OWNED_REPORT.sub("", body or "")


def content_fingerprint(issue):
    """Hash title, source notes and case-insensitive labels of a normalized issue."""
    source = [
        issue["title"],
        source_body(issue["body"]),
        sorted({name.lower() for name in issue["labels"]}),
    ]
    if issue.get('issue_type'):
        source.append(issue['issue_type'].casefold())
    return hashlib.sha256(json.dumps(source, ensure_ascii=False).encode("utf-8")).hexdigest()
