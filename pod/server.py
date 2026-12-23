"""The application: serves the web UI and its API on localhost only."""
import json
import os
import mimetypes
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import generate, indexer, runner, store
from .agents import llm, setup, trace

UI = Path(__file__).resolve().parent.parent / "dashboard" / "dist" / "browser"
FILES = {"state": "state.json", "profile": "app-profile.json",
         "dependencies": "dependency-report.json", "manifest": "manifest.json"}


def _runs():
    states = [store.read_json(p) for p in store.RUNS.glob("*/state.json")]
    return sorted((_live(s) for s in states if s.get("version") == 2), key=lambda s: s["createdAt"], reverse=True)


def _live(state):
    # A run marked running with no worker was cut off, for example by closing the app.
    if state.get("status") == "running" and not runner.busy(state["runId"]):
        state["status"] = "interrupted"
    return state


def _run(run_id: str):
    folder = store.RUNS / run_id
    data = {key: store.read_json(folder / name) for key, name in FILES.items()}
    data["state"] = _live(data["state"])
    log = folder / "audit.jsonl"
    data["audit"] = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    data["changes"] = {p.stem.removeprefix("step-"): store.read_json(p) for p in folder.glob("step-*.json")}
    patch = folder / "migration.patch"
    data["hasPatch"] = patch.exists() and bool(patch.read_bytes().strip())
    return data


def _environment():
    catalog = indexer.latest()
    ai, detail = llm.available()
    if ai:
        ai, problem = llm.check_sign_in()
        detail = detail if ai else problem
    return {"catalog": catalog and {"library": catalog["library"], "version": catalog["version"],
                                    "components": len(catalog["components"]), "source": catalog["source"]},
            "ai": {"available": ai, "detail": detail}, "libraryPackage": setup.default_package()}


class Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        # Windows lets a second pod share the port with a still-running old one, and requests then reach the OLD code.
        # Refuse instead, so a restart can never leave an old pod answering.
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # A browser closing a tab mid-download is not an error worth printing.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _local(self) -> bool:
        # Rejects other host names (DNS rebinding).
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self._local():
            return self.send_error(403)
        path = self.path.split("?")[0]
        if match := re.fullmatch(r"/api/runs/([\w-]+)/log", path):
            return self._log(match[1])
        if match := re.fullmatch(r"/api/runs/([\w-]+)/live\.log", path):
            return self._file(store.RUNS / match[1] / "live.log", download=f"{match[1]}.log")
        if path == "/api/environment":
            return self._json(_environment())
        if path == "/api/runs":
            return self._json(_runs())
        if path == "/api/generations":
            return self._json(generate.all_runs())
        if match := re.fullmatch(r"/api/generations/([\w-]+)", path):
            try:
                return self._json(generate.get(match[1]))
            except runner.Refused:
                return self.send_error(404)
        if match := re.fullmatch(r"/api/generations/([\w-]+)/pictures/([\w-]+\.(?:png|jpg|webp|gif))", path):
            return self._file(store.RUNS / match[1] / "attachments" / match[2])
        if match := re.fullmatch(r"/api/runs/([\w-]+)", path):
            if not (store.RUNS / match[1] / "state.json").exists():
                return self.send_error(404)
            return self._json(_run(match[1]))
        if match := re.fullmatch(r"/api/runs/([\w-]+)/shots/([\w-]+)/(\d+\.png)", path):
            return self._file(store.RUNS / match[1] / "shots" / match[2] / match[3])
        if match := re.fullmatch(r"/api/runs/([\w-]+)/ai", path):
            return self._json(trace.summary(match[1]))
        if match := re.fullmatch(r"/api/runs/([\w-]+)/ai/(\d{1,6})", path):
            texts = {kind: trace.text(match[1], int(match[2]), kind) for kind in ("prompt", "answer")}
            return self._json(texts) if texts["prompt"] is not None else self.send_error(404)
        if match := re.fullmatch(r"/api/runs/([\w-]+)/patch", path):
            return self._file(store.RUNS / match[1] / "migration.patch", download=f"{match[1]}.patch")
        if match := re.fullmatch(r"/api/runs/([\w-]+)/validation", path):
            return self._file(store.RUNS / match[1] / "validation-report.md", download=f"{match[1]}-validation.md")
        if path.startswith("/api/"):
            return self.send_error(404)
        file = (UI / path.lstrip("/")).resolve()
        if not file.is_relative_to(UI.resolve()) or not file.is_file():
            file = UI / "index.html"
        return self._file(file)

    def do_POST(self):
        # Only this UI may act: another web page cannot send this header without a CORS preflight.
        origin = self.headers.get("Origin")
        if not self._local() or self.headers.get("X-Pod") != "1" or (
                origin and not re.fullmatch(r"http://(127\.0\.0\.1|localhost)(:\d+)?", origin)):
            return self.send_error(403)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            self._json(self._act(self.path, body))
        except runner.Refused as error:  # generate.Refused is the same class
            self._json({"error": str(error)}, 400)
        except Exception as error:
            self._json({"error": str(error)[-800:]}, 500)

    def _act(self, path, body):
        if path == "/api/library":
            file, built = indexer.index(body.get("source", "").strip(), force=True)
            return {"message": f"Indexed {file.name}"}
        if path == "/api/runs":
            return {"runId": runner.start(
                source=body.get("source"), branch=body.get("branch"), app_dir=body.get("appDir"),
                audit=body.get("audit", True), allow_ai=body.get("allowAi", False),
                library_package=body.get("libraryPackage", ""))}
        if path == "/api/generate/inspect":
            return generate.inspect(body.get("folder"), body.get("name"), body.get("tech"))
        if path == "/api/generate/pick-folder":
            return {"folder": generate.pick_folder()}
        if path == "/api/generate":
            return {"runId": generate.start(body.get("folder"), body.get("name"), body.get("tech"),
                                            body.get("prompt"), body.get("criteria", ""), body.get("images"))}
        if match := re.fullmatch(r"/api/generations/([\w-]+)/(stop|undo|delete|retry|continue)", path):
            run_id, action = match.groups()
            if action == "undo":
                done = generate.undo(run_id)
                return {"message": f"Undone: {done['removed']} files removed, {done['restored']} files put back."}
            if action == "continue":
                generate.follow_up(run_id, body.get("prompt", ""), body.get("images"))
                return {}
            if action == "retry":
                generate.retry(run_id, body.get("step", ""))
                return {}
            getattr(generate, action)(run_id)
            return {}
        if path == "/api/delete-runs":
            deleted, problems = runner.delete_many(body.get("runIds") or [])
            return {"message": f"Deleted {deleted} run(s). Your app folders were not touched."
                               + (f" Not deleted: {'; '.join(problems)}" if problems else "")}
        match = re.fullmatch(r"/api/runs/([\w-]+)/(decision|resume|rollback|redo|remaining|pause|continue|skip|stop|check|delete)", path)
        if not match:
            raise runner.Refused("Unknown action")
        run_id, action = match.groups()
        if action == "decision":
            runner.decide(run_id, body.get("approved"), body.get("selection"), body.get("note"), body.get("all", False),
                          body.get("stop", False))
        elif action == "resume":
            runner.resume(run_id)
        elif action == "remaining":
            runner.continue_run(run_id, body.get("files"), bool(body.get("allowAi")))
        elif action == "rollback":
            runner.rollback(run_id, body.get("step", ""))
        elif action == "pause":
            runner.pause(run_id)
        elif action == "redo":
            runner.redo(run_id, body.get("step", ""), bool(body.get("allowAi")))
        elif action == "continue":
            runner.unpause(run_id)
        elif action == "skip":
            runner.skip(run_id)
        elif action == "delete":
            runner.delete(run_id)
        elif action == "check":
            runner.check_folder(run_id)
        else:
            runner.stop(run_id)
        return {}

    def _send(self, status, kind, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, "application/json", json.dumps(data).encode())

    def _log(self, run_id: str):
        """New live-log text since `offset` (a negative offset means: the recent end)."""
        file = store.RUNS / run_id / "live.log"
        query = dict(part.split("=", 1) for part in self.path.partition("?")[2].split("&") if "=" in part)
        try:
            offset = int(query.get("offset", "-1"))
        except ValueError:
            offset = -1
        size = file.stat().st_size if file.is_file() else 0
        start = max(0, size - 60_000) if offset < 0 or offset > size else offset
        with file.open("rb") if size else open(os.devnull, "rb") as f:
            f.seek(start)
            data = f.read(200_000)
        self._json({"text": data.decode("utf-8", errors="replace"), "offset": start + len(data), "size": size})

    def _file(self, file: Path, download: str | None = None):
        if not file.is_file():
            return self.send_error(404)
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if file.suffix == ".js":
            kind = "text/javascript"
        extra = {"Content-Disposition": f'attachment; filename="{download}"'} if download else None
        self._send(200, kind, file.read_bytes(), extra)


def serve(port: int = 8765, open_browser: bool = False):
    if not (UI / "index.html").exists():
        raise SystemExit("The web UI is not built. Run: cd dashboard; npm install; npm run build")
    server = Server(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"Platform UI Pod is running at {url}\nKeep this window open. Press Ctrl+C to stop.")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
