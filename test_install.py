"""Offline integration checks. Use disposable homes and a local Git origin."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent


class Distribution(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "test home"
        self.codex = self.home / "alternate codex"
        self.claude = self.home / ".claude"
        self.data = self.home / ".local/share/t3-team"
        self.codex.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.claude),
                        PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull)
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "PYTHONPATH"):
            self.env.pop(key, None)

    def command(self, *args, cwd=ROOT, fails=False):
        result = subprocess.run(args, cwd=cwd, env=self.env, capture_output=True)
        self.assertEqual(result.returncode != 0, fails, result.stderr.decode(errors="replace"))
        return result.stdout

    def test_existing_rules_and_idempotence(self):
        rules = self.codex / "AGENTS.md"
        rules.write_bytes("사용자 규칙\r\n".encode())
        self.command(sys.executable, "install.py")
        first = rules.read_bytes()
        self.assertTrue(first.startswith("사용자 규칙\r\n".encode()))
        self.assertTrue((self.claude / "skills/t3-team-check/SKILL.md").is_file())
        self.command(sys.executable, "install.py")
        self.assertEqual(first, rules.read_bytes())
        self.command(sys.executable, "install.py", "doctor")
        self.command(sys.executable, "install.py", "uninstall")
        self.assertEqual(rules.read_bytes(), "사용자 규칙\r\n".encode())
        self.assertFalse((self.data / "session.py").exists())
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_unmanaged_skill_is_preserved(self):
        path = self.codex / "skills/t3-team/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"custom")
        self.command(sys.executable, "install.py", fails=True)
        self.assertEqual(path.read_bytes(), b"custom")
        self.assertFalse(self.data.exists())

    def test_tag_upgrade_and_rollback(self):
        origin = self.base / "origin"
        client = self.base / "checkout"
        origin.mkdir()
        for name in ("install.py", "update.py", "VERSION"):
            shutil.copyfile(ROOT / name, origin / name)
        for folder in ("skills", "core"):
            shutil.copytree(ROOT / folder, origin / folder)
        self.command("git", "init", "-b", "main", cwd=origin)
        for version in ("1.0.9", "1.0.10"):
            (origin / "VERSION").write_text(version)
            (origin / "core/workflow.md").write_text(version)
            self.command("git", "add", ".", cwd=origin)
            self.command("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                         "commit", "-m", version, cwd=origin)
            self.command("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                         "tag", "-a", "v"+version, "-m", version, cwd=origin)
        self.command("git", "clone", "--branch", "v1.0.9", str(origin), str(client))
        self.command(sys.executable, "install.py", "--provider", "codex", cwd=client)
        for tag, expected in (([], "1.0.10"), (["v1.0.9"], "1.0.9")):
            self.command(sys.executable, "update.py", *tag, cwd=client)
            self.assertEqual((self.data / "workflow.md").read_text(), expected)
            self.assertEqual(json.loads((self.data / "install.json").read_bytes())["version"], expected)
            self.assertFalse(self.claude.exists())
        (self.data / "route.py").write_bytes(b"manual edit")
        self.command(sys.executable, "update.py", cwd=client, fails=True)
        self.assertEqual((self.data / "route.py").read_bytes(), b"manual edit")
        self.assertEqual((client / "VERSION").read_text(), "1.0.9")


if __name__ == "__main__":
    unittest.main()
