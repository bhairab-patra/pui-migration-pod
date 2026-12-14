"""Pause and Stop. Real subprocesses, nothing mocked."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("POD_HOME", __import__("tempfile").mkdtemp(prefix="pod-test-home-"))  # never the real runs folder

from pod import shell  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(120)"]
QUICK = [sys.executable, "-c", "print('hi')"]


def in_thread(control, command, result):
    def work():
        shell.CURRENT.set(control)
        try:
            result["out"] = shell.run(command, Path(tempfile.gettempdir()))
        except BaseException as error:  # noqa: BLE001 - the test inspects Cancelled
            result["error"] = error
    thread = threading.Thread(target=work)
    thread.start()
    return thread


class Control(unittest.TestCase):
    def test_stop_ends_a_running_command_at_once(self):
        control, result = shell.Control(), {}
        thread = in_thread(control, SLEEP, result)
        time.sleep(1.5)
        started = time.time()
        control.stop()
        thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertLess(time.time() - started, 10)
        self.assertIsInstance(result.get("error"), shell.Cancelled)

    def test_pause_holds_the_next_command_until_continue(self):
        control, result = shell.Control(), {}
        control.pause()
        thread = in_thread(control, QUICK, result)
        time.sleep(1.5)
        self.assertTrue(thread.is_alive(), "a paused run starts nothing new")
        self.assertNotIn("out", result)
        control.unpause()
        thread.join(15)
        self.assertEqual(result["out"][0], 0)

    def test_skip_ends_the_running_command_with_skipped_not_cancelled(self):
        control, result = shell.Control(), {}
        thread = in_thread(control, SLEEP, result)
        time.sleep(1.5)
        control.skip()
        thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(result.get("error"), shell.Skipped)
        self.assertFalse(control.cancelled)

    def test_stop_while_paused_cancels(self):
        control, result = shell.Control(), {}
        control.pause()
        thread = in_thread(control, QUICK, result)
        time.sleep(1)
        control.stop()
        thread.join(15)
        self.assertIsInstance(result.get("error"), shell.Cancelled)


class Live(unittest.TestCase):
    def test_output_is_in_the_log_while_the_command_is_still_running(self):
        control, result = shell.Control(), {}
        control.live = Path(tempfile.mkdtemp()) / "live.log"
        # One line only: a newline inside an argument breaks command lines on Windows.
        slow = [sys.executable, "-u", "-c", "import time; print('first-output', flush=True); time.sleep(8); print('final-output')"]
        thread = in_thread(control, slow, result)

        def printed():  # what the command printed, not the command line itself
            text = control.live.read_text(encoding="utf-8") if control.live.exists() else ""
            return [line for line in text.splitlines() if "  $ " not in line]

        deadline = time.time() + 6
        while time.time() < deadline and not any("first-output" in line for line in printed()):
            time.sleep(0.2)
        self.assertTrue(thread.is_alive(), "the command is still working")
        self.assertTrue(any("first-output" in line for line in printed()), "the first line is already on the page")
        self.assertFalse(any("final-output" in line for line in printed()))
        thread.join(20)
        text = control.live.read_text(encoding="utf-8")
        self.assertIn("final-output", text)
        self.assertIn("exit code 0", text)
        self.assertIn("final-output", result["out"][1])


if __name__ == "__main__":
    unittest.main()
