"""Generic worker publication through a stateful, offline GitHub transport."""

import copy
import json
import subprocess
from urllib.parse import parse_qs, urlsplit

import pytest

from app.connectors import _normalize_issue
from app.github_write import GitHubWriter, SourceChanged


REPO = "team/product"
ENDPOINT = f"repos/{REPO}/issues/42"
COMMENT_ENDPOINT = f"{ENDPOINT}/comments"
COMMENT_BODY = (
    "<!-- digital-worker:work:v1:team-op-42 -->\n"
    "## DW-T01 work report\n\n"
    "## Test cases\n1. Launch\n\n"
    "Digital Worker handoff: `DW-L01`\n"
    "<!-- digital-worker:work:end:team-op-42 -->"
)


def comment(number, body):
    return {
        "id": number,
        "body": body,
        "html_url": f"https://github.com/{REPO}/issues/42#issuecomment-{number}",
        "user": {"login": "automation"},
        "created_at": "2026-11-23T10:00:00Z",
        "updated_at": "2026-11-23T10:00:00Z",
    }


class GitHubTransport:
    def __init__(self):
        self.issue = {
            "number": 42, "state": "open", "title": "Launch requirements",
            "body": "Original notes\r\npassword=keep-original-secret\n",
            "labels": [{"name": "Story"}],
            "created_at": "2026-11-23T10:00:00Z",
            "updated_at": "2026-11-23T12:00:00Z",
            "html_url": f"https://github.com/{REPO}/issues/42",
            "assignees": [{"login": "maintainer"}],
        }
        self.comments = [comment(1, "Maintainer's original comment.")]
        self.mutations = []
        self.comment_pages = []
        self.lose_responses = set()
        self.accept_comment = True
        self.accept_assignment = True
        self.after_write = None
        self.after_comments_read = None
        self.page_response = None

    def run(self, argv, **kwargs):
        assert argv[:3] == ["fake-gh", "api", "--method"]
        assert kwargs["shell"] is False
        method, path = argv[3:5]
        if method == "GET" and path == ENDPOINT:
            value = self.issue
        elif method == "GET" and path.startswith(COMMENT_ENDPOINT + "?"):
            query = parse_qs(urlsplit(path).query)
            assert query["per_page"] == ["100"]
            page = int(query["page"][0])
            self.comment_pages.append(page)
            offset = (page - 1) * 100
            value = self.comments[offset:offset + 100]
            if self.page_response is not None:
                value = self.page_response
            if self.after_comments_read is not None:
                self.after_comments_read()
        else:
            assert argv[5:] == ["--input", "-"]
            payload = json.loads(kwargs["input"])
            self.mutations.append((method, path, payload))
            if path == COMMENT_ENDPOINT:
                assert method == "POST" and set(payload) == {"body"}
                value = comment(max((item["id"] for item in self.comments), default=0) + 1, payload["body"])
                if self.accept_comment:
                    self.comments.append(value)
            else:
                assert method == "POST" and path == f"{ENDPOINT}/assignees"
                assert payload == {"assignees": ["test-owner"]}
                if self.accept_assignment:
                    self.issue["assignees"].append({"login": "test-owner"})
                value = self.issue
            if self.after_write is not None:
                self.after_write(path)
            if path in self.lose_responses:
                self.lose_responses.remove(path)
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0, json.dumps(value).encode("utf-8"))


@pytest.fixture
def remote(monkeypatch):
    transport = GitHubTransport()
    monkeypatch.setattr("shutil.which", lambda name: "fake-gh" if name == "gh" else None)
    monkeypatch.setattr("subprocess.run", transport.run)
    return transport


def publish(source, *, kind="dw", target="DW-L01", report="## Test cases\n1. Launch",
            operation="team-op-42", worker="DW-T01", before_write=None):
    return GitHubWriter().publish_work(
        REPO, 42, report, source, kind, target, operation, worker, before_write=before_write,
    )


def test_work_posts_one_marked_comment_without_changing_source_or_existing_comments(remote):
    original_issue = copy.deepcopy(remote.issue)
    original_comment = copy.deepcopy(remote.comments[0])

    result = publish(_normalize_issue(remote.issue))

    assert result == {
        "url": f"https://github.com/{REPO}/issues/42", "body_applied": True,
        "assignee": "DW-L01", "operation_id": "team-op-42",
        "comment_url": f"https://github.com/{REPO}/issues/42#issuecomment-2",
    }
    assert remote.issue == original_issue
    assert remote.comments == [original_comment, comment(2, COMMENT_BODY)]
    assert remote.mutations == [("POST", COMMENT_ENDPOINT, {"body": COMMENT_BODY})]


def test_work_reconciles_lost_post_and_assignment_responses_without_duplicate_effects(remote):
    source = _normalize_issue(remote.issue)
    remote.lose_responses = {COMMENT_ENDPOINT, f"{ENDPOINT}/assignees"}

    first = publish(source, kind="github", target="test-owner")
    assert publish(source, kind="github", target="test-owner") == first

    assert first["assignee"] == "test-owner"
    assert len(remote.comments) == 2
    assert remote.issue["assignees"] == [{"login": "maintainer"}, {"login": "test-owner"}]
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT, f"{ENDPOINT}/assignees"]


def test_work_matches_owned_comment_on_later_pages_before_posting(remote):
    remote.comments = [comment(number, "Unrelated discussion.") for number in range(1, 102)]
    remote.comments.append(comment(102, COMMENT_BODY))

    result = publish(_normalize_issue(remote.issue))

    assert result["comment_url"].endswith("issuecomment-102")
    assert 2 in remote.comment_pages
    assert remote.mutations == []


def test_work_keeps_reports_from_previous_operations(remote):
    source = _normalize_issue(remote.issue)
    publish(source)
    prior_comments = copy.deepcopy(remote.comments)

    publish(source, report="Review approved with evidence.", worker="DW-L01", target="DW-A01", operation="next-op")

    assert remote.comments[:2] == prior_comments
    assert len(remote.comments) == 3
    assert "<!-- digital-worker:work:v1:next-op -->" in remote.comments[2]["body"]
    assert "DW-L01 work report" in remote.comments[2]["body"]


@pytest.mark.parametrize("worker,target", [
    ("DW-T01", "DW-L01"), ("DW-L01", "DW-A01"), ("DW-A01", "DW-L01"),
    ("DW-A02", "DW-T02"), ("DW-M01", "DW-L01"),
])
def test_all_non_bug_roles_publish_comments(remote, worker, target):
    result = publish(_normalize_issue(remote.issue), worker=worker, target=target)
    assert result["assignee"] == target
    assert f"## {worker} work report" in remote.comments[-1]["body"]
    assert remote.issue["body"] == "Original notes\r\npassword=keep-original-secret\n"


def test_internal_person_handoff_does_not_assign_an_internal_id_on_github(remote):
    result = publish(_normalize_issue(remote.issue), kind="person", target="internal:validator@example.test")
    assert result["assignee"] == "internal:validator@example.test"
    assert "Internal person handoff: `internal:validator@example.test`" in remote.comments[-1]["body"]
    assert remote.issue["assignees"] == [{"login": "maintainer"}]
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT]


@pytest.mark.parametrize("change", [
    {"title": "Changed title"}, {"body": "Changed source notes"}, {"labels": []},
    {"state": "closed"}, {"pull_request": {}}, {"number": 41},
])
def test_work_refuses_a_changed_or_ineligible_source(remote, change):
    source = _normalize_issue(remote.issue)
    remote.issue.update(change)
    with pytest.raises(SourceChanged):
        publish(source)
    assert remote.mutations == []


def test_work_refuses_snapshot_for_another_issue(remote):
    source = _normalize_issue(remote.issue)
    source["number"] = 41
    with pytest.raises(SourceChanged):
        publish(source)
    assert remote.mutations == []


def test_work_rechecks_source_after_comment_listing_before_posting(remote):
    source = _normalize_issue(remote.issue)
    remote.after_comments_read = lambda: remote.issue.update(body="Source edited while listing comments.")
    with pytest.raises(SourceChanged):
        publish(source)
    assert remote.mutations == []


@pytest.mark.parametrize("change", [{"body": "New source notes"}, {"state": "closed"}])
def test_source_change_after_comment_prevents_assignment(remote, change):
    source = _normalize_issue(remote.issue)
    remote.after_write = lambda path: remote.issue.update(change)
    with pytest.raises(SourceChanged):
        publish(source, kind="github", target="test-owner")
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT]


@pytest.mark.parametrize("edited", [
    COMMENT_BODY + "\nMaintainer edited this report.",
    COMMENT_BODY.replace("1. Launch", "2. Different test"),
    COMMENT_BODY.replace("<!-- digital-worker:work:v1:team-op-42 -->", ""),
])
def test_work_refuses_user_edits_to_existing_operation_comment(remote, edited):
    remote.comments.append(comment(2, edited))
    with pytest.raises(SourceChanged, match="comment"):
        publish(_normalize_issue(remote.issue))
    assert remote.comments[-1]["body"] == edited
    assert remote.mutations == []


def test_work_refuses_duplicate_operation_markers_across_all_pages(remote):
    remote.comments = [comment(1, COMMENT_BODY)]
    remote.comments.extend(comment(number, "Unrelated.") for number in range(2, 102))
    remote.comments.append(comment(102, COMMENT_BODY))
    with pytest.raises(SourceChanged, match="comment"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []


def test_work_escapes_embedded_markers_and_redacts_secrets(remote):
    publish(_normalize_issue(remote.issue), report={"markdown": (
        "password=do-not-publish\n<!-- digital-worker:work:v1:spoof -->\n"
        "<!-- digital-worker:normalized-bug:v1:spoof -->\n"
        "Authorization: Bearer abcdefghijklmnop"
    )})
    body = remote.comments[-1]["body"]
    assert "password=[redacted]" in body
    assert "do-not-publish" not in body and "abcdefghijklmnop" not in body
    assert "&lt;!-- digital-worker:work:v1:spoof -->" in body
    assert "&lt;!-- digital-worker:normalized-bug:v1:spoof -->" in body
    assert body.count("<!-- digital-worker:work:") == 2


def test_work_calls_grant_guard_before_each_effect_and_resumes_without_reposting(remote):
    source = _normalize_issue(remote.issue)
    guarded = []

    def guard():
        guarded.append(len(remote.mutations))
        if remote.mutations:
            raise RuntimeError("GitHub grant revoked")

    with pytest.raises(RuntimeError, match="grant revoked"):
        publish(source, kind="github", target="test-owner", before_write=guard)
    assert guarded == [0, 1]
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT]
    publish(source, kind="github", target="test-owner")
    assert len(remote.comments) == 2
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT, f"{ENDPOINT}/assignees"]


def test_denied_initial_grant_prevents_all_mutations(remote):
    def guard():
        raise RuntimeError("GitHub grant revoked")

    with pytest.raises(RuntimeError, match="grant revoked"):
        publish(_normalize_issue(remote.issue), before_write=guard)
    assert remote.mutations == []


def test_work_requires_confirmed_comment_and_retries_without_claiming_success(remote):
    source = _normalize_issue(remote.issue)
    remote.accept_comment = False
    remote.lose_responses = {COMMENT_ENDPOINT}
    with pytest.raises(RuntimeError, match="comment"):
        publish(source)
    remote.accept_comment = True
    assert publish(source)["body_applied"] is True
    assert len(remote.comments) == 2


def test_work_requires_confirmed_additive_assignment(remote):
    remote.accept_assignment = False
    with pytest.raises(RuntimeError, match="assignment"):
        publish(_normalize_issue(remote.issue), kind="github", target="test-owner")
    assert len(remote.comments) == 2
    assert remote.issue["assignees"] == [{"login": "maintainer"}]


def test_work_accepts_existing_github_assignment_case_insensitively(remote):
    remote.issue["assignees"].append({"login": "Test-Owner"})
    result = publish(_normalize_issue(remote.issue), kind="github", target="test-owner")
    assert result["assignee"] == "Test-Owner"
    assert [path for _, path, _ in remote.mutations] == [COMMENT_ENDPOINT]


def test_work_detects_comment_edit_during_assignment(remote):
    source = _normalize_issue(remote.issue)

    def edit_comment(path):
        if path.endswith("/assignees"):
            remote.comments[-1]["body"] += "\nExternal edit."

    remote.after_write = edit_comment
    with pytest.raises(SourceChanged, match="comment"):
        publish(source, kind="github", target="test-owner")


@pytest.mark.parametrize("kind,target", [
    ("dw", "DW-T01"), ("dw", "L01"), ("dw", "DW-INVALID"),
    ("github", "bad--login"), ("github", "--json"),
    ("person", ""), ("person", " \t"), ("person", "a" * 129),
    ("person", "person\nnew line"), ("none", "owner"), ("dw", None),
])
def test_work_validates_recipient_without_writes(remote, kind, target):
    with pytest.raises(ValueError):
        publish(_normalize_issue(remote.issue), kind=kind, target=target)
    assert remote.mutations == []


@pytest.mark.parametrize("options", [
    {"worker": "DW-UNKNOWN"}, {"operation": "bad operation"},
    {"operation": ""}, {"report": "  "}, {"report": {}},
    {"report": "x" * 65_536},
])
def test_work_validates_report_operation_and_worker_without_writes(remote, options):
    with pytest.raises(ValueError):
        publish(_normalize_issue(remote.issue), **options)
    assert remote.mutations == []


@pytest.mark.parametrize("page", [
    {}, ["not a comment"], [{"id": 2, "body": None, "html_url": "https://example.test/comment"}],
    [comment(number, "Comment.") for number in range(1, 102)],
])
def test_work_refuses_unreadable_comment_listing_without_writing(remote, page):
    remote.page_response = page
    with pytest.raises(RuntimeError, match="comment|invalid"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []


def test_work_refuses_oversized_comment_page_without_writing(remote):
    remote.comments = [comment(number, "x" * 11_000) for number in range(1, 101)]
    with pytest.raises(RuntimeError, match="too much data"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []


def test_work_refuses_incomplete_listing_when_comment_page_limit_is_reached(remote):
    remote.comments = [comment(number, "Unrelated.") for number in range(1, 5_002)]
    with pytest.raises(RuntimeError, match="page limit"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []
    assert max(remote.comment_pages) <= 51


def test_work_requires_native_github_cli(remote, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "github.cmd")
    with pytest.raises(RuntimeError, match="Native GitHub"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []
