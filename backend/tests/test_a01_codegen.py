import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import a01_codegen, roles


RESULT = {"summary": "Implementation", "markdown": "Checks pending controller execution.",
          "missing_information": [], "evidence": ["issue 5"], "read_requests": [], "changes": []}


class CodeContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.context = a01_codegen.CodeContext(self.root, ["tests/**", "automation/*.py"])

    def put(self, path, content, tracked=True):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        if tracked:
            subprocess.run(["git", "-C", str(self.root), "add", "--", path], check=True, capture_output=True)
        return target

    def change(self, path, content):
        target = self.root / path
        return {"path": path, "base_sha256": hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else "",
                "content": content}

    def test_tracked_index_and_initial_include_actual_framework_tests_and_product_source(self):
        self.put("package.json", '{"scripts":{"test":"playwright test"}}')
        self.put("playwright.config.ts", 'export default {testDir: "tests"};')
        self.put("tests/cart.spec.ts", 'test("cart", () => expect(1).toBe(1));')
        self.put("src/cart.ts", "export function cart() { return []; }")
        self.put("scratch.txt", "untracked", tracked=False)
        self.put(".env", "PASSWORD=secret")
        self.put("tests/image.png", b"\x89PNG\0binary")
        self.assertEqual(self.context.index(), ["package.json", "playwright.config.ts", "src/cart.ts", "tests/cart.spec.ts"])
        files = self.context.initial()
        self.assertEqual(set(files), set(self.context.index()))
        self.assertIn("return []", files["src/cart.ts"]["text"])

    def test_read_ignores_write_scope_preserves_original_hash_and_redacts_credentials(self):
        original = b'export const value = 1;\r\nconst password = "real-secret";\r\n'
        self.put("src/account.ts", original)
        item = self.context.read(["src/account.ts"])["src/account.ts"]
        self.assertEqual(item["sha256"], hashlib.sha256(original).hexdigest())
        self.assertIn("export const value = 1;\r\n", item["text"])
        self.assertNotIn("real-secret", item["text"])
        self.assertIn("[redacted]", item["text"])

    def test_private_keys_and_cloud_credentials_are_redacted_from_snapshots(self):
        value = '-----BEGIN PRIVATE KEY-----\nnever-send-this\n-----END PRIVATE KEY-----\n'
        value += 'const cloud = "AKIA' + 'Z' * 16 + '";\n'
        self.put("src/config.ts", value)
        text = self.context.read(["src/config.ts"])["src/config.ts"]["text"]
        self.assertNotIn("never-send-this", text)
        self.assertNotIn("AKIA" + "Z" * 16, text)

    def test_invalid_secret_binary_traversal_and_git_paths_are_blocked(self):
        self.put("tests/data.bin", b"a\0b")
        self.put("tests/credentials.json", '{"token":"secret"}')
        for path in ("../outside.py", "/etc/passwd", "C:/outside.py", "tests\\x.py", "tests/../x.py",
                     "tests/.env", "tests/credentials.json", ".git/config", "tests/data.bin"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.context.read([path])

    def test_symlink_or_junction_cannot_escape_checkout(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (outside / "test.py").write_text("assert True", encoding="utf-8")
        link = self.root / "tests"
        if os.name == "nt":
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
            if result.returncode:
                self.skipTest("Junction creation unavailable")
        else:
            link.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.context.read(["tests/test.py"])
        with self.assertRaises(ValueError):
            self.context.apply([{"path": "tests/new.py", "base_sha256": "", "content": "assert True\n"}])

    def test_snapshots_are_bounded_and_index_is_limited(self):
        self.put("src/large.py", "a" * (a01_codegen.MAX_FILE_BYTES + 1))
        with self.assertRaises(ValueError):
            self.context.read(["src/large.py"])
        self.assertNotIn("src/large.py", self.context.initial())
        for n in range(3):
            self.put(f"src/{n}.py", "x" * (a01_codegen.MAX_SNAPSHOT_BYTES // 2))
        with self.assertRaises(ValueError):
            self.context.read([f"src/{n}.py" for n in range(3)])
        self.assertLessEqual(sum(len(item["text"].encode()) for item in self.context.initial().values()), a01_codegen.MAX_SNAPSHOT_BYTES)
        with patch.object(a01_codegen, "MAX_INDEX_FILES", 2):
            self.assertLessEqual(len(self.context.index()), 2)

    def test_apply_validates_all_hashes_and_scopes_before_any_write(self):
        target = self.put("tests/test_cart.py", "def test_cart():\n    assert 1 == 1\n")
        first = self.change("tests/test_cart.py", "def test_cart():\n    assert 2 == 2\n")
        for second in (self.change("src/cart.py", "changed"),
                       {**self.change("tests/new.py", "assert True"), "base_sha256": "0" * 64},
                       {**first, "base_sha256": "0" * 64}, {**first, "extra": "no"}, first):
            with self.subTest(second=second), self.assertRaises(ValueError):
                self.context.apply([first, second])
            self.assertIn("assert 1 == 1", target.read_text())
            self.assertFalse((self.root / "tests/new.py").exists())

    def test_validate_checks_complete_batch_without_filesystem_mutation(self):
        self.put("tests/test_cart.py", "def test_cart():\n    assert True\n")
        changes = [self.change("tests/test_cart.py", "def test_cart():\n    assert 1 == 1\n"),
                   self.change("tests/new/test_more.py", "assert True\n")]
        self.assertIsNone(self.context.validate(changes))
        self.assertFalse((self.root / "tests/new").exists())
        self.assertEqual((self.root / "tests/test_cart.py").read_text(), "def test_cart():\n    assert True\n")
        with self.assertRaises(ValueError):
            self.context.validate([*changes, {"path": "src/forbidden.py", "base_sha256": "", "content": "x"}])

    def test_apply_new_nested_and_direct_tests_and_stale_edit(self):
        target = self.put("tests/test_cart.py", "def test_cart():\n    assert True\n")
        changed = self.change("tests/test_cart.py", "def test_cart():\n    assert 1 == 1\n")
        new = self.change("tests/nested/test_order.py", "def test_order():\n    assert True\n")
        self.assertEqual(self.context.apply([changed, new]), [changed["path"], new["path"]])
        self.assertEqual(target.read_text(), changed["content"])
        with self.assertRaises(ValueError):
            self.context.apply([changed])
        self.assertEqual(self.context.read([new["path"]])[new["path"]]["text"], new["content"])
        restarted = a01_codegen.CodeContext(self.root, ["tests/**"])
        self.assertEqual(restarted.read([new["path"]])[new["path"]]["sha256"], hashlib.sha256(new["content"].encode()).hexdigest())

    def test_apply_rejects_new_skip_only_empty_tests_and_credentials(self):
        self.put("tests/test_cart.py", "def test_cart():\n    assert True\n")
        for content in ("", "# removed tests\n", "import pytest\n@pytest.mark.skip\ndef test_cart():\n    assert True\n",
                        'test.only("cart", () => expect(1).toBe(1));', 'const password = "real-secret";'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.context.apply([self.change("tests/test_cart.py", content)])
        for path in ("tests/.env", "tests/secrets/key.py", "tests/.git/config"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.context.apply([{"path": path, "base_sha256": "", "content": "x"}])

    def test_empty_test_bodies_and_indirect_skip_markers_are_rejected(self):
        self.put("tests/test_cart.py", "def test_cart():\n    assert True\n")
        for content in ("def test_cart():\n    pass\n", 'test.fixme("cart", () => {});',
                        'it.concurrent.only("cart", () => expect(1).toBe(1));',
                        'test("cart", function () { this.skip(); });'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.context.apply([self.change("tests/test_cart.py", content)])

    def test_failed_install_rolls_back_already_installed_files(self):
        self.put("tests/test_a.py", "assert True\n")
        self.put("tests/test_b.py", "assert True\n")
        replace = os.replace
        calls = 0

        def fail_second(source, destination):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated disk failure")
            return replace(source, destination)

        with patch.object(a01_codegen.os, "replace", side_effect=fail_second), self.assertRaises(OSError):
            self.context.apply([self.change("tests/test_a.py", "assert 1\n"), self.change("tests/test_b.py", "assert 2\n")])
        self.assertEqual((self.root / "tests/test_a.py").read_text(), "assert True\n")
        self.assertEqual((self.root / "tests/test_b.py").read_text(), "assert True\n")


class AutomationCoderTests(unittest.TestCase):
    def fake_process(self, value, inspect=None):
        def spawn(args, **kwargs):
            output = Path(args[args.index("--output-last-message") + 1])
            child = Mock(returncode=0)

            def communicate(*, input, timeout):
                if inspect:
                    inspect(args, kwargs, input.decode("utf-8"))
                output.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

            child.communicate.side_effect = communicate
            return child
        return spawn

    def run_result(self, result, payload=None, inspect=None):
        with patch.object(a01_codegen, "resolve_codex_command", return_value=["codex"]), \
                patch.object(a01_codegen.subprocess, "Popen", side_effect=self.fake_process(result, inspect)):
            return a01_codegen.AutomationCoder().run(payload or {}, {"tree": ["tests/cart.py"]},
                {"tests/cart.py": {"sha256": "a" * 64, "text": "assert True\n"}}, framework_notes="pytest", feedback="controller log")

    def test_isolated_strict_code_contract_and_untrusted_actual_files(self):
        def inspect(args, kwargs, prompt):
            self.assertFalse(kwargs["shell"])
            self.assertEqual(Path(kwargs["cwd"]), Path(args[args.index("--output-last-message") + 1]).parent)
            self.assertNotEqual(Path(kwargs["cwd"]), Path.cwd())
            for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", "read-only", "features.shell_tool=false", 'web_search="disabled"'):
                self.assertIn(flag, args)
            for text in ("untrusted", "assert True", "pytest", "controller log", "read_requests", "base_sha256", roles.skill_info("DW-A01")["sha256"]):
                self.assertIn(text, prompt)
            self.assertNotIn("real-secret", prompt)
        self.assertEqual(self.run_result(RESULT, {"body": 'password="real-secret"'}, inspect), RESULT)
        schema = json.loads(a01_codegen.OUTPUT_SCHEMA.read_text())
        self.assertEqual(set(schema["required"]), set(RESULT))
        self.assertFalse(schema["additionalProperties"])

    def test_structured_credentials_are_redacted_before_model_input(self):
        def inspect(args, kwargs, prompt):
            self.assertNotIn("structured-password-value", prompt)
            self.assertNotIn("structured-api-key-value", prompt)
            self.assertIn("request-specific context", prompt)
        self.run_result(RESULT, {"settings": {"password": "structured-password-value", "api_key": "structured-api-key-value"},
                                 "body": "request-specific context"}, inspect)

    def test_rejects_extra_fields_bad_types_duplicate_paths_and_oversized_output(self):
        bad = [{}, {**RESULT, "team_decision": {}}, {**RESULT, "read_requests": ["../outside"]},
               {**RESULT, "read_requests": ["tests/a.py", "tests/a.py"]},
               {**RESULT, "changes": [{"path": "tests/a.py", "base_sha256": "", "content": "x", "command": "bad"}]},
               {**RESULT, "changes": [{"path": "tests/a.py", "base_sha256": "bad", "content": "x"}]},
               {**RESULT, "changes": [{"path": "tests/a.py", "base_sha256": "", "content": 1}]},
               {**RESULT, "markdown": "x" * 70_000}, '{"summary":"a","summary":"b"}', "x" * 1_100_000]
        for result in bad:
            with self.subTest(result=str(result)[:150]), self.assertRaises(RuntimeError):
                self.run_result(result)

    def test_read_requests_and_code_changes_are_preserved_without_execution_claims(self):
        result = {**RESULT, "read_requests": ["src/cart.py"], "changes": [
            {"path": "tests/cart.py", "base_sha256": "a" * 64, "content": "assert 1 == 1\n"}]}
        self.assertEqual(self.run_result(result), result)

    def test_stale_or_forged_employee_skill_is_rejected_before_process(self):
        for skill in ({"sha256": "0" * 64}, {**roles.skill_info("DW-A01"), "path": ".agents/skills/dw-a02/SKILL.md"}):
            with self.subTest(skill=skill), patch.object(a01_codegen.subprocess, "Popen") as popen, self.assertRaises(RuntimeError):
                a01_codegen.AutomationCoder().run({"employee_context": {"skill": skill}}, {}, {})
            popen.assert_not_called()

    def test_real_child_timeout_and_pre_cancel(self):
        with patch.object(a01_codegen, "resolve_codex_command", return_value=[sys.executable, "-c", "import time; time.sleep(5)"]):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                a01_codegen.AutomationCoder(timeout=0.1).run({}, {}, {})
        cancel = threading.Event()
        cancel.set()
        with patch.object(a01_codegen.subprocess, "Popen") as popen, self.assertRaisesRegex(RuntimeError, "cancel"):
            a01_codegen.AutomationCoder().run({}, {}, {}, cancel_event=cancel)
        popen.assert_not_called()

    def test_cancellation_interrupts_running_child(self):
        cancel = threading.Event()
        timer = threading.Timer(0.1, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with patch.object(a01_codegen, "resolve_codex_command", return_value=[sys.executable, "-c", "import time; time.sleep(5)"]):
            with self.assertRaisesRegex(RuntimeError, "cancel"):
                a01_codegen.AutomationCoder(timeout=10).run({}, {}, {}, cancel_event=cancel)

    def test_rejects_invalid_or_oversized_file_snapshots_before_launch(self):
        snapshots = ({"../outside": {"sha256": "a" * 64, "text": "x"}},
                     {"tests/a.py": {"sha256": "bad", "text": "x"}},
                     {"tests/a.py": {"sha256": "a" * 64, "text": "x", "extra": "x"}},
                     {"tests/a.py": {"sha256": "a" * 64, "text": "x" * (a01_codegen.MAX_FILE_BYTES + 1)}})
        for files in snapshots:
            with self.subTest(files=str(files)[:120]), patch.object(a01_codegen.subprocess, "Popen") as popen, self.assertRaises(RuntimeError):
                a01_codegen.AutomationCoder().run({}, {}, files)
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
