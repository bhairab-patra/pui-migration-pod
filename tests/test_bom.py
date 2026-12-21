"""package.json and angular.json saved by Windows tools start with a byte order mark: they must still be read."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-bom-"))
sys.path.insert(0, str(PROJECT))

from pod import store  # noqa: E402
from pod.agents import setup  # noqa: E402


class Bom(unittest.TestCase):
    def test_json_with_a_byte_order_mark_is_read(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "package.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"dependencies": {"@angular/core": "^20"}}).encode())
        self.assertEqual(store.read_json(folder / "package.json")["dependencies"]["@angular/core"], "^20")

    def test_the_library_styles_are_added_to_an_angular_json_with_a_mark(self):
        folder = Path(tempfile.mkdtemp())
        config = {"projects": {"app": {"architect": {"build": {"options": {"styles": ["src/styles.css"]}}}}}}
        (folder / "angular.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(config).encode())
        for name in setup.STYLES:  # the library's style files, as npm install would have put them
            (folder / "node_modules" / setup.LIBRARY / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / "node_modules" / setup.LIBRARY / name).write_text("", encoding="utf-8")
        setup._add_styles(folder)
        self.assertIn("platform-ui-lib", (folder / "angular.json").read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
