"""Drive runs in background threads, and the actions a person takes from the UI."""
import getpass
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
from datetime import datetime
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from . import apply, cache, graph, indexer, shell, store
from .agents import llm, setup, verify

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


def thread_of(run_id: str) -> str:
    """A repeated step runs in its own checkpoint thread; decisions must go to the same one."""
    return (store.read_json(store.RUNS / run_id / "state.json") or {}).get("thread") or run_id


def _redo_input(compiled, run_id: str, key: str) -> tuple[dict, str]:
    config = {"configurable": {"thread_id": thread_of(run_id)}}
    values = dict(compiled.get_state(config).values or {})
    if not values.get("repo"):
        raise Refused("This run has not got far enough to repeat a step.")
    values.update(stop=False, goto=None)
    if key == "remaining":
        record = state_of(run_id)
        values.update(allow_ai=bool(record.get("allowAi")))
        values = graph.replan(values, record.get("retryFiles"))
    elif key.startswith("skip:upgrade-"):
        values.update(goto="library", hops=[], queue=[], queue_built=False)
    elif key.startswith("upgrade-"):
        values.update(goto="upgrade", hops=[int(key.split("-")[1])], queue=[], queue_built=False)
    elif key == "library":
        # After an earlier step runs again, the components are worked out afresh: the old list was already used up.
        values.update(goto="library", queue=[], queue_built=False)
    elif key.startswith("migrate-"):
        if ((state_of(run_id)["steps"].get("library") or {}).get("status")) != "committed":
            raise Refused("The UI library is not installed in this app, so components cannot be migrated yet. "
                          "Run the step 'Add the UI library' again first.")
        component = next((c for c in (state_of(run_id).get("components") or []) if c["key"] == key), None)
        if not component:
            raise Refused("This step cannot be repeated.")
        values.update(goto="migrate", queue=[graph._id(component)], queue_built=True, auto_approve=False)
    else:
        raise Refused("This step cannot be repeated.")
    thread = f"{run_id}:{secrets.token_hex(2)}"
    store.update_state(run_id, thread=thread)
    return values, thread


def drive(run_id: str, value, redo: str | None = None, allow_ai: bool | None = None) -> None:
    store.RUNS.mkdir(parents=True, exist_ok=True)
    control = _controls[run_id] = shell.Control()
    control.live = store.RUNS / run_id / "live.log"
    control.run_id = run_id
    control.ai_used = (store.read_json(store.RUNS / run_id / "state.json", {}) or {}).get("aiUsage")
    shell.CURRENT.set(control)
    control.say("--- the pod started working on this run")
    try:
        with SqliteSaver.from_conn_string(str(store.RUNS / "checkpoints.sqlite")) as saver:
            compiled = graph.build(saver)
            if redo:
                value, thread = _redo_input(compiled, run_id, redo)
                if allow_ai is not None:
                    value["allow_ai"] = allow_ai  # switched on from the page, for this and every later step
            else:
                thread = thread_of(run_id)
            compiled.invoke(value, {"configurable": {"thread_id": thread}, "recursion_limit": 1000})
    except shell.Cancelled:
        llm.drop(run_id)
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
    if allow_ai:  # better to say so now than to fail in the middle of the run
        ready, why = llm.available()
        if ready:
            ready, why = llm.check_sign_in()
        if not ready:
            raise Refused(f"The AI agent cannot be used: {why} Untick 'Allow the AI agent' to run without it.")
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    store.update_state(run_id, status="running", source=source, version=2, flow=2, allowAi=bool(allow_ai))
    store.audit(run_id, "run_started", by=getpass.getuser(), source=source, branch=branch, allowAi=allow_ai)
    return run_id, {"run_id": run_id, "source": source, "branch": branch or None, "app_dir": app_dir or None,
                    "audit": bool(audit), "allow_ai": bool(allow_ai), "library_package": library_package or ""}


def start(**options) -> str:
    run_id, value = create(**options)
    _spawn(run_id, drive, run_id, value)
    return run_id


def continue_run(run_id: str, files: list | None = None, allow_ai: bool | None = None) -> None:
    """The Start button on a run that has ended: migrate what is left in it, without a new run."""
    state = state_of(run_id)
    if state.get("flow") != 2:
        raise Refused("This run was made by an older version of the pod. Start a New migration.")
    if state.get("status") not in FINISHED or busy(run_id):
        raise Refused("This run is still working.")
    if (state.get("steps", {}).get("library") or {}).get("status") != "committed":
        raise Refused("The UI library is not installed in this app yet. Run the step 'Add the UI library' again first.")
    if not (store.WORK / run_id / ".git").exists():
        raise Refused("The pod's copy of this app is gone. Start a New migration.")
    use_ai = bool(state.get("allowAi") or allow_ai)
    if use_ai:
        ready, why = llm.available()
        if ready:
            ready, why = llm.check_sign_in()
        if not ready:
            raise Refused(f"The AI agent cannot be used: {why}")
    store.update_state(run_id, status="running", error=None, gate=None, paused=False, note=None, current="continue",
                       allowAi=use_ai, retryFiles=[str(f) for f in files or []] or None,
                       aiBase=(state.get("aiUsage") or {}).get("billed", 0))
    store.audit(run_id, "run_continued", by=getpass.getuser(), files=files or "everything left")
    _spawn(run_id, drive, run_id, None, "remaining", True if use_ai else None)


def decide(run_id: str, approved: bool, selection=None, note=None, approve_all=False, stop_run=False) -> None:
    if state_of(run_id).get("status") != "waiting":
        raise Refused("This run is not waiting for a decision.")
    answer = {"approved": bool(approved), "selection": selection, "note": note, "by": getpass.getuser(),
              "all": bool(approved and approve_all), "stopRun": bool(stop_run and not approved)}
    store.update_state(run_id, status="running")
    _spawn(run_id, drive, run_id, Command(resume=answer))


def redo(run_id: str, key: str, allow_ai: bool | None = None) -> None:
    """Run a skipped, rejected or rolled-back step again, for example after pressing Skip by mistake.
    allow_ai=True turns the AI agent on for the run first, for someone who forgot to tick it at the start."""
    state = state_of(run_id)
    if allow_ai:
        ready, why = llm.available()
        if ready:
            ready, why = llm.check_sign_in()
        if not ready:
            raise Refused(f"The AI agent cannot be turned on: {why}")
    step = state["steps"].get(key)
    if state.get("flow") != 2:
        raise Refused("This run was made by an older version of the pod, which migrated whole element types. "
                      "It cannot be continued. Start a New migration; it migrates one component at a time.")
    if state["status"] not in ("completed", "stopped", "failed", "interrupted"):
        raise Refused("Wait until the run has stopped working, then run the step again.")
    if not step or step["status"] not in ("skipped", "rejected", "rolled_back", "reverted"):
        raise Refused("Only a step that was skipped, rejected or rolled back can be run again.")
    if key.startswith("migrate-") and (state["steps"].get("library") or {}).get("status") != "committed":
        raise Refused("The UI library is not installed in this app, so components cannot be migrated yet. "
                      "Run the step 'Add the UI library' again first.")
    store.update_state(run_id, status="running", error=None, gate=None, **({"allowAi": True} if allow_ai else {}))
    store.audit(run_id, "step_repeated", step=key, by=getpass.getuser())
    if allow_ai:
        store.audit(run_id, "ai_turned_on", by=getpass.getuser())
    _spawn(run_id, drive, run_id, None, key, True if allow_ai else None)


FINISHED = ("completed", "stopped", "failed", "interrupted")


def _remove_tree(folder: Path) -> None:
    def writable(function, path, _):  # git marks its object files read-only, which Windows refuses to delete
        os.chmod(path, stat.S_IWRITE)
        function(path)

    if folder.exists():
        shutil.rmtree(folder, onexc=writable)  # links and junctions are removed, never followed


def delete(run_id: str) -> None:
    """Forget a run: its records, screenshots, patch, private copy and checkpoints. Your app folder is not touched."""
    if not re.fullmatch(r"[\w-]+", run_id or ""):  # never a path
        raise Refused("Unknown run")
    state_of(run_id)  # unknown ids stop here, so only a real run's folders are ever removed
    with _lock:
        if busy(run_id):
            raise Refused("This run is still working. Stop it first, then delete it.")
        try:
            _remove_tree(store.WORK / run_id)
            _remove_tree(store.RUNS / run_id)
        except OSError as error:
            raise Refused(f"Could not delete every file of this run (is one open in another program?): {str(error)[-200:]}")
        _active.pop(run_id, None)
        database = store.RUNS / "checkpoints.sqlite"
        if database.exists():
            connection = sqlite3.connect(database, timeout=10)
            try:
                with connection:
                    for table in ("checkpoints", "writes"):
                        try:  # a repeated step has its own thread, named <run>:<suffix>
                            connection.execute(f"DELETE FROM {table} WHERE thread_id = ? OR thread_id LIKE ?",
                                               (run_id, f"{run_id}:%"))
                        except sqlite3.OperationalError:
                            pass  # nothing has been checkpointed yet
            finally:
                connection.close()


def delete_many(run_ids: list) -> tuple[int, list[str]]:
    """Delete the runs a person selected. One that cannot be deleted does not stop the others."""
    deleted, problems = 0, []
    for run_id in dict.fromkeys(str(x) for x in run_ids):
        try:
            delete(run_id)
            deleted += 1
        except Refused as error:
            problems.append(f"{run_id}: {error}")
    return deleted, problems


def check_folder(run_id: str) -> None:
    """The 'Check my folder' button: install and build in your own folder, after a fix of your own or a failed first check."""
    state = state_of(run_id)
    if not state.get("local") or not any(s.get("status") == "committed" for s in state.get("steps", {}).values()):
        raise Refused("The pod has not changed anything in your folder, so there is nothing to check.")
    if state["status"] in ("running", "waiting"):
        raise Refused("Wait until the run has stopped working, then check your folder.")

    def work():
        control = _controls[run_id] = shell.Control()
        control.live = store.RUNS / run_id / "live.log"
        control.run_id = run_id
        shell.CURRENT.set(control)
        try:
            apply.check_folder(run_id)
        except (shell.Cancelled, shell.Skipped):
            pass
        except Exception as error:
            store.audit(run_id, "folder_check_failed", error=str(error)[-500:])
        finally:
            _controls.pop(run_id, None)
            store.update_state(run_id, checking=False)

    store.update_state(run_id, checking=True)
    try:
        _spawn(run_id, work)
    except Refused:
        store.update_state(run_id, checking=False)
        raise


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


def skip(run_id: str) -> None:
    """Drop the step that is running (it is undone) and go on with the next one.
    A failed Angular upgrade can be skipped too: the library is then installed on the current Angular."""
    state = state_of(run_id)
    current = state.get("current") or ""
    if not busy(run_id) and state.get("status") == "failed" and current.startswith("upgrade-") and state.get("flow") == 2:
        store.update_state(run_id, status="running", error=None,
                           step=(current, {**state["steps"].get(current, {}), "status": "skipped",
                                           "summary": "failed, and skipped by you"}))
        store.audit(run_id, "failed_step_skipped", step=current, by=getpass.getuser())
        _spawn(run_id, drive, run_id, None, f"skip:{current}")
        return
    control = _control(run_id)
    if not current.startswith(("upgrade", "library", "migrate")):
        raise Refused("Only upgrade, library and migration steps can be skipped. Use Stop now for this one.")
    control.skip()
    store.audit(run_id, "skip_requested", step=current, by=getpass.getuser())


def stop(run_id: str) -> None:
    """End the running command now and undo the unfinished step."""
    _control(run_id).stop()


def _undo(repo: Path, step: dict, steps: dict) -> None:
    """`git revert` of one step. When a later change is on the same lines, say which step has to go first."""
    try:
        shell.git(repo, "revert", "--no-edit", step["commit"])
    except RuntimeError:
        files = [f for f in shell.git(repo, "diff", "--name-only", "-z", "--diff-filter=U").split("\0") if f]
        if not files:
            raise
        later = [s.get("title") or k for k, s in steps.items() if s.get("status") == "committed" and s.get("commit")
                 and s["commit"] != step["commit"]
                 and shell.git(repo, "rev-list", "-1", f"{step['commit']}..{s['commit']}", "--", *files)
                 and set(files) & set(shell.git(repo, "show", "--name-only", "-z", "--format=", s["commit"]).split("\0"))]
        raise RuntimeError(f"A later step changed the same lines in {', '.join(files)}. "
                           + (f"Roll back first: {', '.join(later)}." if later else "Undo that later change first.")) from None


def _rollback(run_id: str, key: str, step: dict, status: str) -> None:
    """Undo one approved step in the pod's copy, check the app as after any step, then write it to your folder.
    Whatever goes wrong before that check has passed, everything is as it was."""
    run_dir, repo = store.RUNS / run_id, store.WORK / run_id
    control = _controls[run_id] = shell.Control()
    control.live, control.run_id = run_dir / "live.log", run_id
    shell.CURRENT.set(control)
    before, installed = None, False
    app = repo
    try:
        state = state_of(run_id)
        profile = store.read_json(run_dir / "app-profile.json")
        app = repo / profile["appDir"]
        before, packages = shell.git(repo, "rev-parse", "HEAD"), cache.packages_key(app)
        shell.say(f"=== {key}: rolling back")
        _undo(repo, step, state["steps"])
        # The step may have changed package.json, and another run may have taken this one's packages (cache.restore_packages).
        # Plain HTML pages are checked as they are: the library's files are next to them, no packages are needed.
        if profile["framework"] != "html" and (app / "package.json").exists() \
                and (cache.packages_key(app) != packages or not (app / "node_modules").exists()):
            installed = True
            setup.install(app, run_dir / "logs" / "install.log")
        result = verify.run(app, run_dir, f"revert-{key}", store.read_json(run_dir / "verify-baseline.json"),
                            **graph._technology({"profile": profile}))
        if not result["ok"]:
            raise RuntimeError("The app does not pass its checks without this step, so the step stays. "
                               "A later step may need it.\n" + verify.problems(result)[:1500])
        patch = shell.git(repo, "diff", "--binary", state["base"], "HEAD") + "\n"
    except (Exception, shell.Cancelled, shell.Skipped) as error:
        shell.CURRENT.set(None)  # clean up without being stopped again
        try:
            if before:
                shell.git(repo, "reset", "--quiet", "--hard", before)
                if installed and (app / "node_modules").exists() and not cache.installed(app):
                    setup.install(app, run_dir / "logs" / "install.log")  # the packages of the code that is back now
        except Exception as problem:
            store.audit(run_id, "cleanup_failed", error=str(problem)[-500:])
        stopped = isinstance(error, (shell.Cancelled, shell.Skipped))
        why = "Roll back stopped by you; nothing was changed." if stopped else f"Roll back failed; nothing was changed. {str(error)[:1800]}"
        control.say(f"=== {key}: {why}")
        _controls.pop(run_id, None)
        store.update_state(run_id, status=status, paused=False, error=why)
        return
    problem = None
    try:  # from here on the step is out; what follows only reports it
        (run_dir / "migration.patch").write_text(patch, encoding="utf-8", newline="")
        store.update_state(run_id, step=(key, {**step, "status": "reverted", "summary": "rolled back by a person"}))
        graph._count({"run_id": run_id, "repo": str(repo), "source": state["source"], "profile": profile})
        apply.sync(run_id)  # take the change back out of your folder too
        store.audit(run_id, "reverted", step=key, by=getpass.getuser())
        control.say(f"=== {key}: rolled back")
    except Exception as error:
        problem = f"The step was rolled back, but your folder could not be updated: {str(error)[-800:]}"
        control.say(problem)
    finally:
        _controls.pop(run_id, None)
        store.update_state(run_id, status=status, paused=False, error=problem)


def _needed_by(steps: dict, key: str) -> list[str]:
    """Approved steps that cannot work without this one, the last one first: that is the order to undo them in. A build does not always notice: to React and to the browser
    a library element without the library is just an unknown tag, and the page would silently lose it."""
    def needs(other: str) -> bool:
        if key == "library":
            return other.startswith("migrate-")
        if key.startswith("upgrade-"):
            return other == "library" or other.startswith("migrate-") \
                or other.startswith("upgrade-") and int(other.split("-")[1]) > int(key.split("-")[1])
        return False
    found = [s for k, s in steps.items() if s.get("status") == "committed" and s.get("commit") and needs(k)]
    return [s.get("title") or "a later step" for s in sorted(found[::-1], key=lambda s: s.get("at") or "", reverse=True)]


def rollback(run_id: str, key: str) -> None:
    state = state_of(run_id)
    step = state["steps"].get(key)
    if state["status"] not in ("completed", "stopped"):
        raise Refused("Roll back is available once the run has finished.")
    if not step or step["status"] != "committed" or not step.get("commit"):
        raise Refused("That step has nothing to roll back.")
    if users := _needed_by(state["steps"], key):
        raise Refused(f"Other steps need this one. Roll back first: {', '.join(users[:5])}"
                      + (f" and {len(users) - 5} more." if len(users) > 5 else "."))
    store.update_state(run_id, status="running")
    _spawn(run_id, _rollback, run_id, key, step, state["status"])
