"""Run external tools in the working clone, keep their output, and let a person pause or stop them."""
import contextvars
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import guard

GIT_ID = ["-c", "user.name=ui-pod", "-c", "user.email=ui-pod@localhost"]


class Cancelled(BaseException):
    """The person pressed Stop. A BaseException so no step's error handling mistakes it for a failure."""


class Skipped(BaseException):
    """The person pressed Skip: drop the step that is running and go on with the next one."""


class Control:
    """Pause and stop for one run. Every command and every page check passes through checkpoint()."""

    def __init__(self) -> None:
        self.cancelled = False
        self.skipping = False
        self.paused = False
        self._resume = threading.Event()
        self._resume.set()
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.live: Path | None = None  # the run's live log, shown on the page while it works
        self.run_id: str | None = None
        self.ai_used: dict | None = None  # tokens the AI agent has used in this run

    def say(self, text: str) -> None:
        if not self.live:
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        text = guard.redact(text)[0]  # a secret that a tool prints never reaches the page or the log file
        with self._lock, self.live.open("a", encoding="utf-8", newline="\n") as f:
            f.write("".join(f"{stamp}  {line[:1500]}\n" for line in text.splitlines() or [""]))

    def pause(self) -> None:
        self.paused = True
        self._resume.clear()

    def unpause(self) -> None:
        self.paused = False
        self._resume.set()

    def stop(self) -> None:
        with self._lock:
            self.cancelled = True
            process = self._process
        self._resume.set()
        if process:
            _kill_tree(process)

    def skip(self) -> None:
        with self._lock:
            self.skipping = True
            process = self._process
        self._resume.set()
        if process:
            _kill_tree(process)

    def checkpoint(self) -> None:
        """Wait here while paused; raise when stopped or skipped."""
        while not self._resume.wait(0.5):
            pass
        if self.cancelled:
            raise Cancelled()
        if self.skipping:
            raise Skipped()

    def attach(self, process: subprocess.Popen | None) -> None:
        with self._lock:
            self._process = process
            if process and self.cancelled:
                _kill_tree(process)


CURRENT: contextvars.ContextVar[Control | None] = contextvars.ContextVar("pod_control", default=None)


def say(text: str) -> None:
    """Add a line to the live log of the run this thread belongs to."""
    control = CURRENT.get()
    if control:
        control.say(text)


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def checkpoint() -> None:
    control = CURRENT.get()
    if control:
        control.checkpoint()


def _kill_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":  # npm starts node which starts more processes: end them all
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        import signal
        os.killpg(process.pid, signal.SIGKILL)


def run(cmd: list[str], cwd: Path, timeout: int = 1800, log: Path | None = None, quiet: bool = False) -> tuple[int, str]:
    control = CURRENT.get()
    if control:
        control.checkpoint()
    exe = shutil.which(cmd[0]) or cmd[0]
    process = subprocess.Popen(
        [exe, *cmd[1:]], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace", stdin=subprocess.DEVNULL, start_new_session=sys.platform != "win32",
        # Also covers npm started by `ng update`: the app's lifecycle scripts never run.
        env={**os.environ, "npm_config_ignore_scripts": "true", "NG_CLI_ANALYTICS": "false"})
    if control:
        control.attach(process)
        control.say("$ " + " ".join(cmd)[:300])
    started, finished, timed_out = time.time(), threading.Event(), []

    def watch():  # a heartbeat for quiet commands, and the time limit
        while not finished.wait(20):
            if time.time() - started > timeout:
                timed_out.append(True)
                _kill_tree(process)
                return
            if control:
                control.say(f"... still running ({int(time.time() - started)}s)")

    threading.Thread(target=watch, daemon=True).start()
    lines = []
    try:
        for line in process.stdout:  # shown on the page as it arrives
            lines.append(line)
            if control and not quiet and (text := _ANSI.sub("", line).rstrip()):
                control.say(text)
        process.wait()
    finally:
        finished.set()
        if control:
            control.attach(None)
    if control and control.cancelled:
        control.say("stopped by you")
        raise Cancelled()
    if control and control.skipping:
        control.say("skipped by you")
        raise Skipped()
    if timed_out:
        raise subprocess.TimeoutExpired(cmd, timeout)
    output = "".join(lines)
    if control:
        control.say(f"(finished with exit code {process.returncode} after {int(time.time() - started)}s)")
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"$ {' '.join(cmd)}\n{output}\n")
    return process.returncode, output


def check(cmd: list[str], cwd: Path, **kwargs) -> str:
    code, output = run(cmd, cwd, **kwargs)
    if code:
        raise RuntimeError(f"{' '.join(cmd[:8])} failed:\n{output[-3000:]}")
    return output


def git(repo: Path, *args: str) -> str:
    return check(["git", *GIT_ID, "-c", "core.autocrlf=false", *args], repo, quiet=True).strip()


def commit(repo: Path, message: str) -> str | None:
    """Commit everything; return the commit id, or None when nothing changed."""
    git(repo, "add", "-A")
    if not git(repo, "status", "--porcelain"):
        return None
    git(repo, "commit", "--quiet", "--no-verify", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def discard(repo: Path) -> None:
    """Throw away uncommitted work in the pod's clone (ignored folders such as node_modules stay)."""
    git(repo, "reset", "--quiet", "--hard", "HEAD")
    git(repo, "clean", "-fdq")


def diff(repo: Path, ref: str = "HEAD") -> str:
    git(repo, "add", "-A")
    return git(repo, "diff", "--cached", ref, "--", ".", ":(exclude)**/package-lock.json", ":(exclude)**/*.tgz")
