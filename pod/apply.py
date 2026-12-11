"""Write the approved migration into the person's own folder. No git command ever runs there:
no branch, no commit, no push. Files are written as plain files and git sees them as ordinary edits."""
import hashlib
import shutil
import subprocess
from pathlib import Path

from . import shell, store


def _blob(repo: Path, ref: str, path: str) -> bytes | None:
    result = subprocess.run([shutil.which("git") or "git", "cat-file", "-p", f"{ref}:{path}"], cwd=repo, capture_output=True)
    return result.stdout if result.returncode == 0 else None


def _norm(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _ident(data: bytes | None) -> str:
    return "none" if data is None else hashlib.sha256(_norm(data)).hexdigest()


def sync(run_id: str) -> dict | None:
    """Make your folder match the approved steps (the clone's last commit). Safe to repeat.
    A file you changed yourself since the run began is never overwritten; it is listed instead."""
    state = store.read_json(store.RUNS / run_id / "state.json", {})
    root = Path(state.get("source", ""))
    repo = store.WORK / run_id
    if not state.get("base") or not root.is_dir() or not (repo / ".git").exists():
        return None  # a git URL has no folder of yours to write into
    base = state["base"]
    changed = [p for p in shell.git(repo, "diff", "--name-only", "-z", "--no-renames", base, "HEAD").split("\0") if p]
    applied: dict = dict(state.get("applied") or {})
    written, removed, conflicts = [], [], []
    for path in sorted(set(changed) | set(applied)):
        target = (root / path).resolve()
        if root.resolve() not in target.parents:
            continue
        head, original = _blob(repo, "HEAD", path), _blob(repo, base, path)
        local = target.read_bytes() if target.is_file() else None
        if _ident(local) == _ident(head):
            applied[path] = _ident(head)
            continue
        if _ident(local) not in {_ident(original), applied.get(path)}:
            conflicts.append(path)
            continue
        if head is None:
            target.unlink()
            removed.append(path)
        else:
            if local and b"\r\n" in local and b"\0" not in head:
                head = _norm(head).replace(b"\n", b"\r\n")  # keep the line endings your file already had
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(head)
            written.append(path)
        applied[path] = _ident(head)
    summary = {"written": len(written), "removed": len(removed), "conflicts": conflicts, "folder": str(root),
               "appDir": (state.get("profile") or {}).get("appDir") or "."}
    store.update_state(run_id, applied=applied, local=summary)
    store.audit(run_id, "applied_to_folder", written=len(written), removed=len(removed), conflicts=len(conflicts))
    return summary
