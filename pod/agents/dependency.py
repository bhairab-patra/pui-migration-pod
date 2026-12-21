"""Compatibility with the target library plus npm audit. Reports only; changes nothing."""
import json
import shutil
import subprocess
from pathlib import Path

from .. import cache, store


def _audit(app: Path) -> dict:
    if not (app / "package-lock.json").exists():
        return {"status": "skipped", "reason": "no package-lock.json"}
    npm = shutil.which("npm")
    # --package-lock-only: nothing is installed or written, and no app scripts run.
    result = subprocess.run([npm, "audit", "--json", "--package-lock-only", "--ignore-scripts"],
                            cwd=app, capture_output=True, text=True, encoding="utf-8", timeout=300)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"status": "failed", "reason": result.stderr.strip()[:500]}
    if "vulnerabilities" not in data:
        return {"status": "failed", "reason": data.get("message") or str(data.get("error"))[:500]}
    findings = []
    for name, v in data["vulnerabilities"].items():
        fix = v.get("fixAvailable")
        if isinstance(fix, dict):
            suggestion = f"upgrade {fix['name']} to {fix['version']}" + (" (major)" if fix.get("isSemVerMajor") else "")
        else:
            suggestion = "run npm audit fix" if fix else "no fix available"
        findings.append({"package": name, "severity": v["severity"], "direct": v.get("isDirect", False),
                         "range": v.get("range"), "suggestion": suggestion})
    order = ["critical", "high", "moderate", "low", "info"]
    findings.sort(key=lambda f: (order.index(f["severity"]), not f["direct"], f["package"]))
    return {"status": "completed", "counts": data.get("metadata", {}).get("vulnerabilities", {}), "findings": findings}


def run(run_id: str, repo: Path, profile: dict, catalog: dict, audit: bool = True) -> dict:
    app = repo / profile["appDir"]
    pkg = store.read_json(app / "package.json", {})
    deps = {**pkg.get("devDependencies", {}), **pkg.get("dependencies", {})}
    if profile["framework"] == "angular":
        rows = store.run_node("peers.mjs", stdin=json.dumps({"app": deps, "peers": catalog["peerDependencies"]}))
        note = None
    else:
        rows = []
        note = ("React and plain HTML apps use the library's custom elements, so Angular peer "
                "dependencies do not apply. Verify the custom-element bundle manually.")
    suggestions = [
        f"{'Add' if r['status'] == 'missing' else 'Upgrade'} {r['package']} to {r['required']}"
        for r in rows if r["status"] in ("missing", "incompatible")
    ]
    report = {
        "library": f"{catalog['library']}@{catalog['version']}",
        "compatibility": rows,
        "compatible": all(r["status"] == "ok" for r in rows) if rows else None,
        "note": note,
        "suggestedFixes": suggestions,
        "audit": cache.audit_cached(app / "package-lock.json", lambda: _audit(app)) if audit else {"status": "skipped", "reason": "--no-audit"},
    }
    store.write_json(store.RUNS / run_id / "dependency-report.json", report)
    return report
