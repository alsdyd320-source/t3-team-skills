import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from visual import session


class Visual(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def run_cli(self, *args, script="visual.py", thread="first", fails=False):
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name(script)), *args],
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), T3CODE_THREAD_ID=thread),
            text=True, capture_output=True)
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_starts_off_and_switches(self):
        self.assertEqual(self.run_cli("status"), {"visual": "off"})
        self.assertEqual(list(self.home.iterdir()), [])  # asking leaves nothing behind
        for action, expected in (("on", "on"), ("on", "on"), ("status", "on"),
                                 ("off", "off"), ("off", "off"), ("status", "off")):
            self.assertEqual(self.run_cli(action), {"visual": expected})

    def test_independent_of_team_mode(self):
        self.run_cli("on", "check", script="session.py")
        self.run_cli("on")
        self.assertEqual(self.run_cli("status", script="session.py")["saved"], "check")
        self.run_cli("off", script="session.py")
        self.assertEqual(self.run_cli("status")["visual"], "on")
        self.run_cli("on", "team", script="session.py")
        self.run_cli("off")
        self.assertEqual(self.run_cli("status", script="session.py")["saved"], "team")

    def test_threads_are_isolated(self):
        self.run_cli("on")
        other = "thread:delegated-task:path/../other"
        self.assertEqual(self.run_cli("status", thread=other)["visual"], "off")
        self.run_cli("on", thread=other)
        self.run_cli("off")
        self.assertEqual(self.run_cli("status", thread=other)["visual"], "on")

    def test_rejects_missing_thread_and_unknown_action(self):
        self.run_cli("on", thread="", fails=True)
        self.run_cli("once", fails=True)
        self.run_cli("on", "check", fails=True)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_replace_failure_removes_temp(self):
        with patch.object(Path, "home", return_value=self.home), \
                patch.dict(os.environ, T3CODE_THREAD_ID="first"), \
                patch.object(Path, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                session("on")
        self.assertEqual(list((self.home / ".local/state/t3-team-visual").iterdir()), [])
        self.assertEqual(self.run_cli("status")["visual"], "off")


if __name__ == "__main__":
    unittest.main()
