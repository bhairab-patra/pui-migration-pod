"""Library Indexer skill: read the library once, write catalog/<version>.json and catalog.md."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import store

NATIVE_MAP = Path(__file__).resolve().parent.parent / "catalog" / "native-map.json"


def _is_url(source: str) -> bool:
    return source.startswith(("http://", "https://", "git@"))


def index(source: str, ref: str | None = None, force: bool = False) -> tuple[Path, bool]:
    """Return (catalog path, whether it was rebuilt). `source` is a git URL or a folder."""
    tmp = None
    try:
        commit = None
        if _is_url(source):
            tmp = tempfile.mkdtemp(prefix="pod-lib-")
            cmd = ["git", "clone", "--quiet", "--depth", "1"] + (["--branch", ref] if ref else [])
            # git uses the user's own credential helper; the pod never handles tokens.
            subprocess.run(cmd + [source, tmp], check=True)
            commit = subprocess.run(["git", "-C", tmp, "rev-parse", "HEAD"], capture_output=True,
                                    text=True, check=True).stdout.strip()
        library_dir = tmp or source

        meta = store.run_node("index.mjs", library_dir, "--version-only")
        target = store.CATALOG / f"{meta['version']}.json"
        if target.exists() and not force:
            return target, False

        catalog = store.run_node("index.mjs", library_dir)
        if not catalog["components"]:
            raise RuntimeError("No components found; refusing to write an empty catalog.")
        mapping = store.read_json(NATIVE_MAP)["map"]
        selectors = {c["selector"].split(",")[0].strip() for c in catalog["components"]}
        replaces: dict[str, list[str]] = {}
        for element, candidates in mapping.items():
            match = next((s for s in candidates if s in selectors), None)
            if match:
                replaces.setdefault(match, []).append(element)
        for component in catalog["components"]:
            component["replaces"] = replaces.get(component["selector"].split(",")[0].strip(), [])
        catalog.update(source=source, ref=ref, commit=commit, indexedAt=store.now(), mappingReviewed=False)
        store.write_json(target, catalog)
        _write_markdown(catalog)
        return target, True
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def _write_markdown(catalog: dict) -> None:
    def cell(items):
        return ", ".join(items).replace("|", "\\|") or "-"

    lines = [
        f"# {catalog['library']} {catalog['version']}",
        "",
        f"Source: {catalog['source']}  ",
        "Element mapping: **not yet reviewed by a human**",
        "",
        "| Component | Selector | Import from | Inputs | Outputs | Replaces |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in catalog["components"]:
        lines.append(
            f"| {c['name']} | `{c['selector']}` | `{c['importPath']}` | {cell([i['name'] for i in c['inputs']])}"
            f" | {cell(c['outputs'])} | {cell(c['replaces'])} |"
        )
    (store.CATALOG / "catalog.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def latest() -> dict | None:
    files = [p for p in store.CATALOG.glob("*.json") if p.name != "native-map.json"]
    if not files:
        return None
    newest = max(files, key=lambda p: [int(x) if x.isdigit() else 0 for x in p.stem.split("-")[0].split(".")])
    return store.read_json(newest)
