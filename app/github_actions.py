"""Read bounded, attempt-specific evidence from GitHub Actions."""

import json
import math
import re
import time
from copy import copy
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .connectors import GitHubClient, redact
from .repository import GitRepository, RepositoryCancelled, RepositoryError


FAILURE_CONCLUSIONS = frozenset({"failure", "timed_out", "action_required", "startup_failure"})
_CONCLUSIONS = FAILURE_CONCLUSIONS | {"success", "cancelled", "skipped", "neutral", "stale"}
_STATUSES = {"completed", "in_progress", "pending", "queued", "requested", "waiting"}
_PAGE_SIZE = 50
_MAX_LIST_ITEMS = 1_000
_MAX_PARTITION_ATTEMPTS = 32
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_JOB_LOGS = 20
_MAX_JOB_LOG_CHARS = 32_768
_MAX_TOTAL_LOG_CHARS = 262_144
_MAX_ID = 9_223_372_036_854_775_807
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})")
_EVENT = re.compile(r"[a-z][a-z0-9_]{0,63}")
_ANSI = re.compile(
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|\Z)"
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[^\x1b\x9c]*(?:\x1b\\|\x9c|\Z)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|\x1b[ -/]*[0-~]"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----.*?"
    r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----|\Z)", re.IGNORECASE | re.DOTALL
)
_AUTH_HEADER = re.compile(r"(?i)(\bauthorization\s*:\s*(?:bearer|basic|token)\s+)\S+")
_URL_CREDENTIAL = re.compile(r"(?i)(\b(?:https?|ssh)://)[^\s/@]+@")
_CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?i)(?<![a-z0-9_-])((?:(?:[a-z0-9]+[_-])+(?:password|passwd|token|secret|secret[_-]key|"
    r"api[_-]key|private[_-]key|access[_-]key(?:[_-]id)?|key)|_authToken|_auth|x-amz-signature)"
    r"['\"]?[ \t]*[:=][ \t]*)"
    r"(?!\[redacted\])(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,;\"'\]}]+)"
)


class ActionsSnapshotError(RuntimeError):
    """GitHub Actions evidence could not be read consistently."""


class RunBatch(list):
    """A complete prefix of a large run listing with an inclusive upper bound."""

    def __init__(self, runs, scanned_until):
        super().__init__(runs)
        self.scanned_until = scanned_until


class _ListingOverflow(ActionsSnapshotError):
    """GitHub reported more results than can be paginated."""


class _RequestError(ActionsSnapshotError):
    """The native GitHub CLI request failed."""


class _ResponseLimit(_RequestError):
    """A bounded GitHub response could not be read in full."""


class _Budget:
    def __init__(self, timeout, cancel_event):
        self.deadline = time.monotonic() + timeout
        self.cancel_event = cancel_event

    def is_set(self):
        return self.cancelled() or time.monotonic() >= self.deadline

    def cancelled(self):
        return self.cancel_event is not None and self.cancel_event.is_set()

    def check(self):
        if self.cancelled():
            raise ActionsSnapshotError("GitHub Actions read cancelled.")
        if time.monotonic() >= self.deadline:
            raise ActionsSnapshotError("GitHub Actions read timed out.")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Repeated JSON field.")
        result[key] = value
    return result


def _identifier(value, *, field="identifier"):
    if type(value) is not int or not 1 <= value <= _MAX_ID:
        raise ActionsSnapshotError(f"GitHub returned an invalid Actions {field}.")
    return value


def _target_number(value, field):
    if type(value) is not int or not 1 <= value <= _MAX_ID:
        raise ValueError(f"GitHub Actions {field} must be a positive integer.")


def _instant(value):
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise ValueError("Expected an ISO 8601 timestamp with a timezone.")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _search_timestamp(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _timestamp(value):
    try:
        return _instant(value)
    except (ValueError, OverflowError):
        raise ActionsSnapshotError("GitHub returned an invalid Actions timestamp.") from None


def _url(value, *expected):
    if not isinstance(value, str) or not value.isascii() or value.lower() not in expected:
        raise ActionsSnapshotError("GitHub returned a mismatched Actions resource URL.")
    return value


def _repository_name(value):
    if not isinstance(value, dict):
        raise ActionsSnapshotError("GitHub returned invalid Actions repository metadata.")
    try:
        name = GitHubClient.validate_repo(value.get("full_name"))
    except ValueError:
        raise ActionsSnapshotError("GitHub returned invalid Actions repository metadata.") from None
    _url(value.get("url"), f"https://api.github.com/repos/{name.lower()}")
    _url(value.get("html_url"), f"https://github.com/{name.lower()}")
    return name


def _sha(value):
    try:
        return GitRepository._sha(value)
    except RepositoryError:
        raise ActionsSnapshotError("GitHub returned an invalid Actions head SHA.") from None


def _branch(value):
    if value is None:
        return None
    if (not isinstance(value, str) or not 1 <= len(value) <= 1024
            or any(character in " ~^:?*[\\" or not character.isprintable() for character in value)
            or value == "@" or "@{" in value or ".." in value
            or any(not part or part.startswith(".") or part.endswith((".", ".lock"))
                   for part in value.split("/"))):
        raise ActionsSnapshotError("GitHub returned an invalid Actions head branch.")
    return value


def _safe_text(text):
    text = _ANSI.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    text = _PRIVATE_KEY.sub("[redacted]", text)
    text = _AUTH_HEADER.sub(r"\1[redacted]", text)
    text = _URL_CREDENTIAL.sub(r"\1[redacted]@", text)
    return redact(_CREDENTIAL_ASSIGNMENT.sub(r"\1[redacted]", text))


def _label(value, *, nullable=False):
    if value is None and nullable:
        return ""
    if not isinstance(value, str) or len(value) > 4096:
        raise ActionsSnapshotError("GitHub returned an invalid Actions name.")
    return _safe_text(value)


def _state(value):
    status, conclusion = value.get("status"), value.get("conclusion")
    if not isinstance(status, str) or status not in _STATUSES:
        raise ActionsSnapshotError("GitHub returned an invalid Actions status.")
    if "conclusion" not in value or (conclusion is not None and (
            not isinstance(conclusion, str) or conclusion not in _CONCLUSIONS)):
        raise ActionsSnapshotError("GitHub returned an invalid Actions conclusion.")
    return status, conclusion


def _normalize_run(value, repo, expected_id=None):
    if not isinstance(value, dict):
        raise ActionsSnapshotError("GitHub returned invalid Actions run metadata.")
    run_id = _identifier(value.get("id"), field="run ID")
    if expected_id is not None and run_id != expected_id:
        raise ActionsSnapshotError("GitHub returned a different Actions run.")
    base = _repository_name(value.get("repository"))
    if base.lower() != repo.lower():
        raise ActionsSnapshotError("GitHub returned an Actions run for a different repository.")
    _url(value.get("url"), f"https://api.github.com/repos/{repo.lower()}/actions/runs/{run_id}")
    url = _url(value.get("html_url"), f"https://github.com/{repo.lower()}/actions/runs/{run_id}")
    event = value.get("event")
    if not isinstance(event, str) or not _EVENT.fullmatch(event):
        raise ActionsSnapshotError("GitHub returned an invalid Actions event name.")
    created, updated = value.get("created_at"), value.get("updated_at")
    if _timestamp(created) > _timestamp(updated):
        raise ActionsSnapshotError("GitHub returned inconsistent Actions timestamps.")
    status, conclusion = _state(value)
    return {"repo": repo, "id": run_id, "attempt": _identifier(value.get("run_attempt"), field="attempt"),
            "workflow_id": _identifier(value.get("workflow_id"), field="workflow ID"),
            "name": _label(value.get("name"), nullable=True), "event": event,
            "branch": _branch(value.get("head_branch")),
            "head_repo": _repository_name(value.get("head_repository")), "head_sha": _sha(value.get("head_sha")),
            "status": status, "conclusion": conclusion, "url": url, "created_at": created, "updated_at": updated}


def _steps(values):
    if values is None:
        return []
    if not isinstance(values, list):
        raise ActionsSnapshotError("GitHub returned invalid Actions step metadata.")
    result, seen = [], set()
    for value in values:
        if not isinstance(value, dict):
            raise ActionsSnapshotError("GitHub returned invalid Actions step metadata.")
        number = _identifier(value.get("number"), field="step number")
        if number in seen:
            raise ActionsSnapshotError("GitHub returned repeated Actions step numbers.")
        seen.add(number)
        status, conclusion = _state(value)
        result.append({"number": number, "name": _label(value.get("name")),
                       "status": status, "conclusion": conclusion})
    return result


def _normalize_job(value, run):
    if not isinstance(value, dict):
        raise ActionsSnapshotError("GitHub returned invalid Actions job metadata.")
    identifier = _identifier(value.get("id"), field="job ID")
    run_id = _identifier(value.get("run_id"), field="job run ID")
    # GitHub can omit the attempt field. The attempt-specific endpoint binds it.
    attempt = _identifier(value.get("run_attempt", run["attempt"]), field="job attempt")
    sha = _sha(value.get("head_sha"))
    if (run_id, attempt, sha) != (run["id"], run["attempt"], run["head_sha"]):
        raise ActionsSnapshotError("GitHub returned a job for a different Actions run, attempt, or SHA.")
    repo = run["repo"].lower()
    _url(value.get("run_url"), f"https://api.github.com/repos/{repo}/actions/runs/{run_id}")
    _url(value.get("url"), f"https://api.github.com/repos/{repo}/actions/jobs/{identifier}")
    url = _url(value.get("html_url"), f"https://github.com/{repo}/actions/runs/{run_id}/job/{identifier}",
               f"https://github.com/{repo}/runs/{run_id}/jobs/{identifier}")
    status, conclusion = _state(value)
    return {"id": identifier, "run_id": run_id, "attempt": attempt, "head_sha": sha,
            "name": _label(value.get("name")), "status": status, "conclusion": conclusion,
            "url": url, "steps": _steps(value.get("steps"))}


def _log(status, text="", error=""):
    return {"status": status, "text": text, "error": error}


class GitHubActions:
    """Read workflow runs and bounded failed-job evidence through native gh.

    Job downloads require GitHub CLI 2.97 or newer for
    ``gh api --allow-escape-sequences``. The native process captures the
    response in a bounded pipe before the adapter strips escape sequences.
    """

    def __init__(self, repository=None, *, timeout=120, cancel_event=None):
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or not 0 < timeout <= 3600):
            raise ValueError("GitHub Actions timeout must be between zero and 3600 seconds.")
        if repository is None:
            repository = GitRepository(timeout=min(timeout, 30), output_limit=_MAX_RESPONSE_BYTES)
        else:
            repository = copy(repository)
            repository.timeout = min(repository.timeout, timeout, 30)
            repository.output_limit = min(repository.output_limit, _MAX_RESPONSE_BYTES)
        self._repository = repository
        self.timeout = timeout
        self.cancel_event = cancel_event

    def _budget(self, cancel_event):
        return _Budget(self.timeout, self.cancel_event if cancel_event is None else cancel_event)

    def _get(self, endpoint, budget, *, log=False):
        budget.check()
        try:
            argv = [self._repository._executable("gh"), "api", "--hostname", "github.com",
                    "--method", "GET"]
            # Permit raw bytes only into the bounded, non-terminal log sanitizer.
            if log:
                argv.append("--allow-escape-sequences")
            argv.append(endpoint)
            raw = self._repository._run(argv, input_data=None, cancel_event=budget)
        except RepositoryCancelled:
            budget.check()
            raise ActionsSnapshotError("GitHub Actions read cancelled.") from None
        except (RuntimeError, OSError, ValueError, TypeError) as exc:
            budget.check()
            if isinstance(exc, RepositoryError) and (
                    "exceeded its output limit" in str(exc) or "excessive or invalid output" in str(exc)):
                raise _ResponseLimit("GitHub Actions response exceeded its size limit.") from None
            raise _RequestError("GitHub Actions request failed.") from None
        budget.check()
        return raw

    def _json(self, endpoint, budget):
        raw = self._get(endpoint, budget)
        try:
            return json.loads(raw, object_pairs_hook=_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ActionsSnapshotError("GitHub returned unreadable Actions metadata.") from None

    def _pages(self, endpoint, key, budget, **filters):
        values, seen = [], set()
        total = None
        for page in range(1, _MAX_LIST_ITEMS // _PAGE_SIZE + 1):
            query = urlencode({**filters, "per_page": _PAGE_SIZE, "page": page})
            response = self._json(f"{endpoint}?{query}", budget)
            if not isinstance(response, dict) or type(response.get("total_count")) is not int:
                raise ActionsSnapshotError("GitHub returned an invalid Actions listing page.")
            count, batch = response["total_count"], response.get(key)
            if count > _MAX_LIST_ITEMS:
                raise _ListingOverflow("GitHub Actions listing exceeded the supported result limit.")
            if count < 0 or not isinstance(batch, list) or len(batch) > _PAGE_SIZE:
                raise ActionsSnapshotError("GitHub returned an invalid Actions listing page.")
            if total is not None and count != total:
                raise ActionsSnapshotError("GitHub Actions listing changed during pagination.")
            total = count
            for value in batch:
                if not isinstance(value, dict):
                    raise ActionsSnapshotError("GitHub returned invalid Actions listing metadata.")
                identifier = _identifier(value.get("id"))
                if identifier in seen:
                    raise ActionsSnapshotError("GitHub returned repeated Actions listing identifiers.")
                seen.add(identifier)
                values.append(value)
            if len(values) == total:
                return values
            if len(batch) < _PAGE_SIZE or len(values) > total:
                raise ActionsSnapshotError("GitHub returned an incomplete Actions listing.")
        raise ActionsSnapshotError("GitHub Actions listing exceeded the supported pagination limit.")

    def _read_run(self, repo, run_id, budget):
        return _normalize_run(self._json(f"repos/{repo}/actions/runs/{run_id}", budget), repo, run_id)

    def _run_partition(self, endpoint, start, budget):
        end = datetime.now(timezone.utc).replace(microsecond=0)
        for _ in range(_MAX_PARTITION_ATTEMPTS):
            seconds = int((end - start).total_seconds())
            if seconds < 1:
                raise ActionsSnapshotError("GitHub Actions run listing cannot advance beyond the cursor second.")
            try:
                values = self._pages(endpoint, "workflow_runs", budget,
                                     created=f"{_search_timestamp(start)}..{_search_timestamp(end)}")
            except _ListingOverflow:
                if seconds == 1:
                    raise ActionsSnapshotError(
                        "GitHub Actions exceeded the result limit in the smallest advancing seconds interval."
                    ) from None
                end = start + timedelta(seconds=seconds // 2)
            else:
                return values, end
        raise ActionsSnapshotError("GitHub Actions run listing exceeded the partition limit.")

    def runs(self, repo, since, *, cancel_event=None):
        """Read runs created at or after the exact timestamp, including open runs.

        If the GitHub search exceeds 1,000 results, return a complete oldest
        interval and its inclusive ``RunBatch.scanned_until`` boundary.
        """
        GitHubClient.validate_repo(repo)
        try:
            since = _instant(since)
        except (ValueError, OverflowError):
            raise ValueError("GitHub Actions cursor must be an ISO 8601 timestamp with a timezone.") from None
        budget = self._budget(cancel_event)
        # Search supports whole seconds. Keep the exact cursor for local filtering.
        endpoint = f"repos/{repo}/actions/runs"
        until = None
        try:
            values = self._pages(endpoint, "workflow_runs", budget, created=f">={_search_timestamp(since)}")
        except _ListingOverflow:
            values, until = self._run_partition(endpoint, since.replace(microsecond=0), budget)
        runs = []
        for value in values:
            created = _timestamp(value.get("created_at"))
            if created >= since and (until is None or created <= until):
                runs.append(_normalize_run(value, repo))
        budget.check()
        return runs if until is None else RunBatch(runs, _search_timestamp(until))

    def run(self, repo, run_id, *, cancel_event=None):
        """Read the live state for a single run ID."""
        GitHubClient.validate_repo(repo)
        _target_number(run_id, "run ID")
        budget = self._budget(cancel_event)
        run = self._read_run(repo, run_id, budget)
        budget.check()
        return run

    def _read_log(self, repo, job_id, available_chars, budget):
        try:
            raw = self._get(f"repos/{repo}/actions/jobs/{job_id}/logs", budget, log=True)
        except _ResponseLimit:
            return _log("truncated", error="Job log exceeded the download size limit.")
        except _RequestError:
            return _log("unavailable", error="GitHub did not provide the job log.")
        # gh follows GitHub's redirect to the plain-text job log. Never unpack archives.
        if raw.startswith(("PK\x03\x04", "PK\x05\x06", "PK\x07\x08")):
            return _log("unavailable", error="GitHub did not provide a plain-text job log.")
        text = _safe_text(raw)
        budget.check()
        if not text.strip():
            return _log("unavailable", error="The job log was empty.")
        if len(text) > available_chars:
            return _log("truncated", text[-available_chars:], "Job log excerpt was limited to its final characters.")
        return _log("available", text)

    def snapshot(self, repo, run_id, attempt, *, cancel_event=None):
        """Read all job metadata and a bounded set of logs for the current failed attempt."""
        GitHubClient.validate_repo(repo)
        _target_number(run_id, "run ID")
        _target_number(attempt, "attempt")
        budget = self._budget(cancel_event)
        before = self._read_run(repo, run_id, budget)
        if before["attempt"] != attempt:
            raise ActionsSnapshotError("GitHub Actions run attempt changed before snapshot.")
        if before["status"] != "completed" or before["conclusion"] not in FAILURE_CONCLUSIONS:
            raise ActionsSnapshotError("GitHub Actions run is no longer a completed failure.")

        endpoint = f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs"
        jobs = [_normalize_job(value, before) for value in self._pages(endpoint, "jobs", budget)]
        logs_read, logs_omitted, remaining = 0, 0, _MAX_TOTAL_LOG_CHARS
        for job in jobs:
            if job["conclusion"] not in FAILURE_CONCLUSIONS:
                job["log"] = _log("unavailable", error="Log collection is limited to failed jobs.")
            elif logs_read == _MAX_JOB_LOGS or remaining == 0:
                job["log"] = _log("unavailable", error="Job log collection limit reached.")
                logs_omitted += 1
            else:
                job["log"] = self._read_log(repo, job["id"], min(remaining, _MAX_JOB_LOG_CHARS), budget)
                logs_read += 1
                remaining -= len(job["log"]["text"])

        if before != self._read_run(repo, run_id, budget):
            raise ActionsSnapshotError("GitHub Actions run changed during snapshot.")
        budget.check()
        return {**before, "jobs": jobs, "jobs_total": len(jobs), "logs_omitted": logs_omitted}
