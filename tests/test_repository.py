"""Repository adapter contracts, using real isolated Git repositories."""

import json
from pathlib import Path
import shutil
import subprocess
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

from app.repository import GitRepository, RepositoryError


REPO = "team/product"
BRANCH = "codex/dw-a01/job-42"


def git(cwd, *args):
    result = subprocess.run([shutil.which("git"), "-c", "core.hooksPath=" + __import__("os").devnull,
                             *args], cwd=cwd, shell=False, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return result.stdout.decode("utf-8").strip()


class Remote:
    """Only replace network calls; checkout/index/commit use the native Git client."""

    def __init__(self, source):
        self.source = source
        self.calls = []
        self.effects = []
        self.remote_sha = None
        self.prs = []
        self.lose_push = False
        self.lose_post = False
        self.pages = None
        self.filter_base = False
        self.comments = []
        self.comment_pages = None
        self.lose_comment = False
        self.lose_ready = False
        self.accept_ready = True
        self.adapter = None

    def __call__(self, argv, **options):
        self.calls.append((argv, options))
        cwd = options.get("cwd")
        if Path(argv[0]).name == "fake-gh":
            if argv[1:3] == ["repo", "clone"]:
                assert argv[3] == REPO
                destination = Path(argv[4])
                git(destination.parent, "clone", "--no-checkout", str(self.source), str(destination))
                git(destination, "remote", "set-url", "origin", "https://github.com/team/product.git")
                self.effects.append("clone")
                return ""
            if argv[1:3] == ["pr", "ready"]:
                assert argv[3:6] == ["7", "--repo", REPO]
                assert argv[6:] in ([], ["--undo"])
                self.effects.append("draft" if "--undo" in argv else "ready")
                if self.accept_ready:
                    self.prs[0]["draft"] = "--undo" in argv
                if self.lose_ready:
                    self.lose_ready = False
                    raise RepositoryError("Lost ready response")
                return ""
            assert argv[1:4] == ["api", "--method", "GET"] or argv[1:4] == ["api", "--method", "POST"]
            method, endpoint = argv[3:5]
            route = urlsplit(endpoint)
            if endpoint == "repos/team/product":
                return json.dumps({"default_branch": "main"})
            if route.path == "repos/team/product/git/ref/heads/" + BRANCH:
                return json.dumps({"ref": "refs/heads/" + BRANCH, "object": {"sha": self.remote_sha}})
            if route.path == "repos/team/product/pulls":
                if method == "GET":
                    query = parse_qs(route.query)
                    assert query["state"] == ["all"]
                    assert query["head"] == ["team:" + BRANCH]
                    if "base" in query:
                        assert query["base"] == ["main"]
                    page = int(query["page"][0])
                    values = self.pages(page) if self.pages else self.prs
                    if self.filter_base and "base" in query:
                        values = [value for value in values if value["base"]["ref"] == query["base"][0]]
                    return json.dumps(values)
                assert argv[5:] == ["--input", "-"]
                payload = json.loads(options["input_data"])
                assert payload["head"] == BRANCH
                assert payload["base"] == "main"
                self.prs.append(self.pr(payload))
                self.effects.append("post")
                if self.lose_post:
                    self.lose_post = False
                    raise RepositoryError("Lost response")
                return json.dumps(self.prs[-1])
            if route.path == "repos/team/product/pulls/7":
                return json.dumps(self.prs[0])
            if route.path == "repos/team/product/issues/7/comments":
                if method == "GET":
                    query = parse_qs(route.query)
                    assert query["per_page"] == ["100"]
                    page = int(query["page"][0])
                    values = self.comment_pages(page) if self.comment_pages else self.comments[(page - 1) * 100:page * 100]
                    return json.dumps(values)
                assert argv[5:] == ["--input", "-"]
                payload = json.loads(options["input_data"])
                assert set(payload) == {"body"}
                identifier = 100 + len(self.comments)
                self.comments.append({"id": identifier, "body": payload["body"],
                                      "html_url": f"https://github.com/{REPO}/pull/7#issuecomment-{identifier}"})
                self.effects.append("comment")
                if self.lose_comment:
                    self.lose_comment = False
                    raise RepositoryError("Lost comment response")
                return json.dumps(self.comments[-1])
            raise AssertionError(endpoint)
        if "ls-remote" in argv:
            return "" if self.remote_sha is None else self.remote_sha + "\trefs/heads/" + BRANCH + "\n"
        if "push" in argv:
            assert "--force" not in argv and not any(arg.startswith("+") for arg in argv)
            ref = argv[-1]
            assert ref.endswith(":refs/heads/" + BRANCH)
            self.remote_sha = ref.split(":")[0]
            for pull in self.prs:
                if pull["head"]["ref"] == BRANCH:
                    pull["head"]["sha"] = self.remote_sha
            self.effects.append("push")
            if self.lose_push:
                self.lose_push = False
                raise RepositoryError("Lost response")
            return ""
        return self.adapter._native(argv, **options)

    def pr(self, payload=None):
        payload = payload or {"title": "Add smoke test", "body": "Verified\n\n<!-- digital-worker:a01:op-42 -->", "draft": False}
        return {"number": 7, "html_url": "https://github.com/team/product/pull/7", "state": "open",
                "title": payload["title"], "body": payload["body"], "draft": payload["draft"],
                "head": {"ref": BRANCH, "sha": self.remote_sha, "repo": {"full_name": REPO}},
                "base": {"ref": "main", "repo": {"full_name": REPO}}}


@pytest.fixture
def local(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-b", "main")
    git(source, "config", "user.name", "Fixture")
    git(source, "config", "user.email", "fixture@example.invalid")
    (source / "tests").mkdir()
    (source / "tests/test_first.py").write_text("assert True\n", encoding="utf-8")
    git(source, "add", "--", "tests/test_first.py")
    git(source, "commit", "-m", "Initial fixture")
    remote = Remote(source)
    original_which = shutil.which
    monkeypatch.setattr("app.repository.shutil.which", lambda name: "fake-gh" if name == "gh" else original_which(name))
    adapter = GitRepository(runner=remote)
    remote.adapter = adapter
    return adapter, remote, tmp_path / "checkout"


def prepared(local):
    adapter, remote, workspace = local
    result = adapter.prepare(REPO, workspace, BRANCH)
    return adapter, remote, workspace, result


def publish(adapter, remote, **changes):
    arguments = {"repo": REPO, "branch": BRANCH, "base_branch": "main", "commit": remote.remote_sha,
                 "title": "Add smoke test", "body": "Verified", "draft": False, "operation_id": "op-42"}
    arguments.update(changes)
    return adapter.publish_pr(**arguments)


def test_prepare_creates_owned_branch_and_resumes_original_base_after_commit(local):
    adapter, remote, workspace, result = prepared(local)
    initial = git(workspace, "rev-parse", "HEAD")
    assert result == {"base_branch": "main", "base_commit": initial, "branch": BRANCH}
    (workspace / "tests/test_second.py").write_text("assert 1 == 1\n", encoding="utf-8")
    committed = adapter.commit(workspace, ["tests/test_second.py"], "Add second test")
    assert committed != initial
    assert adapter.prepare(REPO, workspace, BRANCH) == result
    assert remote.effects == ["clone"]


def test_status_and_diff_report_native_working_tree_and_new_files(local):
    adapter, _, workspace, _ = prepared(local)
    (workspace / "tests/test_first.py").write_text("assert False\n", encoding="utf-8")
    (workspace / "tests/new [test].py").write_text("assert True\n", encoding="utf-8")
    assert adapter.status(workspace) == {"tracked": ["tests/test_first.py"], "untracked": ["tests/new [test].py"]}
    assert "+assert False" in adapter.diff(workspace)
    assert adapter.head(workspace) == git(workspace, "rev-parse", "HEAD")


@pytest.mark.parametrize("mutation", ["origin", "pushurl", "branch", "marker", "base"])
def test_prepare_refuses_unowned_or_changed_checkout_without_resetting(local, mutation):
    adapter, _, workspace, _ = prepared(local)
    (workspace / "tests/test_first.py").write_text("User changes\n", encoding="utf-8")
    if mutation == "origin":
        git(workspace, "remote", "set-url", "origin", "https://github.com/other/repo.git")
    elif mutation == "pushurl":
        git(workspace, "config", "remote.origin.pushurl", "https://github.com/other/repo.git")
    elif mutation == "branch":
        git(workspace, "checkout", "-b", "unrelated")
    elif mutation == "marker":
        (workspace / ".git/digital-worker-a01.json").unlink()
    with pytest.raises(RepositoryError):
        adapter.prepare(REPO, workspace, BRANCH, "different" if mutation == "base" else "")
    assert (workspace / "tests/test_first.py").read_text(encoding="utf-8") == "User changes\n"


def test_prepare_refuses_existing_unowned_directory(local):
    adapter, remote, workspace = local
    workspace.mkdir()
    (workspace / "private.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(RepositoryError):
        adapter.prepare(REPO, workspace, BRANCH)
    assert (workspace / "private.txt").read_text() == "keep"
    assert remote.effects == []


@pytest.mark.parametrize("repo,branch", [("../bad", BRANCH), (REPO, "main"), (REPO, "codex/dw-a01/../evil")])
def test_prepare_rejects_invalid_assignment_before_cloning(local, repo, branch):
    adapter, remote, workspace = local
    with pytest.raises(ValueError):
        adapter.prepare(repo, workspace, branch)
    assert remote.effects == []


def test_commit_stages_only_literal_paths_and_replays_without_duplicate_commit(local):
    adapter, _, workspace, _ = prepared(local)
    (workspace / "tests/new [test].py").write_text("assert True\n", encoding="utf-8")
    (workspace / "tests/other.py").write_text("do not stage", encoding="utf-8")
    sha = adapter.commit(workspace, ["tests/new [test].py"], "Add literal filename")
    assert git(workspace, "show", "--pretty=format:", "--name-only", "HEAD") == "tests/new [test].py"
    assert adapter.status(workspace)["untracked"] == ["tests/other.py"]
    assert adapter.commit(workspace, ["tests/new [test].py"], "Replay") == sha
    assert git(workspace, "rev-list", "--count", "HEAD") == "2"


def test_commit_refuses_unexpected_staged_file(local):
    adapter, _, workspace, _ = prepared(local)
    (workspace / "tests/user.py").write_text("user change", encoding="utf-8")
    (workspace / "tests/approved.py").write_text("approved change", encoding="utf-8")
    git(workspace, "add", "--", "tests/user.py")
    original = adapter.head(workspace)
    with pytest.raises(RepositoryError, match="staged"):
        adapter.commit(workspace, ["tests/approved.py"], "Never commit user file")
    assert adapter.head(workspace) == original
    assert git(workspace, "diff", "--cached", "--name-only") == "tests/user.py"


@pytest.mark.parametrize("path", ["../outside.py", ".git/config", "tests", "C:/outside.py"])
def test_commit_rejects_paths_outside_exact_approved_files(local, path):
    adapter, _, workspace, _ = prepared(local)
    with pytest.raises((ValueError, RepositoryError)):
        adapter.commit(workspace, [path], "Must reject")
    assert git(workspace, "rev-list", "--count", "HEAD") == "1"


def test_commit_disables_hooks_and_signing(local):
    adapter, _, workspace, _ = prepared(local)
    hook = workspace / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 91\n", encoding="utf-8")
    hook.chmod(0o755)
    git(workspace, "config", "commit.gpgsign", "true")
    git(workspace, "config", "gpg.program", "missing-digital-worker-signer")
    (workspace / "tests/test_first.py").write_text("assert 2 == 2\n", encoding="utf-8")
    sha = adapter.commit(workspace, ["tests/test_first.py"], "Safe native commit")
    assert sha == adapter.head(workspace)


def test_push_reconciles_lost_response_and_replays_without_repeat_effect(local):
    adapter, remote, workspace, _ = prepared(local)
    sha = adapter.head(workspace)
    remote.lose_push = True
    assert adapter.push(REPO, workspace, BRANCH, sha) == sha
    assert adapter.push(REPO, workspace, BRANCH, sha) == sha
    assert remote.effects == ["clone", "push"]


def test_push_refuses_existing_different_remote_sha(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = "a" * 40
    with pytest.raises(RepositoryError, match="remote|diverg"):
        adapter.push(REPO, workspace, BRANCH, adapter.head(workspace))
    assert remote.effects == ["clone"]


def test_grant_callback_blocks_each_mutation(local):
    adapter, remote, workspace, _ = prepared(local)
    (workspace / "tests/test_first.py").write_text("assert False\n", encoding="utf-8")
    calls = []

    def grant():
        calls.append("check")
        if len(calls) == 2:
            raise RuntimeError("revoked")

    original = adapter.head(workspace)
    with pytest.raises(RuntimeError, match="revoked"):
        adapter.commit(workspace, ["tests/test_first.py"], "Blocked", before_effect=grant)
    assert adapter.head(workspace) == original
    with pytest.raises(RuntimeError, match="revoked"):
        adapter.push(REPO, workspace, BRANCH, original, before_effect=lambda: (_ for _ in ()).throw(RuntimeError("revoked")))
    assert remote.effects == ["clone"]


def test_cancelled_prepare_never_clones(local):
    adapter, remote, workspace = local
    cancellation = threading.Event()
    cancellation.set()
    with pytest.raises(RuntimeError, match="cancel"):
        adapter.prepare(REPO, workspace, BRANCH, cancel_event=cancellation)
    assert remote.effects == []


def test_pr_reconciles_lost_response_and_reuses_exact_owned_pr(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.lose_post = True
    expected = {"number": 7, "url": "https://github.com/team/product/pull/7", "draft": False,
                "head_sha": remote.remote_sha}
    assert publish(adapter, remote) == expected
    assert publish(adapter, remote) == expected
    assert remote.effects == ["clone", "post"]


@pytest.mark.parametrize("change", ["closed", "stale", "wrong_repo", "wrong_base", "wrong_head", "wrong_marker", "edited", "draft", "ambiguous"])
def test_pr_refuses_closed_stale_ambiguous_or_changed_publication(local, change):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    existing = remote.pr()
    if change == "closed":
        existing["state"] = "closed"
    elif change == "stale":
        existing["head"]["sha"] = "b" * 40
    elif change == "wrong_repo":
        existing["head"]["repo"]["full_name"] = "other/repo"
    elif change == "wrong_base":
        existing["base"]["ref"] = "other"
    elif change == "wrong_head":
        existing["head"]["ref"] = "other"
    elif change == "wrong_marker":
        existing["body"] = "Human authored PR"
    elif change == "edited":
        existing["title"] = "Edited by human"
    elif change == "draft":
        existing["draft"] = True
    remote.prs = [existing, dict(existing, number=8)] if change == "ambiguous" else [existing]
    with pytest.raises(RepositoryError):
        publish(adapter, remote)
    assert remote.effects == ["clone"]


def test_pr_pagination_finds_closed_owned_pr_on_second_page(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    first = [dict(remote.pr(), number=i + 10, body="Another operation") for i in range(100)]
    closed = dict(remote.pr(), state="closed")
    remote.pages = lambda page: first if page == 1 else [closed]
    with pytest.raises(RepositoryError):
        publish(adapter, remote)
    assert remote.effects == ["clone"]


def test_pr_draft_payload_and_grant_are_applied_before_external_mutation(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    observed = []
    result = publish(adapter, remote, draft=True, before_effect=lambda: observed.append(list(remote.effects)))
    assert result["draft"] is True
    assert observed == [["clone"]]
    assert remote.prs[0]["body"] == "Verified\n\n<!-- digital-worker:a01:op-42 -->"


def test_native_transport_bounds_output_and_does_not_expose_it():
    import sys

    adapter = GitRepository(output_limit=1024)
    with pytest.raises(RepositoryError, match="output limit") as error:
        adapter._run([sys.executable, "-c", "import sys; sys.stdout.write('private-data' * 10000)"])
    assert "private-data" not in str(error.value)


def test_native_transport_enforces_timeout():
    import sys
    import time

    started = time.monotonic()
    with pytest.raises(RepositoryError, match="timed out"):
        GitRepository(timeout=0.15)._run([sys.executable, "-c", "import time; time.sleep(60)"])
    assert time.monotonic() - started < 5


def test_native_transport_cancels_owned_process_tree(tmp_path):
    import sys

    cancellation = threading.Event()
    marker = tmp_path / "escaped-child.txt"
    descendant = "import time; from pathlib import Path; time.sleep(1); Path(" + repr(str(marker)) + ").write_text('escaped')"
    command = "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', " + repr(descendant) + "]); time.sleep(60)"
    timer = threading.Timer(0.25, cancellation.set)
    timer.start()
    try:
        with pytest.raises(RepositoryError, match="cancel"):
            GitRepository()._run([sys.executable, "-c", command], cancel_event=cancellation)
    finally:
        timer.cancel()
    threading.Event().wait(1.1)
    assert not marker.exists()


def test_native_transport_sends_json_stdin_and_decodes_utf8():
    import sys

    value = GitRepository()._run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
                                input_data='{"message":"Đã kiểm tra"}'.encode("utf-8"))
    assert json.loads(value) == {"message": "Đã kiểm tra"}


def test_commit_preserves_deleted_file_as_an_exact_change(local):
    adapter, _, workspace, _ = prepared(local)
    (workspace / "tests/test_first.py").unlink()
    sha = adapter.commit(workspace, ["tests/test_first.py"], "Remove obsolete test")
    assert sha == adapter.head(workspace)
    assert git(workspace, "ls-tree", "-r", "--name-only", "HEAD") == ""
    assert adapter.commit(workspace, ["tests/test_first.py"], "Replay deletion") == sha


def test_commit_refuses_symlink_traversal_outside_checkout(local):
    import os

    adapter, _, workspace, _ = prepared(local)
    outside = workspace.parent / "outside"
    outside.mkdir()
    (outside / "escape.py").write_text("never commit", encoding="utf-8")
    try:
        os.symlink(outside, workspace / "tests/linked", target_is_directory=True)
    except OSError:
        pytest.skip("This Windows account cannot create symlinks.")
    with pytest.raises(RepositoryError, match="links|junctions"):
        adapter.commit(workspace, ["tests/linked/escape.py"], "Reject symlink escape")
    assert git(workspace, "rev-list", "--count", "HEAD") == "1"


def test_push_requires_posteffect_confirmation(local):
    adapter, remote, workspace, _ = prepared(local)
    transport = adapter._runner

    def lost_effect(argv, **options):
        if "push" in argv:
            return ""
        return transport(argv, **options)

    adapter._runner = lost_effect
    with pytest.raises(RepositoryError, match="confirm"):
        adapter.push(REPO, workspace, BRANCH, adapter.head(workspace))
    assert remote.remote_sha is None


def test_push_refuses_changed_origin_before_external_mutation(local):
    adapter, remote, workspace, _ = prepared(local)
    git(workspace, "remote", "set-url", "origin", "https://github.com/other/repository.git")
    with pytest.raises(RepositoryError, match="origin"):
        adapter.push(REPO, workspace, BRANCH, adapter.head(workspace))
    assert remote.effects == ["clone"]


def test_pr_refuses_remote_head_mismatch_before_post(local):
    adapter, remote, workspace, _ = prepared(local)
    sha = adapter.head(workspace)
    remote.remote_sha = "c" * 40
    with pytest.raises(RepositoryError, match="branch"):
        publish(adapter, remote, commit=sha)
    assert remote.effects == ["clone"]


def test_pr_revoked_grant_never_posts(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)

    def revoked():
        raise RuntimeError("grant revoked")

    with pytest.raises(RuntimeError, match="grant revoked"):
        publish(adapter, remote, before_effect=revoked)
    assert remote.effects == ["clone"]


def test_pr_bounded_pagination_never_posts_when_history_is_incomplete(local, monkeypatch):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    monkeypatch.setattr("app.repository._MAX_PAGES", 1)
    remote.pages = lambda page: [dict(remote.pr(), number=100 * page + index, body="other") for index in range(100)]
    with pytest.raises(RepositoryError, match="bounds"):
        publish(adapter, remote)
    assert remote.effects == ["clone"]


def test_push_suppresses_configured_follow_tags_using_real_local_remote(local):
    adapter, remote, workspace, _ = prepared(local)
    bare = workspace.parent / "bare-remote.git"
    git(workspace.parent, "init", "--bare", str(bare))
    git(workspace, "config", "push.followTags", "true")
    git(workspace, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "tag", "-a", "v1-private", "-m", "Must stay local")
    network_transport = adapter._runner

    def local_transport(argv, **options):
        if "push" in argv:
            local_argv = [str(bare) if value == "origin" else value for value in argv]
            result = adapter._native(local_argv, **options)
            remote.remote_sha = git(bare, "rev-parse", "refs/heads/" + BRANCH)
            return result
        return network_transport(argv, **options)

    adapter._runner = local_transport
    sha = adapter.head(workspace)
    assert adapter.push(REPO, workspace, BRANCH, sha) == sha
    assert git(bare, "for-each-ref", "--format=%(refname)", "refs/tags") == ""
    assert git(bare, "rev-parse", "refs/heads/" + BRANCH) == sha


def test_native_transport_stops_descendant_after_root_process_exits(tmp_path):
    import sys

    marker = tmp_path / "orphaned-child.txt"
    descendant = "import time; from pathlib import Path; time.sleep(1.6); Path(" + repr(str(marker)) + ").write_text('escaped')"
    command = "import subprocess,sys; subprocess.Popen([sys.executable, '-c', " + repr(descendant) + "])"
    with pytest.raises(RepositoryError, match="output stream"):
        GitRepository()._run([sys.executable, "-c", command])
    threading.Event().wait(1)
    assert not marker.exists()


def test_pr_discovers_edited_base_without_creating_another_operation_pr(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    existing = remote.pr()
    existing["base"]["ref"] = "human-edited-base"
    remote.prs = [existing]
    remote.filter_base = True
    with pytest.raises(RepositoryError):
        publish(adapter, remote)
    assert remote.effects == ["clone"]


def revise(adapter, remote, **changes):
    arguments = {"repo": REPO, "number": 7, "branch": BRANCH, "base_branch": "main", "commit": remote.remote_sha,
                 "report": "Latest checks: pytest passed (exit 0).", "draft": False,
                 "operation_id": "op-42", "revision_id": "review-1"}
    arguments.update(changes)
    return adapter.revise_pr(**arguments)


def test_push_fast_forwards_owned_branch_with_real_bare_remote(local):
    adapter, remote, workspace, _ = prepared(local)
    bare = workspace.parent / "revision-remote.git"
    git(workspace.parent, "init", "--bare", str(bare))
    transport = adapter._runner

    def local_remote(argv, **options):
        if "push" in argv:
            output = adapter._native([str(bare) if item == "origin" else item for item in argv], **options)
            remote.remote_sha = git(bare, "rev-parse", "refs/heads/" + BRANCH)
            remote.effects.append("push")
            return output
        return transport(argv, **options)

    adapter._runner = local_remote
    original = adapter.head(workspace)
    assert adapter.push(REPO, workspace, BRANCH, original) == original
    (workspace / "tests/test_first.py").write_text("assert 2 == 2\n", encoding="utf-8")
    revised = adapter.commit(workspace, ["tests/test_first.py"], "Apply reviewer feedback")
    assert revised != original
    assert adapter.push(REPO, workspace, BRANCH, revised) == revised
    assert adapter.push(REPO, workspace, BRANCH, revised) == revised
    assert git(bare, "rev-parse", "refs/heads/" + BRANCH) == revised
    assert remote.effects == ["clone", "push", "push"]


def test_revision_reuses_same_pr_and_preserves_human_body_and_title(local):
    adapter, remote, workspace, _ = prepared(local)
    adapter.push(REPO, workspace, BRANCH, adapter.head(workspace))
    initial = publish(adapter, remote)
    remote.prs[0]["title"] = "Human edited title"
    remote.prs[0]["body"] += "\n\nHuman review notes must stay."
    preserved = {key: remote.prs[0][key] for key in ("title", "body")}
    (workspace / "tests/test_first.py").write_text("assert 3 == 3\n", encoding="utf-8")
    revised = adapter.commit(workspace, ["tests/test_first.py"], "Implement review")
    adapter.push(REPO, workspace, BRANCH, revised)
    result = revise(adapter, remote)
    assert result == {"number": initial["number"], "url": initial["url"], "draft": False, "head_sha": revised,
                      "comment_url": "https://github.com/team/product/pull/7#issuecomment-100"}
    assert {key: remote.prs[0][key] for key in ("title", "body")} == preserved
    assert len(remote.prs) == 1
    assert remote.effects.count("post") == 1
    assert "Latest checks: pytest passed (exit 0)." in remote.comments[0]["body"]
    assert f"https://github.com/{REPO}/commit/{revised}" in remote.comments[0]["body"]
    assert "<!-- digital-worker:a01-revision:op-42:review-1 -->" in remote.comments[0]["body"]


def test_revision_reconciles_lost_comment_response_and_never_repeats_it(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.prs = [remote.pr()]
    remote.lose_comment = True
    result = revise(adapter, remote)
    assert revise(adapter, remote) == result
    assert remote.effects == ["clone", "comment"]
    assert len(remote.comments) == 1


@pytest.mark.parametrize("mutation", ["closed", "base", "repo", "branch", "commit", "marker", "number"])
def test_revision_refuses_changed_or_unowned_pr_before_comment(local, mutation):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    pull = remote.pr()
    remote.prs = [pull]
    if mutation == "closed":
        pull["state"] = "closed"
    elif mutation == "base":
        pull["base"]["ref"] = "human-edited-base"
    elif mutation == "repo":
        pull["base"]["repo"]["full_name"] = "other/repo"
    elif mutation == "branch":
        pull["head"]["ref"] = "other-branch"
    elif mutation == "commit":
        pull["head"]["sha"] = "d" * 40
    elif mutation == "marker":
        pull["body"] = "Human authored PR without operation ownership"
    elif mutation == "number":
        pull["number"] = 8
    with pytest.raises(RepositoryError):
        revise(adapter, remote)
    assert remote.effects == ["clone"]


@pytest.mark.parametrize("initial_draft,requested_draft,effect", [(True, False, "ready"), (False, True, "draft")])
def test_revision_confirms_requested_ready_or_draft_even_after_lost_response(local, initial_draft, requested_draft, effect):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.prs = [dict(remote.pr(), draft=initial_draft)]
    remote.lose_ready = True
    result = revise(adapter, remote, draft=requested_draft)
    assert result["draft"] is requested_draft
    assert remote.prs[0]["draft"] is requested_draft
    assert revise(adapter, remote, draft=requested_draft) == result
    assert remote.effects == ["clone", "comment", effect]


def test_revision_fails_when_github_does_not_confirm_ready_state(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.prs = [dict(remote.pr(), draft=True)]
    remote.accept_ready = False
    with pytest.raises(RepositoryError, match="draft|ready"):
        revise(adapter, remote)
    assert remote.effects == ["clone", "comment", "ready"]


def test_revision_checks_grant_again_between_comment_and_ready(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.prs = [dict(remote.pr(), draft=True)]

    def grant():
        if "comment" in remote.effects:
            raise RuntimeError("grant revoked")

    with pytest.raises(RuntimeError, match="grant revoked"):
        revise(adapter, remote, before_effect=grant)
    assert remote.effects == ["clone", "comment"]
    assert remote.prs[0]["draft"] is True


def test_revision_scans_all_comment_pages_and_refuses_edited_or_ambiguous_receipt(local):
    adapter, remote, workspace, _ = prepared(local)
    remote.remote_sha = adapter.head(workspace)
    remote.prs = [remote.pr()]
    revise(adapter, remote)
    owned = remote.comments[0]
    humans = [{"id": index + 1000, "body": "Human comment", "html_url": f"https://github.com/{REPO}/pull/7#issuecomment-{index + 1000}"}
              for index in range(100)]
    remote.comments = humans + [owned]
    assert revise(adapter, remote)["comment_url"] == owned["html_url"]
    assert remote.effects == ["clone", "comment"]
    owned["body"] += "\nHuman edited the owned revision comment."
    with pytest.raises(RepositoryError, match="comment|revision"):
        revise(adapter, remote)
    assert remote.effects == ["clone", "comment"]
    remote.comments.append(dict(owned, id=9999, html_url=f"https://github.com/{REPO}/pull/7#issuecomment-9999"))
    with pytest.raises(RepositoryError, match="comment|revision"):
        revise(adapter, remote)
    assert remote.effects == ["clone", "comment"]


def test_prepare_resumes_after_clone_pause_without_reclone_or_overwriting_changes(local):
    adapter, remote, workspace = local
    calls = []

    def pause_after_clone():
        calls.append("grant")
        if len(calls) == 2:
            raise RuntimeError("paused after clone")

    with pytest.raises(RuntimeError, match="paused after clone"):
        adapter.prepare(REPO, workspace, BRANCH, before_effect=pause_after_clone)
    assert remote.effects == ["clone"]
    (workspace / "human-note.txt").write_text("preserve after pause", encoding="utf-8")
    result = adapter.prepare(REPO, workspace, BRANCH)
    assert result["branch"] == BRANCH
    assert adapter.head(workspace) == result["base_commit"]
    assert (workspace / "human-note.txt").read_text(encoding="utf-8") == "preserve after pause"
    assert remote.effects == ["clone"]


def test_prepare_resumes_after_checkout_before_marker_and_preserves_user_edit(local):
    adapter, remote, workspace = local
    calls = []

    def pause_before_marker():
        calls.append("grant")
        if len(calls) == 3:
            raise RuntimeError("paused before marker")

    with pytest.raises(RuntimeError, match="paused before marker"):
        adapter.prepare(REPO, workspace, BRANCH, before_effect=pause_before_marker)
    original = adapter.head(workspace)
    assert git(workspace, "symbolic-ref", "--short", "HEAD") == BRANCH
    (workspace / "tests/test_first.py").write_text("human edit after checkout", encoding="utf-8")
    result = adapter.prepare(REPO, workspace, BRANCH)
    assert result == {"base_branch": "main", "base_commit": original, "branch": BRANCH}
    assert (workspace / "tests/test_first.py").read_text(encoding="utf-8") == "human edit after checkout"
    assert remote.effects == ["clone"]


def test_prepare_never_adopts_existing_checkout_with_a_different_clone_intent(local):
    adapter, remote, workspace = local
    calls = []

    def pause_after_clone():
        calls.append("grant")
        if len(calls) == 2:
            raise RuntimeError("pause")

    with pytest.raises(RuntimeError):
        adapter.prepare(REPO, workspace, BRANCH, before_effect=pause_after_clone)
    intent_path = workspace.with_name("." + workspace.name + ".digital-worker-a01-intent.json")
    intent = json.loads(intent_path.read_text(encoding="utf-8"))
    intent["repo"] = "other/repository"
    intent_path.write_text(json.dumps(intent), encoding="utf-8")
    with pytest.raises(RepositoryError, match="intent|ownership"):
        adapter.prepare(REPO, workspace, BRANCH)
    assert remote.effects == ["clone"]


def test_push_refuses_a_known_divergent_commit_in_real_local_history(local):
    adapter, remote, workspace, result = prepared(local)
    (workspace / "tests/revision.py").write_text("revision assertion", encoding="utf-8")
    revised = adapter.commit(workspace, ["tests/revision.py"], "Own revision")
    git(workspace, "checkout", "-b", "human-side-branch", result["base_commit"])
    (workspace / "tests/human.py").write_text("separate assertion", encoding="utf-8")
    git(workspace, "add", "--", "tests/human.py")
    git(workspace, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "Separate history")
    competing = adapter.head(workspace)
    git(workspace, "checkout", BRANCH)
    remote.remote_sha = competing
    assert git(workspace, "merge-base", revised, competing) == result["base_commit"]
    with pytest.raises(RepositoryError, match="diverged"):
        adapter.push(REPO, workspace, BRANCH, revised)
    assert remote.remote_sha == competing
    assert remote.effects == ["clone"]


def test_prepare_recovers_actual_marker_write_failure_without_reclone(local, monkeypatch):
    import os

    adapter, remote, workspace = local
    original_link = os.link
    fail = [True]

    def link(source, target, **options):
        if Path(target).name == "digital-worker-a01.json" and fail[0]:
            fail[0] = False
            raise PermissionError("Simulated interrupted marker publication")
        return original_link(source, target, **options)

    monkeypatch.setattr("app.repository.os.link", link)
    with pytest.raises(RepositoryError, match="metadata"):
        adapter.prepare(REPO, workspace, BRANCH)
    assert not (workspace / ".git/digital-worker-a01.json").exists()
    (workspace / "human-note.txt").write_text("preserve", encoding="utf-8")
    result = adapter.prepare(REPO, workspace, BRANCH)
    assert result["branch"] == BRANCH
    assert (workspace / "human-note.txt").read_text(encoding="utf-8") == "preserve"
    assert remote.effects == ["clone"]


def test_prepare_preserves_incomplete_owned_clone_in_explicit_hold(local):
    adapter, remote, workspace = local
    transport = adapter._runner
    clone_attempts = []

    def incomplete_clone(argv, **options):
        if argv[1:3] == ["repo", "clone"]:
            clone_attempts.append("clone")
            workspace.mkdir()
            (workspace / "partial.txt").write_text("preserve bytes", encoding="utf-8")
            raise RepositoryError("Interrupted clone")
        return transport(argv, **options)

    adapter._runner = incomplete_clone
    with pytest.raises(RepositoryError, match="Interrupted"):
        adapter.prepare(REPO, workspace, BRANCH)
    with pytest.raises(RepositoryError, match="incomplete|preserved"):
        adapter.prepare(REPO, workspace, BRANCH)
    assert clone_attempts == ["clone"]
    assert (workspace / "partial.txt").read_text(encoding="utf-8") == "preserve bytes"
