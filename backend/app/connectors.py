"""Read-only process adapters for the Testing Digital Worker pilot."""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from .issue_content import source_body
from .roles import build_prompt, build_meeting_prompt, build_framework_prompt
from .process_environment import child_environment


OUTPUT_SCHEMA = Path(__file__).with_name("output-schema.json").resolve()
_OUTPUT_LIMIT = 1_048_576
_PAGE_SIZE = 100
_MAX_PAGES = 50
_REPO_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}")
_TOKEN_PATTERN = re.compile(r"\b(?:github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,})\b")
_BEARER_PATTERN = re.compile(r"(?i)(\bbearer[ \t]+)[A-Za-z0-9._~+/=-]{8,}")
_SECRET_PATTERN = re.compile(
    r"(?i)(\b(?:api[_ -]?key|access[_ -]?token|client[_ -]?secret|password|passwd|token)\b['\"]?\s*[:=]\s*)"
    r'''(?!\[redacted\])(?:"[^"\r\n]+"|'[^'\r\n]+'|[^\s,;"'\]}]+)'''
)


def redact(text):
    """Mask common credential forms in source text."""
    text = _TOKEN_PATTERN.sub("[redacted]", text)
    text = _BEARER_PATTERN.sub(r"\1[redacted]", text)
    return _SECRET_PATTERN.sub(r"\1[redacted]", text)


def _redact_payload(payload):
    if isinstance(payload, str):
        return redact(payload)
    if isinstance(payload, dict):
        return {key: _redact_payload(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [_redact_payload(value) for value in payload]
    return payload


def resolve_codex_command():
    executable = shutil.which("codex")
    if not executable:
        return None
    shim = Path(executable)
    if shim.suffix.lower() not in {".cmd", ".bat", ".ps1"}:
        return [executable]
    script = shim.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    local_node = shim.parent / "node.exe"
    node = str(local_node) if local_node.is_file() else shutil.which("node")
    return [node, str(script)] if node and script.is_file() else None


def _terminate_tree(child):
    try:
        if os.name == "nt":
            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(child.pid), "/T", "/F"], shell=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
        else:
            os.killpg(child.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _read_result(output_path):
    try:
        with output_path.open("rb") as output:
            data = output.read(_OUTPUT_LIMIT + 1)
        if len(data) > _OUTPUT_LIMIT:
            raise ValueError
        value = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise RuntimeError("Codex returned unreadable output.") from None
    base_fields = {"summary", "markdown", "missing_information", "evidence"}
    if not isinstance(value, dict) or set(value) not in (base_fields, base_fields | {"team_decision"}):
        raise RuntimeError("Codex returned an invalid result shape.")
    if not all(isinstance(value[key], str) for key in ("summary", "markdown")):
        raise RuntimeError("Codex returned invalid result text.")
    if not all(isinstance(value[key], list) and all(isinstance(item, str) for item in value[key])
               for key in ("missing_information", "evidence")):
        raise RuntimeError("Codex returned invalid result references.")
    if "team_decision" in value:
        decision = value["team_decision"]
        outcomes = {"ready", "approve", "revise", "product_bug", "automation_issue", "flaky",
                    "infrastructure", "unknown", "requirements"}
        if (not isinstance(decision, dict) or set(decision) != {"outcome", "reason"}
                or not isinstance(decision["outcome"], str) or decision["outcome"] not in outcomes
                or not isinstance(decision["reason"], str)):
            raise RuntimeError("Codex returned an invalid team decision.")
    return _redact_payload(value)


class CodexRunner:
    def __init__(self, model="", timeout=600):
        self.model = model
        self.timeout = timeout

    def available(self):
        return resolve_codex_command() is not None

    def run(self, worker_id, payload, framework_notes="", feedback="", cancel_event=None, meeting=False, discovery=False):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Codex run cancelled.")
        executable = resolve_codex_command()
        if executable is None:
            raise RuntimeError("Codex CLI is unavailable.")
        try:
            prompt = (build_framework_prompt(_redact_payload(payload)) if discovery else build_meeting_prompt(worker_id, _redact_payload(payload)) if meeting else
                      build_prompt(worker_id, _redact_payload(payload), redact(framework_notes), redact(feedback)))
            with tempfile.TemporaryDirectory(prefix="dw-codex-") as run_directory:
                output_path = Path(run_directory) / "result.json"
                command = executable + [
                    "-c", "features.shell_tool=false", "-c", 'web_search="disabled"',
                    "-c", 'approval_policy="never"', "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
                    "--skip-git-repo-check", "--sandbox", "read-only", "--output-schema", str(OUTPUT_SCHEMA),
                    "--output-last-message", str(output_path),
                ]
                if self.model:
                    command.extend(["--model", self.model])
                command.append("-")
                process_group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
                child = subprocess.Popen(command, cwd=run_directory, shell=False,
                                         env=child_environment(),
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         **process_group)
                self._communicate(child, prompt.encode("utf-8"), cancel_event)
                if child.returncode != 0:
                    raise RuntimeError("Codex CLI failed. Check CLI authentication and configuration.")
                return _read_result(output_path)
        except (KeyError, OSError, TypeError, ValueError, RecursionError):
            raise RuntimeError("Could not prepare or start Codex CLI.") from None

    def _communicate(self, child, prompt, cancel_event):
        deadline = time.monotonic() + self.timeout
        pending_input = prompt
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Codex run cancelled.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Codex run timed out.")
                try:
                    child.communicate(input=pending_input, timeout=min(remaining, 0.25))
                except subprocess.TimeoutExpired:
                    pending_input = None
                    continue
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("Codex run cancelled.")
                return
        except (RuntimeError, OSError):
            _terminate_tree(child)
            raise


def _normalize_issue(issue):
    limits = {"title": 256, "body": 65_536, "html_url": 2_048, "updated_at": 64}
    values = {key: issue.get(key) for key in limits}
    if values["body"] is None:
        values["body"] = ""
    for key, limit in limits.items():
        if not isinstance(values[key], str) or len(values[key]) > limit:
            raise RuntimeError(f"GitHub issue {key} is invalid or exceeds the supported size.")
    number = issue.get("number")
    labels = issue.get("labels")
    if type(number) is not int or number < 1 or not isinstance(labels, list) or len(labels) > 100:
        raise RuntimeError("GitHub returned invalid issue metadata.")
    names = [label.get("name") if isinstance(label, dict) else None for label in labels]
    if any(not isinstance(name, str) or len(name) > 100 for name in names):
        raise RuntimeError("GitHub returned invalid issue labels.")
    normalized = {"number": number, "title": redact(values["title"]), "body": redact(source_body(values["body"])),
                  "url": values["html_url"], "updated_at": values["updated_at"], "labels": [redact(name) for name in names]}
    created_at = issue.get("created_at")
    if isinstance(created_at, str) and len(created_at) <= 64:
        normalized["created_at"] = created_at
    assignees = issue.get("assignees")
    if isinstance(assignees, list):
        normalized["assignees"] = [
            item["login"] for item in assignees
            if isinstance(item, dict) and isinstance(item.get("login"), str) and len(item["login"]) <= 100
        ]
    issue_type = issue.get('type')
    if isinstance(issue_type, dict) and isinstance(issue_type.get('name'), str):
        normalized['issue_type'] = issue_type['name'][:100]
    return normalized


class GitHubClient:
    def available(self):
        return shutil.which("gh") is not None

    @staticmethod
    def normalize_repo(value):
        """Normalize user input only; adapters still require a strict identifier."""
        message = 'Kho GitHub cần dạng owner/repo hoặc link repo https://github.com/owner/repo.'
        if not isinstance(value, str):
            raise ValueError(message)
        value = value.strip()
        if not value:
            return ''
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError(message)
        try:
            if value.startswith('git@github.com:'):
                repo = value[len('git@github.com:'):].removesuffix('.git')
            elif '://' in value:
                parsed = urlsplit(value)
                valid_transport = (
                    parsed.scheme == 'https' and parsed.username is None and parsed.password is None
                    and parsed.port in (None, 443)
                    or parsed.scheme == 'ssh' and parsed.username == 'git' and parsed.password is None
                    and parsed.port in (None, 22))
                if parsed.hostname != 'github.com' or not valid_transport or not parsed.path.startswith('/'):
                    raise ValueError(message)
                repo = parsed.path[1:].removesuffix('/').removesuffix('.git')
            else:
                repo = value
            return GitHubClient.validate_repo(repo)
        except ValueError:
            raise ValueError(message) from None

    @staticmethod
    def validate_repo(repo):
        if not isinstance(repo, str) or not _REPO_PATTERN.fullmatch(repo) or repo.split("/")[1] in {".", ".."}:
            raise ValueError("Repository must use the owner/repo format.")
        return repo

    @staticmethod
    def validate_login(login):
        # Managed users on github.com include an enterprise suffix: name_code.
        if not isinstance(login, str) or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9_-]{0,37}[A-Za-z0-9])?', login):
            raise ValueError('Invalid GitHub username.')
        return login

    def is_collaborator(self, repo, login):
        """Explicit repository membership; public read access is insufficient."""
        self.validate_repo(repo)
        self.validate_login(login)
        executable = shutil.which('gh')
        if not executable or Path(executable).suffix.lower() in {'.cmd', '.bat', '.ps1'}:
            raise RuntimeError('Native GitHub CLI is unavailable.')
        try:
            process = subprocess.run(
                [executable, 'api', '--hostname', 'github.com', '--method', 'GET',
                 '--include', f'repos/{repo}/collaborators/{login}'],
                shell=False, env=child_environment(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30, check=False)
            if len(process.stdout) > 32768:
                raise ValueError
            first_line = process.stdout.splitlines()[0].decode('ascii')
            if re.fullmatch(r'HTTP/\S+ 204(?: .*)?', first_line) and process.returncode == 0:
                return True
            if re.fullmatch(r'HTTP/\S+ 404(?: .*)?', first_line):
                return False
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            pass
        raise RuntimeError('Could not verify GitHub repository membership.')

    def issues(self, repo):
        self.validate_repo(repo)
        executable = shutil.which("gh")
        if not executable:
            raise RuntimeError("GitHub CLI is unavailable.")
        issues = {}
        for page in range(1, _MAX_PAGES + 2):
            batch = self._page(executable, repo, page)
            if page > _MAX_PAGES and batch:
                raise RuntimeError("GitHub issue listing exceeded the supported page limit.")
            for raw in batch:
                if "pull_request" not in raw:
                    issue = _normalize_issue(raw)
                    issues[issue["number"]] = issue
            if len(batch) < _PAGE_SIZE:
                return list(issues.values())

    def issue(self, repo, number):
        """Read one live source immediately before a recovered local handoff."""
        self.validate_repo(repo)
        if type(number) is not int or number<1:
            raise ValueError('Issue number must be positive.')
        executable=shutil.which('gh')
        if not executable or Path(executable).suffix.lower() in {'.cmd','.bat','.ps1'}:
            raise RuntimeError('Native GitHub CLI is unavailable.')
        try:
            process=subprocess.run([executable,'api','--method','GET',f'repos/{repo}/issues/{number}'],shell=False,
                                   env=child_environment(),
                                   stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30,check=False)
            if process.returncode or len(process.stdout)>_OUTPUT_LIMIT:
                raise RuntimeError('Could not verify the live GitHub source.')
            raw=json.loads(process.stdout)
            if not isinstance(raw,dict):
                raise ValueError
            if raw.get('number')!=number:
                raise ValueError
            if raw.get('state')!='open' or 'pull_request' in raw:
                return None
            return _normalize_issue(raw)
        except (OSError,ValueError,RecursionError,subprocess.TimeoutExpired):
            raise RuntimeError('Could not verify the live GitHub source.') from None

    @staticmethod
    def _page(executable, repo, page):
        command = [executable, "api", "--method", "GET", f"repos/{repo}/issues?state=open&per_page={_PAGE_SIZE}&page={page}"]
        try:
            process = subprocess.run(command, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     env=child_environment(),
                                     stderr=subprocess.DEVNULL, timeout=30, check=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError("GitHub issue listing timed out.") from None
        except OSError:
            raise RuntimeError("Could not start GitHub CLI.") from None
        if process.returncode != 0:
            raise RuntimeError("GitHub issue listing failed. Check CLI authentication and repository access.")
        if len(process.stdout) > 32 * 1024 * 1024:
            raise RuntimeError("GitHub issue page exceeded the supported response size.")
        try:
            batch = json.loads(process.stdout)
        except (ValueError, RecursionError):
            raise RuntimeError("GitHub returned an unreadable issue page.") from None
        if not isinstance(batch, list) or len(batch) > _PAGE_SIZE or not all(isinstance(item, dict) for item in batch):
            raise RuntimeError("GitHub returned an invalid issue page.")
        return batch
