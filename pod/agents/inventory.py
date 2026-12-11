"""App Scanner and Mapper: match every candidate element against the catalog."""
from pathlib import Path

from .. import store
from ..indexer import NATIVE_MAP


def run(run_id: str, repo: Path, profile: dict, catalog: dict) -> dict:
    scan = store.run_node("scan.mjs", str(repo / profile["appDir"]))
    mapping = store.read_json(NATIVE_MAP)["map"]
    by_selector = {c["selector"].split(",")[0].strip(): c for c in catalog["components"]}
    groups: dict[str, dict] = {}
    already = []
    for item in scan["occurrences"]:
        if item["kind"] == "migrated":
            already.append(item)
            continue
        element = item["element"]
        if element not in groups:
            selector = next((s for s in mapping.get(element, []) if s in by_selector), None)
            groups[element] = {
                "element": element,
                "kind": item["kind"],
                "replacement": by_selector[selector]["name"] if selector else None,
                "selector": selector,
                "needsHuman": selector is None or item["kind"] == "class-hint",
                "usages": [],
            }
        groups[element]["usages"].append(
            {"file": item["file"], "line": item["line"], "bindings": item["bindings"]})
    items = sorted(groups.values(), key=lambda g: (g["selector"] is None, -len(g["usages"]), g["element"]))
    for g in items:
        g["count"] = len(g["usages"])
        g["files"] = len({u["file"] for u in g["usages"]})
    manifest = {
        "library": f"{catalog['library']}@{catalog['version']}",
        "framework": scan["framework"],
        "filesScanned": scan["filesScanned"],
        "totals": {
            "elements": sum(g["count"] for g in items),
            "matched": sum(g["count"] for g in items if g["selector"]),
            "unmatched": sum(g["count"] for g in items if not g["selector"]),
            "alreadyMigrated": len(already),
        },
        "items": items,
        "parseErrors": scan["errors"],
    }
    store.write_json(store.RUNS / run_id / "manifest.json", manifest)
    return manifest
