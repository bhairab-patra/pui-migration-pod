"""What is migrated and what is not, per file, read from the code itself.

Because it is read from the code, a repeat run cannot migrate anything twice: a library element is already done.
The ledger adds the other half: what the AI agent looked at and had to keep. While such a file has not changed it
is not sent to the agent again; a new or edited file is.
"""
import hashlib
import os
from pathlib import Path

from . import store
from .agents import blocks

RULES = 5  # raise this when the pod learns to convert more, so kept elements are tried again
DONE = "library"


def scan(app: Path) -> dict:
    return store.run_node("scan.mjs", str(app))


def component_of(app: Path, file: str) -> str:
    """The file a migration step is named after: the TypeScript of an Angular template."""
    other = file.removesuffix(".html") + ".ts"
    return other if file.endswith(".html") and (app / other).is_file() else file


def mapping(catalog: dict) -> dict[str, str]:
    """element -> the library component that replaces it, for the elements that have one."""
    by_selector = {c["selector"].split(",")[0].strip(): c["name"] for c in catalog["components"]}
    table = store.read_json(Path(__file__).resolve().parent.parent / "catalog" / "native-map.json")["map"]
    return {element: next(by_selector[s] for s in selectors if s in by_selector)
            for element, selectors in table.items() if any(s in by_selector for s in selectors)}


def candidates(app: Path, catalog: dict) -> list[dict]:
    """Every element in the app that still has a library component to move to."""
    known = mapping(catalog)
    seen = scan(app)["occurrences"]
    found = [{"element": o["element"], "replacement": known[o["element"]], "file": o["file"], "line": o["line"]}
             for o in seen if o["kind"] != "migrated" and o["element"] in known]
    if os.environ.get("POD_CUSTOM_BLOCKS", "1") != "0":  # markup with no standard name: found by how it looks and what it does
        found += blocks.candidates(app, {(o["file"], o["line"]) for o in seen})
    return found


def _ledger(source: str) -> Path:
    path = Path(source)
    name = str(path.resolve()).lower() if path.exists() else source
    return store.ROOT / "ledger" / (hashlib.sha1(name.encode()).hexdigest()[:16] + ".json")


def _digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() if path.is_file() else ""


# What was written, until rules 5, when the agent left something without saying why. Such an entry explains nothing, so the
# element is looked at again.
NO_REASON_THEN = "looked at by the AI agent and kept as it was"
NO_REASON = "not converted, and the AI agent did not say why. Press Try again, or convert it by hand"


def reviewed(source: str, app: Path) -> dict[str, dict[str, str]]:
    """file -> {element: why it was kept}, only for files that are exactly as the agent left them."""
    entries = store.read_json(_ledger(source), {})
    return {file: {element: why for element, why in e["kept"].items() if why != NO_REASON_THEN} for file, e in entries.items()
            if "kept" in e and e.get("rules") == RULES and e.get("digest") == _digest(app / file)}


def remember(source: str, app: Path, files: list[str], kept: list[dict], catalog: dict, only=None, by: str = "") -> None:
    """After the agent has converted these files: note what stayed, against the file's content now.
    `only(element)` limits this to one phase; what was noted for the other phases is kept."""
    entries = store.read_json(_ledger(source), {})
    left = [c for c in candidates(app, catalog) if only is None or only(c["element"])]
    for file in files:
        elements = sorted({c["element"] for c in left if c["file"] == file})
        old = entries.get(file) or {}
        carried = {e: why for e, why in (old.get("kept") or {}).items() if only is not None and not only(e)
                   and old.get("rules") == RULES}
        if not elements and not carried:
            entries.pop(file, None)
            continue
        reasons = {k.get("element", ""): k.get("reason", "") for k in kept if k.get("file") in (file, None, "")}
        entries[file] = {"digest": _digest(app / file), "rules": RULES, "at": store.now(), "by": by, "kept": {
            **carried, **{e: reasons.get(e) or NO_REASON for e in elements}}}
    store.write_json(_ledger(source), entries)


def kept_by_other_models(source: str, app: Path, model: str) -> int:
    """Files left as they are on the word of another AI model than the one in use now."""
    entries, current = store.read_json(_ledger(source), {}), reviewed(source, app)
    return sum(1 for file in current if entries[file].get("by") and entries[file]["by"] != model)


def forget(source: str, files: list[str]) -> None:
    """Have these files looked at again."""
    entries = store.read_json(_ledger(source), {})
    if any(file in entries for file in files):
        store.write_json(_ledger(source), {k: v for k, v in entries.items() if k not in files})


def cached(source: str, app: Path, name: str, files: list[str], work) -> dict:
    """An AI answer about these files, asked again only when one of them changed: repeat runs cost nothing."""
    key = hashlib.sha1(f"{RULES}|".encode() + "|".join(f + _digest(app / f) for f in files).encode()).hexdigest()
    entries = store.read_json(_ledger(source), {})
    if entries.get(name, {}).get("key") == key:
        return entries[name]["value"]
    value = work()
    if value.get("by") == "AI agent":  # a plain text scan is free, and must not stand in for the agent later
        entries[name] = {"key": key, "value": value}
        store.write_json(_ledger(source), entries)
    return value


def snapshot(app: Path, source: str) -> dict:
    """Per file: how many elements are library components, and what is still to do (with the reason, if known)."""
    from . import indexer
    known = mapping(indexer.latest())
    seen = reviewed(source, app)
    files: dict[str, dict] = {}
    unsupported: dict[str, dict] = {}
    for item in scan(app)["occurrences"]:
        done = item["kind"] == "migrated"
        if not done and item["element"] not in known:
            if item["element"] != "input:hidden":  # nothing in the library replaces it: listed, not counted
                row = unsupported.setdefault(item["element"], {"element": item["element"], "count": 0, "files": []})
                row["count"] += 1
                if item["file"] not in row["files"]:
                    row["files"].append(item["file"])
            continue
        entry = files.setdefault(item["file"], {"file": item["file"], "done": 0, "pending": 0, "items": {}})
        if done:
            entry["done"] += 1
            continue
        entry["pending"] += 1
        row = entry["items"].setdefault(item["element"], {
            "element": item["element"], "replacement": known[item["element"]], "count": 0, "lines": [],
            "reason": seen.get(item["file"], {}).get(item["element"])})
        row["count"] += 1
        row["lines"].append(item["line"])
    for entry in files.values():
        entry["items"] = list(entry["items"].values())
        entry["status"] = ("done" if not entry["pending"]
                           else "kept" if all(i["reason"] for i in entry["items"])
                           else "partial" if entry["done"] else "todo")
    done = sum(f["done"] for f in files.values())
    total = done + sum(f["pending"] for f in files.values())
    return {"files": sorted(files.values(), key=lambda f: f["file"]), "done": done, "total": total,
            "percent": round(100 * done / total) if total else 100,
            "unsupported": sorted(unsupported.values(), key=lambda u: u["element"])}
