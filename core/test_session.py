import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from session import session


class Session(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def run_cli(self, *args, thread="first", fails=False):
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("session.py")), *args],
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), T3CODE_THREAD_ID=thread),
            text=True, capture_output=True)
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_once_does_not_create_session(self):
        for name in ("team", "check"):
            self.assertEqual(self.run_cli("once", name)["effective"], name)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(self.run_cli("status")["effective"], "off")

    def test_switch_once_restore_and_disable(self):
        for default, override in (("team", "check"), ("check", "team")):
            self.run_cli("on", default)
            self.assertEqual(self.run_cli("status")["saved"], default)
            self.assertEqual(self.run_cli("once", override)["effective"], override)
            self.assertEqual(self.run_cli("status")["independent_review"], default == "check")
        self.assertEqual(self.run_cli("off")["saved"], "off")
        self.assertEqual(self.run_cli("off")["saved"], "off")

    def test_replace_failure_preserves_saved_mode_and_removes_temp(self):
        self.run_cli("on", "team")
        folder = self.home / ".local/state/t3-team"
        saved, = folder.iterdir()
        with patch.object(Path, "home", return_value=self.home), \
                patch.dict(os.environ, T3CODE_THREAD_ID="first"), \
                patch.object(Path, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                session("on", "check")
        self.assertEqual(list(folder.iterdir()), [saved])
        self.assertEqual(self.run_cli("status")["saved"], "team")

    def test_threads_are_isolated(self):
        self.run_cli("on", "check")
        other = "thread:delegated-task:path/../other"
        self.assertEqual(self.run_cli("status", thread=other)["saved"], "off")
        self.run_cli("on", "team", thread=other)
        self.run_cli("off")
        self.assertEqual(self.run_cli("status", thread=other)["saved"], "team")
        state, = list((self.home / ".local/state/t3-team").iterdir())
        if os.name != "nt":
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(state.read_text(), "team")

    def test_missing_identity_or_invalid_command(self):
        self.run_cli("on", "team", thread="", fails=True)
        self.run_cli("on", fails=True)
        self.run_cli("on", "invalid", fails=True)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_off_and_status_reject_mode_without_changing_state(self):
        self.run_cli("on", "team")
        self.run_cli("off", "team", fails=True)
        self.assertEqual(self.run_cli("status")["saved"], "team")
        self.run_cli("status", "check", fails=True)
        self.assertEqual(self.run_cli("status")["saved"], "team")

    def test_corrupt_state_cannot_enable_work(self):
        self.run_cli("on", "team")
        state, = list((self.home / ".local/state/t3-team").iterdir())
        state.write_text("unknown")
        self.run_cli("status", fails=True)
        self.assertEqual(self.run_cli("off")["saved"], "off")


if __name__ == "__main__":
    unittest.main(verbosity=2)
