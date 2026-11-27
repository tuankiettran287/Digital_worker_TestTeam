import json
import subprocess

import pytest

from app.connectors import _normalize_issue


REPO = "team/product"
ENDPOINT = f"repos/{REPO}/issues/42"


class FakeGitHub:
    def __init__(self):
        self.issue = {
            "number": 42,
            "state": "open",
            "title": "Crash on launch",
            "body": "First-hand notes\r\n\r\npassword=private-key\n",
            "labels": [{"name": "Bug"}],
            "updated_at": "2026-11-23T12:00:00Z",
            "created_at": "2026-11-23T10:00:00Z",
            "html_url": "https://github.com/team/product/issues/42",
            "assignees": [{"login": "maintainer"}],
        }
        self.mutations = []
        self.lose_response_for = set()
        self.accept_assignment = True
        self.edit_after_patch = False

    def run(self, argv, **kwargs):
        assert argv[:3] == ["fake-gh", "api", "--method"]
        assert kwargs["shell"] is False
        method, path = argv[3:5]
        if method == "GET":
            assert path == ENDPOINT
        else:
            assert argv[5:] == ["--input", "-"]
            payload = json.loads(kwargs["input"])
            self.mutations.append(method)
            if method == "PATCH":
                assert path == ENDPOINT
                assert set(payload) == {"body"}
                self.issue.update(payload)
                if self.edit_after_patch:
                    self.issue["title"] = "Different title"
            else:
                assert method == "POST" and path == f"{ENDPOINT}/assignees"
                assert payload == {"assignees": ["bug-owner"]}
                if self.accept_assignment:
                    self.issue["assignees"].extend({"login": login} for login in payload["assignees"])
            if method in self.lose_response_for:
                self.lose_response_for.remove(method)
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.issue).encode("utf-8"))


@pytest.fixture
def remote(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr("shutil.which", lambda name: "fake-gh" if name == "gh" else None)
    monkeypatch.setattr("subprocess.run", fake.run)
    return fake


def publish(source, *, kind="dw", target="DW-L01", report="## Steps\n1. Launch", operation="op-42"):
    from app.github_write import GitHubWriter

    return GitHubWriter().publish_bug(REPO, 42, report, source, kind, target, operation)


def test_dw_publication_preserves_notes_and_ignores_generated_report_on_sync(remote):
    from app.issue_content import content_fingerprint, source_body

    source = _normalize_issue(remote.issue)
    original = remote.issue["body"]
    result = publish(source)

    assert result == {
        "url": "https://github.com/team/product/issues/42",
        "assignee": "DW-L01",
        "body_applied": True,
        "operation_id": "op-42",
    }
    assert remote.mutations == ["PATCH"]
    assert remote.issue["body"].startswith(original)
    assert "## Steps\n1. Launch" in remote.issue["body"]
    assert "DW-L01" in remote.issue["body"]
    assert source_body(remote.issue["body"]) == original
    remote.issue["body"] += "\n\nNew note from maintainer."
    assert source_body(remote.issue["body"]) == original + "\n\nNew note from maintainer."
    remote.issue["body"] = remote.issue["body"].removesuffix("\n\nNew note from maintainer.")
    remote.issue["updated_at"] = "2026-11-23T12:05:00Z"
    after = _normalize_issue(remote.issue)
    assert after["body"] == "First-hand notes\r\n\r\npassword=[redacted]\n"
    assert after["created_at"] == "2026-11-23T10:00:00Z"
    assert after["assignees"] == ["maintainer"]
    assert content_fingerprint(after) == content_fingerprint(source)


def test_human_retry_confirms_body_and_assignment_without_duplicate_writes(remote):
    source = _normalize_issue(remote.issue)
    remote.lose_response_for = {"PATCH", "POST"}
    result = publish(source, kind="github", target="bug-owner")
    assert result["assignee"] == "bug-owner"
    assert result["body_applied"] is True
    assert publish(source, kind="github", target="bug-owner") == result
    assert remote.mutations == ["PATCH", "POST"]
    assert remote.issue["assignees"] == [{"login": "maintainer"}, {"login": "bug-owner"}]


@pytest.mark.parametrize(
    "change", [{"title": "Different title"}, {"body": "More notes"}, {"labels": []}, {"state": "closed"}, {"pull_request": {}}]
)
def test_publication_refuses_changed_source(remote, change):
    from app.github_write import SourceChanged

    source = _normalize_issue(remote.issue)
    remote.issue.update(change)
    with pytest.raises(SourceChanged):
        publish(source)
    assert remote.mutations == []


def test_publication_refuses_assignment_when_source_changes_after_body_write(remote):
    from app.github_write import SourceChanged

    source = _normalize_issue(remote.issue)
    remote.edit_after_patch = True
    with pytest.raises(SourceChanged):
        publish(source, kind="github", target="bug-owner")
    assert remote.mutations == ["PATCH"]


def test_publication_requires_verified_assignee_presence(remote):
    source = _normalize_issue(remote.issue)
    remote.accept_assignment = False
    with pytest.raises(RuntimeError, match="assignment"):
        publish(source, kind="github", target="bug-owner")
    assert remote.mutations == ["PATCH", "POST"]


def test_revoked_write_grant_after_body_update_prevents_assignment(remote):
    from app.github_write import GitHubWriter

    def before_write():
        if remote.mutations:
            raise RuntimeError("GitHub write grant was revoked.")

    with pytest.raises(RuntimeError, match="grant was revoked"):
        GitHubWriter().publish_bug(
            REPO, 42, "Reproduction", _normalize_issue(remote.issue),
            "github", "bug-owner", "op-42", before_write=before_write,
        )
    assert remote.mutations == ["PATCH"]
    assert remote.issue["assignees"] == [{"login": "maintainer"}]


def test_publication_refuses_a_snapshot_from_a_different_issue(remote):
    from app.github_write import SourceChanged

    source = _normalize_issue(remote.issue)
    source["number"] = 41
    with pytest.raises(SourceChanged):
        publish(source)
    assert remote.mutations == []


def test_new_operation_replaces_only_the_prior_report(remote):
    source = _normalize_issue(remote.issue)
    publish(source)
    remote.issue["body"] += "\n\nMaintainer added more information."
    remote.issue["body"] += "\n\n<!-- digital-worker:normalized-bug:v1:example -->\nAn unfinished marker."
    updated_source = _normalize_issue(remote.issue)
    publish(updated_source, report="Updated reproduction", operation="replacement")
    assert "1. Launch" not in remote.issue["body"]
    assert "Updated reproduction" in remote.issue["body"]
    assert _normalize_issue(remote.issue)["body"] == updated_source["body"]


@pytest.mark.parametrize("kind,target", [("github", "bad--user"), ("github", "--json"), ("dw", "L01"), ("none", "")])
def test_publication_rejects_invalid_targets_without_mutating(remote, kind, target):
    with pytest.raises(ValueError):
        publish(_normalize_issue(remote.issue), kind=kind, target=target)
    assert remote.mutations == []


def test_publication_rejects_reports_that_would_exceed_body_limit(remote):
    remote.issue["body"] = "x" * 65_500
    with pytest.raises(ValueError, match="body"):
        publish(_normalize_issue(remote.issue))
    assert remote.mutations == []
