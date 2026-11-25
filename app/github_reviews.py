"""Bounded, read-only GitHub pull-request review snapshots.

Review bodies are untrusted content. This adapter preserves GitHub's formal
identity and association fields; the controller decides which reviews confer
authority. Only inline comments written by their review's author are attached.
"""

from datetime import datetime
import json
import math
import re
import time

from .connectors import GitHubClient, redact
from .repository import GitRepository


_PAGE_SIZE = 100
_MAX_PAGES = 50
_MAX_BODY = 65_536
_MAX_RESPONSE = 4_194_304
_MAX_SNAPSHOT_BYTES = 16_777_216
_STATES = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED", "COMMENTED", "PENDING"}
_ASSOCIATIONS = {"COLLABORATOR", "CONTRIBUTOR", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR",
                 "MANNEQUIN", "MEMBER", "NONE", "OWNER"}
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
_BOT_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,98}[A-Za-z0-9])?(?:\[bot\])?")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class ReviewSnapshotError(RuntimeError):
    """A complete review snapshot could not be safely established."""


class _Budget:
    def __init__(self, timeout, cancel_event):
        self.deadline = time.monotonic() + timeout
        self.cancel_event = cancel_event
        self.bytes_read = 0

    def is_set(self):
        # GitRepository's native process loop also checks this while running.
        return ((self.cancel_event is not None and self.cancel_event.is_set())
                or time.monotonic() >= self.deadline)

    def check(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise ReviewSnapshotError("GitHub review snapshot cancelled.")
        if time.monotonic() >= self.deadline:
            raise ReviewSnapshotError("GitHub review snapshot timed out.")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Repeated JSON field.")
        result[key] = value
    return result


def _integer(value):
    if type(value) is not int or not 1 <= value <= 9_223_372_036_854_775_807:
        raise ReviewSnapshotError("GitHub returned an invalid review identifier or line.")
    return value


def _enum(value, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ReviewSnapshotError("GitHub returned invalid review metadata.")
    return value


def _url(value, expected):
    # Exact shapes exclude credentials, ports, query strings, external hosts,
    # unexpected PR numbers and review/comment fragments for another record.
    if (not isinstance(value, str) or len(value) > 2048 or not value.isascii()
            or value.lower() != expected.lower()):
        raise ReviewSnapshotError("GitHub returned a mismatched review resource URL.")
    return value


def _user(value):
    if not isinstance(value, dict):
        raise ReviewSnapshotError("GitHub returned invalid review author metadata.")
    kind = _enum(value.get("type"), {"User", "Bot"})
    login = value.get("login")
    pattern = _BOT_LOGIN if kind == "Bot" else _LOGIN
    if not isinstance(login, str) or not pattern.fullmatch(login) or "--" in login:
        raise ReviewSnapshotError("GitHub returned invalid review author metadata.")
    return login, kind


def _timestamp(value, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise ReviewSnapshotError("GitHub returned an invalid review timestamp.")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ReviewSnapshotError("GitHub returned an invalid review timestamp.") from None
    return value


def _body(value):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > _MAX_BODY or "\x00" in value:
        raise ReviewSnapshotError("GitHub review body is invalid or exceeds its size limit.")
    return redact(value)


def _sha(value):
    try:
        return GitRepository._sha(value)
    except RuntimeError:
        raise ReviewSnapshotError("GitHub returned an invalid review commit SHA.") from None


def _branch(value):
    try:
        return GitRepository._ref(value)
    except ValueError:
        raise ReviewSnapshotError("GitHub returned an invalid pull-request branch.") from None


def _repository(value):
    if not isinstance(value, dict):
        raise ReviewSnapshotError("GitHub returned invalid pull-request repository metadata.")
    try:
        name = GitHubClient.validate_repo(value.get("full_name"))
    except ValueError:
        raise ReviewSnapshotError("GitHub returned invalid pull-request repository metadata.") from None
    _url(value.get("url"), f"https://api.github.com/repos/{name}")
    _url(value.get("html_url"), f"https://github.com/{name}")
    return name


class GitHubReviews:
    """Read complete REST snapshots without performing any GitHub mutation.

    ``repository`` may supply an existing GitRepository (including its fake
    runner in tests). Defaults own native processes with bounded pipes and
    descendant cancellation. ``timeout`` bounds the entire snapshot; native
    commands are additionally limited to at most 30 seconds each.
    """

    def __init__(self, repository=None, *, timeout=120, cancel_event=None):
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or not 0 < timeout <= 3600):
            raise ValueError("Review snapshot timeout must be between zero and 3600 seconds.")
        self._repository = repository or GitRepository(timeout=min(timeout, 30), output_limit=_MAX_RESPONSE)
        self.timeout = timeout
        self.cancel_event = cancel_event

    def _get(self, endpoint, budget):
        budget.check()
        try:
            argv = [self._repository._executable("gh"), "api", "--hostname", "github.com",
                    "--method", "GET", endpoint]
            raw = self._repository._run(argv, input_data=None, cancel_event=budget)
        except (RuntimeError, OSError, ValueError, TypeError):
            budget.check()
            raise ReviewSnapshotError("GitHub review snapshot request failed.") from None
        budget.check()
        try:
            if not isinstance(raw, str):
                raise ValueError
            size = len(raw.encode("utf-8"))
            if size > _MAX_RESPONSE:
                raise ValueError
            budget.bytes_read += size
            if budget.bytes_read > _MAX_SNAPSHOT_BYTES:
                raise ReviewSnapshotError("GitHub review snapshot exceeded its total size limit.")
            return json.loads(raw, object_pairs_hook=_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ReviewSnapshotError("GitHub returned unreadable or excessive review metadata.") from None

    def _pages(self, endpoint, budget):
        values = []
        seen = set()
        for page in range(1, _MAX_PAGES + 2):
            batch = self._get(f"{endpoint}?per_page={_PAGE_SIZE}&page={page}", budget)
            if not isinstance(batch, list) or len(batch) > _PAGE_SIZE:
                raise ReviewSnapshotError("GitHub returned an invalid review listing page.")
            if page > _MAX_PAGES and batch:
                raise ReviewSnapshotError("GitHub review listing exceeded the supported page limit.")
            for value in batch:
                if not isinstance(value, dict):
                    raise ReviewSnapshotError("GitHub returned invalid review listing metadata.")
                identifier = _integer(value.get("id"))
                if identifier in seen:
                    raise ReviewSnapshotError("GitHub returned repeated review or comment identifiers.")
                seen.add(identifier)
                values.append(value)
            if len(batch) < _PAGE_SIZE:
                return values
        return values

    @staticmethod
    def _pull(value, repo, number):
        if not isinstance(value, dict) or type(value.get("number")) is not int or value["number"] != number:
            raise ReviewSnapshotError("GitHub returned a different or invalid pull request.")
        web = f"https://github.com/{repo}/pull/{number}"
        _url(value.get("url"), f"https://api.github.com/repos/{repo}/pulls/{number}")
        url = _url(value.get("html_url"), web)
        state = _enum(value.get("state"), {"open", "closed"})
        merged, draft = value.get("merged"), value.get("draft")
        if type(merged) is not bool or type(draft) is not bool or (merged and state != "closed"):
            raise ReviewSnapshotError("GitHub returned invalid pull-request state metadata.")
        head, base = value.get("head"), value.get("base")
        if not isinstance(head, dict) or not isinstance(base, dict):
            raise ReviewSnapshotError("GitHub returned invalid pull-request branch metadata.")
        head_repo, base_repo = _repository(head.get("repo")), _repository(base.get("repo"))
        if base_repo.lower() != repo.lower():
            raise ReviewSnapshotError("GitHub returned a pull request for a different base repository.")
        author, author_type = _user(value.get("user"))
        result = {"number": number, "url": url, "state": state, "merged": merged, "draft": draft,
                  "head": {"repo": head_repo, "ref": _branch(head.get("ref")), "sha": _sha(head.get("sha"))},
                  "base": {"repo": base_repo, "ref": _branch(base.get("ref"))},
                  "author": {"login": author, "type": author_type}}
        # The base SHA is checked for consistency even though it is not part of
        # the public binding: moving the target branch can invalidate context.
        return result, _sha(base.get("sha"))

    @staticmethod
    def _review(value, repo, number):
        identifier = _integer(value.get("id"))
        author, kind = _user(value.get("user"))
        state = _enum(value.get("state"), _STATES)
        commit = value.get("commit_id")
        commit = "" if commit is None and state == "PENDING" else _sha(commit)
        _url(value.get("pull_request_url"), f"https://api.github.com/repos/{repo}/pulls/{number}")
        return {"id": identifier, "author": author, "author_type": kind,
                "association": _enum(value.get("author_association"), _ASSOCIATIONS),
                "state": state, "commit_id": commit,
                "submitted_at": _timestamp(value.get("submitted_at"), nullable=True),
                "body": _body(value.get("body")),
                "url": _url(value.get("html_url"), f"https://github.com/{repo}/pull/{number}#pullrequestreview-{identifier}"),
                "comments": []}

    @staticmethod
    def _comment(value, repo, number):
        identifier = _integer(value.get("id"))
        review_id = _integer(value.get("pull_request_review_id"))
        author, kind = _user(value.get("user"))
        path = value.get("path")
        if (not isinstance(path, str) or not 1 <= len(path) <= 4096
                or not all(character.isprintable() for character in path)
                or "\\" in path or ":" in path
                or any(part in {"", ".", ".."} for part in path.split("/"))):
            raise ReviewSnapshotError("GitHub returned an invalid inline comment path.")
        line, original_line = value.get("line"), value.get("original_line")
        if line is not None:
            _integer(line)
        if original_line is not None:
            _integer(original_line)
        _url(value.get("pull_request_url"), f"https://api.github.com/repos/{repo}/pulls/{number}")
        result = {"id": identifier, "author": author, "path": path, "line": line,
                  "original_line": original_line, "commit_id": _sha(value.get("commit_id")),
                  "body": _body(value.get("body")),
                  "url": _url(value.get("html_url"), f"https://github.com/{repo}/pull/{number}#discussion_r{identifier}"),
                  "updated_at": _timestamp(value.get("updated_at"))}
        return review_id, kind, result

    def snapshot(self, repo: str, number: int, *, cancel_event=None) -> dict:
        """Return the assigned PR and all reviews, or fail without partial data."""
        GitHubClient.validate_repo(repo)
        if type(number) is not int or not 1 <= number <= 9_223_372_036_854_775_807:
            raise ValueError("Pull-request number must be a positive integer.")
        budget = _Budget(self.timeout, cancel_event if cancel_event is not None else self.cancel_event)
        endpoint = f"repos/{repo}/pulls/{number}"
        before, base_sha = self._pull(self._get(endpoint, budget), repo, number)
        raw_reviews = self._pages(endpoint + "/reviews", budget)
        raw_comments = self._pages(endpoint + "/comments", budget)
        reviews = [self._review(value, repo, number) for value in raw_reviews]
        by_id = {review["id"]: review for review in reviews}
        for value in raw_comments:
            review_id, kind, comment = self._comment(value, repo, number)
            review = by_id.get(review_id)
            if review is None:
                raise ReviewSnapshotError("GitHub returned an inline comment for an unknown review.")
            if review["author"].lower() == comment["author"].lower() and review["author_type"] == kind:
                review["comments"].append(comment)
        after, after_base_sha = self._pull(self._get(endpoint, budget), repo, number)
        if before != after or base_sha != after_base_sha:
            raise ReviewSnapshotError("GitHub pull-request binding changed during the review snapshot.")
        budget.check()
        return {**after, "reviews": reviews}
