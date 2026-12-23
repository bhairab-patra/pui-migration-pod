"""Detect framework and version from package.json and the lock file."""
from pathlib import Path

from .. import store

IGNORE = {"node_modules", "dist", "build", "target", "coverage", ".git"}
UI_LIBS = ("@angular/material", "@mui/", "primeng", "ng-zorro-antd", "bootstrap", "antd", "@ng-select",
           "ngx-toastr", "ag-grid", "tailwindcss", "@solifi/")


def find_app_dir(repo: Path, requested: str | None = None) -> Path:
    if requested:
        path = (repo / requested).resolve()
        if not path.is_relative_to(repo.resolve()) or not path.is_dir():
            raise ValueError(f"--app-dir must be a folder inside the repo: {requested}")
        return path
    candidates = [p.parent for p in repo.rglob("package.json") if not IGNORE & set(p.relative_to(repo).parts)]
    for key in ("@angular/core", "react"):
        for folder in sorted(candidates, key=lambda p: len(p.parts)):
            pkg = store.read_json(folder / "package.json", {})
            if key in {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}:
                return folder
    return repo


def run(run_id: str, repo: Path, app_dir: str | None = None) -> dict:
    app = find_app_dir(repo, app_dir)
    pkg = store.read_json(app / "package.json", {})
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    framework, package = next(
        ((name, p) for name, p in (("angular", "@angular/core"), ("react", "react"), ("vue", "vue")) if p in deps),
        ("html", None),
    )
    lock = store.read_json(app / "package-lock.json", {})
    locked = lock.get("packages", {}).get(f"node_modules/{package}", {}).get("version") if package else None
    served = next((label for name, label in (("next", "Next.js"), ("gatsby", "Gatsby"), ("@remix-run/react", "Remix"), ("expo", "Expo"),
                                             ("react-native", "React Native")) if name in deps), None) if framework == "react" else None
    profile = {
        "buildTool": served,
        "framework": framework,
        "declaredVersion": deps.get(package) if package else None,
        "installedVersion": locked,
        "supported": framework in ("angular", "react", "html"),
        "appDir": app.relative_to(repo).as_posix() or ".",
        "packageName": pkg.get("name"),
        "lockFile": next((n for n in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml") if (app / n).exists()), None),
        "uiLibraries": {k: v for k, v in deps.items() if k.startswith(UI_LIBS)},
    }
    store.write_json(store.RUNS / run_id / "app-profile.json", profile)
    return profile
