"""Orchestrator: a LangGraph state machine with a human gate before and after every change.

It never edits code itself. Each node asks an agent to work, records the result, and moves on.
"""
import os
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import apply, cache, coverage, guard, indexer, phases, shell, store
from .agents import blocks, dependency, discovery, inventory, llm, packages, parity, setup, trace, validate, verify, web, web_parity

# Element types the codemod can migrate on its own, in the order they run.
CODEMOD = ["button", "input", "textarea"]
ELEMENTS = {"button": ["button"], "input": [f"input:{t}" for t in ("text", "email", "password", "tel", "url", "search")],
            "textarea": ["textarea"]}
# Elements the AI agent is asked about a second time when its first answer left them in place.
TABLES = {"table", "mat-table", "p-table", "nz-table", "ag-grid-angular"}


def enabled(step: str) -> bool:
    """'prepare' (install and take a baseline) runs; 'upgrade' (Angular) is turned off for now.
    'cleanup' (dead code and format) runs at the end. POD_ENABLE_STEPS=prepare,cleanup,upgrade in .env turns the upgrade on too."""
    return step in [s.strip() for s in os.environ.get("POD_ENABLE_STEPS", "prepare,cleanup").split(",")]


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
    types: list[str]  # element types chosen at the plan screen
    queue: list[str]  # components still to migrate
    queue_built: bool
    plan_done: bool  # the plan was approved: the components (and the app shell) are worked out after the library step
    auto_approve: bool  # the person pressed 'approve this and all remaining'
    baseline: dict
    stop: bool
    skip: bool
    goto: str  # start a repeat run at this step instead of at the beginning


def _dir(state) -> Path:
    return store.RUNS / state["run_id"]


def _app(state) -> Path:
    return Path(state["repo"]) / state["profile"]["appDir"]


def _technology(state) -> dict:
    """What the checks need to know for an app that is not Angular (the default)."""
    framework = state["profile"]["framework"]
    return {"framework": framework} if web.is_web(framework) else {}


def _count(state) -> None:
    """Read from the code what is migrated by now, for the page. Never the reason a step fails."""
    try:
        store.update_state(state["run_id"], coverage=coverage.snapshot(_app(state), state["source"]))
    except Exception as error:
        shell.say(f"Could not count the migrated elements: {str(error)[-200:]}")


def _learn(state, step: dict) -> None:
    """Remember what the AI agent looked at and kept, so an unchanged file is not sent to it again."""
    details = step["details"]
    if details.get("reviewed"):
        phase = details.get("phase")
        coverage.remember(state["source"], _app(state), details["reviewed"], details.get("kept") or [], indexer.latest(),
                          only=(lambda e: phases.of(e) == phase) if phase else None, by=llm.model())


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
            _record(state, name, "failed", summary=_short(error))
            store.update_state(run_id, status="failed")
            store.audit(run_id, "step_failed", step=name, error=str(error)[-1500:])
            raise
        _record(state, name, status, summary=summary)
        store.audit(run_id, f"step_{status}", step=name, summary=summary)
        return update
    return node


def _short(error: Exception) -> str:
    """For the table of steps. How to set up .npmrc is shown once, in full, below it."""
    text = str(error)
    return text.split("\n\n")[0] + " See the message below." if isinstance(error, setup.NoLibraryAccess) else text[-1500:]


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
        with (repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as f:
            f.write("\n.npmrc\n")  # it can hold a token; npm reads it, git never does
        shell.commit(repo, "baseline")
    else:
        branch = ["--branch", state["branch"]] if state.get("branch") else []
        store.WORK.mkdir(parents=True, exist_ok=True)
        shell.check(["git", "clone", "--quiet", "-c", "core.autocrlf=false", *branch, source, str(repo)], store.WORK)
    with (repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as f:
        f.write("\n.pod-dist/\nnode_modules/\n.angular/\n")
    with (repo / ".git" / "info" / "attributes").open("a", encoding="utf-8") as f:
        f.write(f"\n{web.ELEMENTS_DIR}/** -diff\n")  # the library's own files are not something to review line by line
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
        raise RuntimeError(f"Unsupported framework: {profile['framework']}. The pod migrates Angular, React and plain HTML apps.")
    profile["agent"] = web.AGENTS[profile["framework"]]
    if profile.get("buildTool"):
        raise RuntimeError(f"This is a {profile['buildTool']} app. It renders on a server or a device, where the library's web components "
                           "cannot run without extra set-up, so the pod does not change it. React apps that build to static files "
                           "(Vite, Create React App, webpack...) are supported.")
    store.write_json(_dir(state) / "app-profile.json", profile)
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
    summary = f"{totals['elements']} elements to migrate; compatible: {report['compatible']}; {vulnerable} vulnerable packages"
    framework = state["profile"]["framework"]
    if web.is_web(framework):
        use_ai = bool(state.get("allow_ai"))
        work = lambda: web.analyse(_app(state), framework, catalog, use_ai)
        analysis = coverage.cached(state["source"], _app(state), "@analysis", web.source_files(_app(state), framework), work) \
            if use_ai else work()
        store.write_json(_dir(state) / "web-analysis.json", analysis)
        found = sum(i["count"] for f in analysis["files"] for i in f["items"])
        layout = ", ".join(analysis["shellFiles"]) or "no header or menu yet"
        summary = (f"{web.AGENTS[framework]} ({analysis['by']}): {found} elements in {len(analysis['files'])} files; "
                   f"layout: {layout}; {vulnerable} vulnerable packages")
        store.update_state(state["run_id"], analysis=analysis)
    _count(state)
    return {}, "passed", summary


def _plan(state: RunState):
    manifest = store.read_json(_dir(state) / "manifest.json")
    counts = {g["element"]: g["count"] for g in manifest["items"]}
    options = [{"type": t, "count": sum(counts.get(e, 0) for e in ELEMENTS[t])} for t in CODEMOD]
    options = [o for o in options if o["count"]]
    framework = state["profile"]["framework"]
    hops = setup.upgrade_hops(state["profile"], indexer.latest()) if enabled("upgrade") else []
    note = None
    if web.is_web(framework):
        options = []
        note = (f"This is a {'React' if framework == 'react' else 'plain HTML'} app, so there is no Angular upgrade. The library's "
                "web components are used. The header and side menu sit beside your content, never around it, so events keep working.")
        if not (state.get("allow_ai") and llm.available()[0]):
            note += " The AI agent is off, so only the library is installed and set up: converting your files needs the agent."
    elif not options:
        note = ("This app has no plain buttons, text inputs or textareas that can be converted automatically. "
                "The library is still installed and set up, and the app shell is still migrated first.")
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
    steps = []
    version = (indexer.latest() or {}).get("version", "")
    if web.is_web(framework):
        where = "import it in your entry file" if framework == "react" else f"copy its elements into {web.ELEMENTS_DIR} and load them in every page"
        steps = [f"Install {setup.LIBRARY}@{version} with npm and {where}",
                 "Add the platform UI layout: header, and the side menu if the app has one",
                 "Convert the other files one by one to library elements"]
    elif framework == "angular":
        steps = [f"Install {setup.LIBRARY}@{version} with npm and set up its styles",
                 "Migrate the app shell (header, menu, layout): the entry point comes first",
                 "Update every icon, the breadcrumb and the loaders to the platform UI icons, breadcrumb and spinner",
                 "Migrate in phases, each built and checked before the next: P1 forms (buttons, inputs, selects, radios), "
                 "P2 other components (cards, tabs, menus), P3 tables and dialogs (each table is analysed first)",
                 "Remove the old UI packages, styles and fonts nothing uses any more (Material theme, icon font, ...)",
                 "Remove the dead code this made unused and format the changed files"]
    answer = _gate(state, "plan", "Choose what to migrate", options=options, hops=hops, steps=steps,
                   canMigrate=True, note=note, agent=web.AGENTS[framework],
                   next=("install packages, build the app as it is now and take screenshots. This can take several minutes."
                         if enabled("prepare") else
                         "add the library, which also installs the packages. 'Install and take baseline' is turned off."))
    selection = answer.get("selection")  # None means: everything offered; an empty list means: none of the element types
    chosen = [t for t in CODEMOD if t in ([o["type"] for o in options] if selection is None else selection)]
    return {"stop": not answer["approved"], "types": chosen, "queue": [],
            "queue_built": False, "plan_done": True, "hops": hops, "switch_hops": switch_hops}


# ---- preparation -------------------------------------------------------------------------------

def _prepare(state: RunState):
    app, log = _app(state), _dir(state) / "logs" / "install.log"
    target = setup.major(indexer.latest().get("peerDependencies", {}).get("@angular/core"))
    if not enabled("upgrade") and target and state["profile"]["framework"] == "angular":
        _record(state, f"upgrade-{target}", "disabled", title=f"Upgrade Angular to {target}",
                summary="turned off for now; the library is installed on your current Angular")
    if not state.get("library_package"):
        setup.check_library_access(app, indexer.latest()["version"])
    if not enabled("prepare"):  # the first change that passes becomes what later steps are compared with
        return {"baseline": None}, "disabled", "turned off for now; adding the library installs the packages"
    if (app / "package.json").exists() or state["profile"]["framework"] != "html":  # plain HTML may have no packages
        setup.install(app, log)
    shell.discard(Path(state["repo"]))
    reused = None if os.environ.get("POD_FAKE_BUILD") else cache.restore_baseline(app, _dir(state))
    if reused:  # the same code was built and captured before: nothing to build or capture again
        baseline = reused
        shell.say("Baseline: this exact code was built and captured before; those results are reused")
    else:
        baseline = verify.run(app, _dir(state), "baseline", **_technology(state))
        if not baseline["ok"]:
            raise RuntimeError("The app does not build before any change, so nothing can be verified:\n" + baseline["buildError"])
        if not os.environ.get("POD_FAKE_BUILD"):
            cache.save_baseline(app, _dir(state), baseline)
    store.write_json(_dir(state) / "verify-baseline.json", baseline)
    blank = sum(p["blank"] for p in baseline["pages"])
    note = f"; {blank} pages render blank without a back end or sign-in" if blank else ""
    return {"baseline": baseline}, "passed", (f"app builds; {len(baseline['pages'])} pages captured{note}"
                                                + (" (reused: the code is unchanged since an earlier run)" if reused else ""))


def _change(state: RunState, key: str, title: str, message: str, work) -> dict:
    """One reversible change: apply, verify, repair once, ask a person, then commit or discard."""
    repo, app, run_dir = Path(state["repo"]), _app(state), _dir(state)
    step_file = run_dir / f"step-{key}.json"
    step = store.read_json(step_file)
    if not step or step.get("decided"):  # not on resume: the change is already in the working copy
        shell.discard(repo)
        store.update_state(state["run_id"], current=key, status="running")
        _record(state, key, "running", title=title)
        trace.STEP.set(key)  # every AI call from here on belongs to this step
        try:
            if not os.environ.get("POD_FAKE_BUILD") and (app / "package.json").exists() and not (app / "node_modules").exists():
                # another run took this one's packages (see cache.restore_packages), or they were never installed
                setup.install(app, run_dir / "logs" / "install.log")
            details = work() or {}
            framework = state["profile"]["framework"]
            attempts = 3 if state.get("allow_ai") and llm.available()[0] else 0
            hints = {"names": True}
            version = web.major(state["profile"].get("installedVersion") or state["profile"].get("declaredVersion"))

            def full():  # build, page checks, and the validation agent: is everything still possible that was before?
                if key.startswith("migrate-") and not shell.diff(repo):  # the code is what the last step left, and that passed
                    shell.say("Nothing changed in this step, so there is nothing to build or check")
                    return {"label": key, "ok": True, "buildError": "", "pages": [], "newConsoleErrors": [], "note": None}
                static = None
                # This one reads Angular templates; React and plain HTML are compared by web_parity, after the page checks.
                if attempts and not web.is_web(framework) and validate.enabled():
                    early, static = _before_the_build(repo, app, hints["names"])
                    if early:
                        hints["names"] = False  # said once: the library may be newer than the catalog, so the build has the last word
                        return early
                found = verify.run(app, run_dir, key, state.get("baseline"), **_technology(state))
                if web.is_web(framework):
                    static = {"check": lambda: web_parity.check(repo, app, version if framework == "react" else None, indexer.latest())}
                return validate.attach(found, repo, indexer.latest(), static)

            def check():
                found = full()
                trace.verdict(state["run_id"], key, found["ok"], verify.problems(found))  # how good was that answer?
                return found

            result = check()
            last_error = None
            for attempt in range(1, attempts + 1):  # each fix can uncover the next compile error, or the next lost behaviour
                if result["ok"]:
                    break
                error_now = verify.problems(result)
                if error_now == last_error:  # the last fix changed nothing that matters: stop paying for the same answer
                    shell.say("AI agent: the same error is still there, so it stops trying")
                    break
                last_error = error_now
                shell.checkpoint()
                store.audit(state["run_id"], "ai_repair", step=key, attempt=attempt)
                # Against HEAD: the checks above stage everything, and an unstaged diff would then be empty, so the AI agent
                # would be asked to repair files it never gets to see.
                shell.git(repo, "add", "-A")
                changed = [n for n in shell.git(repo, "diff", "--cached", "--name-only", "-z", "--relative=" + state["profile"]["appDir"].strip("."),
                                                "HEAD").split("\0") if n]
                templates = [c.removesuffix(".ts") + ".html" for c in changed if c.endswith(".ts")]
                system = web.system_prompt(framework, state["profile"].get("installedVersion") or state["profile"].get("declaredVersion")) \
                    if web.is_web(framework) else None
                code_before = shell.diff(repo)
                llm.repair(app, sorted(set(changed + templates)), error_now, indexer.latest(),
                           *([system] if system else []))
                if shell.diff(repo) == code_before and result.get("unbuilt") and not validate.failing_units(result):
                    result = check()  # only a name that is not in the catalog: let the build decide
                    continue
                if shell.diff(repo) == code_before:  # building the same code again would only take time to fail the same way
                    shell.say("AI agent: it had no change to offer for this, so it stops trying")
                    break
                if system:
                    web.check(app, changed, indexer.latest())
                result = check()
            # React and HTML: a page and its script change together, so the whole step is undone instead of one file.
            if not result["ok"] and not result["buildError"] and not web.is_web(framework) and validate.failing_units(result):
                # Still lost after the repairs (or no AI agent): put those components back as they were. The app keeps
                # working exactly as before, and the review page says what stayed and why.
                put_back = validate.restore(repo, result)
                if put_back:
                    shell.say("Validation agent: behaviour that has no equivalent would be lost; put back as before: " + ", ".join(put_back))
                    store.audit(state["run_id"], "validation_restored", step=key, files=put_back)
                    result = check()
                    result.setdefault("parity", {"findings": [], "proved": [], "unverified": []})["restored"] = put_back
                    details.setdefault("aiNotes", []).append(
                        "Validation agent: kept the original code of " + ", ".join(put_back)
                        + " because converting it would have lost behaviour the library does not have.")
                    details["validationRestored"] = put_back
        except shell.Skipped:
            control = shell.CURRENT.get()
            control.skipping = False  # so the clean-up below is not skipped as well
            shell.discard(repo)
            _record(state, key, "skipped", title=title, summary="skipped by you; the step was undone")
            store.audit(state["run_id"], "skipped", step=key)
            # Nothing can follow a skipped library or upgrade step, so the run ends there.
            return {"stop": True} if key.startswith("library") else {}
        except setup.NoLibraryAccess as error:  # not the app's fault and nothing for the AI agent: say what to do
            shell.discard(repo)
            _record(state, key, "failed", title=title, summary=_short(error))
            raise
        except Exception as error:
            import traceback
            where = traceback.extract_tb(error.__traceback__)[-1]  # the raising line, so a crash is findable from the log
            shell.say(f"Step crashed in {Path(where.filename).name}:{where.lineno} ({where.name}): {error}")
            details, result = {}, {"ok": False, "buildError": str(error)[-3000:], "pages": [], "newConsoleErrors": [], "note": None}
        step = {"key": key, "title": title, "details": details, "verification": result,
                "diff": shell.diff(repo)[:200_000], "decided": False}
        step["warnings"] = guard.risky_additions(step["diff"])  # shown on the review page, never hidden
        if not result["ok"]:
            shell.discard(repo)
            step["decided"] = True
        store.write_json(step_file, step)

    if not step["verification"]["ok"]:
        reason = verify.problems(step["verification"])
        if key.startswith(("upgrade", "library")):
            # Nothing can follow without this step, so stop here and let the person retry it.
            step_file.unlink()
            _record(state, key, "failed", title=title, summary=reason[-1500:])
            hint = "" if state.get("allow_ai") else " The AI agent can fix such errors: start a new run with it allowed."
            if not state.get("baseline"):
                hint += " The app was not built before this change (that step is turned off), so check that it builds on its own."
            raise RuntimeError(f"{title} failed and was rolled back.{hint}")
        _record(state, key, "rolled_back", title=title, summary=reason[-1500:])
        store.audit(state["run_id"], "rolled_back", step=key)
        answer = _gate(state, "failed", f"{title} failed the check and was rolled back. Continue with the next step?", step=key)
        return {"stop": not answer["approved"]}

    if not step["diff"]:
        step["decided"] = True
        store.write_json(step_file, step)
        _learn(state, step)
        if key == "library":  # an earlier approval already put it in: nothing left to add, and nothing missing
            _record(state, key, "committed", title=title, summary="the library is already in place")
        else:
            _record(state, key, "skipped", title=title, summary="nothing could be changed automatically; see the skipped list")
        return {}

    if state.get("auto_approve") and key.startswith("migrate-") and key not in REVIEWED_ALWAYS:
        answer = {"approved": True, "by": "approve-all"}
        store.audit(state["run_id"], "auto_approved", step=key)
    else:
        answer = _gate(state, "review", f"Review: {title}", step=key)
    adopted = {}
    if answer["approved"]:
        if not state.get("baseline"):  # no baseline step: compare later changes with this approved one
            adopted = {"baseline": step["verification"]}
            store.write_json(run_dir / "verify-baseline.json", step["verification"])
        commit = shell.commit(repo, message)
        _record(state, key, "committed", title=title, summary=_summary(step), commit=commit)
        _learn(state, step)
        _count(state)
        try:  # the approved change goes into your own folder right now, not at the end of the run
            local = apply.sync(state["run_id"])
            if local:
                shell.say(f"Your folder: {local['written']} files written, {local['removed']} removed"
                          + (f", {len(local['conflicts'])} left alone because you changed them" if local["conflicts"] else ""))
        except Exception as error:  # the step is already approved and committed; do not fail it over this
            shell.say(f"Could not write to your folder: {str(error)[-300:]}")
    else:
        shell.discard(repo)
        if (repo / state["profile"]["appDir"] / "package.json").exists() and key.startswith(("upgrade", "library")):
            setup.install(app, run_dir / "logs" / "install.log")
        _record(state, key, "rejected", title=title, summary="changes discarded")
    step["decided"] = True
    store.write_json(step_file, step)
    return {"skip": not answer["approved"], **({"stop": True} if answer.get("stopRun") else {}), **adopted, **({"auto_approve": True} if answer.get("all") else {})}


def _before_the_build(repo: Path, app: Path, look_at_names: bool = True) -> tuple[dict | None, dict | None]:
    """Two checks that take a second and cost nothing: is behaviour lost, does an element not exist in the library? When
    one fails, the AI agent can repair it at once; a build and a round of page checks would only find the same later.
    Returns (a failed result or None, the static findings to use again after the build)."""
    try:
        static = validate.static_check(repo, indexer.latest())
        names = llm.invented(app, [p.relative_to(app).as_posix() for n in validate.changed_files(repo)
                                   if (p := repo / n).is_relative_to(app)], indexer.latest())
    except Exception:  # the full check says what is wrong
        return None, None
    names = names if look_at_names else []
    if static["ok"] and not names:
        return None, static
    found = validate.attach({"label": "", "unbuilt": True, "ok": not names, "pages": [], "newConsoleErrors": [], "note": None, "buildError": ""},
                            repo, indexer.latest(), static)
    if names:
        found["newConsoleErrors"] = [f"<{name}> is not in the library's catalog. Use a component from the catalog, or keep the original element."
                                     for name in names]
    shell.say("Checked before building: " + verify.problems(found)[:300])
    return found, static


def _summary(step: dict) -> str:
    details = step["details"]
    if details.get("validationRestored"):
        return (f"{(details.get('summary') or _plain_summary(details))}; kept as before by the validation agent: "
                f"{', '.join(details['validationRestored'])}")[:600]
    if details.get("summary"):
        return details["summary"]
    return _plain_summary(details)


def _plain_summary(details: dict) -> str:
    if "converted" in details:
        return f"{details['converted']} converted" + (f", {details['left']} kept (see why in the inventory)" if details["left"] else "")
    if "aiNotes" in details and not details.get("replaced"):
        return "converted by the AI agent; check the changes"
    if "replaced" in details:
        replaced, skipped = details["replaced"], details["skipped"]
        return f"{len(replaced) if isinstance(replaced, list) else replaced} replaced, {len(skipped)} left for a person"
    return "verified and committed"


def _upgrade(state: RunState):
    target = state["hops"][0]
    log = _dir(state) / "logs" / "upgrade.log"

    def work():
        setup.upgrade(_app(state), target, log)

    update = _change(state, f"upgrade-{target}", f"Upgrade Angular to {target}", f"chore: upgrade Angular to {target}", work)
    status = (store.read_json(_dir(state) / "state.json")["steps"].get(f"upgrade-{target}") or {}).get("status")
    if update.get("skip") or status in ("skipped", "rejected"):
        # The person chose to keep the old Angular. Carry on: the library is installed against it and the
        # build check says whether that works.
        update = {k: v for k, v in update.items() if k not in ("skip", "stop")}
        shell.say(f"Angular {target} was not applied; the library will be installed on the current Angular")
    return {**update, "hops": state["hops"][1:]}


def _library(state: RunState):
    log = _dir(state) / "logs" / "install.log"
    framework = state["profile"]["framework"]
    if web.is_web(framework):
        def web_work():
            package = state.get("library_package") or setup.default_package()
            return web.add_library(_app(state), framework, indexer.latest()["version"], package, log)

        update = _change(state, "library", "Add the platform UI library", "chore: add platform UI library", web_work)
        if update.get("skip"):
            update["stop"] = True
        return update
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
        if state.get("library_package"):  # a package someone chose on purpose is used as given
            return {"package": setup.add_library(_app(state), package, log)}
        return {"package": setup.add_library_from_registry_first(
            _app(state), indexer.latest()["version"], setup.default_package(), log)}

    title = "Switch to the platform UI library" if other else "Add the platform UI library"
    message = f"chore: replace {other} with the platform UI library" if other else "chore: add platform UI library"
    update = _change(state, "library", title, message, work)
    if update.get("skip"):
        update["stop"] = True
    return update


def _angular_major(state) -> int:
    profile = state["profile"]
    return setup.major(profile.get("installedVersion") or profile.get("declaredVersion"))


def _run_codemod(state, app: Path | None = None, **options) -> dict:
    return store.run_node("migrate.mjs", stdin=store.dumps({
        "app": str(app or _app(state)), "types": state["types"], "library": indexer.latest()["library"],
        "angularMajor": _angular_major(state), **options}))


def _id(component: dict) -> str:
    """What the queue holds: a file can be in the plan once per phase, so the file alone is not enough."""
    return component.get("id") or component["path"]


def _component_key(path: str) -> str:
    return "migrate-" + re.sub(r"[^A-Za-z0-9]+", "_", path.removesuffix(".ts")).strip("_")


SHELL = "@shell"  # the queue entry for the application shell; it always goes first, it is the entry point
SHELL_KEY = "migrate-shell"
LOADERS, LOADERS_KEY = "@loaders", "migrate-loaders"            # then the loading indicators ...
BREADCRUMB, BREADCRUMB_KEY = "@breadcrumb", "migrate-breadcrumb"  # ... the breadcrumb ...
ICONS, ICONS_KEY = "@icons", "migrate-icons"                    # ... every icon ...
CLEANUP, CLEANUP_KEY = "@cleanup", "migrate-cleanup"            # ... and, after every component, the dead code and the format
PACKAGES, PACKAGES_KEY = "@packages", "migrate-packages"        # ... the old UI packages, styles and fonts nothing uses any more ...
COMMON = (SHELL, LOADERS, BREADCRUMB, ICONS, PACKAGES, CLEANUP)
REVIEWED_ALWAYS = {SHELL_KEY, LOADERS_KEY, BREADCRUMB_KEY, PACKAGES_KEY, CLEANUP_KEY}  # never approved by 'approve all'
# What each AI common step looks for, what it must leave behind, and the library parts it may use.
AI_COMMON = {
    LOADERS: {"key": LOADERS_KEY, "title": "Update the loaders to the platform UI spinner", "marker": "pui-lib-spinner",
              "component": "SpinnerComponent", "rules": "LOADER_RULES", "focus": ["spinner", "loader", "loading"],
              "tag": re.compile(r"<(mat-spinner|mat-progress-spinner|p-progressspinner)\b|class=\"[^\"]*\b(spinner|loader|spinner-border|"
                                r"spinner-grow|spinner-overlay|loading-overlay|loading-spinner)\b", re.I),
              "name": re.compile(r"loading|spinner|loader", re.I)},
    BREADCRUMB: {"key": BREADCRUMB_KEY, "title": "Update the breadcrumb to the platform UI breadcrumb", "marker": "pui-lib-breadcrumb",
                 "component": "BreadcrumbComponent", "rules": "BREADCRUMB_RULES", "focus": ["breadcrumb", "icon"],
                 "tag": re.compile(r"<(mat-breadcrumb|xng-breadcrumb|ngb-breadcrumb|p-breadcrumb)\b|aria-label=\"breadcrumb\"|"
                                   r"class=\"[^\"]*\bbreadcrumb", re.I),
                 "name": re.compile(r"breadcrumb", re.I)},
}


def _common_files(app: Path, step: dict) -> list[str]:
    """Templates (and their component code) that still draw this part themselves, not with the library."""
    found: list[str] = []
    for html in sorted((app / "src").rglob("*.html")) if (app / "src").is_dir() else []:
        if "node_modules" in html.parts:
            continue
        text = html.read_text(encoding="utf-8", errors="ignore")
        if step["marker"] in text:
            continue
        if step["tag"].search(text) or (step["name"].search(html.name) and text.strip()):
            found += llm._with_component(app, html.relative_to(app).as_posix())
    return found[:12]


def _loader_files(app: Path) -> list[str]:
    return _common_files(app, AI_COMMON[LOADERS])


def _shell_info(state) -> dict | None:
    info = store.run_node("shell.mjs", stdin=store.dumps({"app": str(_app(state))}))
    return info if info.get("found") and not info.get("migrated") else None


# Elements that belong to the layout: the app shell step replaces them, not a component step.
LAYOUT_ELEMENTS = {"header", "nav", "aside", "class:sidebar", "footer"}


def _pending(state, shell_files: set[str], app: Path | None = None, phase: int | None = None) -> dict[str, list[dict]]:
    """Per component, every element that still has a library component to move to (of one phase, when given)."""
    app = app or _app(state)
    codemod_types = {e for t in CODEMOD for e in ELEMENTS[t]}
    chosen = {e for t in state.get("types") or [] for e in ELEMENTS[t]}
    found: dict[str, list[dict]] = {}
    for item in coverage.candidates(app, indexer.latest()):
        if item["element"] in codemod_types and item["element"] not in chosen:
            continue  # unticked at the plan screen
        if (item["element"] in LAYOUT_ELEMENTS or item["element"] == blocks.ELEMENT) and item["file"] in shell_files:
            continue  # the app shell step takes care of it
        if phase and phases.of(item["element"]) != phase:
            continue
        found.setdefault(coverage.component_of(app, item["file"]), []).append(item)
    return found


def _unchanged_since_review(state) -> dict[str, dict[str, str]]:
    """file -> elements the AI agent already looked at and kept, for files that have not changed since."""
    return coverage.reviewed(state["source"], _app(state))


def _plan_web(state) -> list[dict]:
    """From the analysis: the layout first, then one step per file."""
    analysis = store.read_json(_dir(state) / "web-analysis.json") or {"files": [], "shellFiles": [], "menuKind": "none"}
    names = {"sidebar": "header and side menu", "menu": "header and its menu"}
    found = [{"key": SHELL_KEY, "path": SHELL, "shell": True, "replaced": 0, "left": 0,
              "title": f"Add the platform UI layout ({names.get(analysis['menuKind'], 'header')})"}]
    reviewed = _unchanged_since_review(state)
    # The scanner finds what the page lists as left; the analysis adds what only a reader sees (a fake button, a spinner).
    pending = web.pending(_app(state), indexer.latest(), set(analysis["shellFiles"]))
    plans = {p["path"]: p["items"] for p in analysis["files"]}
    readable = set(web.source_files(_app(state), state["profile"]["framework"]))
    for path in [*plans, *(p for p in pending if p not in plans and p in readable)]:
        if path in reviewed and all(i["element"] in reviewed[path] for i in pending.get(path) or plans[path]):
            continue
        items = [i for i in plans.get(path, []) if not (i["element"] in LAYOUT_ELEMENTS and path in analysis["shellFiles"])]
        if not items:
            count = Counter((i["element"], i["replacement"]) for i in pending.get(path, []))
            items = [{"element": e, "replacement": r, "count": n} for (e, r), n in count.items()]
        if items:
            found.append({"key": _component_key(path), "path": path, "title": f"Migrate {path}",
                          "replaced": sum(i["count"] for i in items), "left": 0, "items": items})
    return found


def _migrate_web(state: RunState, info: dict, catalog: dict) -> dict:
    framework = state["profile"]["framework"]
    usable, why = llm.available()
    if not (state.get("allow_ai") and usable):
        reason = "the AI agent is off for this run" if not state.get("allow_ai") else f"the AI agent is not ready ({why})"
        _record(state, info["key"], "skipped", title=info["title"],
                summary=f"not migrated: {reason}. Converting a {framework} app needs the AI agent. Turn on the AI agent and run again.")
        return {}
    version = state["profile"].get("installedVersion") or state["profile"].get("declaredVersion")
    analysis = store.read_json(_dir(state) / "web-analysis.json") or {"files": [], "shellFiles": [], "menuKind": "none"}

    def work():
        if info.get("shell"):
            title = state["profile"].get("packageName") or Path(state["source"]).name
            return web.migrate_shell(_app(state), framework, version, analysis, catalog, title)
        details = web.migrate_component(_app(state), framework, version, info["path"], info["items"], catalog)
        return {**details, "reviewed": [info["path"]]}

    return _change(state, info["key"], info["title"], f"feat(ui): {info['title'].lower()} to the platform UI library", work)


def _plan_components(state) -> list[dict]:
    """Dry run: which components have something to migrate. Nothing is changed."""
    if web.is_web(state["profile"]["framework"]):
        return _plan_web(state)
    report = _run_codemod(state, dry=True) if state.get("types") else {"components": {}}
    found = []
    shell_info = _shell_info(state)
    if shell_info:
        names = {"sidebar": "header and side menu", "menu": "header and its menu", "header": "header", "plain": "layout"}
        found.append({"key": SHELL_KEY, "path": SHELL, "shell": True, "replaced": 0, "left": 0,
                      "title": f"Migrate the app shell ({shell_info['shell']['className']}: {names[shell_info['kind']]})"})
    icons = _run_codemod({**state, "types": []}, dry=True, icons=True)
    if icons["replaced"]:  # deterministic and cheap, so before the steps that ask the AI agent: they then have less to read
        found.append({"key": ICONS_KEY, "path": ICONS, "common": "icons", "replaced": len(icons["replaced"]), "left": 0, "codemod": 1,
                      "title": f"Update the icons to the platform UI icons ({len(icons['replaced'])} found)"})
    for path in (BREADCRUMB, LOADERS):
        spec = AI_COMMON[path]
        files = _common_files(_app(state), spec)
        if files:
            found.append({"key": spec["key"], "path": path, "common": path[1:], "files": files, "replaced": 0, "left": 0, "title": spec["title"]})
    shell_files = set((shell_info or {}).get("files") or [])
    reviewed = _unchanged_since_review(state)

    def rank(path: str, elements: set) -> int:  # dialogs first (their callers change with them), tables last: they are the biggest
        if elements & {"mat-dialog", "class:modal"} or re.search(r"dialog|modal|confirm", path, re.I):
            return 0
        return 2 if elements & TABLES else 1

    # One pass over the app per phase (forms, then the other components, then tables and dialogs). A phase is finished,
    # built and page-checked before the next starts, so the app runs after every phase.
    for phase in (phases.FORMS, phases.COMPONENTS, phases.DATA):
        pending = _pending(state, shell_files, phase=phase)
        names = set(pending)
        if phase == phases.FORMS:  # the codemod (buttons, inputs, text areas) belongs to the forms phase
            names |= set(report["components"])
        order = sorted(names, key=lambda p: (rank(p, {i["element"] for i in pending.get(p, [])}), p))
        for path in order:
            codemod = (report["components"].get(path) or {}).get("replaced", 0) if phase == phases.FORMS else 0
            items = pending.get(path, [])
            if not codemod and all(i["element"] in reviewed.get(i["file"], {}) for i in items):
                continue  # nothing new here since the last run: not sent to the AI agent again
            found.append({"key": _component_key(path) + f"_p{phase}", "id": f"{path}#p{phase}", "path": path, "phase": phase,
                          "title": f"{phases.name(phase)}: {Path(path).stem} ({Path(path).parent.as_posix()})",
                          "replaced": max(codemod, len(items)), "left": 0, "codemod": codemod})
    if found and packages.installed(_app(state)):  # decided when it runs: only what nothing uses any more is removed
        found.append({"key": PACKAGES_KEY, "path": PACKAGES, "common": "packages", "replaced": 0, "left": 0, "codemod": 1,
                      "title": "Remove the old UI packages, styles and fonts nothing uses any more"})
    if enabled("cleanup") and found:
        found.append({"key": CLEANUP_KEY, "path": CLEANUP, "common": "cleanup", "replaced": 0, "left": 0, "codemod": 1,
                      "title": "Remove dead code and format the code"})
    return found


def _migrate_shell(state: RunState, info: dict, catalog: dict) -> dict:
    """The layout around every page. Different in every app, so the AI agent rewrites it; the same build and page
    checks and the same human review as any other step decide whether it stays."""
    usable, why = llm.available()
    if not (state.get("allow_ai") and usable):
        reason = ("the AI agent is off for this run" if not state.get("allow_ai") else f"the AI agent is not ready ({why})")
        _record(state, SHELL_KEY, "skipped", title=info["title"],
                summary=f"not migrated: {reason}. The header, user menu and navigation differ in every app, so start a new run "
                        "with 'Allow the AI agent' ticked to migrate the shell. The rest of the migration goes on.")
        return {}
    shape = _shell_info(state) or {}

    def work():
        if not shape:
            raise RuntimeError("The application shell was not found any more.")
        notes = llm.migrate_shell(_app(state), shape, catalog)
        html = (_app(state) / shape["shell"]["html"]).read_text(encoding="utf-8") if shape["shell"]["html"] else ""
        code = (_app(state) / shape["shell"]["ts"]).read_text(encoding="utf-8")
        template = html or code  # a component without a .html file keeps its template inside the TypeScript
        slot = shape.get("slot") or ("<router-outlet" if shape.get("outlet", True) else "")
        lost_outlet = bool(slot) and slot not in template
        if "pui-lib-app-shell" not in template or lost_outlet or "PuiAppShellComponent" not in code:
            raise RuntimeError("The AI agent did not produce a working app shell (the template must use pui-lib-app-shell with "
                               "the page content inside it, and its TypeScript must import PuiAppShellComponent). Nothing was kept.")
        return {"aiNotes": notes, "replaced": [shape["shell"]["selector"]], "skipped": []}

    return _change(state, SHELL_KEY, info["title"], "feat(ui): migrate the app shell to the platform UI library", work)


def _cleanup(state: RunState, info: dict, catalog: dict) -> dict:
    """The dead code agent: remove what the migration made unused, then format what it changed. No AI tokens."""
    repo, app_dir = Path(state["repo"]), state["profile"]["appDir"].strip("./\\")
    base = store.read_json(_dir(state) / "state.json")["base"]
    relative = ["--relative=" + app_dir] if app_dir else []
    changed = [p for p in shell.git(repo, "diff", "--name-only", *relative, base, "HEAD").split("\n")
               if p and p.endswith((".ts", ".html", ".scss", ".css"))]
    before = {}
    for name in changed:
        blob = apply._blob(repo, base, f"{app_dir}/{name}" if app_dir else name)
        if blob is not None and name.endswith((".html", ".ts")):
            before[name] = blob.decode("utf-8", errors="ignore").replace("\r\n", "\n")
    library = {c["name"]: c["selector"] for c in catalog["components"]}

    def work():
        report = store.run_node("cleanup.mjs", stdin=store.dumps(
            {"app": str(_app(state)), "files": changed, "before": before, "library": library, "format": True}))
        notes = ([f"removed file {f}" for f in report["removedFiles"]] + [f"removed {i}" for i in report["removedImports"]]
                 + [f"removed unused {m}" for m in report["removedMembers"]] + [f"formatted {f}" for f in report["formatted"]]
                 + ([report["note"]] if report["note"] else []))
        for line in notes[:12]:
            shell.say("Dead code agent: " + line)
        summary = (f"{len(report['removedFiles'])} files, {len(report['removedImports'])} imports and {len(report['removedMembers'])} "
                   f"members removed; {len(report['formatted'])} files formatted")
        return {"aiNotes": notes, "replaced": report["removedFiles"], "skipped": [], "summary": summary}
    return _change(state, CLEANUP_KEY, info["title"], "chore: remove dead code and format the migrated files", work)


def _migrate_common(state: RunState, info: dict, catalog: dict) -> dict:
    """The steps every app needs after the app shell: icons, the breadcrumb, loading indicators; dead code at the end."""
    if info["path"] == CLEANUP:
        return _cleanup(state, info, catalog)
    if info["path"] == PACKAGES:
        return _change(state, PACKAGES_KEY, info["title"], "chore: remove the old UI packages, styles and fonts",
                       lambda: packages.run(_app(state), _dir(state) / "logs" / "packages.log"))
    if info["path"] == ICONS:
        def icons():
            report = _run_codemod({**state, "types": []}, icons=True)
            report.update(converted=len(report["replaced"]), left=len(report["skipped"]))
            return report
        return _change(state, ICONS_KEY, info["title"], "feat(ui): migrate icons to the platform UI library", icons)
    spec = AI_COMMON[info["path"]]
    usable, why = llm.available()
    if not (state.get("allow_ai") and usable):
        reason = "the AI agent is off for this run" if not state.get("allow_ai") else f"the AI agent is not ready ({why})"
        _record(state, spec["key"], "skipped", title=info["title"],
                summary=f"not migrated: {reason}. This part differs in every app, so turn on the AI agent and run again.")
        return {}

    def ask():
        files = [f for f in info["files"] if (_app(state) / f).is_file()]
        notes = llm.migrate_common(getattr(llm, spec["rules"]), _app(state), files, catalog, spec["focus"])
        text = "".join((_app(state) / f).read_text(encoding="utf-8", errors="ignore") for f in files)
        if spec["marker"] not in text or spec["component"] not in text:
            raise RuntimeError(f"The AI agent did not produce {spec['marker']} (the template must use it and its TypeScript "
                               f"must import {spec['component']}). Nothing was kept.")
        return {"aiNotes": notes, "replaced": files, "skipped": []}
    return _change(state, spec["key"], info["title"], f"feat(ui): {info['title'].lower()}", ask)


def _dialog_callers(app: Path, component: str, items: list[dict]) -> list[str]:
    """A dialog can only move to the library together with the code that opens it."""
    if not any(i["element"] in ("mat-dialog", "class:modal") for i in items):
        return []
    name = re.search(r"export class (\w+)", (app / component).read_text(encoding="utf-8"))
    if not name:
        return []
    callers = []
    for file in (app / "src").rglob("*.ts"):
        if not file.name.endswith(".spec.ts") and re.search(rf"\.open\(\s*{name[1]}\b", file.read_text(encoding="utf-8")):
            relative = file.relative_to(app).as_posix()
            callers += [relative, *([relative.removesuffix(".ts") + ".html"] if file.with_suffix(".html").exists() else [])]
    return callers


def _convert_by_rule(state, app: Path, info: dict, path: str, shell_files: set[str], use_ai: bool):
    """The free part of a component: the codemod. Returns its report, what is left and the files the AI agent needs."""
    report = _run_codemod(state, app, only=path) if info.get("codemod", 1) else {"replaced": [], "skipped": [], "components": {}}
    left = _pending(state, shell_files, app, info.get("phase")).get(path, [])
    paths = sorted({path, *(i["file"] for i in left)} | set(_dialog_callers(app, path, left))) if left and use_ai else []
    return report, left, paths


def _prefetch(state, components: list[dict]) -> None:
    """Ask the AI agent about several components at the same time, while earlier ones are built and reviewed.
    It works on a throw-away copy. An answer is only used if the real files are still the same when their step runs."""
    usable = llm.available()[0]
    if not (state.get("allow_ai") and usable) or web.is_web(state["profile"]["framework"]) or llm.parallel() < 2:
        return
    try:
        copy = _dir(state) / "prefetch"
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(_app(state), copy, ignore=shutil.ignore_patterns("node_modules", "dist", ".angular", ".pod-dist", ".git", ".npmrc", "target"))
        shell_files = set((_shell_info(state) or {}).get("files") or [])
        jobs, first = [], set()
        for info in components:
            if info.get("shell") or info.get("common"):
                continue
            if info["path"] in first:  # a later phase of a file that an earlier phase changes first: its answer would be stale
                continue
            first.add(info["path"])
            _, left, paths = _convert_by_rule(state, copy, info, info["path"], shell_files, True)
            if left:
                jobs.append((paths, left))
        if jobs:
            shell.say(f"AI agent: preparing {len(jobs)} components, {min(llm.parallel(), len(jobs))} at a time")
            llm.prefetch(state["run_id"], copy, jobs, indexer.latest())
    except Exception as error:  # only a head start: every step can still ask for itself
        shell.say(f"Could not prepare the components ahead: {str(error)[-300:]}")


def _migrate(state: RunState):
    """One component per visit: its template and its TypeScript change together, are checked, then approved."""
    if ((store.read_json(_dir(state) / "state.json") or {}).get("steps", {}).get("library") or {}).get("status") != "committed":
        raise RuntimeError("The UI library is not installed in this app yet, so no component can use it: its imports would not resolve and the app would not build. Run the step 'Add the UI library' first.")
    if not state.get("queue_built"):
        components = _plan_components(state)
        store.update_state(state["run_id"], components=components)
        shell.say(f"{len(components)} components to migrate: " + ", ".join(c["path"] for c in components[:12]))
        _prefetch(state, components)
        return {"queue": [_id(c) for c in components], "queue_built": True}
    wanted = state["queue"][0]
    info = next(c for c in store.read_json(_dir(state) / "state.json")["components"] if _id(c) == wanted)
    path = info["path"]
    if info.get("phase"):
        shell.say(f"=== {phases.name(info['phase'])}: {info['title'].split(': ', 1)[-1]}")
    catalog = indexer.latest()
    if web.is_web(state["profile"]["framework"]) or path in COMMON:
        work_on = _migrate_web if web.is_web(state["profile"]["framework"]) else \
            (_migrate_shell if path == SHELL else _migrate_common)
        update = work_on(state, info, catalog)
        _keep_earlier(state, info)
        return {**update, "queue": state["queue"][1:]}

    app = _app(state)
    shell_files = set((_shell_info(state) or {}).get("files") or [])
    use_ai = bool(state.get("allow_ai")) and llm.available()[0]
    if not use_ai and not info.get("codemod", 1):
        wanted = Counter(i["element"] for i in _pending(state, shell_files, phase=info.get("phase")).get(path, []))
        _record(state, info["key"], "skipped", title=info["title"],
                summary="not migrated: " + ", ".join(f"{n} x {e}" for e, n in wanted.items())
                        + " can only be converted by the AI agent, which is off or not ready for this run. "
                          "Turn on the AI agent and run again.")
        _keep_earlier(state, info)
        return {"queue": state["queue"][1:]}

    def work():
        before = len(_pending(state, shell_files, phase=info.get("phase")).get(path, []))
        report, left, paths = _convert_by_rule(state, app, info, path, shell_files, use_ai)
        if left and use_ai:
            files = sorted({i["file"] for i in left})
            try:
                edits = llm.migrate_component(app, paths, left, catalog, run_id=state["run_id"])
            except Exception as error:
                if not report["replaced"]:
                    raise
                # What the rules converted is good and free: it is not thrown away because the AI service had a problem.
                shell.say(f"AI agent: no answer for this component ({str(error)[:300]}); keeping what was converted by rule")
                report.update(phase=info.get("phase"), aiNotes=[f"The AI agent gave no answer ({str(error)[:200]}). Only what the "
                              "rules convert was changed; press Try again on this file for the rest."],
                              skipped=[{"file": i["file"], "line": i["line"], "type": i["element"], "reason": "the AI agent gave no answer; try again"}
                                       for i in left], converted=max(before - len(left), 0), left=len(left))
                return report
            notes, kept = list(edits.notes), [k.model_dump() for k in edits.kept]
            left = _pending(state, shell_files, phase=info.get("phase")).get(path, [])
            tables = [i for i in left if i["element"] in TABLES]
            stays = parity.must_stay(app, files, catalog, "table") if tables else []
            if stays:  # it was told to keep such a table: asking again would only pay for an answer that is put back
                shell.say(f"AI agent: the table stays, the library has no equivalent for: {', '.join(stays)[:200]}")
            elif tables:
                shell.say(f"AI agent: {len(tables)} table(s) still there, asking once more")
                again = llm.migrate_component(app, paths, tables, catalog, insist=True)
                notes += again.notes
                kept = [k for k in kept if k["element"] not in TABLES] + [k.model_dump() for k in again.kept]
                left = _pending(state, shell_files, phase=info.get("phase")).get(path, [])
            report.update(aiNotes=notes, reviewed=files, kept=kept, phase=info.get("phase"))
        why = {(k["file"], k["element"]): k["reason"] for k in report.get("kept", [])}
        codemod_why = {(s["file"], s["line"]): s["reason"] for s in report["skipped"]}
        report["skipped"] = [{"file": i["file"], "line": i["line"], "type": i["element"],
                              "reason": why.get((i["file"], i["element"])) or codemod_why.get((i["file"], i["line"]))
                              or ("kept by the AI agent" if use_ai else "needs the AI agent")} for i in left]
        report.update(converted=max(before - len(left), 0), left=len(left))
        return report

    update = _change(state, info["key"], info["title"], f"feat(ui): {info['title'].lower()} to the platform UI library", work)
    _keep_earlier(state, info)
    return {**update, "queue": state["queue"][1:]}


def replan(state: dict, files: list[str] | None) -> dict:
    """'Start' on a run that has ended: what is left in this same run, including what you added to your folder since.
    Nothing is copied again and no library component is converted twice."""
    run_id = state["run_id"]
    shell.say("=== continuing this run: reading your folder again")
    apply.sync(run_id)
    changed = apply.refresh(run_id)
    state = {**state, "types": list(CODEMOD), "plan_done": True, "queue_built": True, "hops": [], "switch_hops": [],
             "auto_approve": False}
    if changed:
        shell.say(f"{len(changed)} files changed in your folder since the pod's copy: " + ", ".join(changed[:8]))
        state["baseline"] = None  # the old screenshots are of older code; the next approved step replaces them
        if any(name.endswith("package.json") for name in changed):
            setup.install(_app(state), _dir(state) / "logs" / "install.log")
    framework = state["profile"]["framework"]
    if web.is_web(framework):
        analysis = web.analyse(_app(state), framework, indexer.latest(), bool(state.get("allow_ai")) and llm.available()[0])
        store.write_json(_dir(state) / "web-analysis.json", analysis)
        store.update_state(run_id, analysis=analysis)
    if files:  # asked for by name: look again, even if the AI agent kept something there before
        coverage.forget(state["source"], files)
    record = store.read_json(_dir(state) / "state.json")
    found = _plan_components(state)
    if web.is_web(framework) and (record["steps"].get(SHELL_KEY) or {}).get("status") == "committed":
        found = [c for c in found if not c.get("shell")]
    if files:
        app = _app(state)
        names = {coverage.component_of(app, f) for f in files}
        shell_files = set((_shell_info(state) or {}).get("files") or []) if not web.is_web(framework) else set()
        found = [c for c in found if c["path"] in names or (c.get("shell") and shell_files & set(files))
                 or (c.get("common") and set(c.get("files") or []) & set(files))]
    if all(c.get("common") in ("cleanup", "packages") for c in found):
        found = []  # only the clean-up is left: with no new work before it there is nothing new for it to clean
    waiting = 0
    if not (state.get("allow_ai") and llm.available()[0]):  # only queue what the rule-based codemod can still do
        waiting = sum(1 for c in found if not c.get("codemod"))
        found = [c for c in found if c.get("codemod")]
    steps = dict(record["steps"])
    for component in found:
        before = steps.pop(component["key"], None)
        if before and before.get("status") == "committed":
            component["previous"] = before
        (_dir(state) / f"step-{component['key']}.json").unlink(missing_ok=True)
    paths = {_id(c) for c in found}
    components = [c for c in record.get("components") or [] if _id(c) not in paths] + found
    note = (f"Continuing with {len(found)} component(s)." if found else
            "Nothing new to do. Items the AI agent kept are tried again with 'Try again' on their file.")
    others = coverage.kept_by_other_models(state["source"], _app(state), llm.model()) if state.get("allow_ai") else 0
    if others:
        note += f" {others} file(s) hold elements that another AI model kept; 'Try again' on a file asks {llm.model()}."
    if waiting:
        note += f" {waiting} component(s) need the AI agent, which is off for this run."
    store.update_state(run_id, components=components, steps=steps, note=note)
    shell.say(note)
    _count(state)
    _prefetch(state, found)
    return {**state, "queue": [_id(c) for c in found], "goto": "migrate" if found else "finish", "stop": False}


def _keep_earlier(state, info: dict) -> None:
    """A second try that changes nothing, or is rejected, must not hide that the first one is in the app."""
    before = info.get("previous")
    now = (store.read_json(_dir(state) / "state.json")["steps"].get(info["key"]) or {})
    if before and now.get("status") != "committed":
        _record(state, info["key"], "committed", title=before.get("title") or info["title"], commit=before.get("commit"),
                summary=f"migrated earlier; the last try was {now.get('status', 'not run')}: {now.get('summary', '')}"[:600])


def _finish(state: RunState):
    run_id = state["run_id"]
    llm.drop(run_id)
    shutil.rmtree(_dir(state) / "prefetch", ignore_errors=True)
    if state.get("repo"):
        base = store.read_json(_dir(state) / "state.json")["base"]
        patch = shell.git(Path(state["repo"]), "diff", "--binary", base, "HEAD")
        (_dir(state) / "migration.patch").write_text(patch + "\n", encoding="utf-8", newline="")
    apply.sync(run_id)
    if state.get("repo") and state.get("profile"):
        _count(state)
        cache.stamp(_app(state))  # node_modules matches the package files as the run left them: a later run can use it
    try:  # your folder must install and build, not only the pod's private copy
        record = store.read_json(_dir(state) / "state.json")
        head = shell.git(Path(state["repo"]), "rev-parse", "HEAD") if state.get("repo") else None
        checked = record.get("checkedHead") == head and ((record.get("local") or {}).get("check") or {}).get("ok")
        if any(s.get("status") == "committed" for s in record["steps"].values()) and not checked:
            if (apply.check_folder(run_id) or {}).get("ok"):
                store.update_state(run_id, checkedHead=head)
    except (shell.Cancelled, shell.Skipped):
        raise
    except Exception as error:
        shell.say(f"Could not check your folder: {str(error)[-300:]}")
    try:  # what was proved, lost, fixed and not checked, for the whole run
        record = validate.report(run_id)
        store.update_state(run_id, validation=record["totals"])
    except Exception as error:
        shell.say(f"Could not write the validation report: {str(error)[-200:]}")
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
    if state.get("plan_done") and not state.get("queue_built"):
        return "migrate"  # first visit: work out which components there are (and the app shell)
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
    graph.add_conditional_edges(START, lambda s: s.get("goto") or "clone", ["clone", "upgrade", "library", "migrate", "finish"])
    graph.add_edge("clone", "discovery")
    graph.add_edge("discovery", "confirm_stack")
    graph.add_conditional_edges("confirm_stack", lambda s: "finish" if s.get("stop") else "analyse", ["analyse", "finish"])
    graph.add_edge("analyse", "plan")
    graph.add_conditional_edges("plan", lambda s: "finish" if s.get("stop") else "prepare", ["prepare", "finish"])
    for node in ("prepare", "upgrade", "library", "migrate"):
        graph.add_conditional_edges(node, _next, ["upgrade", "library", "migrate", "finish"])
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
