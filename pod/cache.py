"""Repeat runs on the same app are quick: what is unchanged is not done again.
 - packages: node_modules of an earlier finished run, installed from the same package.json + lock file, is moved in instead of `npm ci`;
 - baseline: the build and page captures of code that has not changed are reused;
 - audit: `npm audit` for the same lock file is reused for a day.
Everything is keyed by a hash of exactly what it was made from, so a changed file always means a fresh result."""
import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import shell, store

CACHE = store.ROOT / "cache"
SKIP = {"node_modules", "dist", ".angular", ".pod-dist", ".git", "vendor", "target", ".cache"}
STAMP = ".pod-install.json"


def _sha(*parts: bytes) -> str:
    h = hashlib.sha1()
    for part in parts:
        h.update(part.replace(b"\r\n", b"\n"))
    return h.hexdigest()[:20]


@functools.lru_cache(maxsize=1)
def _node() -> bytes:  # packages with native parts are built for one Node version
    try:
        return subprocess.run([shutil.which("node") or "node", "--version"], capture_output=True).stdout.strip()
    except OSError:
        return b""


def packages_key(app: Path) -> str:
    def read(name):
        path = app / name
        return path.read_bytes() if path.is_file() else b""
    return _sha(read("package.json"), read("package-lock.json"), _node())


def installed(app: Path) -> bool:
    """node_modules is already there for exactly these package files (a resumed run, or a step that left them alone)."""
    return _stamp_of(app / "node_modules") == packages_key(app)


def _stamp_of(folder: Path) -> str | None:
    try:
        return json.loads((folder / STAMP).read_text(encoding="utf-8")).get("key")
    except (OSError, ValueError):
        return None


def stamp(app: Path) -> None:
    folder = app / "node_modules"
    if folder.is_dir():
        (folder / STAMP).write_text(json.dumps({"key": packages_key(app), "at": store.now()}), encoding="utf-8")


def _idle(run_id: str) -> bool:
    """Only a run that is over gives its packages away: one that is working or waiting for you still needs them."""
    return (store.read_json(store.RUNS / run_id / "state.json", {}) or {}).get("status") in ("completed", "failed", "stopped", "cancelled")


def restore_packages(app: Path, own: Path | None = None) -> bool:
    """Take the node_modules of an earlier, finished run when it was installed from these very package.json and lock files.
    A rename on the same disk costs nothing, where copying tens of thousands of small files takes minutes on Windows."""
    key = packages_key(app)
    target = app / "node_modules"
    if not store.WORK.is_dir():
        return False
    for run in sorted(store.WORK.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not run.is_dir() or (own and run.resolve() in (own.resolve(), *own.resolve().parents)) or not _idle(run.name):
            continue
        for folder in [run / "node_modules", *(d / "node_modules" for d in run.iterdir() if d.is_dir() and d.name != "node_modules")]:
            if folder.is_dir() and _stamp_of(folder) == key:
                try:
                    shutil.rmtree(target, ignore_errors=True)
                    os.replace(folder, target)
                except OSError:
                    continue
                stamp(app)
                return True
    return False


def source_key(app: Path, extra: tuple[Path, ...] = ()) -> str:
    """A hash of the app's own files (not node_modules or build output) and of the code that measures them."""
    h = hashlib.sha1()
    for path in sorted(p for p in app.rglob("*") if p.is_file() and not (SKIP & set(p.relative_to(app).parts))):
        h.update(path.relative_to(app).as_posix().encode())
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    for path in extra:
        h.update(path.read_bytes())
    return h.hexdigest()[:20]


def _measuring_code() -> tuple[Path, ...]:
    here = Path(__file__).resolve().parent
    return (here / "agents" / "verify.py", here / "agents" / "probe.py", here.parent / "tools" / "surface.mjs")


def baseline_key(app: Path) -> str:
    return source_key(app, _measuring_code())


def restore_baseline(app: Path, run_dir: Path) -> dict | None:
    folder = CACHE / "baseline" / baseline_key(app)
    try:
        result = json.loads((folder / "verify-baseline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    shots = run_dir / "shots" / "baseline"
    shutil.rmtree(shots, ignore_errors=True)
    if (folder / "baseline").is_dir():
        shutil.copytree(folder / "baseline", shots)
    if any(not (shots / p["image"]).is_file() for p in result.get("pages", [])):
        return None
    os.utime(folder, None)
    return result


def save_baseline(app: Path, run_dir: Path, result: dict) -> None:
    folder = CACHE / "baseline" / baseline_key(app)
    try:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        if (run_dir / "shots" / "baseline").is_dir():
            shutil.copytree(run_dir / "shots" / "baseline", folder / "baseline")
        store.write_json(folder / "verify-baseline.json", result)
        for p in sorted((CACHE / "baseline").iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[10:]:
            shutil.rmtree(p, ignore_errors=True)
    except Exception as error:
        shell.say(f"Could not keep the baseline for the next run: {str(error)[:150]}")


def audit_cached(lock: Path, make, max_age: int = 86400) -> dict:
    """npm audit asks the registry, so its answer is reused for a day for the same lock file."""
    key = _sha(lock.read_bytes()) if lock.is_file() else ""
    file = CACHE / "audit" / f"{key}.json"
    if key and file.is_file() and time.time() - file.stat().st_mtime < max_age:
        try:
            return json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            pass
    result = make()
    if key and result.get("status") == "completed":
        store.write_json(file, result)
    return result
