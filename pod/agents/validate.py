"""The migration validation agent.

A migration is only done when the app still does what it did. Building and taking screenshots cannot show that: a
mat-table that sorted, paged, filtered and selected can come out of a conversion as a pretty table that does none of it.
This agent compares the app BEFORE and AFTER every step, and fixes what it finds instead of just reporting it.

  1. Static parity  (parity.py)  every handler, binding, form control, link, validation rule and every feature of the old
                                 third-party component is traced to the new code, or listed as having no equivalent.
  2. Runtime parity (probe.py)   the page is used before and after: rows, sorting, search, paging, selection, controls.
  3. Fix, in this order          the AI agent is given the exact lost behaviour and the library input that carries it
                                 (graph.py repair loop, up to 3 tries); if it is still lost, the component is put back as it
                                 was (restore): nothing is ever left broken, and the person is told what stayed and why.
  4. Report                      per step and for the whole run: proved, degraded, lost, fixed, kept, and what could not
                                 be tried (validation-report.json and .md in the run folder).

`POD_VALIDATE=0` turns the static and runtime checks off (not recommended).
"""
import os
from pathlib import Path

from .. import apply, shell, store
from . import parity

SOURCE_EXT = (".ts", ".html")


def enabled() -> bool:
    return os.environ.get("POD_VALIDATE", "1") != "0"


def changed_files(repo: Path) -> list[str]:
    """Files of the working copy that differ from HEAD (the state before this step), relative to the repo."""
    shell.git(repo, "add", "-A")
    names = shell.git(repo, "diff", "--cached", "--name-only", "-z", "--no-renames", "HEAD").split("\0")
    return [n for n in names if n.endswith(SOURCE_EXT) and not n.endswith((".spec.ts", ".d.ts")) and "node_modules" not in n]


def static_check(repo: Path, catalog: dict) -> dict:
    """Before = HEAD, after = the working copy."""
    def before(path: str) -> str | None:
        blob = apply._blob(repo, "HEAD", path)
        return blob.decode("utf-8", errors="ignore").replace("\r\n", "\n") if blob is not None else None

    def after(path: str) -> str | None:
        file = repo / path
        return file.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n") if file.is_file() else None

    return parity.compare(changed_files(repo), before, after, catalog)


def attach(result: dict, repo: Path, catalog: dict, static: dict | None = None) -> dict:
    """Add the static findings to a verification result and decide again whether the step stands.
    `static`: the findings, when they were just worked out for exactly this code."""
    if not enabled():
        return result
    if result.get("buildError"):
        return result  # the build comes first; the same check runs again after it is repaired
    shape = result.setdefault("parity", {"findings": [], "proved": [], "unverified": []})
    shape["findings"] = [f for f in shape["findings"] if f["source"] != "static"]
    try:
        static = static["check"]() if static and "check" in static else static or static_check(repo, catalog)
    except Exception as error:  # the agent never breaks a step by failing itself: it says so and the person decides
        shape["findings"].append({"source": "static", "unit": "validation agent", "severity": "warn", "kind": "agent-error",
                                  "what": f"the static behaviour check could not run: {str(error)[-200:]}", "fix": "", "evidence": ""})
        return result
    shape["findings"] += static["findings"]
    shape["preserved"] = static["preserved"]
    shape["units"] = static["units"]
    shape["stale"] = static["stale"]
    if not static["ok"]:
        result["ok"] = False
    return result


def failing_units(result: dict) -> list[str]:
    return sorted({f["unit"] for f in (result.get("parity") or {}).get("findings", [])
                   if f["source"] == "static" and f["severity"] == "fail" and f["unit"].endswith(SOURCE_EXT)})


def restore(repo: Path, result: dict) -> list[str]:
    """Last resort, per component: put its code and template back as they were before the step.
    The element stays what it was; nothing is lost. Returns the files that were put back."""
    done = []
    for unit in failing_units(result):
        files = [unit] + ([unit[:-3] + ".html"] if unit.endswith(".ts") else [])
        for path in files:
            if apply._blob(repo, "HEAD", path) is not None:
                shell.git(repo, "checkout", "HEAD", "--", path)
                done.append(path)
    return sorted(set(done))


def summary(result: dict) -> dict:
    findings = (result.get("parity") or {}).get("findings", [])
    return {"fail": sum(f["severity"] == "fail" for f in findings), "warn": sum(f["severity"] == "warn" for f in findings),
            "proved": len((result.get("parity") or {}).get("proved", [])) + len((result.get("parity") or {}).get("preserved", [])),
            "unverified": len((result.get("parity") or {}).get("unverified", [])),
            "restored": (result.get("parity") or {}).get("restored", [])}


# ---- the report of a whole run -----------------------------------------------------------------------------------

def report(run_id: str) -> dict:
    """Every step of the run: what was proved, what changed, what was lost and fixed, what could not be checked."""
    run_dir = store.RUNS / run_id
    state = store.read_json(run_dir / "state.json", {})
    steps, totals = [], {"fail": 0, "warn": 0, "proved": 0, "unverified": 0, "restored": 0}
    for key, info in (state.get("steps") or {}).items():
        step = store.read_json(run_dir / f"step-{key}.json")
        if not step:
            continue
        verification = step.get("verification") or {}
        s = summary(verification)
        parity_data = verification.get("parity") or {}
        steps.append({"key": key, "title": step.get("title"), "status": info.get("status"), **s,
                      "findings": parity_data.get("findings", []), "unverified": parity_data.get("unverified", []),
                      "proved": (parity_data.get("proved", []) + parity_data.get("preserved", []))[:40]})
        for k in ("fail", "warn", "proved", "unverified"):
            totals[k] += s[k]
        totals["restored"] += len(s["restored"])
    data = {"runId": run_id, "at": store.now(), "totals": totals, "steps": steps}
    store.write_json(run_dir / "validation-report.json", data)
    (run_dir / "validation-report.md").write_text(_markdown(data), encoding="utf-8", newline="\n")
    return data


def _markdown(data: dict) -> str:
    t = data["totals"]
    lines = [f"# Migration validation report ({data['runId']})", "",
             f"Behaviours proved to survive: **{t['proved']}** · warnings: **{t['warn']}** · lost behaviour found: **{t['fail']}** · "
             f"components put back as they were: **{t['restored']}** · could not be tried: **{t['unverified']}**", ""]
    for s in data["steps"]:
        if not (s["findings"] or s["restored"] or s["unverified"]):
            continue
        lines += [f"## {s['title'] or s['key']} ({s['status']})", ""]
        if s["restored"]:
            lines += ["Put back as it was (the library has no equivalent for something it did): " + ", ".join(f"`{f}`" for f in s["restored"]), ""]
        for f in s["findings"]:
            lines.append(f"- **{f['severity'].upper()}** ({f['kind']}) `{f['unit']}`: {f['what']}" + (f" — _fix:_ {f['fix']}" if f.get("fix") else ""))
        for u in s["unverified"]:
            lines.append(f"- _not tried:_ {u}")
        lines.append("")
    lines += ["## What this does not prove", "",
              "- Pages that need a back end or sign-in show no data unless `pod-validation.json` supplies fixtures: sorting, search, paging "
              "and selection are only tried where rows are visible.",
              "- Clicks that change data (save, delete, submit) are never made. Try them by hand.",
              "- The app's own unit and end-to-end tests are not run.", ""]
    return "\n".join(lines)
