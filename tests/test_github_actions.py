import json
import threading
from copy import deepcopy
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from app.repository import GitRepository, RepositoryError


REPO = "team/product"
HEAD_REPO = "fork/product"
ID = 58
ATTEMPT = 2
SHA = "a" * 40
CREATED = "2026-11-25T02:30:00Z"
UPDATED = "2026-11-25T02:45:00Z"
RUNS = f"repos/{REPO}/actions/runs"
RUN = f"{RUNS}/{ID}"
JOBS = f"{RUN}/attempts/{ATTEMPT}/jobs"
LOGS = f"repos/{REPO}/actions/jobs"
API = f"https://api.github.com/{RUN}"
WEB = f"https://github.com/{REPO}/actions/runs/{ID}"


def repository(name):
    return {"full_name": name, "url": f"https://api.github.com/repos/{name}",
            "html_url": f"https://github.com/{name}"}


def workflow_run(identifier=ID, **overrides):
    return {
        "id": identifier, "run_attempt": ATTEMPT, "workflow_id": 123,
        "name": "CI checks", "event": "pull_request", "head_branch": "feature/build",
        "head_sha": SHA, "status": "completed", "conclusion": "failure",
        "created_at": CREATED, "updated_at": UPDATED, "repository": repository(REPO),
        "head_repository": repository(HEAD_REPO),
        "url": f"https://api.github.com/{RUNS}/{identifier}",
        "html_url": f"https://github.com/{REPO}/actions/runs/{identifier}",
        **overrides,
    }


def job(identifier=84, **overrides):
    return {
        "id": identifier, "run_id": ID, "head_sha": SHA, "name": "CI / test",
        "status": "completed", "conclusion": "failure", "run_url": API,
        "url": f"https://api.github.com/{LOGS}/{identifier}",
        "html_url": f"{WEB}/job/{identifier}",
        "steps": [{"number": 7, "name": "Run Tests", "status": "completed", "conclusion": "failure"}],
        **overrides,
    }


class Remote:
    def __init__(self):
        self.current = workflow_run()
        self.run_results = []
        self.runs = [self.current]
        self.jobs = [job()]
        self.log = "error: test suite failed\n"
        self.calls = []
        self.runs_total = None
        self.jobs_total = None

    @staticmethod
    def page(query, key, values, total):
        assert int(query["per_page"][0]) <= 100
        page_size = int(query["per_page"][0])
        offset = (int(query["page"][0]) - 1) * page_size
        return json.dumps({"total_count": len(values) if total is None else total,
                           key: values[offset:offset + page_size]})

    def __call__(self, argv, *, cwd, input_data, cancel_event, timeout, output_limit):
        assert argv[:5] == ["fake-gh.exe", "api", "--hostname", "github.com", "--method"]
        assert argv[5] == "GET" and input_data is None
        endpoint = urlsplit(argv[-1])
        is_log = endpoint.path.startswith(LOGS + "/") and endpoint.path.endswith("/logs")
        assert argv[6:-1] == (["--allow-escape-sequences"] if is_log else [])
        query = parse_qs(endpoint.query)
        self.calls.append((endpoint.path, query))
        if endpoint.path == RUNS:
            created_filter = query["created"][0]
            if ".." in created_filter:
                lower_bound, upper_bound = created_filter.split("..", 1)
            else:
                assert "%3E%3D" in endpoint.query
                lower_bound = created_filter.removeprefix(">=")
                upper_bound = "9999-12-31T23:59:59Z"
            matching_runs = [run for run in self.runs if lower_bound <= run["created_at"] <= upper_bound]
            return self.page(query, "workflow_runs", matching_runs, self.runs_total)
        if endpoint.path == RUN:
            return json.dumps(self.run_results.pop(0) if self.run_results else self.current)
        if endpoint.path == JOBS:
            return self.page(query, "jobs", self.jobs, self.jobs_total)
        if is_log:
            if callable(self.log):
                return self.log(output_limit, cancel_event)
            return self.log
        raise AssertionError(f"Unexpected API endpoint {endpoint.path}")


@pytest.fixture
def remote():
    from app.github_actions import GitHubActions

    fake = Remote()
    transport = GitRepository(runner=fake)
    transport._executable = lambda name: "fake-gh.exe"
    return GitHubActions(transport), fake


@pytest.fixture
def partition_clock(monkeypatch):
    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 25, 22, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("app.github_actions.datetime", FakeDatetime)


def test_run_normalizes_identity_and_preserves_fork(monkeypatch):
    from app.github_actions import GitHubActions

    fake = Remote()
    monkeypatch.setattr("app.repository.shutil.which", lambda name: "fake-gh.exe")
    monkeypatch.setattr(GitRepository, "_native", staticmethod(fake))
    actions = GitHubActions()
    assert actions.run(REPO, ID) == {
        "repo": REPO, "id": ID, "attempt": ATTEMPT, "workflow_id": 123,
        "name": "CI checks", "event": "pull_request", "branch": "feature/build",
        "head_repo": HEAD_REPO, "head_sha": SHA, "status": "completed",
        "conclusion": "failure", "url": WEB, "created_at": CREATED, "updated_at": UPDATED,
    }


def test_listing_pages_using_utc_time_and_inclusive_precise_cursor(remote):
    actions, fake = remote
    fake.runs = [workflow_run(index) for index in range(1, 108)]
    fake.runs[0].update(created_at="2026-11-25T02:29:59Z")
    fake.runs[1].update(status="pending", conclusion=None)
    runs = actions.runs(REPO, "2026-11-24T21:30:00-05:00")
    assert [run["id"] for run in runs] == list(range(2, 108))
    assert runs[0]["conclusion"] is None
    assert 2 <= len(fake.calls) <= 5
    assert all(query["created"] == [f">={CREATED}"] for _, query in fake.calls)


def test_listing_honors_subsecond_cursor(remote):
    actions, fake = remote
    fake.runs.append(workflow_run(59, created_at="2026-11-25T02:30:01Z"))
    assert [run["id"] for run in actions.runs(REPO, "2026-11-25T02:30:00.5Z")] == [59]
    assert fake.calls[0][1]["created"] == [f">={CREATED}"]


def test_listing_ignores_same_day_history_beyond_api_limit(remote):
    actions, fake = remote
    fake.runs = [workflow_run(index, created_at="2026-11-25T02:00:00Z") for index in range(1, 1002)]
    fake.runs.append(workflow_run(1002))
    assert [run["id"] for run in actions.runs(REPO, CREATED)] == [1002]


def test_listing_partitions_large_backlog_and_revisits_the_inclusive_boundary(remote, partition_clock):
    actions, fake = remote
    boundary = "2026-11-25T12:30:00Z"
    fake.runs = [workflow_run(index) for index in range(1, 601)]
    fake.runs.append(workflow_run(601, created_at=boundary, updated_at=boundary))
    recent = "2026-11-25T20:30:00Z"
    fake.runs.extend(workflow_run(index, created_at=recent, updated_at=recent) for index in range(602, 1202))

    batch = actions.runs(REPO, CREATED)
    assert isinstance(batch, list)
    assert [run["id"] for run in batch] == list(range(1, 602))
    assert batch.scanned_until == boundary
    followup = actions.runs(REPO, batch.scanned_until)
    assert [run["id"] for run in followup] == list(range(601, 1202))


def test_listing_can_advance_an_empty_interval_before_backlog(remote, partition_clock):
    actions, fake = remote
    recent = "2026-11-25T20:30:00Z"
    fake.runs = [workflow_run(index, created_at=recent, updated_at=recent) for index in range(1, 1002)]
    batch = actions.runs(REPO, CREATED)
    assert batch == []
    assert batch.scanned_until == "2026-11-25T12:30:00Z"


def test_listing_refuses_overflow_that_cannot_be_partitioned_below_a_second(remote, partition_clock):
    actions, fake = remote
    fake.runs = [workflow_run(index) for index in range(1, 1002)]
    with pytest.raises(RuntimeError, match="second"):
        actions.runs(REPO, CREATED)
    assert len(fake.calls) <= 33


def test_listing_refuses_incomplete_and_repeated_results(remote):
    actions, fake = remote
    fake.runs_total = 3
    with pytest.raises(RuntimeError, match="incomplete"):
        actions.runs(REPO, CREATED)
    fake.runs_total = None
    fake.runs.append(deepcopy(fake.current))
    with pytest.raises(RuntimeError, match="repeated"):
        actions.runs(REPO, CREATED)


def test_snapshot_refuses_job_listing_overflow(remote):
    actions, fake = remote
    fake.jobs_total = 1001
    with pytest.raises(RuntimeError, match="result limit"):
        actions.snapshot(REPO, ID, ATTEMPT)
    assert [path for path, _ in fake.calls] == [RUN, JOBS]


@pytest.mark.parametrize("mutate", [
    lambda value: value.update(id=99),
    lambda value: value.update(run_attempt=False),
    lambda value: value.update(head_sha="a" * 39),
    lambda value: value.update(updated_at="2026-11-34T02:45:00Z"),
    lambda value: value.update(html_url=WEB + "?token=hidden"),
    lambda value: value.update(url=API.replace("api.github.com", "example.invalid")),
    lambda value: value.update(repository=repository("other/product")),
    lambda value: value["head_repository"].update(html_url="https://github.com/forK/product"),
])
def test_run_refuses_invalid_identity_before_returning_metadata(remote, mutate):
    actions, fake = remote
    mutate(fake.current)
    with pytest.raises(RuntimeError):
        actions.run(REPO, ID)


def test_snapshot_is_bound_to_requested_attempt_and_keeps_both_job_url_forms(remote):
    actions, fake = remote
    fake.jobs.append(job(85, html_url=f"https://github.com/{REPO}/runs/{ID}/jobs/85",
                         conclusion="success", steps=[]))
    snapshot = actions.snapshot(REPO, ID, ATTEMPT)
    assert snapshot["head_repo"] == HEAD_REPO
    assert snapshot["jobs_total"] == 2 and snapshot["logs_omitted"] == 0
    assert snapshot["jobs"][0] == {
        "id": 84, "run_id": ID, "attempt": ATTEMPT, "head_sha": SHA, "name": "CI / test",
        "status": "completed", "conclusion": "failure", "url": WEB + "/job/84",
        "steps": [{"number": 7, "name": "Run Tests", "status": "completed", "conclusion": "failure"}],
        "log": {"status": "available", "text": fake.log, "error": ""},
    }
    assert snapshot["jobs"][1]["log"]["status"] == "unavailable"
    assert [path for path, _ in fake.calls] == [RUN, JOBS, LOGS + "/84/logs", RUN]


def test_snapshot_preserves_startup_failure_without_branch_or_steps(remote):
    actions, fake = remote
    fake.current.update(head_branch=None, name=None, conclusion="startup_failure")
    fake.jobs[0].update(steps=None, conclusion="startup_failure")
    result = actions.snapshot(REPO, ID, ATTEMPT)
    assert result["branch"] is None
    assert result["name"] == ""
    assert result["jobs"][0]["steps"] == []


@pytest.mark.parametrize("overrides", [
    {"run_id": 99}, {"run_attempt": 1}, {"head_sha": "b" * 40},
    {"html_url": WEB + "/job/99"}, {"html_url": "https://example.invalid/job/84"},
    {"url": f"https://api.github.com/{LOGS}/84"},
    {"run_url": API + "0"}, {"steps": [{"number": True}]},
])
def test_snapshot_rejects_mismatched_job_metadata_before_log_reads(remote, overrides):
    actions, fake = remote
    fake.jobs.append(job(85, **overrides))
    with pytest.raises(RuntimeError):
        actions.snapshot(REPO, ID, ATTEMPT)
    assert [path for path, _ in fake.calls] == [RUN, JOBS]


@pytest.mark.parametrize("overrides", [
    {"run_attempt": 3}, {"head_sha": "b" * 40}, {"conclusion": "success"},
    {"head_repository": repository("other/product")},
])
def test_snapshot_rechecks_live_run_after_log_reads(remote, overrides):
    actions, fake = remote
    fake.run_results = [fake.current, workflow_run(**overrides)]
    with pytest.raises(RuntimeError, match="changed"):
        actions.snapshot(REPO, ID, ATTEMPT)
    assert fake.calls[-1][0] == RUN and fake.calls[-2][0] == LOGS + "/84/logs"


def test_snapshot_refuses_nonfailure_or_wrong_attempt_before_jobs(remote):
    actions, fake = remote
    with pytest.raises(RuntimeError, match="attempt"):
        actions.snapshot(REPO, ID, ATTEMPT - 1)
    fake.current.update(conclusion="success")
    with pytest.raises(RuntimeError, match="failure"):
        actions.snapshot(REPO, ID, ATTEMPT)
    assert [path for path, _ in fake.calls] == [RUN, RUN]


def test_snapshot_redacts_credentials_and_removes_terminal_control_sequences(remote):
    actions, fake = remote
    fake.log = (
        "\x1b[31mFailed\x1b[0m\x00\r\n"
        "\x1b]8;;https://example.invalid/terminal-hidden\x1b\\click\x1b]8;;\x1b\\\n"
        "password=synthetic-password Authorization: Basic c3ludGhldGljOnZhbHVl\n"
        "ghp_abcdefghijklmnopqrstuvwxyz   https://user:synthetic-userinfo@example.invalid\n"
        "AWS_SECRET_ACCESS_KEY=synthetic-aws-secret\n"
        "-----BEGIN OPENSSH PRIVATE KEY-----\nsynthetic-private-material\n"
        "-----END OPENSSH PRIVATE KEY-----\n"
        "-----BEGIN PRIVATE KEY-----\nsynthetic-unclosed-material\n"
    )
    result = actions.snapshot(REPO, ID, ATTEMPT)["jobs"][0]["log"]
    assert result["status"] == "available"
    assert result["text"].startswith("Failed\nclick\n")
    assert "[redacted]" in result["text"]
    for fragment in ["terminal-hidden", "synthetic-password", "c3ludGhldGljOnZhbHVl", "ghp_",
                     "synthetic-userinfo", "synthetic-aws-secret", "synthetic-private-material",
                     "synthetic-unclosed-material"]:
        assert fragment not in result["text"]


@pytest.mark.parametrize("result,expected", [
    ("x" * 45_000, "truncated"),
    ("x" * 1_048_577, "truncated"),
    ("PK\x03\x04archive bytes", "unavailable"),
    ("", "unavailable"),
    (RepositoryError("bad response with password=synthetic-error-secret"), "unavailable"),
    (RepositoryError("Repository command exceeded its output limit."), "truncated"),
])
def test_missing_oversized_and_unreadable_logs_keep_failed_step_evidence(remote, result, expected):
    actions, fake = remote

    def request_log(output_limit, _):
        assert output_limit <= 1_048_576
        if isinstance(result, Exception):
            raise result
        return result

    fake.log = request_log
    snapshot = actions.snapshot(REPO, ID, ATTEMPT)
    failed_job = snapshot["jobs"][0]
    assert failed_job["steps"][0]["conclusion"] == "failure"
    assert failed_job["log"]["status"] == expected
    assert len(failed_job["log"]["text"]) <= 32_768
    assert failed_job["log"]["error"]
    assert "synthetic-error-secret" not in str(failed_job)


def test_snapshot_caps_attempted_failed_logs_and_preserves_all_paginated_jobs(remote):
    actions, fake = remote
    fake.jobs = [job(index, conclusion="timed_out") for index in range(1, 110)]
    fake.log = lambda *_: "small log"
    snapshot = actions.snapshot(REPO, ID, ATTEMPT)
    assert snapshot["jobs_total"] == len(snapshot["jobs"]) == 109
    assert snapshot["logs_omitted"] == 89
    assert sum(path.endswith("/logs") for path, _ in fake.calls) == 20
    assert snapshot["jobs"][-1]["log"]["status"] == "unavailable"


def test_snapshot_caps_aggregate_log_text(remote):
    actions, fake = remote
    fake.jobs = [job(index, conclusion="action_required") for index in range(1, 21)]
    fake.log = "x" * 40_000
    snapshot = actions.snapshot(REPO, ID, ATTEMPT)
    assert sum(len(item["log"]["text"]) for item in snapshot["jobs"]) == 262_144
    assert sum(path.endswith("/logs") for path, _ in fake.calls) == 8
    assert snapshot["logs_omitted"] == 12


def test_snapshot_sanitizes_long_hyphenated_log_lines_within_read_budget(remote):
    actions, fake = remote
    actions.timeout = 1
    fake.log = ("segment-" * 3500) + "end"
    assert actions.snapshot(REPO, ID, ATTEMPT)["jobs"][0]["log"]["text"] == fake.log


def test_snapshot_cancellation_during_log_request_aborts_entire_read(remote):
    actions, fake = remote
    event = threading.Event()

    def cancel_during_request(*_):
        event.set()
        raise RepositoryError("Native repository command failed.")

    fake.log = cancel_during_request
    with pytest.raises(RuntimeError, match="cancelled"):
        actions.snapshot(REPO, ID, ATTEMPT, cancel_event=event)
    assert [path for path, _ in fake.calls] == [RUN, JOBS, LOGS + "/84/logs"]


def test_snapshot_timeout_applies_to_all_requests_combined(remote, monkeypatch):
    actions, fake = remote
    clock = [0.0]
    monkeypatch.setattr("app.github_actions.time.monotonic", lambda: clock[0])
    original = Remote.__call__

    def advance(self, *args, **options):
        result = original(self, *args, **options)
        clock[0] += 31
        return result

    actions._repository._runner = lambda *args, **options: advance(fake, *args, **options)
    with pytest.raises(RuntimeError, match="timed out"):
        actions.snapshot(REPO, ID, ATTEMPT)
    assert len(fake.calls) == 4


def test_default_transport_is_native_and_refuses_shell_shims(monkeypatch):
    from app.github_actions import GitHubActions

    fake = Remote()
    monkeypatch.setattr("app.repository.shutil.which", lambda name: "fake-gh.exe")
    monkeypatch.setattr(GitRepository, "_native", staticmethod(fake))
    assert GitHubActions().run(REPO, ID)["id"] == ID
    monkeypatch.setattr("app.repository.shutil.which", lambda name: "gh.cmd")
    with pytest.raises(RuntimeError, match="request failed"):
        GitHubActions().run(REPO, ID)
