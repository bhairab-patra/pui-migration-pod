import json
import tempfile
import unittest
from pathlib import Path

from pod.agents import setup

ERROR = ("npm error code EINTEGRITY\nnpm error sha1-AAA= integrity checksum failed when using sha1: "
         "wanted sha1-AAA= but got sha1-BBB=. (1208725 bytes)")


def app_with_lock(lock) -> Path:
    d = Path(tempfile.mkdtemp())
    (d / "package-lock.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(lock).encode())
    return d


GITLAB = "https://gitlab.com/api/v4/projects/1/packages/npm/@solifi/platform-ui-lib/-/@solifi/platform-ui-lib-1.1.0.tgz"
LOCK = {"lockfileVersion": 3, "packages": {
    "": {"name": "x"},
    "node_modules/@solifi/platform-ui-lib": {"version": "1.1.0", "resolved": GITLAB, "integrity": "sha1-AAA="},
    "node_modules/rxjs": {"version": "7.0.0", "resolved": "https://registry.npmjs.org/rxjs/-/rxjs-7.0.0.tgz", "integrity": "sha512-KEEP"}}}


class Heal(unittest.TestCase):
    def test_only_the_stale_checksum_is_dropped(self):
        d = app_with_lock(LOCK)
        self.assertEqual(len(setup.heal_lock(d, ERROR)), 1)
        lock = json.loads((d / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        self.assertNotIn("integrity", lock["node_modules/@solifi/platform-ui-lib"])
        self.assertEqual(lock["node_modules/rxjs"]["integrity"], "sha512-KEEP")

    def test_other_errors_leave_the_lock_alone(self):
        d = app_with_lock(LOCK)
        self.assertEqual(setup.heal_lock(d, "npm error code ERESOLVE"), [])

    def test_the_registry_comes_from_the_apps_own_lock(self):
        self.assertEqual(setup.lock_registry(app_with_lock(LOCK)), "https://gitlab.com/api/v4/projects/1/packages/npm/")
        self.assertEqual(setup.lock_registry(app_with_lock({"packages": {}})), "")
