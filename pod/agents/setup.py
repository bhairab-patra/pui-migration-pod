"""Prepare the clone: install packages, upgrade Angular one major at a time, add the UI library."""
import json
import os
import re
import shutil
from pathlib import Path

from .. import cache, shell, store

LIBRARY = "@solifi/platform-ui-lib"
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


def install(app: Path, log: Path, legacy: bool = False) -> None:
    """`legacy` (React and HTML apps): do not let npm add the Angular packages the library lists as peers.
    Whatever goes wrong with the app's own lock file or peer ranges is retried, so one stale entry never stops a run."""
    if os.environ.get("POD_FAKE_BUILD"):  # tests only
        return
    if cache.installed(app):
        shell.say("Packages: already installed and unchanged since, nothing to do")
        return
    if cache.restore_packages(app, app):
        shell.say("Packages: an earlier finished run was installed from these same package files; its node_modules is reused")
        return
    # --ignore-scripts: the target app's lifecycle scripts never run on this machine.
    base = ["--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline"]
    args = ["npm", "ci" if (app / "package-lock.json").exists() else "install", *base, *(["--legacy-peer-deps"] if legacy else [])]
    code, output = shell.run(args, app, log=log)
    if code and args[1] == "ci":
        if healed := heal_lock(app, output):
            shell.say(f"package-lock.json had an out-of-date checksum for {len(healed)} package(s) "
                      f"({healed[0][:120]}); the registry now serves a different file. Dropping those checksums and retrying.")
            code, output = shell.run(args, app, log=log)
        if code:
            code, output = shell.run(["npm", "install", *args[2:]], app, log=log)
    if code and ("EINTEGRITY" in output or "integrity checksum failed" in output):
        if healed := heal_lock(app, output):
            shell.say("Out-of-date checksum in package-lock.json; dropping it and retrying.")
            code, output = shell.run(["npm", "install", *args[2:]], app, log=log)
    if code and "ERESOLVE" in output:
        # The app already lists the UI library (an earlier run put it in your folder) and it asks for a newer
        # Angular than the app has. Only the peer check is relaxed; the build check says whether it works.
        shell.say("Peer dependency conflict; retrying with --legacy-peer-deps")
        code, output = shell.run(["npm", "install", "--legacy-peer-deps", *base], app, log=log)
    if code:
        raise RuntimeError("npm install failed:\n" + output[-3000:])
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


def angular_is_older_than_library(app: Path, catalog: dict) -> bool:
    """True when the library asks for a newer Angular than the app has, so npm must be told to accept it."""
    installed = store.read_json(app / "node_modules" / "@angular" / "core" / "package.json", {}).get("version")
    declared = store.read_json(app / "package.json", {}).get("dependencies", {}).get("@angular/core")
    wanted = major(catalog.get("peerDependencies", {}).get("@angular/core"))
    have = major(installed or declared)
    return bool(wanted and have and have < wanted)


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
        shell.check(["npm", "install", "--save-dev", f"typescript@{wanted}", "--ignore-scripts", "--no-audit", "--no-fund"],
                    app, log=log)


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
    """Where the library is installed from: POD_LIBRARY_REGISTRY, else the registry this app's own lock file used."""
    return os.environ.get("POD_LIBRARY_REGISTRY", "").strip() or lock_registry(app)


def add_library_from_registry_first(app: Path, version: str, fallback: str, log: Path, legacy: bool = False,\
                                    **options) -> str:
    """`npm install @solifi/platform-ui-lib@<version>` from the registry, so package.json names the version.
    The copy shipped with the pod (vendor/*.tgz) is used only when POD_USE_BUNDLED_LIBRARY=1."""
    try:
        return add_library(app, f"{LIBRARY}@{version}", log, legacy, registry_url=library_registry(app), **options)
    except Exception as error:
        if not fallback or os.environ.get("POD_USE_BUNDLED_LIBRARY") != "1":
            raise RuntimeError(
                f"{LIBRARY}@{version} could not be installed from the npm registry: {str(error).splitlines()[0][:200]}\n"
                f"The pod installs the library from the registry only. Tell npm where it lives: set POD_LIBRARY_REGISTRY in the pod's "
                f".env to the registry URL (and sign in with `npm login --scope=@solifi --registry=<url>`, or put the token in your "
                f"~/.npmrc), or add `@solifi:registry=<url>` to the app's .npmrc. Offline or no access: set POD_USE_BUNDLED_LIBRARY=1 "
                f"to use the copy that ships with the pod.\n" + "\n".join(str(error).splitlines()[1:6])) from error
        shell.say(f"Could not install {LIBRARY}@{version} from the npm registry ({str(error).splitlines()[0][:160]}). "
                  "POD_USE_BUNDLED_LIBRARY=1: using the copy that ships with the pod instead.")
        return add_library(app, fallback, log, legacy, **options)


def add_library(app: Path, package: str, log: Path, legacy: bool = False, styles="angular", registry_url: str = "") -> str:
    """`package` is a built library folder, a .tgz, or an npm spec such as @solifi/platform-ui-lib@1.1.0."""
    if os.environ.get("POD_FAKE_BUILD"):  # tests only
        (app / "library.txt").write_text(package or LIBRARY, encoding="utf-8")
        return package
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
    # legacy: Angular was not upgraded, so npm must be told to accept the library's newer Angular peers.
    command = ["npm", "install", spec, "--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline",
               *(["--legacy-peer-deps"] if legacy else []), *(["--save-exact"] if registry else []),
               # the registry the app's own lock file already got the library from (a private one), not npmjs
               *([f"--{LIBRARY.split('/')[0]}:registry={registry_url}"] if registry and registry_url else [])]
    try:
        shell.check(command, app, log=log)
    except RuntimeError as error:
        text = str(error)
        if heal_lock(app, text):
            shell.say("Out-of-date checksum in package-lock.json; dropping it and retrying.")
            shell.check(command, app, log=log)
        elif not legacy and any(w in text for w in ("ERESOLVE", "legacy-peer-deps")):
            shell.say("Peer dependency conflict; retrying with --legacy-peer-deps")
            shell.check([*command, "--legacy-peer-deps"], app, log=log)
        else:
            raise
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


def switch_library(app: Path, old: str, package: str, log: Path, legacy: bool = False) -> dict:
    """Call remove_library first."""
    spec = add_library(app, package, log, legacy)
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
