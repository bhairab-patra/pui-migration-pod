"""Drive runs in background threads, and the actions a person takes from the UI."""
import getpass
import secrets
import threading
from datetime import datetime
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from . import apply, graph, indexer, shell, store
from .agents import verify

_active: dict[str, threading.Thread] = {}
_controls: dict[str, shell.Control] = {}
_lock = threading.Lock()


class Refused(ValueError):
    """A request that cannot be honoured; the message is shown to the user."""


def busy(run_id: str) -> bool:
    thread = _active.get(run_id)
    return bool(thread and thread.is_alive())


def state_of(run_id: str) -> dict:
    state = store.read_json(store.RUNS / run_id / "state.json")
    if not state:
        raise Refused("Unknown run")
    return state


def drive(run_id: str, value) -> None:
    store.RUNS.mkdir(parents=True, exist_ok=True)
    control = _controls[run_id] = shell.Control()
    control.live = store.RUNS / run_id / "live.log"
    shell.CURRENT.set(control)
    control.say("--- the pod started working on this run")
    try:
        with SqliteSaver.from_conn_string(str(store.RUNS / "checkpoints.sqlite")) as saver:
            graph.build(saver).invoke(value, {"configurable": {"thread_id": run_id}, "recursion_limit": 60})
    except shell.Cancelled:
        shell.CURRENT.set(None)  # clean up without being stopped again
        try:
            repo = store.WORK / run_id
            if (repo / ".git").exists():
                shell.discard(repo)  # the step that was running is thrown away; approved steps stay
                apply.sync(run_id)
        except Exception as error:
            store.audit(run_id, "cleanup_failed", error=str(error)[-500:])
        finally:
            store.update_state(run_id, status="interrupted", paused=False,
                               error="Stopped by you. The step that was running was undone. "
                                     "Press Continue to start that step again.")
            store.audit(run_id, "run_cancelled", by=getpass.getuser())
    except Exception as error:
        store.update_state(run_id, status="failed", error=str(error)[-2000:])
        store.audit(run_id, "run_failed", error=str(error)[-2000:])
    finally:
        _controls.pop(run_id, None)
        store.update_state(run_id, paused=False)


def _spawn(run_id: str, target, *args) -> None:
    with _lock:
        if busy(run_id):
            raise Refused("This run is already working. Wait for it to finish.")
        _active[run_id] = threading.Thread(target=target, args=args, daemon=True)
        _active[run_id].start()


def create(source: str, branch=None, app_dir=None, audit=True, allow_ai=False, library_package="") -> tuple[str, dict]:
    source = (source or "").strip().strip('"')
    if not source:
        raise Refused("Enter the app folder or git URL.")
    # A value starting with "-" would be read by git as an option.
    if source.startswith("-") or (branch or "").startswith("-"):
        raise Refused("Invalid source or branch")
    if not Path(source).is_dir() and not source.startswith(("https://", "git@")):
        raise Refused(f"Folder not found: {source}")
    if not indexer.latest():
        raise Refused("Index the UI library first.")
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    store.update_state(run_id, status="running", source=source, version=2)
    store.audit(run_id, "run_started", by=getpass.getuser(), source=source, branch=branch, allowAi=allow_ai)
    return run_id, {"run_id": run_id, "source": source, "branch": branch or None, "app_dir": app_dir or None,
                    "audit": bool(audit), "allow_ai": bool(allow_ai), "library_package": library_package or ""}


def start(**options) -> str:
    run_id, value = create(**options)
    _spawn(run_id, drive, run_id, value)
    return run_id


def decide(run_id: str, approved: bool, selection=None, note=None) -> None:
    if state_of(run_id).get("status") != "waiting":
        raise Refused("This run is not waiting for a decision.")
    answer = {"approved": bool(approved), "selection": selection, "note": note, "by": getpass.getuser()}
    store.update_state(run_id, status="running")
    _spawn(run_id, drive, run_id, Command(resume=answer))


def resume(run_id: str) -> None:
    """Continue from the last checkpoint after a failure or a restart."""
    if state_of(run_id).get("status") == "waiting":
        raise Refused("This run is waiting for your decision.")
    store.update_state(run_id, status="running", error=None)
    _spawn(run_id, drive, run_id, None)


def _control(run_id: str) -> shell.Control:
    control = _controls.get(run_id)
    if not control or not busy(run_id):
        raise Refused("Nothing is running for this run.")
    return control


def pause(run_id: str) -> None:
    _control(run_id).pause()
    store.update_state(run_id, paused=True)
    store.audit(run_id, "paused", by=getpass.getuser())


def unpause(run_id: str) -> None:
    _control(run_id).unpause()
    store.update_state(run_id, paused=False)
    store.audit(run_id, "continued", by=getpass.getuser())


def stop(run_id: str) -> None:
    """End the running command now and undo the unfinished step."""
    _control(run_id).stop()


def _rollback(run_id: str, key: str, step: dict) -> None:
    run_dir, repo = store.RUNS / run_id, store.WORK / run_id
    profile = store.read_json(run_dir / "app-profile.json")
    try:
        shell.git(repo, "revert", "--no-edit", step["commit"])
        result = verify.run(repo / profile["appDir"], run_dir, f"revert-{key}", store.read_json(run_dir / "verify-baseline.json"))
        if not result["ok"]:
            shell.git(repo, "reset", "--quiet", "--hard", "HEAD~1")
            raise RuntimeError("The app does not pass without this step (a later step depends on it).")
        base = state_of(run_id)["base"]
        (run_dir / "migration.patch").write_text(shell.git(repo, "diff", "--binary", base, "HEAD") + "\n",
                                                 encoding="utf-8", newline="")
        store.update_state(run_id, status="completed", error=None,
                           step=(key, {**step, "status": "reverted", "summary": "rolled back by a person"}))
        apply.sync(run_id)  # take the change back out of your folder too
        store.audit(run_id, "reverted", step=key, by=getpass.getuser())
    except Exception as error:
        shell.run(["git", "revert", "--abort"], repo)
        store.update_state(run_id, status="completed", error=f"Roll back failed: {str(error)[-800:]}")


def rollback(run_id: str, key: str) -> None:
    state = state_of(run_id)
    step = state["steps"].get(key)
    if state["status"] not in ("completed", "stopped"):
        raise Refused("Roll back is available once the run has finished.")
    if not step or step["status"] != "committed" or not step.get("commit"):
        raise Refused("That step has nothing to roll back.")
    store.update_state(run_id, status="running")
    _spawn(run_id, _rollback, run_id, key, step)
