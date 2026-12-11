"""Orchestrator: a LangGraph state machine with a human gate before and after every change.

It never edits code itself. Each node asks an agent to work, records the result, and moves on.
"""
import shutil
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import apply, indexer, shell, store
from .agents import dependency, discovery, inventory, llm, setup, verify

# Element types the codemod can migrate on its own, in the order they run.
CODEMOD = ["button", "input", "textarea"]
ELEMENTS = {"button": ["button"], "input": [f"input:{t}" for t in ("text", "email", "password", "tel", "url", "search")],
            "textarea": ["textarea"]}


class RunState(TypedDict, total=False):
    run_id: str
    source: str
    branch: str | None
    app_dir: str | None
    audit: bool
    allow_ai: bool
    library_package: str
    repo: str
    profile: dict
    hops: list[int]
    switch_hops: list[int]  # upgrades done inside the library switch
    queue: list[str]
    baseline: dict
    stop: bool
    skip: bool


def _dir(state) -> Path:
    return store.RUNS / state["run_id"]


def _app(state) -> Path:
    return Path(state["repo"]) / state["profile"]["appDir"]


def _record(state, name: str, status: str, **extra):
    shell.say(f"=== {name}: {status}" + (f" - {extra['summary'][:300]}" if extra.get("summary") else ""))
    store.update_state(state["run_id"], step=(name, {"status": status, "at": store.now(), **extra}))


def _node(name_of, work):
    """Record running / failed around an agent; the agent records its own result."""
    def node(state: RunState):
        name = name_of(state) if callable(name_of) else name_of
        run_id = state["run_id"]
        store.update_state(run_id, current=name, status="running", gate=None)
        _record(state, name, "running")
        try:
            update, status, summary = work(state)
        except Exception as error:
            _record(state, name, "failed", summary=str(error)[-1500:])
            store.update_state(run_id, status="failed")
            store.audit(run_id, "step_failed", step=name, error=str(error)[-1500:])
            raise
        _record(state, name, status, summary=summary)
        store.audit(run_id, f"step_{status}", step=name, summary=summary)
        return update
    return node


def _gate(state: RunState, kind: str, title: str, **data) -> dict:
    """Stop until a person decides. LangGraph re-runs the node on resume, so keep this repeatable."""
    run_id = state["run_id"]
    store.update_state(run_id, current=kind, status="waiting", gate={"kind": kind, "title": title, **data})
    answer = interrupt({"gate": kind})
    approved = bool(answer.get("approved"))
    store.audit(run_id, "approved" if approved else "rejected", gate=title, by=answer.get("by"), note=answer.get("note"))
    store.update_state(run_id, gate=None, status="running")
    return answer


# ---- analysis ----------------------------------------------------------------------------------

def _clone(state: RunState):
    run_id, source = state["run_id"], state["source"]
    repo = store.WORK / run_id
    local = Path(source)
    if repo.exists():
        shutil.rmtree(repo)  # left over from a failed attempt of this same run
    if local.is_dir() and not (local / ".git").exists():
        shutil.copytree(local, repo, ignore=shutil.ignore_patterns("node_modules", "dist", ".angular", "target"))
        shell.git(repo, "init", "--quiet")
        shell.commit(repo, "baseline")
    else:
        branch = ["--branch", state["branch"]] if state.get("branch") else []
        store.WORK.mkdir(parents=True, exist_ok=True)
        shell.check(["git", "clone", "--quiet", "-c", "core.autocrlf=false", *branch, source, str(repo)], store.WORK)
    with (repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as f:
        f.write("\n.pod-dist/\nnode_modules/\n.angular/\n")
    included = _include_uncommitted(local, repo, state.get("branch")) if (local / ".git").exists() else 0
    # The patch starts here, so it holds only the migration and applies on top of your own edits.
    commit = shell.git(repo, "rev-parse", "HEAD")
    store.update_state(run_id, base=commit)
    summary = f"private working copy made ({commit[:8]}); your folder is untouched until you approve changes"
    if included:
        summary += f", including {included} files you had not committed"
    return {"repo": str(repo)}, "passed", summary


def _include_uncommitted(local: Path, repo: Path, branch: str | None) -> int:
    """Copy edits you have not committed, so the pod works on the app as it is on your disk."""
    if branch and branch != shell.git(local, "rev-parse", "--abbrev-ref", "HEAD"):
        return 0  # they belong to the branch you have open, not the one asked for
    patch = repo / ".git" / "uncommitted.patch"
    shell.git(local, "diff", "HEAD", "--binary", f"--output={patch}")
    if patch.stat().st_size:
        shell.git(repo, "apply", "--whitespace=nowarn", str(patch))
    for name in shell.git(local, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        source = local / name
        if name and source.is_file() and not source.name.startswith((".env", ".npmrc")):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, repo / name)
    count = len(shell.git(repo, "status", "--porcelain", "--untracked-files=all").splitlines())
    if count:
        shell.commit(repo, "chore: include uncommitted changes from your folder")
    return count


def _discovery(state: RunState):
    profile = discovery.run(state["run_id"], Path(state["repo"]), state.get("app_dir"))
    if not profile["supported"]:
        raise RuntimeError(f"Unsupported framework: {profile['framework']}")
    version = profile["installedVersion"] or profile["declaredVersion"] or ""
    return {"profile": profile}, "passed", f"{profile['framework']} {version} in {profile['appDir']}"


def _confirm_stack(state: RunState):
    answer = _gate(state, "confirm_stack", "Is the detected technology stack correct?")
    return {"stop": not answer["approved"]}


def _analyse(state: RunState):
    catalog = indexer.latest()
    report = dependency.run(state["run_id"], Path(state["repo"]), state["profile"], catalog, state.get("audit", True))
    manifest = inventory.run(state["run_id"], Path(state["repo"]), state["profile"], catalog)
    totals = manifest["totals"]
    vulnerable = len(report["audit"].get("findings", []))
    return {}, "passed", f"{totals['elements']} elements to migrate; compatible: {report['compatible']}; {vulnerable} vulnerable packages"


def _plan(state: RunState):
    manifest = store.read_json(_dir(state) / "manifest.json")
    counts = {g["element"]: g["count"] for g in manifest["items"]}
    options = [{"type": t, "count": sum(counts.get(e, 0) for e in ELEMENTS[t])} for t in CODEMOD]
    options = [o for o in options if o["count"]]
    framework = state["profile"]["framework"]
    hops = setup.upgrade_hops(state["profile"], indexer.latest())
    note = None
    if framework != "angular":
        note = "Automatic migration supports Angular. This run ends after analysis."
    elif not options:
        note = "Nothing to migrate: this app has no plain buttons, text inputs or textareas. No code will be changed."
    other = setup.other_library(_app(state)) if framework == "angular" else None
    if other:
        used = setup.imported_names(_app(state), other)
        known = {c["name"] for c in indexer.latest()["components"]}
        missing = sorted(n for n in used if n.endswith("Component") and n not in known)
        options.insert(0, {"type": "switch-library", "count": len(used),
                           "label": f"Switch from {other} to {setup.LIBRARY} ({len(used)} imports)"})
        note = f"This app uses {other}. It will be replaced with {setup.LIBRARY}."
        note += " The two libraries differ, so allow the AI agent or the build may fail."
        if hops:
            note += f" Angular is upgraded to {hops[-1]} in the same step, and you review both together."
        if missing:
            note += f" Not in the new library, needs a person or the AI agent: {', '.join(missing)}."
    switch_hops, hops = (hops, []) if other else ([], hops)
    answer = _gate(state, "plan", "Choose what to migrate", options=options, hops=hops,
                   canMigrate=framework == "angular" and bool(options), note=note)
    chosen = [t for t in CODEMOD if t in (answer.get("selection") or [o["type"] for o in options])]
    return {"stop": not answer["approved"] or framework != "angular" or not (chosen or other), "queue": chosen, "hops": hops, "switch_hops": switch_hops}


# ---- preparation -------------------------------------------------------------------------------

def _prepare(state: RunState):
    app, log = _app(state), _dir(state) / "logs" / "install.log"
    setup.install(app, log)
    shell.discard(Path(state["repo"]))
    baseline = verify.run(app, _dir(state), "baseline")
    if not baseline["ok"]:
        raise RuntimeError("The app does not build before any change, so nothing can be verified:\n" + baseline["buildError"])
    store.write_json(_dir(state) / "verify-baseline.json", baseline)
    blank = sum(p["blank"] for p in baseline["pages"])
    note = f"; {blank} pages render blank without a back end or sign-in" if blank else ""
    return {"baseline": baseline}, "passed", f"app builds; {len(baseline['pages'])} pages captured{note}"


def _change(state: RunState, key: str, title: str, message: str, work) -> dict:
    """One reversible change: apply, verify, repair once, ask a person, then commit or discard."""
    repo, app, run_dir = Path(state["repo"]), _app(state), _dir(state)
    step_file = run_dir / f"step-{key}.json"
    step = store.read_json(step_file)
    if not step or step.get("decided"):  # not on resume: the change is already in the working copy
        shell.discard(repo)
        store.update_state(state["run_id"], current=key, status="running")
        _record(state, key, "running")
        try:
            details = work() or {}
            result = verify.run(app, run_dir, key, state["baseline"])
            attempts = 3 if state.get("allow_ai") and llm.available()[0] else 0
            for attempt in range(1, attempts + 1):  # each fix can uncover the next compile error
                if result["ok"]:
                    break
                shell.checkpoint()
                store.audit(state["run_id"], "ai_repair", step=key, attempt=attempt)
                changed = shell.git(repo, "diff", "--name-only", "--relative=" + state["profile"]["appDir"].strip(".")).split()
                templates = [c.removesuffix(".ts") + ".html" for c in changed if c.endswith(".ts")]
                llm.repair(app, sorted(set(changed + templates)),
                           result["buildError"] or "\n".join(result["newConsoleErrors"]), indexer.latest())
                result = verify.run(app, run_dir, key, state["baseline"])
        except Exception as error:
            details, result = {}, {"ok": False, "buildError": str(error)[-3000:], "pages": [], "newConsoleErrors": [], "note": None}
        step = {"key": key, "title": title, "details": details, "verification": result,
                "diff": shell.diff(repo)[:200_000], "decided": False}
        if not result["ok"]:
            shell.discard(repo)
            step["decided"] = True
        store.write_json(step_file, step)

    if not step["verification"]["ok"]:
        reason = step["verification"]["buildError"] or "; ".join(step["verification"]["newConsoleErrors"])
        if key.startswith(("upgrade", "library")):
            # Nothing can follow without this step, so stop here and let the person retry it.
            step_file.unlink()
            _record(state, key, "failed", summary=reason[-1500:])
            hint = "" if state.get("allow_ai") else " The AI agent can fix such errors: start a new run with it allowed."
            raise RuntimeError(f"{title} failed and was rolled back.{hint}")
        _record(state, key, "rolled_back", summary=reason[-1500:])
        store.audit(state["run_id"], "rolled_back", step=key)
        answer = _gate(state, "failed", f"{title} failed the check and was rolled back. Continue with the next step?", step=key)
        return {"stop": not answer["approved"]}

    if not step["diff"]:
        step["decided"] = True
        store.write_json(step_file, step)
        _record(state, key, "skipped", summary="nothing could be changed automatically; see the skipped list")
        return {}

    answer = _gate(state, "review", f"Review: {title}", step=key)
    if answer["approved"]:
        commit = shell.commit(repo, message)
        _record(state, key, "committed", summary=_summary(step), commit=commit)
    else:
        shell.discard(repo)
        if (repo / state["profile"]["appDir"] / "package.json").exists() and key.startswith(("upgrade", "library")):
            setup.install(app, run_dir / "logs" / "install.log")
        _record(state, key, "rejected", summary="changes discarded")
    step["decided"] = True
    store.write_json(step_file, step)
    return {"skip": not answer["approved"]}


def _summary(step: dict) -> str:
    details = step["details"]
    if "replaced" in details:
        return f"{len(details['replaced'])} replaced, {len(details['skipped'])} left for a person"
    return "verified and committed"


def _upgrade(state: RunState):
    target = state["hops"][0]
    log = _dir(state) / "logs" / "upgrade.log"

    def work():
        setup.upgrade(_app(state), target, log)

    update = _change(state, f"upgrade-{target}", f"Upgrade Angular to {target}", f"chore: upgrade Angular to {target}", work)
    if update.get("skip"):
        update["stop"] = True  # the library cannot be installed on an old Angular
    return {**update, "hops": state["hops"][1:]}


def _library(state: RunState):
    log = _dir(state) / "logs" / "install.log"
    other = setup.other_library(_app(state))
    if not other:  # on resume after a switch, the old name is already gone from package.json
        previous = store.read_json(_dir(state) / "step-library.json") or {}
        other = previous.get("details", {}).get("switchedFrom")

    def work():
        package = state.get("library_package") or setup.default_package()
        if other:
            setup.remove_library(_app(state), other, log)
            for target in state.get("switch_hops") or []:
                setup.upgrade(_app(state), target, _dir(state) / "logs" / "upgrade.log")
            return setup.switch_library(_app(state), other, package, log)
        return {"package": setup.add_library(_app(state), package, log)}

    title = "Switch to the platform UI library" if other else "Add the platform UI library"
    message = f"chore: replace {other} with the platform UI library" if other else "chore: add platform UI library"
    update = _change(state, "library", title, message, work)
    if update.get("skip"):
        update["stop"] = True
    return update


def _migrate(state: RunState):
    element = state["queue"][0]
    catalog = indexer.latest()

    def work():
        app = _app(state)
        report = store.run_node("migrate.mjs", stdin=store.dumps({"app": str(app), "type": element, "library": catalog["library"]}))
        if state.get("allow_ai") and llm.available()[0] and report["skipped"]:
            report["aiNotes"] = llm.convert(app, element, report["skipped"], catalog)
        return report

    update = _change(state, f"migrate-{element}", f"Migrate {element} elements",
                     f"feat(ui): migrate {element} elements to the platform UI library", work)
    return {**update, "queue": state["queue"][1:]}


def _finish(state: RunState):
    run_id = state["run_id"]
    if state.get("repo"):
        base = store.read_json(_dir(state) / "state.json")["base"]
        patch = shell.git(Path(state["repo"]), "diff", "--binary", base, "HEAD")
        (_dir(state) / "migration.patch").write_text(patch + "\n", encoding="utf-8", newline="")
    apply.sync(run_id)
    stopped = state.get("stop")
    store.update_state(run_id, status="stopped" if stopped else "completed", current="done", gate=None)
    store.audit(run_id, "run_stopped" if stopped else "run_completed")
    return {}


def _next(state: RunState) -> str:
    if state.get("stop"):
        return "finish"
    if state.get("hops"):
        return "upgrade"
    if not (_dir(state) / "step-library.json").exists():
        return "library"
    return "migrate" if state.get("queue") else "finish"


def build(checkpointer):
    graph = StateGraph(RunState)
    graph.add_node("clone", _node("clone", _clone))
    graph.add_node("discovery", _node("discovery", _discovery))
    graph.add_node("confirm_stack", _confirm_stack)
    graph.add_node("analyse", _node("analyse", _analyse))
    graph.add_node("plan", _plan)
    graph.add_node("prepare", _node("prepare", lambda s: _prepare(s)))
    graph.add_node("upgrade", _upgrade)
    graph.add_node("library", _library)
    graph.add_node("migrate", _migrate)
    graph.add_node("finish", _finish)
    graph.add_edge(START, "clone")
    graph.add_edge("clone", "discovery")
    graph.add_edge("discovery", "confirm_stack")
    graph.add_conditional_edges("confirm_stack", lambda s: "finish" if s.get("stop") else "analyse", ["analyse", "finish"])
    graph.add_edge("analyse", "plan")
    graph.add_conditional_edges("plan", lambda s: "finish" if s.get("stop") else "prepare", ["prepare", "finish"])
    for node in ("prepare", "upgrade", "library", "migrate"):
        graph.add_conditional_edges(node, _next, ["upgrade", "library", "migrate", "finish"])
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
