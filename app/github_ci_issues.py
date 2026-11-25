"""Publish and reconcile a new issue for a frozen GitHub Actions finding."""

import json
import re
from time import monotonic

from .connectors import GitHubClient, _normalize_issue, redact
from .github_write import GitHubWriter, SourceChanged
from .issue_content import OPERATION_ID
from .repository import GitRepository, RepositoryError


_MARKER = "<!-- digital-worker:ci-issue:v1:"
_MAX_ID = 9_223_372_036_854_775_807
_MAX_TITLE = 250
_MAX_BODY = 65_536
_PAGE_SIZE = 100
_MAX_PAGES = 50
_PUBLICATION_TIMEOUT = 120


class CIIssueReconciliationError(RuntimeError):
    """GitHub did not establish the outcome of a CI issue publication."""


class _Deadline:
    def __init__(self):
        self.expires_at = monotonic() + _PUBLICATION_TIMEOUT

    def is_set(self):
        return monotonic() >= self.expires_at

    def check(self):
        if self.is_set():
            raise CIIssueReconciliationError("GitHub CI issue publication timed out.")


class GitHubCIIssues:
    def __init__(self, repository=None):
        self._repository = repository if repository is not None else GitRepository(timeout=30)

    def publish_bug(self, repo, title, report, source, target_kind, target, operation_id,
                    *, before_write=None, creation_state="", record_intent=None):
        """Confirm the frozen issue and its handoff through the durable outbox.

        A previous creation intent permits reconciliation and confirmed issue
        assignment. It never permits a second creation request. For first
        creation, the live preflight precedes the local durable grant, which
        must validate current local authority and claim the operation.
        """
        GitHubClient.validate_repo(repo)
        if creation_state not in ("", "posting"):
            raise ValueError("Invalid CI issue creation state.")
        if not isinstance(operation_id, str) or not re.fullmatch(OPERATION_ID, operation_id):
            raise ValueError("Invalid CI issue operation ID.")
        title = self._title(title)
        body = self._body(repo, source, report, target_kind, target, operation_id)
        endpoint = f"repos/{repo}/issues"
        deadline = _Deadline()
        listing_match = self._operation_issue(endpoint, operation_id, deadline)
        if listing_match is None:
            if creation_state == "posting":
                raise CIIssueReconciliationError("CI issue creation is awaiting GitHub reconciliation.")
            if not callable(record_intent):
                raise ValueError("CI issue creation requires a durable intent callback.")
            if before_write is not None:
                before_write()
            deadline.check()
            record_intent("posting")
            try:
                listing_match = self._api("POST", endpoint, deadline, {"title": title, "body": body})
            except CIIssueReconciliationError:
                listing_match = self._operation_issue(endpoint, operation_id, deadline)
                if listing_match is None:
                    raise CIIssueReconciliationError(
                        "CI issue creation is awaiting GitHub reconciliation."
                    ) from None

        number = listing_match.get("number")
        self._verify(listing_match, repo, number, title, body)
        issue_endpoint = f"{endpoint}/{number}"

        def read_current():
            raw = self._api("GET", issue_endpoint, deadline)
            self._verify(raw, repo, number, title, body)
            return _normalize_issue(raw)

        issue = read_current()
        if target_kind == "github" and GitHubWriter._assignee(issue, target) is None:
            if before_write is not None:
                before_write()
            try:
                self._api("POST", f"{issue_endpoint}/assignees", deadline, {"assignees": [target]})
            except CIIssueReconciliationError:
                # A response can be lost after GitHub adds the assignee.
                pass
            issue = read_current()
            if GitHubWriter._assignee(issue, target) is None:
                raise CIIssueReconciliationError("GitHub did not confirm the requested CI issue assignment.")
        return {
            "url": issue["url"], "number": number, "body_applied": True, "assignee": target,
            "operation_id": operation_id, "issue_source": issue,
        }

    @staticmethod
    def _title(title):
        if not isinstance(title, str):
            raise ValueError("CI issue title is invalid.")
        title = title.strip()
        if not 1 <= len(title) <= _MAX_TITLE or not title.isprintable():
            raise ValueError("CI issue title is invalid or exceeds the supported size.")
        title = redact(title)
        if len(title) > _MAX_TITLE:
            raise ValueError("CI issue title exceeds the supported size.")
        return title

    @staticmethod
    def _body(repo, source, report, target_kind, target, operation_id):
        if not isinstance(source, dict):
            raise ValueError("CI issue source is invalid.")
        source_repo = GitHubClient.validate_repo(source.get("repo"))
        run_id, attempt, url = source.get("id"), source.get("attempt"), source.get("url")
        if source_repo.lower() != repo.lower():
            raise SourceChanged("The Actions run belongs to a different repository.")
        if not _positive_id(run_id) or not _positive_id(attempt):
            raise ValueError("CI issue run ID or attempt is invalid.")
        if not _matches_url(url, f"https://github.com/{repo}/actions/runs/{run_id}"):
            raise ValueError("CI issue run URL does not match its repository and run ID.")
        try:
            sha = GitRepository._sha(source.get("head_sha"))
        except RepositoryError:
            raise ValueError("CI issue commit SHA is invalid.") from None
        markdown = report.get("markdown") if isinstance(report, dict) else report
        if isinstance(markdown, str):
            markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
            markdown = markdown.replace(_MARKER, "&lt;" + _MARKER[1:])
        block = GitHubWriter._report_block(markdown, target_kind, target, operation_id)
        body = (
            f"{_MARKER}{operation_id} -->\n"
            f"Source: [GitHub Actions run {run_id}]({url}), attempt {attempt}, commit `{sha}`."
            f"{block}"
        )
        if len(body) > _MAX_BODY or "\x00" in body:
            raise ValueError("CI issue body is invalid or exceeds the supported size.")
        try:
            body.encode("utf-8")
        except UnicodeError:
            raise ValueError("CI issue body contains invalid Unicode.") from None
        return body

    def _operation_issue(self, endpoint, operation_id, deadline):
        marker = re.compile(rf"{re.escape(_MARKER)}{re.escape(operation_id)}(?=[\s>]|$)")
        seen = set()
        matches = []
        for page in range(1, _MAX_PAGES + 2):
            batch = self._api(
                "GET", f"{endpoint}?state=all&per_page={_PAGE_SIZE}&page={page}", deadline, response_type=list,
            )
            if len(batch) > _PAGE_SIZE:
                raise CIIssueReconciliationError("GitHub returned an invalid CI issue listing page.")
            if page > _MAX_PAGES and batch:
                raise CIIssueReconciliationError("GitHub issue listing exceeded the supported page limit.")
            for item in batch:
                number = item.get("number") if isinstance(item, dict) else None
                if not _positive_id(number) or number in seen:
                    raise CIIssueReconciliationError("GitHub returned invalid or repeated issues.")
                seen.add(number)
                body = item.get("body")
                if body is not None and (not isinstance(body, str) or len(body) > _MAX_BODY):
                    raise CIIssueReconciliationError("GitHub returned an invalid issue body.")
                if body and marker.search(body):
                    matches.append(item)
            if len(batch) < _PAGE_SIZE:
                break
        if len(matches) > 1:
            raise SourceChanged("More than one GitHub issue carries this CI publication marker.")
        return matches[0] if matches else None

    @staticmethod
    def _verify(raw, repo, number, title, body):
        api_repo = f"https://api.github.com/repos/{repo}"
        if (not _positive_id(number) or type(raw.get("number")) is not int or raw["number"] != number
                or raw.get("state") != "open" or "pull_request" in raw
                or not _matches_url(raw.get("repository_url"), api_repo)
                or not _matches_url(raw.get("url"), f"{api_repo}/issues/{number}")
                or not _matches_url(raw.get("html_url"), f"https://github.com/{repo}/issues/{number}")
                or raw.get("title") != title or raw.get("body") != body):
            raise SourceChanged("The GitHub issue for this CI publication changed or does not match.")

    def _api(self, method, endpoint, deadline, payload=None, *, response_type=dict):
        deadline.check()
        try:
            argv = [self._repository._executable("gh"), "api", "--hostname", "github.com",
                    "--method", method, endpoint]
            data = None
            if payload is not None:
                argv.extend(["--input", "-"])
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            raw = self._repository._run(argv, input_data=data, cancel_event=deadline)
        except (RuntimeError, OSError, ValueError, TypeError):
            deadline.check()
            raise CIIssueReconciliationError("GitHub CI issue request failed.") from None
        deadline.check()
        try:
            value = json.loads(raw, object_pairs_hook=_unique_object)
        except (ValueError, RecursionError):
            raise CIIssueReconciliationError("GitHub returned unreadable CI issue metadata.") from None
        if not isinstance(value, response_type):
            raise CIIssueReconciliationError("GitHub returned invalid CI issue metadata.")
        return value


def _positive_id(value):
    return type(value) is int and 1 <= value <= _MAX_ID


def _matches_url(value, expected):
    return isinstance(value, str) and value.isascii() and value.lower() == expected.lower()


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Repeated JSON field.")
    return result
