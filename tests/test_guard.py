import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Before the pod is imported: whatever runs these tests write must never land in the real runs folder.
os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-test-home-"))

from pod import guard, shell, store  # noqa: E402
from pod.agents import llm  # noqa: E402

BEDROCK = {"LLM_PROVIDER": "bedrock", "ANTHROPIC_MODEL": "m", "AWS_REGION": "us-west-2",
           "AWS_ACCESS_KEY_ID": "fake", "AWS_SECRET_ACCESS_KEY": "fake"}
CATALOG = {"library": "lib", "components": [
    {"name": "ButtonComponent", "selector": "pui-lib-button", "inputs": [{"name": "label", "type": "string"}, {"name": "items", "type": "Item[]"}],
     "outputs": ["buttonClick"], "replaces": ["button"]},
    {"name": "PuiTableComponent", "selector": "pui-lib-table", "inputs": [], "outputs": [], "replaces": ["mat-table"]}]}


class Guard(unittest.TestCase):
    def test_secrets_are_hidden_and_the_code_around_them_is_kept(self):
        text, count = guard.redact('const k = "AKIAABCDEFGHIJKLMNOP";\nconst password = "hunter2hunter2";\nconst n = 1;')
        self.assertEqual(count, 2)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", text)
        self.assertNotIn("hunter2hunter2", text)
        self.assertIn("const n = 1;", text)

    def test_sensitive_and_protected_paths(self):
        for path in (".env", "ui/.env.local", "keys/server.pem", ".npmrc", "node_modules/a/b.ts", ".git/config", "terraform.tfvars"):
            self.assertTrue(guard.sensitive_path(path), path)
        for path in ("src/app/a.ts", "src/environments/environment.ts", "package.json"):
            self.assertFalse(guard.sensitive_path(path), path)

    def test_risky_code_is_refused_only_when_new(self):
        self.assertEqual(guard.forbidden_additions("x", "el.innerHTML = a"), ["innerHTML assignment"])
        self.assertEqual(guard.forbidden_additions("el.innerHTML = a", "el.innerHTML = a; b()"), [], "already there, not new")
        found = guard.risky_additions("+++ b/a.ts\n+fetch('https://other.example.com/x')\n+const ok = 1")
        self.assertEqual([f["what"] for f in found], ["a new external web address"])

    def test_live_log_never_shows_a_secret(self):
        control = shell.Control()
        control.live = Path(tempfile.mkdtemp()) / "live.log"
        control.say("token ghp_" + "a" * 30)
        self.assertNotIn("ghp_aaaa", control.live.read_text(encoding="utf-8"))


class Ai(unittest.TestCase):
    def test_only_relevant_components_are_described_and_briefly(self):
        compact = llm._compact(CATALOG, ["button"])
        self.assertEqual([c["name"] for c in compact], ["ButtonComponent"])
        self.assertEqual(compact[0]["inputs"], ["label", "items:Item[]"], "a type is shown only when it is not obvious")
        self.assertEqual(len(llm._compact(CATALOG, None)), 2)

    def test_repair_sends_only_the_files_the_error_names(self):
        candidates = ["src/a/a.component.ts", "src/a/a.component.html", "src/b/b.component.ts", "src/c/c.component.html"]
        sent = llm._files_in("src/a/a.component.ts:4:1 - error TS2304", candidates)
        self.assertEqual(sent, ["src/a/a.component.html", "src/a/a.component.ts"])

    def _run_ask(self, files: dict, reply: str, env=None):
        import anthropic
        app = Path(tempfile.mkdtemp())
        for name, text in files.items():
            (app / name).parent.mkdir(parents=True, exist_ok=True)
            (app / name).write_text(text, encoding="utf-8")
        usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=50, cache_creation_input_tokens=10)
        message = SimpleNamespace(content=[SimpleNamespace(type="text", text=reply)], stop_reason="end_turn", usage=usage)
        client = mock.MagicMock()
        client.messages.stream.return_value.__enter__.return_value.get_final_message.return_value = message
        with mock.patch.dict(os.environ, {**BEDROCK, **(env or {})}), mock.patch.object(anthropic, "AnthropicBedrock", return_value=client):
            notes = llm.repair(app, list(files), "error in a.html, b.ts and c.ts", CATALOG)
        return app, notes, client

    def test_secrets_and_secret_files_are_not_sent_and_risky_answers_are_not_kept(self):
        reply = ('{"files": [{"path": "a.html", "content": "<div [innerHTML]=\\"x\\"></div>"}, '
                 '{"path": "b.ts", "content": "const key = \\"[AWS access key id hidden by the pod]\\";"}, '
                 '{"path": "c.ts", "content": "const ok = 2;"}], "notes": ["n"]}')
        app, notes, client = self._run_ask({"a.html": "<p>hi</p>", "b.ts": 'const key = "AKIAABCDEFGHIJKLMNOP";',
                                            "c.ts": "const ok = 1;", ".env": "SECRET=1"}, reply)
        sent = str(client.messages.stream.call_args.kwargs["messages"])
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", sent)
        self.assertNotIn("SECRET=1", sent)
        self.assertEqual((app / "a.html").read_text(encoding="utf-8"), "<p>hi</p>", "an answer that adds [innerHTML] is not kept")
        self.assertIn("AKIAABCDEFGHIJKLMNOP", (app / "b.ts").read_text(encoding="utf-8"), "a placeholder never replaces a real value")
        self.assertEqual((app / "c.ts").read_text(encoding="utf-8"), "const ok = 2;")
        self.assertTrue(any("innerHTML" in n for n in notes))
        self.assertIn("cache_control", sent, "the catalog is cached between calls")

    def test_usage_is_counted_against_a_budget(self):
        control = shell.Control()
        control.run_id = "r-test"
        shell.CURRENT.set(control)
        try:
            with mock.patch.object(store, "update_state") as update:
                self._run_ask({"a.html": "<p>hi</p>"}, '{"files": [], "notes": []}', {"POD_AI_TOKEN_BUDGET": "200"})
                self.assertEqual(control.ai_used["billed"], 130, "input + cache writes + output; cache reads are not billed in full")
                self.assertEqual(update.call_args.kwargs["aiUsage"]["cached"], 50)
                self._run_ask({"a.html": "<p>hi</p>"}, '{"files": [], "notes": []}', {"POD_AI_TOKEN_BUDGET": "200"})  # 130 of 200: allowed
                with self.assertRaises(RuntimeError) as stopped:                                                        # 260 of 200: stop
                    self._run_ask({"a.html": "<p>hi</p>"}, '{"files": [], "notes": []}', {"POD_AI_TOKEN_BUDGET": "200"})
                self.assertIn("budget", str(stopped.exception))
        finally:
            shell.CURRENT.set(None)


if __name__ == "__main__":
    unittest.main()
