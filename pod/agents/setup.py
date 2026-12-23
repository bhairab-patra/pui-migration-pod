"""Prepare the clone: install packages, upgrade Angular one major at a time, add the UI library."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .. import cache, shell, store

LIBRARY = "@solifi/platform-ui-lib"
# Where the library is published. Shown in the message that explains .npmrc; POD_LIBRARY_REGISTRY replaces it.
GITLAB_REGISTRY = "https://gitlab.com/api/v4/projects/85776875/packages/npm/"
# On every install. --ignore-scripts: the app's lifecycle scripts never run on this machine. --legacy-peer-deps: a peer
# range (the library asks for a newer Angular than many apps have) never stops an install; the build check decides.
NPM_FLAGS = ["--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline", "--legacy-peer-deps"]
# Released together under one version number, unlike @angular/material or @angular/cdk.
ANGULAR_CORE = {"animations", "common", "compiler", "compiler-cli", "core", "elements", "forms", "localize", "platform-browser",
                "platform-browser-dynamic", "platform-server", "router", "service-worker", "upgrade"}
BUNDLED = Path(__file__).resolve().parents[2] / "vendor"
STYLES = ["styles/fonts.css", "styles/tokens.css", "styles/themes/theme-new.css"]


def _entries(node):
    """Every package record of a package-lock.json (lockfile v1 `dependencies` and v2/v3 `packages`)."""
    if isinstance(node, dict):
        for key in ("packages", "dependencies"):
            for entry in (node.get(key) or {}).values():
                if isinstance(entry, dict):
                    yield entry
                    yield from _entries(entry)


def heal_lock(app: Path, output: str) -> list[str]:
    """npm says EINTEGRITY when package-lock.json holds a checksum the registry no longer serves (a package was
    republished under the same version). The lock is stale, not the app: drop only those checksums so npm records the
    current ones. Returns what was changed."""
    lock = app / "package-lock.json"
    if not lock.is_file() or "EINTEGRITY" not in output and "integrity checksum failed" not in output:
        return []
    wanted = set(re.findall(r"wanted (sha\d+-[A-Za-z0-9+/=]+)", output))
    config = json.loads(lock.read_text(encoding="utf-8-sig"))
    healed = []
    for entry in _entries(config):
        # the checksum npm named; when it did not name one, the company's own packages
        if entry.get("integrity") and (entry["integrity"] in wanted or not wanted and LIBRARY.split("/")[0] in str(entry.get("resolved", ""))):
            del entry["integrity"]
            healed.append(entry.get("resolved") or entry.get("version") or "?")
    if healed:
        lock.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return healed


def lock_registry(app: Path) -> str:
    """Where this app's own lock file got the library from (a private registry), so the library can come from there too."""
    lock = app / "package-lock.json"
    try:
        config = json.loads(lock.read_text(encoding="utf-8-sig")) if lock.is_file() else {}
    except ValueError:
        return ""
    for entry in _entries(config):
        match = re.match(rf"(https?://.+?/)(?:-/)?{re.escape(LIBRARY)}/-/", str(entry.get("resolved", "")))
        if match:
            return match[1]
    return ""


class NoLibraryAccess(RuntimeError):
    """npm cannot reach the private registry the library lives in. Only a person can fix this, so the message says how."""


def _no_access(output: str, app: Path) -> NoLibraryAccess | None:
    """The message to show when npm was refused the library, or None when something else went wrong."""
    code = re.search(r"\b(E401|E403|E404|ENEEDAUTH)\b", output)
    if not code or not re.search(r"@solifi(?:/|%2f)platform-ui-lib|ENEEDAUTH", output, re.I):
        return None
    known = library_registry(app)
    registry = (known or GITLAB_REGISTRY).rstrip("/") + "/"
    why = {"E404": "GitLab does not show it to this token: the token may not read the project" if known else
                   "npm looked in the public registry, because no GitLab registry is set for @solifi",
           "E403": "GitLab refused the token: it has no permission to read the package"}.get(
               code[1], "GitLab did not accept the sign-in: the token is missing, wrong or expired")
    return NoLibraryAccess(
        f"{LIBRARY} is not installed. {why} ({code[1]}).\n\n"
        f"Configure .npmrc with your GitLab personal access token (PAT):\n"
        f"1. In GitLab, create a PAT with the scope read_api.\n"
        f"2. Put these two lines in the .npmrc file in your user folder ({Path.home() / '.npmrc'}), or next to the app's package.json:\n\n"
        f"@solifi:registry={registry}\n"
        f"{re.sub(r'^https?:', '', registry)}:_authToken=YOUR_GITLAB_PAT\n\n"
        f"3. Press Start on this page. The pod reads .npmrc again each time; it does not need a restart.\n"
        f"Do not commit a .npmrc that holds a token.")


def use_your_npmrc(app: Path) -> None:
    """The pod installs in its own copy of the app. Bring the .npmrc that is in your folder now, so a token you add after
    a failed install counts on Retry. git never sees it: it is in no diff, commit, AI prompt or patch."""
    try:
        run_id, *inside = app.resolve().relative_to(store.WORK.resolve()).parts
    except ValueError:
        return  # already your own folder
    source = (store.read_json(store.RUNS / run_id / "state.json", {}) or {}).get("source") or ""
    mine = Path(source, *inside, ".npmrc")
    if not source or not mine.is_file():
        return
    copy = app / ".npmrc"
    if copy.is_file() and copy.read_bytes() == mine.read_bytes():
        return
    repo = store.WORK / run_id
    if (repo / ".git").exists():
        name = "/".join([*inside, ".npmrc"])
        if shell.git(repo, "ls-files", "--", name):
            shell.git(repo, "update-index", "--skip-worktree", "--", name)
        else:
            exclude = repo / ".git" / "info" / "exclude"
            exclude.parent.mkdir(exist_ok=True)
            with exclude.open("a", encoding="utf-8") as f:
                f.write("\n.npmrc\n")
    shutil.copyfile(mine, copy)
    shell.say("Using the .npmrc from your folder")


def check_library_access(app: Path, version: str) -> None:
    """A question to the registry that takes a second, asked before minutes of installing and building. Only a clear
    refusal stops the run; when offline, npm may still have the package in its cache."""
    if os.environ.get("POD_FAKE_BUILD") or os.environ.get("POD_USE_BUNDLED_LIBRARY") == "1":
        return
    use_your_npmrc(app)
    try:
        code, output = shell.run(["npm", "view", f"{LIBRARY}@{version}", "version", "--prefer-offline",
                                  *_registry_option(app)], app, timeout=60, quiet=True)
    except subprocess.TimeoutExpired:
        return  # a slow network is not a refusal
    if code and (refused := _no_access(output, app)):
        raise refused


def _npm(args: list[str], app: Path, log: Path) -> tuple[int, str]:
    """npm prefers its own cache (faster). When the cache is older than a version the app asks for, npm says the version
    does not exist: then the registry is asked."""
    code, output = shell.run(args, app, log=log)
    if code and re.search(r"\b(ETARGET|ENOTCACHED|notarget)\b", output) and "--prefer-offline" in args:
        shell.say("npm's cache is out of date; asking the registry")
        code, output = shell.run([a if a != "--prefer-offline" else "--prefer-online" for a in args], app, log=log)
    return code, output


def missing_peers(app: Path) -> list[str]:
    """--legacy-peer-deps makes npm leave out, and even remove, packages that only a peer range asks for. These are the
    required ones the app's own dependencies are now without."""
    pkg = store.read_json(app / "package.json", {})
    direct = {**pkg.get("devDependencies", {}), **pkg.get("dependencies", {})}
    modules, missing = app / "node_modules", {}
    angular = (store.read_json(modules / "@angular" / "core" / "package.json", {}) or {}).get("version")
    for name in direct:
        if name == LIBRARY and "@angular/core" not in direct:
            continue  # React and HTML apps use the web components: they must not pull Angular in
        config = store.read_json(modules / name / "package.json", {}) or {}
        optional = config.get("peerDependenciesMeta", {})
        for peer, wanted in config.get("peerDependencies", {}).items():
            if peer in direct or optional.get(peer, {}).get("optional") or (modules / peer / "package.json").exists():
                continue
            # the app may be on an older Angular than the library asks for: Angular packages all share one version
            missing.setdefault(peer, angular if peer.startswith("@angular/") and angular
                               and peer.split("/")[1] in ANGULAR_CORE else wanted)
    return [f"{name}@{wanted}" for name, wanted in sorted(missing.items())]


def add_missing_peers(app: Path, log: Path, save: bool) -> None:
    for _ in range(3):  # a peer can have peers of its own
        missing = missing_peers(app)
        if not missing:
            return
        shell.say("Adding packages that others need and --legacy-peer-deps left out: " + ", ".join(missing))
        code, _ = _npm(["npm", "install", *missing, *NPM_FLAGS, *([] if save else ["--no-save"])], app, log)
        if code:
            shell.say("They could not be added; the build check says whether the app needs them")
            return


def install(app: Path, log: Path) -> None:
    """Whatever goes wrong with the app's own lock file is retried, so one stale entry never stops a run."""
    if os.environ.get("POD_FAKE_BUILD"):  # tests only
        return
    use_your_npmrc(app)
    if cache.installed(app):
        shell.say("Packages: already installed and unchanged since, nothing to do")
        return
    if cache.restore_packages(app, app):
        shell.say("Packages: an earlier finished run was installed from these same package files; its node_modules is reused")
        return
    args = ["npm", "ci" if (app / "package-lock.json").exists() else "install", *NPM_FLAGS]
    code, output = _npm(args, app, log)
    if code and args[1] == "ci":
        if healed := heal_lock(app, output):
            shell.say(f"package-lock.json had an out-of-date checksum for {len(healed)} package(s) "
                      f"({healed[0][:120]}); the registry now serves a different file. Dropping those checksums and retrying.")
            code, output = _npm(args, app, log)
        if code:
            code, output = _npm(["npm", "install", *args[2:]], app, log)
    if code and ("EINTEGRITY" in output or "integrity checksum failed" in output):
        if healed := heal_lock(app, output):
            shell.say("Out-of-date checksum in package-lock.json; dropping it and retrying.")
            code, output = _npm(["npm", "install", *args[2:]], app, log)
    if code:
        raise _no_access(output, app) or RuntimeError("npm install failed:\n" + output[-3000:])
    add_missing_peers(app, log, save=False)
    cache.stamp(app)


def major(version: str | None) -> int:
    match = re.search(r"\d+", version or "")
    return int(match[0]) if match else 0


def upgrade_hops(profile: dict, catalog: dict) -> list[int]:
    """Angular majors still to visit before the library can be installed."""
    if profile["framework"] != "angular":
        return []
    current = major(profile["installedVersion"] or profile["declaredVersion"])
    required = major(catalog["peerDependencies"].get("@angular/core"))
    return list(range(current + 1, required + 1)) if current else []


def upgrade(app: Path, target: int, log: Path) -> None:
    pkg = store.read_json(app / "package.json")
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    names = ["@angular/core", "@angular/cli"] + [n for n in ("@angular/material", "@angular/cdk") if n in deps]
    # ng update runs Angular's own migrations. It needs a clean tree, which the pod guarantees.
    shell.check(["node", "node_modules/@angular/cli/bin/ng.js", "update", *[f"{n}@{target}" for n in names],
                 "--allow-dirty", "--force"], app, log=log)
    _pin_typescript(app, log)


def _pin_typescript(app: Path, log: Path) -> None:
    """`ng update` can install a TypeScript that Angular's own build tools reject (6.x for Angular 20)."""
    if os.environ.get("POD_FAKE_BUILD"):
        return
    compiler = store.read_json(app / "node_modules" / "@angular" / "compiler-cli" / "package.json", {})
    wanted = compiler.get("peerDependencies", {}).get("typescript")
    installed = store.read_json(app / "node_modules" / "typescript" / "package.json", {}).get("version")
    if not wanted or not installed:
        return
    code, _ = shell.run(["node", "-e", "process.exit(require('semver').satisfies(process.argv[1], process.argv[2]) ? 0 : 1)",
                         installed, wanted], store.TOOLS)
    if code:
        shell.check(["npm", "install", "--save-dev", f"typescript@{wanted}", *NPM_FLAGS], app, log=log)


def default_package() -> str:
    from .. import indexer
    catalog = indexer.latest() or {}
    # The package shipped with the pod, so nobody has to say where the library is.
    bundled = BUNDLED / f"solifi-platform-ui-lib-{catalog.get('version')}.tgz"
    if bundled.is_file():
        return str(bundled)
    source = catalog.get("source", "")
    return source if Path(source).is_dir() and (Path(source) / "package.json").exists() else ""


def library_registry(app: Path) -> str:
    """Where the library is installed from: POD_LIBRARY_REGISTRY, else the app's .npmrc or yours, else the registry this
    app's own lock file used."""
    if chosen := os.environ.get("POD_LIBRARY_REGISTRY", "").strip():
        return chosen
    for file in (app / ".npmrc", Path.home() / ".npmrc"):
        text = file.read_text(encoding="utf-8-sig", errors="ignore") if file.is_file() else ""
        if match := re.search(r"^\s*@solifi:registry\s*=\s*[\"']?(https?://[^\s\"']+)", text, re.M):
            return match[1]
    return lock_registry(app)


def _registry_option(app: Path) -> list[str]:
    registry = library_registry(app)
    return [f"--{LIBRARY.split('/')[0]}:registry={registry}"] if registry else []


def add_library_from_registry_first(app: Path, version: str, fallback: str, log: Path, **options) -> str:
    """`npm install @solifi/platform-ui-lib@<version>` from the registry, so package.json names the version.
    The copy shipped with the pod (vendor/*.tgz) is used only when POD_USE_BUNDLED_LIBRARY=1."""
    try:
        return add_library(app, f"{LIBRARY}@{version}", log, **options)
    except Exception as error:
        if not fallback or os.environ.get("POD_USE_BUNDLED_LIBRARY") != "1":
            raise _no_access(str(error), app) or error
        shell.say(f"Could not install {LIBRARY}@{version} from the npm registry ({str(error).splitlines()[0][:160]}). "
                  "POD_USE_BUNDLED_LIBRARY=1: using the copy that ships with the pod instead.")
        return add_library(app, fallback, log, **options)


def add_library(app: Path, package: str, log: Path, styles="angular") -> str:
    """`package` is a built library folder, a .tgz, or an npm spec such as @solifi/platform-ui-lib@1.1.0."""
    if os.environ.get("POD_FAKE_BUILD"):  # tests only
        (app / "library.txt").write_text(package or LIBRARY, encoding="utf-8")
        return package
    use_your_npmrc(app)
    path = Path(package)
    registry = False
    if path.exists():
        vendor = app / "vendor"
        vendor.mkdir(exist_ok=True)
        if path.is_dir():
            for old in vendor.glob("solifi-platform-ui-lib-*.tgz"):
                old.unlink()
            shell.check(["npm", "pack", str(path.resolve()), "--ignore-scripts"], vendor, log=log)
            tarball = next(vendor.glob("solifi-platform-ui-lib-*.tgz"), None)
            if not tarball:
                raise RuntimeError(f"npm pack did not produce the library package from {path}")
        else:
            tarball = Path(shutil.copy(path, vendor))
        spec = f"./vendor/{tarball.name}"
    elif re.fullmatch(rf"{re.escape(LIBRARY)}(@[\w.^~-]+)?", package):
        spec = package
        registry = "@" in package
    else:
        raise RuntimeError(f"Library package not found: {package or '(not set)'}")
    # the private registry the library lives in, not npmjs
    command = ["npm", "install", spec, *NPM_FLAGS, *(["--save-exact", *_registry_option(app)] if registry else [])]
    try:
        shell.check(command, app, log=log)
    except RuntimeError as error:
        text = str(error)
        if heal_lock(app, text):
            shell.say("Out-of-date checksum in package-lock.json; dropping it and retrying.")
        elif re.search(r"\b(ETARGET|ENOTCACHED|notarget)\b", text):
            shell.say("npm's cache is out of date; asking the registry")
            command = [a if a != "--prefer-offline" else "--prefer-online" for a in command]
        else:
            raise
        shell.check(command, app, log=log)
    add_missing_peers(app, log, save=True)
    cache.stamp(app)  # node_modules matches the package files as npm left them
    if styles == "angular":  # web apps load the styles themselves (agents/web.py)
        _add_styles(app)
    if path.exists():
        keep_vendor(app)
    return spec


def keep_vendor(app: Path) -> None:
    """Many projects ignore *.tgz. Without this exception the library file package.json points to would be left out
    of the change, and the app could not be installed."""
    ignore = app / ".gitignore"
    text = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if "!vendor/" not in text:
        with ignore.open("a", encoding="utf-8") as f:
            f.write("\n!vendor/\n!vendor/*.tgz\n")


def _add_styles(app: Path) -> None:
    file = app / "angular.json"
    if not file.exists():
        raise RuntimeError("angular.json not found; automatic migration supports Angular CLI apps only.")
    config = json.loads(file.read_text(encoding="utf-8-sig"))
    styles = [f"node_modules/{LIBRARY}/{s}" for s in STYLES if (app / "node_modules" / LIBRARY / s).exists()]
    for project in config["projects"].values():
        for target in ("build", "test"):
            options = project.get("architect", {}).get(target, {}).get("options")
            if options is not None:
                options["styles"] = styles + [s for s in options.get("styles", []) if s not in styles]
    file.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def other_library(app: Path) -> str | None:
    """A different build of the same component family, to be replaced rather than kept alongside."""
    pkg = store.read_json(app / "package.json", {})
    return next((n for n in pkg.get("dependencies", {}) if n.endswith("/platform-ui") and n != LIBRARY), None)


def imported_names(app: Path, library: str) -> set[str]:
    pattern = re.compile(rf"import\s+(?:type\s+)?\{{([^}}]*)\}}\s*from\s*['\"]{re.escape(library)}['\"]")
    names = set()
    for file in (app / "src").rglob("*.ts"):
        for group in pattern.findall(file.read_text(encoding="utf-8")):
            names |= {n.strip().split(" as ")[0] for n in group.split(",") if n.strip()}
    return names


def remove_library(app: Path, old: str, log: Path) -> None:
    """Done before an Angular upgrade, so `ng update` never has to reach the old library's registry."""
    if not os.environ.get("POD_FAKE_BUILD"):
        shell.check(["npm", "uninstall", old, "--ignore-scripts", "--legacy-peer-deps", "--no-audit", "--no-fund"],
                    app, log=log)


def switch_library(app: Path, old: str, package: str, log: Path) -> dict:
    """Call remove_library first."""
    spec = add_library(app, package, log)
    # Only real import/export statements: the same name inside example text is left alone.
    pattern = re.compile(rf"^(\s*(?:import|export)(?![\w:])[^;'\"`]*?(?:from\s*)?)(['\"]){re.escape(old)}(['\"/])", re.M)
    files = []
    for file in (app / "src").rglob("*.ts"):
        with file.open(encoding="utf-8", newline="") as f:
            text = f.read()
        changed = pattern.sub(rf"\g<1>\g<2>{LIBRARY}\g<3>", text)
        if changed != text:
            file.write_text(changed, encoding="utf-8", newline="")
            files.append(file.relative_to(app).as_posix())
    config_file = app / "angular.json"
    config = json.loads(config_file.read_text(encoding="utf-8-sig"))
    for project in config["projects"].values():
        for target in project.get("architect", {}).values():
            options = target.get("options", {})
            if "styles" in options:
                options["styles"] = [x for x in options["styles"] if f"node_modules/{old}/" not in str(x)]
    config_file.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return {"package": spec, "switchedFrom": old, "files": files}
