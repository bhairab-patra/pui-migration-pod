import os
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("POD_HOME", __import__("tempfile").mkdtemp(prefix="pod-test-home-"))  # never the real runs folder

from pod.agents import llm  # noqa: E402

BEDROCK = {"LLM_PROVIDER": "bedrock", "ANTHROPIC_MODEL": "global.anthropic.test-model",
           "AWS_REGION": "us-west-2", "AWS_ACCESS_KEY_ID": "fake", "AWS_SECRET_ACCESS_KEY": "fake"}


class Bedrock(unittest.TestCase):
    """No network: the SDK client is replaced, so nothing reaches AWS."""

    def test_status_and_missing_settings(self):
        with mock.patch.dict(os.environ, BEDROCK):
            self.assertEqual(llm.available(), (True, "bedrock: global.anthropic.test-model"))
        with mock.patch.dict(os.environ, {**BEDROCK, "AWS_REGION": ""}):
            self.assertFalse(llm.available()[0])

    def test_request_and_reply(self):
        import tempfile

        import anthropic

        reply = 'Here: {"files": [{"path": "a.html", "content": "<pui-lib-button></pui-lib-button>"},' \
                ' {"path": "../outside.txt", "content": "x"}], "notes": ["done"]}'
        message = SimpleNamespace(content=[SimpleNamespace(type="text", text=reply)], stop_reason="end_turn")
        client = mock.MagicMock()
        client.messages.stream.return_value.__enter__.return_value.get_final_message.return_value = message
        app = Path(tempfile.mkdtemp())
        (app / "a.html").write_text("<button></button>", encoding="utf-8")
        with mock.patch.dict(os.environ, BEDROCK), mock.patch.object(anthropic, "AnthropicBedrock", return_value=client):
            notes = llm.repair(app, ["a.html"], "boom", {"library": "x", "components": []})
        self.assertEqual(notes, ["done"])
        self.assertIn("pui-lib-button", (app / "a.html").read_text(encoding="utf-8"))
        self.assertFalse((app.parent / "outside.txt").exists(), "only files that were sent may be written")
        self.assertEqual(client.messages.stream.call_args.kwargs["model"], "global.anthropic.test-model")


if __name__ == "__main__":
    unittest.main()
