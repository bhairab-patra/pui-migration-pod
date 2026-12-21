"""Files on disk are the source of truth, so a run can resume and the dashboard can read it."""
import json
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("POD_HOME") or Path(__file__).resolve().parent.parent)
TOOLS = Path(__file__).resolve().parent.parent / "tools"
CATALOG = ROOT / "catalog"
RUNS = ROOT / "runs"
WORK = ROOT / "work"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path, default=None):
    # utf-8-sig: package.json and angular.json saved by Windows tools start with a byte order mark
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def audit(run_id: str, event: str, **details) -> None:
    path = RUNS / run_id / "audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), "event": event, **details}) + "\n")


_state_lock = threading.RLock()  # AI answers arriving at the same time record their tokens here too


def update_state(run_id: str, **changes) -> dict:
    path = RUNS / run_id / "state.json"
    with _state_lock:
        state = read_json(path, {"runId": run_id, "createdAt": now(), "steps": {}})
        step = changes.pop("step", None)
        if step:
            state["steps"][step[0]] = step[1]
        state.update(changes, updatedAt=now())
        write_json(path, state)
    return state


def run_node(script: str, *args: str, stdin: str | None = None):
    """Run a deterministic Node tool and parse its JSON output."""
    result = subprocess.run(
        ["node", str(TOOLS / script), *args],
        input=stdin, capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode:
        raise RuntimeError(f"{script} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def dumps(data) -> str:
    return json.dumps(data)
