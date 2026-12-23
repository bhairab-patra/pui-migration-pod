"""Common step for every Angular app: remove the old UI packages, styles and fonts that nothing uses any more.

The dead-code step removes unused components, imports and members. It does not touch what the migration left behind
OUTSIDE the code: the Material theme in angular.json, the icon font in index.html, `@angular/material` in package.json.
Left in place they are download weight, a second look and feel on the page, and a reason the old library can never be
upgraded or audited away. No AI tokens.

Safe by being conservative: a package goes only when NOTHING in src/ mentions it any more (specs included, so the app's
own tests do not break). Anything still used is kept and listed with the file that uses it. The usual build and page
checks and the validation agent still decide whether the step stands.
"""
import json
import os
import re
from pathlib import Path

from .. import shell, store

SKIP = {"node_modules", "dist", ".angular", ".pod-dist", ".git"}
# package -> (patterns that mean "still used" in code, templates and styles)
LEGACY = {
    "@angular/material": [r"@angular/material", r"<mat-[a-z]", r"\bmat[A-Z][A-Za-z]+\b", r"\bmat-[a-z-]+=", r"\bmat\.[a-z-]+\("],
    "@ng-bootstrap/ng-bootstrap": [r"@ng-bootstrap/ng-bootstrap", r"<ngb-[a-z]", r"\bngb[A-Z][A-Za-z]+\b"],
    "ngx-bootstrap": [r"ngx-bootstrap"],
    "primeng": [r"primeng", r"<p-[a-z]"],
    "primeicons": [r"primeicons", r"\bpi pi-[a-z]"],
    "ng-zorro-antd": [r"ng-zorro-antd", r"<nz-[a-z]", r"\bnz-[a-z-]+="],
    "material-icons": [r"material-icons", r"<mat-icon", r"class=\"[^\"]*\bmaterial-icons\b"],
    "material-symbols": [r"material-symbols", r"<mat-icon", r"\bmaterial-symbols-[a-z]+"],
    "@mdi/font": [r"@mdi/font", r"\bmdi mdi-[a-z]"],
}
ICON_FONT = re.compile(r"<link[^>]+(fonts\.googleapis\.com/(?:icon|css2?\?family=Material)|material-icons|material-symbols)[^>]*>\s*\n?", re.I)
# a style line that does nothing except load a package
PURE_IMPORT = r"^[ \t]*@(?:import|use)\s+['\"]~?{pkg}[^'\"]*['\"][^;\n]*;[ \t]*\n?"


def _files(app: Path, *suffixes: str):
    root = app / "src"
    if not root.is_dir():
        return
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in suffixes and not (SKIP & set(path.parts)):
            yield path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def installed(app: Path) -> list[str]:
    pkg = store.read_json(app / "package.json", {}) or {}
    have = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    return [name for name in [*LEGACY, "@angular/cdk"] if name in have]


def _uses(app: Path, package: str, text_by_file: dict[Path, str]) -> str | None:
    """The first file that still needs this package, or None."""
    patterns = LEGACY.get(package) or [re.escape(package)]
    rx = re.compile("|".join(patterns))
    for path, text in text_by_file.items():
        if rx.search(text):
            return path.relative_to(app).as_posix()
    return None


def _strip_pure_imports(app: Path, package: str) -> list[str]:
    """Remove style lines that only load the package. Returns the files changed."""
    changed = []
    for path in _files(app, ".scss", ".sass", ".css", ".less"):
        text = _read(path)
        new = re.sub(PURE_IMPORT.format(pkg=re.escape(package)), "", text, flags=re.M)
        if new != text:
            path.write_text(new, encoding="utf-8", newline="")
            changed.append(path.relative_to(app).as_posix())
    return changed


def _strip_angular_json(app: Path, package: str) -> bool:
    path = app / "angular.json"
    if not path.is_file():
        return False
    config = json.loads(_read(path))
    touched = False
    needle = re.compile(rf"(^|/|~){re.escape(package)}(/|$)")

    def clean(options: dict) -> None:
        nonlocal touched
        for key in ("styles", "scripts"):
            items = options.get(key)
            if not isinstance(items, list):
                continue
            kept = [i for i in items if not needle.search(i if isinstance(i, str) else str(i.get("input", "")).replace("node_modules/", ""))]
            if len(kept) != len(items):
                options[key] = kept
                touched = True

    for project in (config.get("projects") or {}).values():
        for target in (project.get("architect") or project.get("targets") or {}).values():
            clean(target.get("options") or {})
            for configuration in (target.get("configurations") or {}).values():
                clean(configuration)
    if touched:
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
    return touched


def _strip_icon_font(app: Path) -> bool:
    index = app / "src" / "index.html"
    if not index.is_file():
        return False
    text = _read(index)
    new = ICON_FONT.sub("", text)
    if new != text:
        index.write_text(new, encoding="utf-8", newline="")
        return True
    return False


def run(app: Path, log: Path) -> dict:
    """Remove what nothing uses. Returns the usual step details (replaced, skipped, aiNotes, summary)."""
    present = installed(app)
    removed, kept, notes = [], [], []
    for package in [p for p in present if p != "@angular/cdk"]:
        # Pure style imports do not count as use: they go with the package.
        scan = {p: _read(p) for p in _files(app, ".ts", ".html", ".scss", ".sass", ".css", ".less")}
        scan = {p: re.sub(PURE_IMPORT.format(pkg=re.escape(package)), "", t, flags=re.M) if p.suffix in (".scss", ".sass", ".css", ".less") else t
                for p, t in scan.items()}
        where = _uses(app, package, scan)
        if where:
            kept.append({"file": where, "line": 0, "reason": f"{package} is still used here, so it stays"})
            continue
        for file in _strip_pure_imports(app, package):
            notes.append(f"removed the {package} import from {file}")
        if _strip_angular_json(app, package):
            notes.append(f"removed {package} styles/scripts from angular.json")
        removed.append(package)
    # The icon font goes when no icon of that family is used any more.
    icon_users = [p for p in present if p in ("material-icons", "material-symbols")]
    if not icon_users or all(p in removed for p in icon_users):
        marker = re.compile(r"<mat-icon|material-icons|material-symbols")
        if not any(marker.search(_read(p)) for p in _files(app, ".ts", ".html", ".scss", ".css")) and _strip_icon_font(app):
            notes.append("removed the icon font link from index.html")
    cdk = "@angular/cdk" in present
    if cdk:
        used = next((p.relative_to(app).as_posix() for p in _files(app, ".ts", ".html", ".scss", ".css")
                     if "@angular/cdk" in _read(p) or re.search(r"\bcdk[A-Z]\w*|<cdk-", _read(p))), None)
        if used:
            kept.append({"file": used, "line": 0, "reason": "@angular/cdk is still used here, so it stays"})
        elif "@angular/material" in removed or "@angular/material" not in present:
            removed.append("@angular/cdk")
    if removed:
        if os.environ.get("POD_FAKE_BUILD"):  # tests only: no npm
            pkg = store.read_json(app / "package.json")
            for section in ("dependencies", "devDependencies"):
                for name in removed:
                    pkg.get(section, {}).pop(name, None)
            store.write_json(app / "package.json", pkg)
        else:
            setup.use_your_npmrc(app)
            shell.check(["npm", "uninstall", *removed, *setup.NPM_FLAGS], app, log=log)
            setup.add_missing_peers(app, log, save=True)
        notes = [f"removed package {name}" for name in removed] + notes
    for line in notes[:12]:
        shell.say("Packages agent: " + line)
    summary = (f"{len(removed)} unused UI package(s) removed" + (f" ({', '.join(removed)})" if removed else "")
               + (f"; {len(kept)} still used and kept" if kept else ""))
    return {"aiNotes": notes + [f"kept: {k['reason']} ({k['file']})" for k in kept], "replaced": removed, "skipped": kept, "summary": summary}
