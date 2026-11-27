"""Native Git and GitHub publication for isolated A01 workspaces.

Only controller-supplied paths and refs reach Git. Network mutations are
reconciled from remote state before a retry can create another effect.
"""

import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import threading
import time
import uuid
from urllib.parse import quote, urlencode

from .connectors import GitHubClient, _terminate_tree, redact
from .issue_content import OPERATION_ID


_MARKER_FILE = "digital-worker-a01.json"
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_BRANCH_PREFIX = "codex/dw-a01/"
_PAGE_SIZE = 100
_MAX_PAGES = 50
_MAX_BODY = 65_536


class RepositoryError(RuntimeError):
    """A repository effect could not be safely confirmed."""


class RepositoryCancelled(RepositoryError):
    """Repository work was cancelled before its next effect."""


class _WindowsJob:
    """Own descendants even if their original parent exits before cancellation."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                        ("PerJobUserTimeLimit", ctypes.c_longlong), ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.SetInformationJobObject.restype = wintypes.BOOL
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise RepositoryError("Could not create a repository process job.")
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise RepositoryError("Could not configure the repository process job.")

    def attach_and_resume(self, child):
        import ctypes
        from ctypes import wintypes

        if not self.kernel.AssignProcessToJobObject(self.handle, int(child._handle)):
            raise RepositoryError("Could not own the repository process tree.")
        native = ctypes.WinDLL("ntdll")
        native.NtResumeProcess.argtypes = [wintypes.HANDLE]
        native.NtResumeProcess.restype = ctypes.c_long
        if native.NtResumeProcess(int(child._handle)) != 0:
            raise RepositoryError("Could not start the owned repository process tree.")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class GitRepository:
    def __init__(self, *, runner=None, timeout=120, output_limit=4_194_304):
        if not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 3600:
            raise ValueError("Repository timeout must be between zero and 3600 seconds.")
        if type(output_limit) is not int or not 1024 <= output_limit <= 32 * 1024 * 1024:
            raise ValueError("Repository output limit is invalid.")
        self._runner = runner or self._native
        self.timeout = timeout
        self.output_limit = output_limit

    @staticmethod
    def _cancel(cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise RepositoryCancelled("Repository operation cancelled.")

    def _effect(self, cancel_event, before_effect):
        self._cancel(cancel_event)
        if before_effect is not None:
            before_effect()
        self._cancel(cancel_event)

    @staticmethod
    def _executable(name):
        executable = shutil.which(name)
        if not executable or Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
            raise RepositoryError(f"Native {name} executable is unavailable.")
        return executable

    def _run(self, argv, *, cwd=None, input_data=None, cancel_event=None):
        self._cancel(cancel_event)
        value = self._runner(argv, cwd=cwd, input_data=input_data, cancel_event=cancel_event,
                             timeout=self.timeout, output_limit=self.output_limit)
        if not isinstance(value, str) or len(value.encode("utf-8")) > self.output_limit:
            raise RepositoryError("Repository command returned excessive or invalid output.")
        return value

    @staticmethod
    def _native(argv, *, cwd=None, input_data=None, cancel_event=None, timeout=120,
                output_limit=4_194_304):
        """Run one native process with bounded pipes and cancellable descendants."""
        GitRepository._cancel(cancel_event)
        from app.process_environment import child_environment
        environment = child_environment()
        for key in list(environment):
            if key.startswith("GIT_") and key not in {"GIT_SSH", "GIT_SSH_COMMAND"}:
                environment.pop(key, None)
        environment.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never",
                            "GH_PROMPT_DISABLED": "1", "GH_HOST": "github.com", "GIT_CONFIG_COUNT": "6",
                            "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull,
                            "GIT_CONFIG_KEY_1": "commit.gpgSign", "GIT_CONFIG_VALUE_1": "false",
                            "GIT_CONFIG_KEY_2": "tag.gpgSign", "GIT_CONFIG_VALUE_2": "false",
                            "GIT_CONFIG_KEY_3": "credential.interactive", "GIT_CONFIG_VALUE_3": "false",
                            "GIT_CONFIG_KEY_4": "maintenance.auto", "GIT_CONFIG_VALUE_4": "false",
                            "GIT_CONFIG_KEY_5": "gc.auto", "GIT_CONFIG_VALUE_5": "0"})
        job = _WindowsJob() if os.name == "nt" else None
        # Start suspended on Windows so no descendant can be created before its
        # process is assigned to our kill-on-close job. POSIX owns a new session.
        process_options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW | 0x4} if job is not None else {"start_new_session": True}
        child = None
        try:
            child = subprocess.Popen(argv, cwd=cwd, shell=False,
                                     stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     env=environment, **process_options)
            if job is not None:
                job.attach_and_resume(child)
        except (OSError, RepositoryError):
            if job is not None:
                job.close()
            if child is not None:
                _terminate_tree(child)
            raise RepositoryError("Could not start the native repository command.") from None
        output = bytearray()
        overflow = threading.Event()
        read_failed = threading.Event()

        def read_output():
            try:
                while True:
                    block = child.stdout.read(8192)
                    if not block:
                        return
                    remaining = output_limit - len(output)
                    output.extend(block[:remaining])
                    if len(block) > remaining:
                        overflow.set()
                        return
            except (OSError, ValueError):
                read_failed.set()

        def write_input():
            try:
                child.stdin.write(input_data)
                child.stdin.close()
            except (OSError, ValueError):
                pass

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        if input_data is not None:
            threading.Thread(target=write_input, daemon=True).start()
        deadline = time.monotonic() + timeout
        try:
            while child.poll() is None:
                GitRepository._cancel(cancel_event)
                if overflow.is_set():
                    raise RepositoryError("Repository command exceeded its output limit.")
                if time.monotonic() >= deadline:
                    raise RepositoryError("Repository command timed out.")
                overflow.wait(0.05)
            reader.join(timeout=1)
            if reader.is_alive():
                raise RepositoryError("Repository command left an unclosed output stream.")
            GitRepository._cancel(cancel_event)
            if overflow.is_set() or read_failed.is_set():
                raise RepositoryError("Repository command exceeded its output limit or returned invalid data.")
            if child.returncode:
                raise RepositoryError("Native repository command failed.")
            return output.decode("utf-8", errors="strict")
        except RepositoryError:
            _terminate_tree(child)
            raise
        except (OSError, UnicodeError):
            _terminate_tree(child)
            raise RepositoryError("Repository command returned invalid text.") from None
        finally:
            if job is not None:
                job.close()
            if child.poll() is None:
                _terminate_tree(child)
            reader.join(timeout=1)
            if not reader.is_alive():
                child.stdout.close()

    def _git(self, workspace, *arguments, cancel_event=None):
        argv = [self._executable("git"), "--literal-pathspecs", "-c", "core.hooksPath=" + os.devnull,
                "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *arguments]
        return self._run(argv, cwd=workspace, cancel_event=cancel_event)

    def _api(self, method, endpoint, payload=None, cancel_event=None):
        argv = [self._executable("gh"), "api", "--method", method, endpoint]
        data = None
        if payload is not None:
            argv.extend(["--input", "-"])
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw = self._run(argv, input_data=data, cancel_event=cancel_event)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            raise RepositoryError("GitHub returned unreadable repository metadata.") from None

    @staticmethod
    def _ref(value, *, owned=False):
        if (not isinstance(value, str) or not 1 <= len(value) <= 240
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", value)
                or ".." in value or any(not part or part.startswith(".") or part.endswith((".", ".lock")) for part in value.split("/"))):
            raise ValueError("Repository branch is invalid.")
        if owned and (not value.startswith(_BRANCH_PREFIX)
                      or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value[len(_BRANCH_PREFIX):])):
            raise ValueError("A01 must use its assigned codex/dw-a01 job branch.")
        return value

    @staticmethod
    def _sha(value):
        if not isinstance(value, str) or not _SHA.fullmatch(value):
            raise RepositoryError("Repository commit SHA is invalid.")
        return value

    @staticmethod
    def _safe_path(path):
        path = Path(os.path.abspath(path))
        for candidate in (path, *path.parents):
            try:
                attributes = candidate.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                raise RepositoryError("Repository workspace path cannot be inspected.") from None
            if stat.S_ISLNK(attributes.st_mode) or getattr(attributes, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise RepositoryError("Repository workspace cannot traverse links or junctions.")
        return path

    def _checkout(self, workspace, cancel_event=None):
        workspace = self._safe_path(workspace)
        metadata = self._safe_path(workspace / ".git")
        if not workspace.is_dir() or not metadata.is_dir():
            raise RepositoryError("An isolated native Git checkout is required.")
        top = self._git(workspace, "rev-parse", "--show-toplevel", cancel_event=cancel_event).strip()
        if os.path.normcase(os.path.abspath(top)) != os.path.normcase(str(workspace)):
            raise RepositoryError("The checkout does not own this workspace.")
        return workspace

    @staticmethod
    def _origin_matches(url, repo):
        patterns = (r"https://github\.com/([^/]+/[^/]+)", r"git@github\.com:([^/]+/[^/]+)",
                    r"ssh://git@github\.com/([^/]+/[^/]+)")
        for pattern in patterns:
            match = re.fullmatch(pattern, url)
            if match and match[1].removesuffix(".git").lower() == repo.lower():
                return True
        return False

    def _origin(self, workspace, repo, cancel_event=None):
        for arguments in (("remote", "get-url", "--all", "origin"),
                          ("remote", "get-url", "--push", "--all", "origin")):
            urls = self._git(workspace, *arguments, cancel_event=cancel_event).splitlines()
            if len(urls) != 1 or not self._origin_matches(urls[0], repo):
                raise RepositoryError("The checkout origin does not match the assigned GitHub repository.")

    def _owned(self, workspace, repo=None, branch=None, base_branch="", cancel_event=None):
        workspace = self._checkout(workspace, cancel_event)
        marker_path = self._safe_path(workspace / ".git" / _MARKER_FILE)
        try:
            with marker_path.open("rb") as handle:
                raw = handle.read(16_385)
            if len(raw) > 16_384:
                raise ValueError
            marker = json.loads(raw)
            if (not isinstance(marker, dict) or set(marker) != {"version", "repo", "branch", "base_branch", "base_commit"}
                    or marker["version"] != 1):
                raise ValueError
            GitHubClient.validate_repo(marker["repo"])
            self._ref(marker["branch"], owned=True)
            self._ref(marker["base_branch"])
            self._sha(marker["base_commit"])
        except (OSError, ValueError, TypeError, RecursionError):
            raise RepositoryError("The checkout has no valid A01 ownership marker.") from None
        if ((repo is not None and marker["repo"].lower() != repo.lower())
                or (branch is not None and marker["branch"] != branch)
                or (base_branch and marker["base_branch"] != base_branch)):
            raise RepositoryError("The checkout ownership or base branch changed.")
        self._origin(workspace, marker["repo"], cancel_event)
        current = self._git(workspace, "symbolic-ref", "--quiet", "HEAD", cancel_event=cancel_event).strip()
        if current != "refs/heads/" + marker["branch"]:
            raise RepositoryError("The checkout is no longer on its assigned job branch.")
        common = self._git(workspace, "merge-base", marker["base_commit"], "HEAD", cancel_event=cancel_event).strip()
        if common != marker["base_commit"]:
            raise RepositoryError("The checkout no longer descends from its recorded base commit.")
        return workspace, marker

    def _intent_path(self, workspace):
        return self._safe_path(workspace.with_name("." + workspace.name + ".digital-worker-a01-intent.json"))

    def _read_intent(self, workspace, repo, branch, base_branch):
        path = self._intent_path(workspace)
        if not path.exists():
            return None
        try:
            with path.open("rb") as handle:
                raw = handle.read(16_385)
            if len(raw) > 16_384:
                raise ValueError
            value = json.loads(raw)
            if (not isinstance(value, dict)
                    or set(value) != {"version", "repo", "workspace", "branch", "base_branch", "base_commit", "phase"}
                    or type(value["version"]) is not int or value["version"] != 1
                    or value["phase"] not in {"cloning", "checkout", "complete"}
                    or not isinstance(value["workspace"], str)
                    or os.path.normcase(value["workspace"]) != os.path.normcase(str(workspace))):
                raise ValueError
            GitHubClient.validate_repo(value["repo"])
            self._ref(value["branch"], owned=True)
            self._ref(value["base_branch"])
            if value["phase"] == "cloning":
                if value["base_commit"] != "":
                    raise ValueError
            else:
                self._sha(value["base_commit"])
            if (value["repo"].lower() != repo.lower() or value["branch"] != branch
                    or (base_branch and value["base_branch"] != base_branch)):
                raise ValueError
        except (OSError, ValueError, TypeError, RecursionError, RepositoryError):
            raise RepositoryError("The workspace clone intent does not match this assignment.") from None
        return value

    def _write_record(self, path, value, *, exclusive=False):
        """Atomically persist our own metadata without following a link."""
        path = self._safe_path(path)
        temporary = self._safe_path(path.with_name(path.name + ".tmp-" + uuid.uuid4().hex))
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                json.dump(value, handle)
                handle.flush()
                os.fsync(handle.fileno())
            if exclusive:
                # Hard-link creation atomically refuses an existing target on
                # both Windows and POSIX; no incomplete final marker is visible.
                os.link(temporary, path)
            else:
                os.replace(temporary, path)
        except OSError:
            raise RepositoryError("Could not record A01 checkout ownership metadata.") from None
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def prepare(self, repo, workspace, branch, base_branch="", cancel_event=None, before_effect=None):
        GitHubClient.validate_repo(repo)
        self._ref(branch, owned=True)
        if not isinstance(base_branch, str):
            raise ValueError("Repository base branch must be text.")
        if base_branch:
            self._ref(base_branch)
        self._cancel(cancel_event)
        workspace = self._safe_path(workspace)
        marker_path = self._safe_path(workspace / ".git" / _MARKER_FILE)
        if workspace.exists() and marker_path.exists():
            _, marker = self._owned(workspace, repo, branch, base_branch, cancel_event)
            prior_intent = self._read_intent(workspace, repo, branch, marker["base_branch"])
            if prior_intent is not None and prior_intent["phase"] != "complete":
                if prior_intent["base_commit"] not in {"", marker["base_commit"]}:
                    raise RepositoryError("The completed checkout no longer matches its clone intent.")
                prior_intent.update({"base_commit": marker["base_commit"], "phase": "complete"})
                self._write_record(self._intent_path(workspace), prior_intent)
            return {key: marker[key] for key in ("base_branch", "base_commit", "branch")}
        intent = self._read_intent(workspace, repo, branch, base_branch)
        if workspace.exists() and (intent is None or intent["phase"] == "complete"):
            raise RepositoryError("The existing checkout has no valid pending A01 ownership intent.")
        if intent is not None:
            if intent["phase"] == "complete":
                raise RepositoryError("The completed A01 checkout is missing; its ownership history was preserved.")
            base_branch = intent["base_branch"]
        if not base_branch:
            metadata = self._api("GET", f"repos/{repo}", cancel_event=cancel_event)
            if not isinstance(metadata, dict):
                raise RepositoryError("GitHub returned invalid repository metadata.")
            base_branch = metadata.get("default_branch")
            self._ref(base_branch)
        if not workspace.exists():
            workspace.parent.mkdir(parents=True, exist_ok=True)
            self._effect(cancel_event, before_effect)
            if intent is None:
                intent = {"version": 1, "repo": repo.lower(), "workspace": str(workspace), "branch": branch,
                          "base_branch": base_branch, "base_commit": "", "phase": "cloning"}
                self._write_record(self._intent_path(workspace), intent, exclusive=True)
            self._run([self._executable("gh"), "repo", "clone", repo, str(workspace), "--", "--no-checkout"],
                      cwd=workspace.parent, cancel_event=cancel_event)
        try:
            workspace = self._checkout(workspace, cancel_event)
        except RepositoryCancelled:
            raise
        except RepositoryError:
            raise RepositoryError("The owned clone is incomplete or ambiguous; its files were preserved for inspection.") from None
        self._origin(workspace, repo, cancel_event)
        base_ref = intent["base_commit"] or "refs/remotes/origin/" + base_branch
        base_commit = self._sha(self._git(workspace, "rev-parse", "--verify", "--end-of-options",
                                         base_ref + "^{commit}", cancel_event=cancel_event).strip())
        if intent["phase"] == "cloning":
            intent.update({"base_commit": base_commit, "phase": "checkout"})
            self._write_record(self._intent_path(workspace), intent)
        current = self._git(workspace, "symbolic-ref", "--quiet", "HEAD", cancel_event=cancel_event).strip()
        if current == "refs/heads/" + branch:
            common = self._git(workspace, "merge-base", base_commit, "HEAD", cancel_event=cancel_event).strip()
            if common != base_commit:
                raise RepositoryError("The pending owned checkout no longer descends from its recorded base.")
        else:
            default = self._git(workspace, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", cancel_event=cancel_event).strip()
            prefix = "refs/remotes/origin/"
            if not default.startswith(prefix) or current != "refs/heads/" + default[len(prefix):]:
                raise RepositoryError("The pending checkout changed branches; its files were preserved.")
            default_sha = self._git(workspace, "rev-parse", "--verify", default, cancel_event=cancel_event).strip()
            if self._git(workspace, "rev-parse", "--verify", "HEAD", cancel_event=cancel_event).strip() != default_sha:
                raise RepositoryError("The pending checkout's initial branch changed; its commits were preserved.")
            references = self._git(workspace, "for-each-ref", "--format=%(refname)%00%(objectname)",
                                   "refs/heads/" + branch, cancel_event=cancel_event).splitlines()
            existing = [line.split("\0", 1)[1] for line in references if line.startswith("refs/heads/" + branch + "\0")]
            if existing and existing != [base_commit]:
                raise RepositoryError("The pending job branch changed; its commits were preserved.")
            self._effect(cancel_event, before_effect)
            if existing:
                self._git(workspace, "checkout", "--no-track", branch, cancel_event=cancel_event)
            else:
                self._git(workspace, "checkout", "--no-track", "-b", branch, base_commit, cancel_event=cancel_event)
        marker = {"version": 1, "repo": repo.lower(), "branch": branch,
                  "base_branch": base_branch, "base_commit": base_commit}
        self._effect(cancel_event, before_effect)
        marker_path = self._safe_path(workspace / ".git" / _MARKER_FILE)
        self._write_record(marker_path, marker, exclusive=True)
        intent["phase"] = "complete"
        self._write_record(self._intent_path(workspace), intent)
        return {key: marker[key] for key in ("base_branch", "base_commit", "branch")}

    def status(self, workspace):
        workspace = self._checkout(workspace)
        raw = self._git(workspace, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
        tracked, untracked = [], []
        for item in raw.split("\0"):
            if not item:
                continue
            if len(item) < 4 or item[2] != " ":
                raise RepositoryError("Git returned an invalid working-tree status.")
            (untracked if item[:2] == "??" else tracked).append(item[3:])
        return {"tracked": sorted(set(tracked)), "untracked": sorted(set(untracked))}

    def diff(self, workspace):
        workspace = self._checkout(workspace)
        return self._git(workspace, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "HEAD", "--")

    def head(self, workspace):
        workspace = self._checkout(workspace)
        return self._sha(self._git(workspace, "rev-parse", "--verify", "HEAD").strip())

    def _staged(self, workspace, cancel_event=None):
        value = self._git(workspace, "diff", "--cached", "--name-only", "--no-renames", "-z", "--", cancel_event=cancel_event)
        return set(filter(None, value.split("\0")))

    def commit(self, workspace, paths, message, cancel_event=None, before_effect=None):
        workspace, _ = self._owned(workspace, cancel_event=cancel_event)
        if not isinstance(paths, list) or not 1 <= len(paths) <= 256:
            raise ValueError("Commit requires an explicit bounded file list.")
        approved = set()
        for value in paths:
            if (not isinstance(value, str) or not value or len(value) > 4096 or "\\" in value or ":" in value or "\0" in value
                    or PurePosixPath(value).is_absolute() or any(part in {"", ".", ".."} or part.lower() == ".git" for part in value.split("/"))):
                raise ValueError("Commit paths must be exact files inside the checkout.")
            target = self._safe_path(workspace / value)
            if target.is_dir():
                raise ValueError("Commit paths cannot name directories.")
            approved.add(value)
        if (not isinstance(message, str) or not message.strip() or len(message) > 8192 or "\0" in message):
            raise ValueError("Commit message is invalid.")
        if not self._staged(workspace, cancel_event).issubset(approved):
            raise RepositoryError("Unexpected staged files prevent this commit.")
        tracked = set(filter(None, self._git(workspace, "ls-files", "-z", "--", *sorted(approved),
                                            cancel_event=cancel_event).split("\0")))
        # A replay can include a deletion already present in HEAD: Git no longer
        # knows that path and `git add` would reject it. Existing files and index
        # entries are the only paths that still need staging.
        stage_paths = [value for value in sorted(approved) if (workspace / value).exists() or value in tracked]
        if stage_paths:
            self._effect(cancel_event, before_effect)
            self._git(workspace, "add", "--", *stage_paths, cancel_event=cancel_event)
        staged = self._staged(workspace, cancel_event)
        if not staged.issubset(approved):
            raise RepositoryError("Unexpected staged files prevent this commit.")
        if not staged:
            return self.head(workspace)
        self._effect(cancel_event, before_effect)
        self._git(workspace, "-c", "user.name=Digital Worker", "-c", "user.email=digital-worker@users.noreply.github.com",
                  "commit", "--no-gpg-sign", "--no-verify", "-m", redact(message), cancel_event=cancel_event)
        return self.head(workspace)

    def _remote_head(self, workspace, branch, cancel_event=None):
        raw = self._git(workspace, "ls-remote", "--heads", "origin", "refs/heads/" + branch, cancel_event=cancel_event).strip()
        if not raw:
            return None
        lines = raw.splitlines()
        fields = lines[0].split("\t")
        if len(lines) != 1 or len(fields) != 2 or fields[1] != "refs/heads/" + branch:
            raise RepositoryError("Git returned ambiguous remote branch metadata.")
        return self._sha(fields[0])

    def push(self, repo, workspace, branch, commit, cancel_event=None, before_effect=None):
        GitHubClient.validate_repo(repo)
        self._ref(branch, owned=True)
        self._sha(commit)
        workspace, _ = self._owned(workspace, repo, branch, cancel_event=cancel_event)
        if self.head(workspace) != commit:
            raise RepositoryError("The local branch no longer matches the requested commit.")
        remote = self._remote_head(workspace, branch, cancel_event)
        if remote == commit:
            return commit
        if remote is not None:
            try:
                ancestor = self._git(workspace, "merge-base", remote, commit, cancel_event=cancel_event).strip()
            except RepositoryCancelled:
                raise
            except RepositoryError:
                raise RepositoryError("The remote job branch diverged from the requested commit.") from None
            if ancestor != remote:
                raise RepositoryError("The remote job branch diverged from the requested commit.")
        self._effect(cancel_event, before_effect)
        error = None
        try:
            self._git(workspace, "-c", "remote.origin.mirror=false", "push", "--porcelain", "--no-verify",
                      "--no-follow-tags", "--recurse-submodules=no", "origin", commit + ":refs/heads/" + branch,
                      cancel_event=cancel_event)
        except RepositoryError as failure:
            error = failure
        # Read even after cancellation/transport loss: the push may already exist.
        if self._remote_head(workspace, branch) == commit:
            return commit
        if error is not None:
            raise error
        raise RepositoryError("GitHub did not confirm the pushed branch commit.")

    def _github_head(self, repo, branch, commit, cancel_event=None):
        value = self._api("GET", f"repos/{repo}/git/ref/heads/{quote(branch, safe='/')}", cancel_event=cancel_event)
        if (not isinstance(value, dict) or value.get("ref") != "refs/heads/" + branch
                or not isinstance(value.get("object"), dict) or value["object"].get("sha") != commit):
            raise RepositoryError("The GitHub branch no longer matches the requested commit.")

    def _existing_pr(self, repo, branch, base_branch, commit, title, body, draft, cancel_event=None):
        matches, seen = [], set()
        for page in range(1, _MAX_PAGES + 2):
            # Discover all bases for this exact owned head. Filtering by base
            # would hide a PR whose base a reviewer edited, allowing a second
            # PR for an operation that already has a durable effect.
            query = urlencode({"state": "all", "head": repo.split("/")[0] + ":" + branch,
                               "per_page": _PAGE_SIZE, "page": page})
            values = self._api("GET", f"repos/{repo}/pulls?{query}", cancel_event=cancel_event)
            if not isinstance(values, list) or len(values) > _PAGE_SIZE or (page > _MAX_PAGES and values):
                raise RepositoryError("GitHub pull request listing exceeded its bounds.")
            for value in values:
                if not isinstance(value, dict) or type(value.get("number")) is not int or value["number"] < 1 or value["number"] in seen:
                    raise RepositoryError("GitHub returned invalid or repeated pull requests.")
                seen.add(value["number"])
                matches.append(value)
            if len(values) < _PAGE_SIZE:
                break
        if len(matches) > 1:
            raise RepositoryError("The job branch has ambiguous pull requests.")
        if not matches:
            return None
        value = matches[0]
        number = value["number"]
        expected_url = f"https://github.com/{repo}/pull/{number}"
        try:
            valid = (value["state"] == "open" and value["title"] == title and value["body"] == body
                     and type(value["draft"]) is bool and value["draft"] == draft
                     and value["head"]["ref"] == branch and value["head"]["sha"] == commit
                     and value["head"]["repo"]["full_name"].lower() == repo.lower()
                     and value["base"]["ref"] == base_branch and value["base"]["repo"]["full_name"].lower() == repo.lower()
                     and value["html_url"].lower() == expected_url.lower())
        except (KeyError, TypeError, AttributeError):
            valid = False
        if not valid:
            raise RepositoryError("The existing pull request is closed, stale, edited, or belongs to another operation.")
        return {"number": number, "url": value["html_url"], "draft": draft, "head_sha": commit}

    def publish_pr(self, repo, branch, base_branch, commit, title, body, draft, operation_id,
                   cancel_event=None, before_effect=None):
        GitHubClient.validate_repo(repo)
        self._ref(branch, owned=True)
        self._ref(base_branch)
        self._sha(commit)
        if (not isinstance(title, str) or not title.strip() or len(title) > 256
                or any(not character.isprintable() for character in title)
                or not isinstance(body, str) or type(draft) is not bool
                or not isinstance(operation_id, str) or not re.fullmatch(OPERATION_ID, operation_id)):
            raise ValueError("Pull request publication metadata is invalid.")
        title = redact(title.strip())
        body = redact(body).replace("<!-- digital-worker:a01:", "&lt;!-- digital-worker:a01:").rstrip()
        body += f"\n\n<!-- digital-worker:a01:{operation_id} -->"
        if len(body) > _MAX_BODY:
            raise ValueError("Pull request body exceeds the supported size.")
        self._github_head(repo, branch, commit, cancel_event)
        existing = self._existing_pr(repo, branch, base_branch, commit, title, body, draft, cancel_event)
        if existing is not None:
            self._github_head(repo, branch, commit, cancel_event)
            return existing
        self._effect(cancel_event, before_effect)
        failure = None
        try:
            self._api("POST", f"repos/{repo}/pulls", {"head": branch, "base": base_branch,
                      "title": title, "body": body, "draft": draft}, cancel_event=cancel_event)
        except RepositoryError as error:
            failure = error
        # POST can apply before a timeout/cancel. Confirm the durable effect first.
        self._github_head(repo, branch, commit)
        existing = self._existing_pr(repo, branch, base_branch, commit, title, body, draft)
        if existing is not None:
            return existing
        if failure is not None:
            raise failure
        raise RepositoryError("GitHub did not confirm the A01 pull request.")

    def _revision_pr(self, repo, number, branch, base_branch, commit, operation_id, cancel_event=None):
        value = self._api("GET", f"repos/{repo}/pulls/{number}", cancel_event=cancel_event)
        marker = f"<!-- digital-worker:a01:{operation_id} -->"
        try:
            valid = (isinstance(value, dict) and type(value["number"]) is int and value["number"] == number
                     and value["state"] == "open" and type(value["draft"]) is bool
                     and isinstance(value["title"], str) and 0 < len(value["title"]) <= 256
                     and isinstance(value["body"], str) and len(value["body"]) <= _MAX_BODY
                     and value["body"].count(marker) == 1
                     and value["head"]["ref"] == branch and value["head"]["sha"] == commit
                     and value["head"]["repo"]["full_name"].lower() == repo.lower()
                     and value["base"]["ref"] == base_branch
                     and value["base"]["repo"]["full_name"].lower() == repo.lower()
                     and value["html_url"].lower() == f"https://github.com/{repo}/pull/{number}".lower())
        except (KeyError, TypeError, AttributeError):
            valid = False
        if not valid:
            raise RepositoryError("The existing A01 pull request is closed, stale, or has changed ownership/base.")
        return value

    def _revision_comment(self, repo, number, operation_id, revision_id, expected_body, cancel_event=None):
        marker = re.compile(rf"<!-- digital-worker:a01-revision:{re.escape(operation_id)}:{re.escape(revision_id)}(?=[\s>]|$)")
        matches, seen = [], set()
        for page in range(1, _MAX_PAGES + 2):
            values = self._api("GET", f"repos/{repo}/issues/{number}/comments?per_page={_PAGE_SIZE}&page={page}",
                               cancel_event=cancel_event)
            if not isinstance(values, list) or len(values) > _PAGE_SIZE or (page > _MAX_PAGES and values):
                raise RepositoryError("GitHub revision comment listing exceeded its bounds.")
            for value in values:
                if (not isinstance(value, dict) or type(value.get("id")) is not int or value["id"] < 1
                        or value["id"] in seen or not isinstance(value.get("body"), str) or len(value["body"]) > _MAX_BODY
                        or not isinstance(value.get("html_url"), str)):
                    raise RepositoryError("GitHub returned invalid or repeated revision comments.")
                expected_urls = {f"https://github.com/{repo}/{kind}/{number}#issuecomment-{value['id']}".lower()
                                 for kind in ("issues", "pull")}
                if value["html_url"].lower() not in expected_urls:
                    raise RepositoryError("GitHub returned a revision comment for another pull request.")
                seen.add(value["id"])
                if marker.search(value["body"]):
                    matches.append(value)
            if len(values) < _PAGE_SIZE:
                break
        if len(matches) > 1 or (matches and matches[0]["body"] != expected_body):
            raise RepositoryError("The revision comment was edited or is ambiguous.")
        return matches[0] if matches else None

    def revise_pr(self, repo, number, branch, base_branch, commit, report, draft, operation_id, revision_id,
                  cancel_event=None, before_effect=None):
        """Append one revision receipt and confirm the same PR's review state."""
        GitHubClient.validate_repo(repo)
        self._ref(branch, owned=True)
        self._ref(base_branch)
        self._sha(commit)
        if isinstance(report, dict):
            report = report.get("markdown")
        if (type(number) is not int or number < 1 or type(draft) is not bool
                or not isinstance(report, str) or not report.strip()
                or not isinstance(operation_id, str) or not re.fullmatch(OPERATION_ID, operation_id)
                or not isinstance(revision_id, str) or not re.fullmatch(OPERATION_ID, revision_id)):
            raise ValueError("A01 revision publication metadata is invalid.")
        safe_report = redact(report.strip()).replace("<!-- digital-worker:", "&lt;!-- digital-worker:")
        body = (f"<!-- digital-worker:a01-revision:{operation_id}:{revision_id} -->\n"
                f"## A01 revision check report\n\n{safe_report}\n\n"
                f"Commit: [{commit}](https://github.com/{repo}/commit/{commit})")
        if len(body) > _MAX_BODY:
            raise ValueError("Revision comment body exceeds the supported size.")

        def read_state(cancellation=None):
            self._github_head(repo, branch, commit, cancellation)
            self._revision_pr(repo, number, branch, base_branch, commit, operation_id, cancellation)
            comment = self._revision_comment(repo, number, operation_id, revision_id, body, cancellation)
            current = self._revision_pr(repo, number, branch, base_branch, commit, operation_id, cancellation)
            self._github_head(repo, branch, commit, cancellation)
            return current, comment

        current, comment = read_state(cancel_event)
        if comment is None:
            self._effect(cancel_event, before_effect)
            failure = None
            try:
                self._api("POST", f"repos/{repo}/issues/{number}/comments", {"body": body}, cancel_event=cancel_event)
            except RepositoryError as error:
                failure = error
            current, comment = read_state()
            if comment is None:
                if failure is not None:
                    raise failure
                raise RepositoryError("GitHub did not confirm the A01 revision comment.")
        if current["draft"] != draft:
            self._effect(cancel_event, before_effect)
            argv = [self._executable("gh"), "pr", "ready", str(number), "--repo", repo]
            if draft:
                argv.append("--undo")
            failure = None
            try:
                self._run(argv, cancel_event=cancel_event)
            except RepositoryError as error:
                failure = error
            current, comment = read_state()
            if current["draft"] != draft:
                if failure is not None:
                    raise failure
                raise RepositoryError("GitHub did not confirm the requested ready/draft state.")
        if comment is None:
            raise RepositoryError("The A01 revision comment disappeared during review-state publication.")
        return {"number": number, "url": current["html_url"], "draft": current["draft"],
                "head_sha": commit, "comment_url": comment["html_url"]}
