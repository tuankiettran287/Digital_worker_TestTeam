"""Publish worker reports to existing GitHub issues with confirmed effects."""

import json
from pathlib import Path
import re
import shutil
import subprocess

from .connectors import GitHubClient, _normalize_issue, redact
from .issue_content import OPERATION_ID, REPORT_MARKER, content_fingerprint, owned_report, source_body
from .roles import WORKERS


_MAX_BODY = 65_536
_MAX_RESPONSE = 1024 * 1024
_COMMENT_PAGE_SIZE = 100
_MAX_COMMENT_PAGES = 50
_WORK_MARKER = "<!-- digital-worker:work:"
_GITHUB_LOGIN = re.compile(r"(?=.{1,39}\Z)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


class SourceChanged(RuntimeError):
    """The current issue is different from the issue supplied to the Bug Writer."""


class GitHubWriter:
    def publish_work(self, repo, number, report, expected_source, target_kind, target, operation_id,
                     worker_id, before_write=None):
        """Append one operation-owned comment and confirm its configured handoff.

        Bug Writer publications continue to use ``publish_bug``. A comment is
        immutable for an operation: edited or ambiguous matches require review.
        """
        GitHubClient.validate_repo(repo)
        if type(number) is not int or number < 1:
            raise ValueError("Issue number must be a positive integer.")
        if expected_source.get("number", number) != number:
            raise SourceChanged("The source snapshot is for a different GitHub issue.")
        if not isinstance(operation_id, str) or not re.fullmatch(OPERATION_ID, operation_id):
            raise ValueError("Invalid Digital Worker operation ID.")
        if not isinstance(worker_id, str) or worker_id not in WORKERS or worker_id == "DW-T02":
            raise ValueError("Invalid comment publication worker; Bug Writer uses publish_bug.")
        block = self._work_comment(report, target_kind, target, operation_id, worker_id)
        expected_fingerprint = content_fingerprint(expected_source)
        executable = shutil.which("gh")
        if not executable or Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
            raise RuntimeError("Native GitHub CLI executable is unavailable.")
        endpoint = f"repos/{repo}/issues/{number}"

        def read_current():
            current = self._api(executable, "GET", endpoint)
            if current.get("number") != number or current.get("state") != "open" or "pull_request" in current:
                raise SourceChanged("The source is no longer an open issue.")
            issue = _normalize_issue(current)
            if content_fingerprint(issue) != expected_fingerprint:
                raise SourceChanged("The GitHub issue changed after the Digital Worker read it.")
            return issue

        def read_state():
            read_current()
            comment = self._operation_comment(executable, endpoint, operation_id, block)
            # Listing can take multiple requests; never write against an issue
            # that changed while its comments were being enumerated.
            return read_current(), comment

        issue, comment = read_state()
        if comment is None:
            self._attempt_write(executable, "POST", f"{endpoint}/comments", {"body": block}, before_write)
            issue, comment = read_state()
            if comment is None:
                raise RuntimeError("GitHub did not confirm the Digital Worker comment.")

        assignee = target
        if target_kind == "github":
            assigned = self._assignee(issue, target)
            if assigned is None:
                self._attempt_write(executable, "POST", f"{endpoint}/assignees", {"assignees": [target]}, before_write)
                issue, comment = read_state()
                if comment is None:
                    raise SourceChanged("The GitHub comment disappeared during assignment.")
                assigned = self._assignee(issue, target)
                if assigned is None:
                    raise RuntimeError("GitHub did not confirm the requested assignment.")
            assignee = assigned
        return {
            "url": issue["url"], "body_applied": True, "assignee": assignee,
            "operation_id": operation_id, "comment_url": comment["html_url"],
        }

    @staticmethod
    def _work_comment(report, target_kind, target, operation_id, worker_id):
        if not isinstance(target, str):
            raise ValueError("Invalid Digital Worker handoff target.")
        if target_kind == "dw" and target in WORKERS and target != worker_id:
            label = "Digital Worker handoff"
        elif target_kind == "github" and _GITHUB_LOGIN.fullmatch(target):
            label = "GitHub assignee"
        elif (target_kind == "person" and target.strip() and len(target) <= 128
              and all(character.isprintable() for character in target)):
            label = "Internal person handoff"
        else:
            raise ValueError("Invalid Digital Worker handoff target.")
        if isinstance(report, dict):
            report = report.get("markdown")
        if not isinstance(report, str) or not report.strip():
            raise ValueError("Digital Worker report must contain Markdown.")
        markdown = redact(report.strip())
        recipient = redact(target).replace("`", "&#96;")
        for marker in (_WORK_MARKER, REPORT_MARKER):
            markdown = markdown.replace(marker, "&lt;" + marker[1:])
            recipient = recipient.replace(marker, "&lt;" + marker[1:])
        block = (
            f"{_WORK_MARKER}v1:{operation_id} -->\n"
            f"## {worker_id} work report\n\n{markdown}\n\n"
            f"{label}: `{recipient}`\n"
            f"{_WORK_MARKER}end:{operation_id} -->"
        )
        if len(block) > _MAX_BODY:
            raise ValueError("The GitHub comment body would exceed the supported size.")
        return block

    def _operation_comment(self, executable, endpoint, operation_id, expected_body):
        marker = re.compile(
            rf"{re.escape(_WORK_MARKER)}(?:v1|end):{re.escape(operation_id)}(?=[\s>]|$)"
        )
        matches = []
        seen_ids = set()
        for page in range(1, _MAX_COMMENT_PAGES + 2):
            comments = self._api(
                executable, "GET", f"{endpoint}/comments?per_page={_COMMENT_PAGE_SIZE}&page={page}",
                response_type=list,
            )
            if len(comments) > _COMMENT_PAGE_SIZE:
                raise RuntimeError("GitHub returned an invalid comment page.")
            if page > _MAX_COMMENT_PAGES and comments:
                raise RuntimeError("GitHub comment listing exceeded the supported page limit.")
            for comment in comments:
                if (not isinstance(comment, dict) or type(comment.get("id")) is not int or comment["id"] < 1
                        or not isinstance(comment.get("body"), str) or len(comment["body"]) > _MAX_BODY
                        or not isinstance(comment.get("html_url"), str) or not comment["html_url"]
                        or len(comment["html_url"]) > 2_048 or comment["id"] in seen_ids):
                    raise RuntimeError("GitHub returned invalid or repeated comments.")
                seen_ids.add(comment["id"])
                if marker.search(comment["body"]):
                    matches.append(comment)
            if len(comments) < _COMMENT_PAGE_SIZE:
                break
        if len(matches) > 1 or (matches and matches[0]["body"] != expected_body):
            raise SourceChanged("The GitHub comment for this operation changed or is ambiguous.")
        return matches[0] if matches else None

    def publish_bug(self, repo, number, report, expected_source, target_kind, target, operation_id, before_write=None):
        """Publish and confirm the report and its configured handoff."""
        GitHubClient.validate_repo(repo)
        if type(number) is not int or number < 1:
            raise ValueError("Issue number must be a positive integer.")
        if expected_source.get("number", number) != number:
            raise SourceChanged("The source snapshot is for a different GitHub issue.")
        if not isinstance(operation_id, str) or not re.fullmatch(OPERATION_ID, operation_id):
            raise ValueError("Invalid Bug Writer operation ID.")
        block = self._report_block(report, target_kind, target, operation_id)
        expected_fingerprint = content_fingerprint(expected_source)
        executable = shutil.which("gh")
        if not executable or Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
            raise RuntimeError("Native GitHub CLI executable is unavailable.")
        endpoint = f"repos/{repo}/issues/{number}"

        def read_current():
            current = self._api(executable, "GET", endpoint)
            if current.get("number") != number or current.get("state") != "open" or "pull_request" in current:
                raise SourceChanged("The source is no longer an open issue.")
            issue = _normalize_issue(current)
            if content_fingerprint(issue) != expected_fingerprint:
                raise SourceChanged("The GitHub issue changed after the Bug Writer read it.")
            return current.get("body") or "", issue

        body, issue = read_current()
        original = source_body(body)
        existing = owned_report(body, operation_id)
        if existing is not None and existing != block:
            raise SourceChanged("The GitHub report for this operation changed.")
        if existing is None:
            merged = original + block
            if len(merged) > _MAX_BODY:
                raise ValueError("The GitHub issue body would exceed the supported size.")
            self._attempt_write(executable, "PATCH", endpoint, {"body": merged}, before_write)
            body, issue = read_current()
            if source_body(body) != original:
                raise SourceChanged("The GitHub issue notes changed during publication.")
            if owned_report(body, operation_id) != block:
                raise RuntimeError("GitHub did not confirm the Bug Writer report.")

        assignee = target
        if target_kind == "github":
            assigned = self._assignee(issue, target)
            if assigned is None:
                self._attempt_write(executable, "POST", f"{endpoint}/assignees", {"assignees": [target]}, before_write)
                body, issue = read_current()
                if source_body(body) != original or owned_report(body, operation_id) != block:
                    raise SourceChanged("The GitHub issue changed during Bug Writer assignment.")
                assigned = self._assignee(issue, target)
                if assigned is None:
                    raise RuntimeError("GitHub did not confirm the requested assignment.")
            assignee = assigned
        return {"url": issue["url"], "body_applied": True, "assignee": assignee, "operation_id": operation_id}

    @staticmethod
    def _assignee(issue, target):
        return next((login for login in issue.get("assignees", []) if login.lower() == target.lower()), None)

    @staticmethod
    def _report_block(report, target_kind, target, operation_id):
        if not isinstance(target, str):
            raise ValueError("Invalid Bug Writer handoff target.")
        if target_kind == "dw" and target in WORKERS and target != "DW-T02":
            footer = f"Digital Worker handoff: `{target}`"
        elif target_kind == "github" and _GITHUB_LOGIN.fullmatch(target):
            footer = f"GitHub assignee: `{target}`"
        elif target_kind == 'person' and re.fullmatch(r'[A-Za-z0-9_.@-]{1,100}',target):
            footer = f"Internal handoff: `{target}`"
        else:
            raise ValueError("Invalid Bug Writer handoff target.")
        if isinstance(report, dict):
            report = report.get("markdown")
        if not isinstance(report, str) or not report.strip():
            raise ValueError("Bug Writer report must contain Markdown.")
        markdown = redact(report.strip()).replace(REPORT_MARKER, "&lt;" + REPORT_MARKER[1:])
        return (
            f"\n\n{REPORT_MARKER}v1:{operation_id} -->\n"
            f"## Standardized bug report\n\n{markdown}\n\n{footer}\n"
            f"{REPORT_MARKER}end:{operation_id} -->"
        )

    def _attempt_write(self, executable, method, endpoint, payload, before_write):
        if before_write is not None:
            before_write()
        # A transport error can occur after GitHub applies a mutation. The caller
        # reads the stored issue and checks the effect before deciding to retry.
        try:
            self._api(executable, method, endpoint, payload)
        except RuntimeError:
            pass

    @staticmethod
    def _api(executable, method, endpoint, payload=None, *, response_type=dict):
        argv = [executable, "api", "--method", method, endpoint]
        options = {"stdin": subprocess.DEVNULL}
        if payload is not None:
            argv.extend(["--input", "-"])
            options = {"input": json.dumps(payload).encode("utf-8")}
        try:
            from app.process_environment import child_environment
            process = subprocess.run(
                argv, shell=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,env=child_environment(),
                timeout=30, check=False, **options,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("GitHub CLI request failed.") from None
        if process.returncode or len(process.stdout) > _MAX_RESPONSE:
            raise RuntimeError("GitHub CLI request failed or returned too much data.")
        try:
            value = json.loads(process.stdout)
        except (ValueError, RecursionError):
            raise RuntimeError("GitHub returned an unreadable issue.") from None
        if not isinstance(value, response_type):
            resource = "comment page" if response_type is list else "issue"
            raise RuntimeError(f"GitHub returned an invalid {resource}.")
        return value
