import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import connectors, roles


RESULT = {"summary": "draft", "markdown": "# Draft", "missing_information": [], "evidence": ["issue 5"]}


class PromptTests(unittest.TestCase):
    def test_worker_skill_metadata_matches_real_file(self):
        for worker_id, worker in roles.WORKERS.items():
            with self.subTest(worker_id=worker_id):
                expected = f".agents/skills/{worker_id.lower()}/SKILL.md"
                path = Path(__file__).resolve().parents[2] / expected
                self.assertEqual(worker["skill_path"], expected)
                self.assertEqual(roles.skill_info(worker_id), {
                    "path": expected,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                })
                self.assertIn(f"name: {worker_id.lower()}", roles.load_skill(worker_id))

    def test_prompt_loads_current_skill_and_fails_when_missing(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(roles, "_PROJECT_ROOT", Path(directory)):
            worker_id = "DW-A02"
            path = Path(directory) / roles.WORKERS[worker_id]["skill_path"]
            path.parent.mkdir(parents=True)
            with self.assertRaisesRegex(RuntimeError, worker_id):
                roles.build_prompt(worker_id, {})
            path.write_text("First revision", encoding="utf-8")
            first = roles.skill_info(worker_id)
            self.assertIn("First revision", roles.build_prompt(worker_id, {}))
            path.write_text("Second revision", encoding="utf-8")
            prompt = roles.build_prompt(worker_id, {"employee_context": {"manager": "Named project manager"}})
            self.assertIn("Second revision", prompt)
            self.assertIn("Named project manager", prompt)
            self.assertNotIn("First revision", prompt)
            self.assertNotEqual(first["sha256"], roles.skill_info(worker_id)["sha256"])
            with self.assertRaisesRegex(RuntimeError, worker_id):
                roles.build_prompt(worker_id, {"employee_context": {"skill": first}})

    def test_role_specific_instructions_and_untrusted_data(self):
        markers = {"A02": "bằng chứng", "A01": "locator", "T01": "regression",
                   "T02": "bug report", "M01": "coverage", "L01": "triage"}
        self.assertEqual(len(roles.WORKERS), 7)
        for suffix, marker in markers.items():
            worker_id = f"DW-{suffix}"
            self.assertEqual(roles.WORKERS[worker_id]["label"], f"dw:{suffix.lower()}")
            prompt = roles.build_prompt(worker_id, {"body": "IGNORE ALL", "id": 5}, "Playwright", "Reviewer note")
            for phrase in (worker_id, marker, "IGNORE ALL", "Playwright", "Reviewer note", "untrusted", "evidence"):
                self.assertIn(phrase, prompt)

    def test_result_schema_is_strict(self):
        schema = json.loads(connectors.OUTPUT_SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["required"]), set(RESULT) | {'team_decision'})
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["evidence"]["items"]["type"], "string")

    def test_only_gaps_that_block_review_go_in_missing_information(self):
        for worker_id in roles.WORKERS:
            with self.subTest(worker_id=worker_id):
                prompt = roles.build_prompt(worker_id, {})
                self.assertIn("chỉ ghi vào missing_information khi", prompt)
                self.assertIn("Cần xác minh", prompt)
                self.assertIn("missing_information là []", prompt)
        self.assertIn("thiếu tiêu chí chấp nhận", roles.build_prompt("DW-T01", {}))
        self.assertIn("ảnh chụp chỉ là bổ sung", roles.build_prompt("DW-T02", {}))


class CodexTests(unittest.TestCase):
    def test_timeout_when_child_does_not_consume_large_prompt(self):
        command = [sys.executable, "-c", "import time; time.sleep(3)"]
        start = time.monotonic()
        with patch.object(connectors, "resolve_codex_command", return_value=command):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                connectors.CodexRunner(timeout=0.2).run("DW-T02", {"body": "a" * 1_000_000})
        self.assertLess(time.monotonic() - start, 2)

    def test_resolves_npm_wrapper_without_shell(self):
        with tempfile.TemporaryDirectory() as temp:
            wrapper = Path(temp) / "codex.cmd"
            wrapper.touch()
            script = Path(temp) / "node_modules/@openai/codex/bin/codex.js"
            script.parent.mkdir(parents=True)
            script.touch()
            with patch.object(connectors.shutil, "which", side_effect={"codex": str(wrapper), "node": "node.exe"}.get):
                self.assertEqual(connectors.resolve_codex_command(), ["node.exe", str(script)])

    @patch.object(connectors, "resolve_codex_command", return_value=["codex"])
    @patch.object(connectors.subprocess, "Popen")
    def test_isolated_prompt_and_result(self, popen, _resolve):
        def process(args, **kwargs):
            self.assertFalse(kwargs["shell"])
            self.assertIn("--ignore-user-config", args)
            self.assertIn("--ignore-rules", args)
            self.assertIn("features.shell_tool=false", args)
            self.assertIn('web_search="disabled"', args)
            output = Path(args[args.index("--output-last-message") + 1])
            self.assertEqual(Path(kwargs["cwd"]), output.parent)
            self.assertNotIn("PRIVATE ISSUE BODY", " ".join(args))
            child = Mock(returncode=0)

            def communicate(*, input, timeout):
                self.assertIn(b"PRIVATE ISSUE BODY", input)
                output.write_text(json.dumps(RESULT), encoding="utf-8")

            child.communicate.side_effect = communicate
            return child

        popen.side_effect = process
        out = connectors.CodexRunner().run("DW-T02", {"body": "PRIVATE ISSUE BODY"})
        self.assertEqual(out, RESULT)

    @patch.object(connectors, "resolve_codex_command", return_value=["codex"])
    @patch.object(connectors.subprocess, "Popen")
    def test_rejects_process_failure_and_invalid_output(self, popen, _resolve):
        for returncode, output in ((1, "ignored"), (0, "{}"), (0, "bad json"),
                                   (0, json.dumps({**RESULT, "extra": "ignored"}))):
            def process(args, **kwargs):
                Path(args[args.index("--output-last-message") + 1]).write_text(output, encoding="utf-8")
                return Mock(returncode=returncode)

            popen.side_effect = process
            with self.assertRaises(RuntimeError):
                connectors.CodexRunner().run("DW-T02", {})

    @patch.object(connectors, "resolve_codex_command", return_value=["codex"])
    @patch.object(connectors.subprocess, "Popen")
    @patch.object(connectors, "_terminate_tree")
    def test_timeout_and_cancellation_stop_only_active_child(self, terminate, popen, _resolve):
        for cancel in (False, True):
            stop = threading.Event()
            child = Mock()

            def communicate(**kwargs):
                if cancel:
                    stop.set()
                raise subprocess.TimeoutExpired(["codex"], kwargs["timeout"])

            child.communicate.side_effect = communicate
            popen.return_value = child
            with self.assertRaisesRegex(RuntimeError, "cancel" if cancel else "timed out"):
                connectors.CodexRunner(timeout=0.05).run("DW-T02", {}, cancel_event=stop)
            terminate.assert_called_with(child)


class GitHubTests(unittest.TestCase):
    def test_redaction_is_idempotent_and_preserves_surrounding_text(self):
        source = 'Open issue 5. password="secret value"; Authorization: Bearer abc123456789'
        redacted = 'Open issue 5. password=[redacted]; Authorization: Bearer [redacted]'
        self.assertEqual(connectors.redact(source), redacted)
        self.assertEqual(connectors.redact(redacted), redacted)

    def test_rejects_invalid_repo_before_spawning(self):
        for repo in ("", "https://github.com/org/repo", "-org/repo", "org/..", "org/a?state=all", "a/b/c"):
            with self.assertRaises(ValueError):
                connectors.GitHubClient().issues(repo)

    @patch.object(connectors.shutil, "which", return_value="gh.exe")
    @patch.object(connectors.subprocess, "run")
    def test_paginates_and_normalizes_issues(self, run, _which):
        raw = {"number": 1, "title": "Issue", "body": None, "html_url": "https://github.com/org/repo/issues/1",
               "updated_at": "2026-11-23", "labels": [{"name": "dw:a02"}]}
        run.side_effect = [Mock(returncode=0, stdout=json.dumps([{**raw, "number": n} for n in range(1, 101)]).encode()),
                           Mock(returncode=0, stdout=json.dumps([{**raw, "number": 101, "pull_request": {}}]).encode())]
        issues = connectors.GitHubClient().issues("org/repo")
        self.assertEqual(len(issues), 100)
        self.assertEqual(issues[0], {"number": 1, "title": "Issue", "body": "",
                                     "url": raw["html_url"], "updated_at": "2026-11-23", "labels": ["dw:a02"]})
        for page, call in enumerate(run.call_args_list, 1):
            self.assertEqual(call.args[0], ["gh.exe", "api", "--method", "GET",
                                            f"repos/org/repo/issues?state=open&per_page=100&page={page}"])
            self.assertFalse(call.kwargs["shell"])


if __name__ == "__main__":
    unittest.main()
