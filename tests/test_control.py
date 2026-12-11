"""Pause and Stop. Real subprocesses, nothing mocked."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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

    def test_output_reaches_the_live_log_while_the_command_runs(self):
        control, result = shell.Control(), {}
        control.live = Path(tempfile.mkdtemp()) / "logs" / "live.log"
        slow = [sys.executable, "-u", "-c", "import time\nprint('first line', flush=True)\ntime.sleep(8)\nprint('last line')"]
        thread = in_thread(control, slow, result)
        deadline = time.time() + 6
        while time.time() < deadline and not (control.live.exists() and "first line" in control.live.read_text(encoding="utf-8")):
            time.sleep(0.3)
        self.assertTrue(thread.is_alive(), "the command is still running")
        self.assertIn("first line", control.live.read_text(encoding="utf-8"))
        self.assertNotIn("last line", control.live.read_text(encoding="utf-8"))
        thread.join(20)
        self.assertIn("last line", control.live.read_text(encoding="utf-8"))
        self.assertIn("$ ", control.live.read_text(encoding="utf-8"))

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
        slow = [sys.executable, "-u", "-c", "import time\nprint('first line', flush=True)\ntime.sleep(8)\nprint('last line')"]
        thread = in_thread(control, slow, result)
        deadline = time.time() + 6
        while time.time() < deadline and not (control.live.exists() and "first line" in control.live.read_text(encoding="utf-8")):
            time.sleep(0.2)
        self.assertTrue(thread.is_alive(), "the command is still working")
        text = control.live.read_text(encoding="utf-8")
        self.assertIn("first line", text)
        self.assertIn("$ ", text)
        self.assertNotIn("last line", text)
        thread.join(20)
        self.assertIn("last line", control.live.read_text(encoding="utf-8"))
        self.assertIn("exit code 0", control.live.read_text(encoding="utf-8"))
        self.assertIn("last line", result["out"][1])


if __name__ == "__main__":
    unittest.main()
