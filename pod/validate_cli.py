"""`python -m pod validate <app folder>`: the validation agent on a migration that is already in your folder.

Before = the last commit (HEAD), after = the files on disk. Static behaviour parity only: it needs no build, no install and
no AI. Exit code 1 when behaviour was lost, so it can run in CI."""
import json
import subprocess
import sys
from pathlib import Path

from . import indexer
from .agents import parity


def main(app: str, as_json: bool = False) -> int:
    root = Path(app).resolve()
    catalog = indexer.latest()
    if not catalog:
        print("Index the UI library first: python -m pod index <library>")
        return 2

    def git(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True).stdout

    top = Path(git("rev-parse", "--show-toplevel").decode().strip() or root)
    names = [n for n in git("diff", "--name-only", "-z", "HEAD").decode().split("\0") + git("ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
             if n.endswith((".ts", ".html")) and not n.endswith((".spec.ts", ".d.ts")) and "node_modules" not in n]
    if not names:
        print("Nothing changed since the last commit: nothing to compare.")
        return 0

    def before(path: str):
        blob = subprocess.run(["git", "-C", str(top), "cat-file", "-p", f"HEAD:{path}"], capture_output=True)
        return blob.stdout.decode("utf-8", "ignore").replace("\r\n", "\n") if blob.returncode == 0 else None

    def after(path: str):
        file = top / path
        return file.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n") if file.is_file() else None

    result = parity.compare(names, before, after, catalog)
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        order = {"fail": 0, "warn": 1, "info": 2}
        for f in sorted(result["findings"], key=lambda f: order[f["severity"]]):
            print(f"[{f['severity'].upper():4}] {f['unit']}: {f['what']}" + (f"\n         fix: {f['fix']}" if f["fix"] else ""))
        print(f"\n{result['units']} components compared, {len(result['preserved'])} behaviours proved to survive, "
              f"{sum(f['severity'] == 'fail' for f in result['findings'])} lost, {sum(f['severity'] == 'warn' for f in result['findings'])} to check.")
        for line in result["stale"]:
            print(f"capability map out of date: {line}")
    return 0 if result["ok"] else 1
