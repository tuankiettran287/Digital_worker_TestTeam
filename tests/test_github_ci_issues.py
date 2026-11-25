"""CI issue publication through a fake GitHub native transport."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from app.github_write import SourceChanged
from app.repository import GitRepository, RepositoryError


REPO = "team/product"
ISSUES = f"repos/{REPO}/issues"
RUN_URL = f"https://github.com/{REPO}/actions/runs/123"
OPERATION = "ci-operation-42"
MARKER = f"<!-- digital-worker:ci-issue:v1:{OPERATION} -->"
REPORT = "The checkout failed after submitting the form."
TITLE = "Checkout submission fails"
SOURCE = {"repo": REPO, "id": 123, "attempt": 2, "head_sha": "a" * 40, "url": RUN_URL}


def issue(number, **fields):
    url = f"https://api.github.com/{ISSUES}/{number}"
    return {
        "id": 1_000 + number, "number": number, "url": url,
        "repository_url": f"https://api.github.com/repos/{REPO}",
        "html_url": f"https://github.com/{REPO}/issues/{number}",
        "state": "open", "title": TITLE, "body": None, "assignees": [], "labels": [],
        "updated_at": "2026-11-25T00:00:00Z", **fields,
    }


class Remote:
    def __init__(self):
        self.issues = {}
        self.listing = None
        self.raw_listing = None
        self.events = []
        self.intent = ""
        self.create_error = None
        self.assignment_allowed = True

    def record_intent(self, state):
        self.intent = state
        self.events.append(("intent", state))

    def authorize(self):
        self.events.append(("authorize", self.intent))

    def __call__(self, argv, **options):
        assert argv[:5] == ["fake-gh", "api", "--hostname", "github.com", "--method"]
        method, endpoint = argv[5:7]
        route = urlsplit(endpoint)
        self.events.append((method, endpoint))
        if method == "GET":
            assert len(argv) == 7
            assert options["input_data"] is None
            if route.path == ISSUES:
                query = parse_qs(route.query)
                page = int(query.pop("page")[0])
                assert query == {"state": ["all"], "per_page": ["100"]}
                if self.raw_listing is not None:
                    return self.raw_listing
                if self.listing is not None:
                    value = self.listing(page)
                else:
                    value = list(self.issues.values())[(page - 1) * 100:page * 100]
            else:
                assert route.path.startswith(ISSUES + "/")
                value = self.issues[int(route.path.rsplit("/", 1)[1])]
        else:
            assert method == "POST"
            assert argv[7:] == ["--input", "-"]
            payload = json.loads(options["input_data"])
            if route.path == ISSUES:
                assert self.intent == "posting"
                assert set(payload) == {"title", "body"}
                if self.create_error == "not applied":
                    raise RepositoryError("token=irrelevant-transport-code")
                number = max(self.issues, default=0) + 1
                value = issue(number, **payload)
                self.issues[number] = value
                if self.create_error == "response lost":
                    raise RepositoryError("token=irrelevant-transport-code")
            else:
                assert route.path.startswith(ISSUES + "/") and route.path.endswith("/assignees")
                number = int(route.path.split("/")[-2])
                value = self.issues[number]
                if self.assignment_allowed:
                    value["assignees"] = [{"login": login.lower()} for login in payload["assignees"]]
                else:
                    raise RepositoryError("GitHub was unavailable during assignment.")
        return json.dumps(value)


@pytest.fixture
def remote(monkeypatch):
    from app import github_ci_issues

    monkeypatch.setattr("app.repository.shutil.which", lambda _: "fake-gh")
    fake = Remote()
    return github_ci_issues.GitHubCIIssues(repository=GitRepository(runner=fake, timeout=30)), fake


def publish(adapter, fake, **changes):
    arguments = {
        "repo": REPO, "title": TITLE, "report": {"markdown": REPORT}, "source": SOURCE,
        "target_kind": "dw", "target": "DW-L01", "operation_id": OPERATION,
        "before_write": fake.authorize, "creation_state": fake.intent, "record_intent": fake.record_intent,
    }
    arguments.update(changes)
    return adapter.publish_bug(**arguments)


def test_recovers_single_issue_after_create_response_is_lost(remote):
    adapter, fake = remote
    fake.create_error = "response lost"
    result = publish(adapter, fake)
    assert {key: value for key, value in result.items() if key != "issue_source"} == {
        "url": f"https://github.com/{REPO}/issues/1", "number": 1, "body_applied": True,
        "assignee": "DW-L01", "operation_id": OPERATION,
    }
    assert result["issue_source"]["number"] == 1
    assert RUN_URL in result["issue_source"]["body"]
    assert fake.events[1:4] == [("authorize", ""), ("intent", "posting"), ("POST", ISSUES)]
    assert fake.events[-1] == ("GET", f"{ISSUES}/1")
    assert len(fake.issues) == 1
    assert MARKER in fake.issues[1]["body"]


def test_restart_reconciles_issue_on_later_page_without_posting(remote):
    adapter, fake = remote
    publish(adapter, fake)
    existing = fake.issues[1]
    fake.listing = lambda page: [issue(n) for n in range(2, 102)] if page == 1 else [existing]
    fake.events.clear()
    result = publish(adapter, fake)
    assert result["number"] == 1
    assert [method for method, _ in fake.events] == ["GET", "GET", "GET"]


def test_no_visible_issue_with_persisted_intent_stays_read_only(remote):
    adapter, fake = remote
    fake.create_error = "not applied"
    for _ in range(2):
        with pytest.raises(RuntimeError, match="reconcil") as caught:
            publish(adapter, fake)
        assert "irrelevant-transport-code" not in str(caught.value)
    assert fake.events.count(("POST", ISSUES)) == 1
    assert fake.issues == {}


@pytest.mark.parametrize("conflict", ["edited", "title", "closed", "multiple", "pull request", "foreign"])
def test_conflicting_marker_prevents_creating_or_assigning_an_issue(remote, conflict):
    adapter, fake = remote
    publish(adapter, fake)
    existing = fake.issues[1]
    if conflict == "edited":
        existing["body"] += "\nEdited by someone else."
    elif conflict == "title":
        existing["title"] = "Different title"
    elif conflict == "closed":
        existing["state"] = "closed"
    elif conflict == "multiple":
        fake.issues[2] = issue(2, body=existing["body"])
    elif conflict == "pull request":
        existing["pull_request"] = {}
    else:
        existing["html_url"] = "https://github.com/another/product/issues/1"
    fake.events.clear()
    with pytest.raises(SourceChanged):
        publish(adapter, fake)
    assert all(method == "GET" for method, _ in fake.events)


def test_retries_assignee_after_confirming_previously_created_issue(remote):
    adapter, fake = remote
    fake.assignment_allowed = False
    with pytest.raises(RuntimeError, match="confirm.*assign"):
        publish(adapter, fake, target_kind="github", target="Dev-Team")
    assert len(fake.issues) == 1
    assert fake.issues[1]["assignees"] == []
    fake.assignment_allowed = True
    result = publish(adapter, fake, target_kind="github", target="Dev-Team")
    assert result["assignee"] == "Dev-Team"
    assert result["issue_source"]["assignees"] == ["dev-team"]
    assert fake.events.count(("POST", ISSUES)) == 1
    assert fake.events.count(("POST", f"{ISSUES}/1/assignees")) == 2


@pytest.mark.parametrize("change", [
    {"repo": "unknown/product"}, {"id": True}, {"id": 0}, {"attempt": "2"}, {"attempt": 0},
    {"head_sha": "a" * 39}, {"url": RUN_URL + "?token=private-value"},
    {"url": "https://github.com/team/product/actions/runs/999"},
])
def test_rejects_invalid_ci_source_before_using_transport(remote, change):
    adapter, fake = remote
    with pytest.raises((ValueError, SourceChanged)):
        publish(adapter, fake, source={**SOURCE, **change})
    assert fake.events == []


def test_redacts_report_and_title_and_escapes_user_operation_marker(remote):
    adapter, fake = remote
    publish(adapter, fake, title="Failure password=not-for-github",
            report=f"token=a-private-token\n{MARKER}\n<!-- digital-worker:normalized-bug:v1:{OPERATION} -->",
            source={**SOURCE, "name": "token=untrusted-source-field"})
    published = fake.issues[1]
    assert published["title"] == "Failure password=[redacted]"
    body = published["body"]
    assert "token=[redacted]" in body
    assert "private-token" not in body and "untrusted-source-field" not in body
    assert body.count(MARKER) == 1
    assert body.count(f"<!-- digital-worker:normalized-bug:v1:{OPERATION} -->") == 1
    assert RUN_URL in body and "attempt 2" in body and SOURCE["head_sha"] in body


def test_requires_durable_intent_before_first_post(remote):
    adapter, fake = remote
    with pytest.raises((RuntimeError, ValueError), match="intent"):
        publish(adapter, fake, record_intent=None)
    assert fake.issues == {}
    assert ("POST", ISSUES) not in fake.events


def test_failed_create_preflight_leaves_intent_empty_for_retry(remote):
    adapter, fake = remote

    def authorize():
        raise PermissionError("CI publication authority was revoked.")

    with pytest.raises(PermissionError):
        publish(adapter, fake, before_write=authorize)
    assert fake.intent == ""
    assert ("POST", ISSUES) not in fake.events
    assert publish(adapter, fake)["number"] == 1


def test_authority_rechecked_before_remote_assignment(remote):
    adapter, fake = remote

    def authorize():
        if fake.issues:
            assert fake.intent == "posting"
            raise PermissionError("CI publication authority was revoked.")

    with pytest.raises(PermissionError):
        publish(adapter, fake, before_write=authorize, target_kind="github", target="Dev-Team")
    assert len(fake.issues) == 1
    assert ("POST", f"{ISSUES}/1/assignees") not in fake.events


def test_full_pagination_limit_does_not_treat_partial_listing_as_absence(remote):
    adapter, fake = remote
    fake.listing = lambda page: [issue(number) for number in range((page - 1) * 100 + 1, page * 100 + 1)]
    with pytest.raises(RuntimeError, match="page limit"):
        publish(adapter, fake)
    assert ("POST", ISSUES) not in fake.events


def test_same_title_without_operation_marker_does_not_own_publication(remote):
    adapter, fake = remote
    fake.issues[1] = issue(1, body="Independent report with the same title.")
    assert publish(adapter, fake)["number"] == 2
    assert fake.issues[1]["body"] == "Independent report with the same title."


def test_duplicate_json_body_cannot_hide_an_operation_marker(remote):
    adapter, fake = remote
    fake.raw_listing = f'[{{"number":9,"body":{json.dumps(MARKER)},"body":null}}]'
    with pytest.raises(RuntimeError, match="metadata"):
        publish(adapter, fake)
    assert ("POST", ISSUES) not in fake.events


def test_publication_deadline_is_shared_across_listing_pages(remote, monkeypatch):
    adapter, fake = remote
    tick = [0]
    monkeypatch.setattr("app.github_ci_issues.monotonic", lambda: tick[0], raising=False)

    def slow_listing(page):
        tick[0] += 61
        return [issue(number) for number in range((page - 1) * 100 + 1, page * 100 + 1)]

    fake.listing = slow_listing
    with pytest.raises(RuntimeError, match="timed out"):
        publish(adapter, fake)
    assert len(fake.events) == 2
    assert fake.intent == ""


def test_expired_preflight_leaves_no_creation_intent(remote, monkeypatch):
    adapter, fake = remote
    tick = [0]
    monkeypatch.setattr("app.github_ci_issues.monotonic", lambda: tick[0], raising=False)

    def slow_preflight():
        tick[0] += 120

    with pytest.raises(RuntimeError, match="timed out"):
        publish(adapter, fake, before_write=slow_preflight)
    assert fake.intent == ""
    assert ("POST", ISSUES) not in fake.events
