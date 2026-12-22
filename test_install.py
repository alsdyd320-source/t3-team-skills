"""Offline integration checks. Use disposable homes and a local Git origin."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("t3_install", ROOT / "install.py")
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)
RULES = install.source("core/session-rules.md")
BODY = RULES.strip()
BLOCK = install.START + b"\n" + RULES.rstrip() + b"\n" + install.END + b"\n"
GIT = ("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid")


class Distribution(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()  # the installer records real paths
        self.home = self.base / "test home"
        self.codex = self.home / "alternate codex"
        self.claude = self.home / ".claude"
        self.data = self.home / ".local/share/t3-team"
        self.codex.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.claude),
                        PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull)
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "PYTHONPATH"):
            self.env.pop(key, None)

    def command(self, *args, cwd=ROOT, fails=False):
        result = subprocess.run(args, cwd=cwd, env=self.env, capture_output=True)
        self.assertEqual(result.returncode != 0, fails, result.stderr.decode(errors="replace"))
        self.stderr = result.stderr.decode(errors="replace")
        return result.stdout

    def main(self, *args):
        """install.py in this process, without the slow core tests that every run repeats."""
        with mock.patch.multiple(install, HOME=self.home, DATA=self.data,
                                 MANIFEST=self.data / "install.json"), \
                mock.patch.dict(os.environ, self.env), \
                mock.patch.object(sys, "argv", ["install.py", *args]), \
                mock.patch.object(install.subprocess, "run"), \
                redirect_stdout(io.StringIO()) as out:
            install.main()
        return out.getvalue()

    def refused(self, message, *args):
        """The command fails with this message and changes no file."""
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, message):
            self.main(*args)
        self.assertEqual(self.snapshot(), before)

    def snapshot(self):
        return {path: path.read_bytes() for path in self.base.rglob("*") if path.is_file()}

    def package(self, folder):
        folder.mkdir(parents=True)
        for name in ("install.py", "update.py", "VERSION"):
            shutil.copyfile(ROOT / name, folder / name)
        for name in ("skills", "core"):
            shutil.copytree(ROOT / name, folder / name)

    def manifest(self):
        return json.loads((self.data / "install.json").read_bytes())

    def test_check_install_reports_all_differences(self):
        self.main("install")
        self.command(sys.executable, "-B", "check_install.py")
        rules = self.codex / "AGENTS.md"
        rules.write_bytes(rules.read_bytes() * 2)
        (self.data / "route.py").write_bytes(b"changed")
        (self.data / "session.py").unlink()
        self.command(sys.executable, "-B", "check_install.py", fails=True)
        for name in ("AGENTS.md", "route.py", "session.py"):
            self.assertIn(name, self.stderr)

    def test_existing_rules_and_idempotence(self):
        rules = self.codex / "AGENTS.md"
        rules.write_bytes("사용자 규칙\r\n".encode())
        self.command(sys.executable, "install.py")
        first = rules.read_bytes()
        self.assertTrue(first.startswith("사용자 규칙\r\n".encode()))
        self.assertTrue((self.claude / "skills/t3-team-check/SKILL.md").is_file())
        self.assertTrue((self.claude / "skills/t3-team-visual/SKILL.md").is_file())
        self.assertTrue((self.data / "visual.md").is_file())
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

    def test_update_refuses_foreign_or_missing_repository(self):
        parent = self.base / "parent"
        copy = parent / "tools/t3-team-skills"
        self.package(copy)
        self.command("git", "init", "-b", "main", cwd=parent)
        self.command(*GIT, "commit", "--allow-empty", "-m", "base", cwd=parent)
        self.command("git", "add", ".", cwd=parent)
        self.command(*GIT, "commit", "-m", "package", cwd=parent)
        self.command(*GIT, "tag", "-a", "v9.9.9", "-m", "tag", "HEAD~1", cwd=parent)
        self.command("git", "remote", "add", "origin", str(parent), cwd=parent)
        before = self.command("git", "rev-parse", "HEAD", cwd=parent)
        self.command(sys.executable, "update.py", cwd=copy, fails=True)
        self.assertIn("독립된 Git 체크아웃", self.stderr)
        self.assertEqual(self.command("git", "rev-parse", "HEAD", cwd=parent), before)
        self.assertEqual(self.command("git", "branch", "--show-current", cwd=parent), b"main\n")
        plain = self.base / "zip/t3-team-skills"
        self.package(plain)
        self.command(sys.executable, "update.py", cwd=plain, fails=True)
        self.assertIn("독립된 Git 체크아웃", self.stderr)
        self.assertNotIn("Traceback", self.stderr)
        self.env["GIT_DIR"] = str(parent / ".git")  # must not redirect the ZIP copy to the parent
        self.command(sys.executable, "update.py", cwd=plain, fails=True)
        self.assertIn("독립된 Git 체크아웃", self.stderr)
        del self.env["GIT_DIR"]
        self.assertEqual(self.command("git", "rev-parse", "HEAD", cwd=parent), before)
        self.assertEqual(self.command("git", "branch", "--show-current", cwd=parent), b"main\n")

    def test_changed_home_is_rejected_but_uninstall_uses_record(self):
        self.command(sys.executable, "install.py")
        other = self.base / "other codex"
        self.env["CODEX_HOME"] = str(other)
        for args in ((), ("doctor",)):
            self.command(sys.executable, "install.py", *args, fails=True)
            self.assertIn(str(other), self.stderr)
            self.assertIn(str(self.codex), self.stderr)
        self.assertFalse(other.exists())
        self.command(sys.executable, "install.py", "uninstall")
        self.assertFalse((self.codex / "skills/t3-team/SKILL.md").exists())
        self.assertFalse(other.exists())
        self.env["CODEX_HOME"] = str(self.codex)
        self.command(sys.executable, "install.py")
        del self.env["CODEX_HOME"]
        self.command(sys.executable, "install.py", "doctor")
        self.assertFalse((self.home / ".codex").exists())

    def test_stale_installed_file_is_removed_unless_modified(self):
        self.command(sys.executable, "install.py")
        stale = self.codex / "skills/old/SKILL.md"
        stale.parent.mkdir(parents=True)
        manifest = self.manifest()
        manifest["hashes"][str(stale)] = install.digest(b"old")
        (self.data / "install.json").write_text(json.dumps(manifest))
        stale.write_bytes(b"old")
        self.command(sys.executable, "install.py", "doctor", fails=True)
        self.command(sys.executable, "install.py")
        self.assertFalse(stale.exists())
        self.command(sys.executable, "install.py", "doctor")
        manifest = self.manifest()
        manifest["hashes"][str(stale)] = install.digest(b"old")
        (self.data / "install.json").write_text(json.dumps(manifest))
        stale.write_bytes(b"mine")
        self.command(sys.executable, "install.py", fails=True)
        self.command(sys.executable, "install.py", "uninstall", fails=True)
        self.assertEqual(stale.read_bytes(), b"mine")
        stale.write_bytes(b"old")
        self.command(sys.executable, "install.py", "uninstall")
        self.assertFalse(stale.exists())

    def test_recorded_path_outside_owned_folders_is_never_deleted(self):
        self.command(sys.executable, "install.py")
        clean = self.manifest()
        notes = self.home / "docs/SKILL.md"
        notes.parent.mkdir()
        notes.write_bytes(b"private")
        rules = self.codex / "AGENTS.md"
        targets = [notes, rules, self.data / "install.json"]
        if os.name != "nt":
            (self.codex / "skills/linked").symlink_to(notes.parent, target_is_directory=True)
            targets.append(self.codex / "skills/linked/SKILL.md")
        for target in targets:
            with self.subTest(target=target):
                manifest = json.loads(json.dumps(clean))
                manifest["hashes"][str(target)] = install.digest(target.read_bytes())
                (self.data / "install.json").write_text(json.dumps(manifest))
                kept = rules.read_bytes()
                for action in ("install", "doctor", "uninstall"):
                    self.command(sys.executable, "install.py", action, fails=True)
                    self.assertIn("관리 범위 밖", self.stderr)
                self.assertEqual(notes.read_bytes(), b"private")
                self.assertEqual(rules.read_bytes(), kept)
                self.assertTrue((self.codex / "skills/t3-team/SKILL.md").is_file())

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_symlinks_neither_escape_nor_alias_owned_folders(self):
        notes = self.home / "docs/SKILL.md"
        notes.parent.mkdir(parents=True)
        skill = self.codex / "skills/t3-team"

        def record(path):
            manifest = self.manifest()
            manifest["hashes"][str(path)] = install.digest(path.read_bytes())
            (self.data / "install.json").write_text(json.dumps(manifest))

        # An installed skill folder swapped for a link to private files, identical or recorded.
        self.command(sys.executable, "install.py")
        for private in ((skill / "SKILL.md").read_bytes(), b"private"):
            notes.write_bytes(private)
            shutil.rmtree(skill, ignore_errors=True)
            skill.unlink(missing_ok=True)
            skill.symlink_to(notes.parent, target_is_directory=True)
            record(skill / "SKILL.md")
            for action in ("install", "doctor", "uninstall"):
                self.command(sys.executable, "install.py", action, fails=True)
                self.assertIn("관리 범위 밖", self.stderr)
            self.assertEqual(notes.read_bytes(), private)
        skill.unlink()
        self.command(sys.executable, "install.py")

        # skills linked to the home itself must not expose the personal rules file.
        self.command(sys.executable, "install.py", "uninstall")
        shutil.rmtree(self.codex / "skills")
        (self.codex / "skills").symlink_to(self.codex, target_is_directory=True)
        rules = self.codex / "AGENTS.md"
        rules.write_bytes(b"mine\n")
        self.command(sys.executable, "install.py")
        record(rules)
        self.command(sys.executable, "install.py", "uninstall", fails=True)
        self.assertIn("관리 범위 밖", self.stderr)
        self.assertTrue(rules.read_bytes().startswith(b"mine\n"))

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_home_spelled_through_a_symlink_keeps_installed_files(self):
        alias = self.base / "alias"
        alias.symlink_to(self.home, target_is_directory=True)
        real = dict(self.env)
        self.env.update(HOME=str(alias), USERPROFILE=str(alias))
        self.command(sys.executable, "install.py")
        self.env = real
        for name in ("./session.py", "../t3-team/route.py"):  # other spellings of live files
            manifest = self.manifest()
            target = f"{self.data}/{name}"  # Path would normalize "./" away
            manifest["hashes"][target] = install.digest(Path(target).read_bytes())
            (self.data / "install.json").write_text(json.dumps(manifest))
        self.command(sys.executable, "install.py")
        self.command(sys.executable, "install.py", "doctor")
        for name in ("session.py", "route.py", "workflow.md"):
            self.assertTrue((self.data / name).is_file())
        self.command(sys.executable, "install.py", "uninstall")
        self.assertFalse(self.data.exists() and any(self.data.iterdir()))

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_doctor_accepts_both_spellings_of_a_symlinked_home(self):
        alias = self.base / "alias"
        alias.symlink_to(self.home, target_is_directory=True)
        real = dict(self.env)
        linked = dict(self.env, HOME=str(alias), USERPROFILE=str(alias))
        record = self.data / "install.json"
        path = self.data / "route.py"
        for installed, checked in ((linked, real), (real, linked)):
            with self.subTest(home=checked["HOME"]):
                self.env = installed
                self.command(sys.executable, "-B", "install.py", "install")
                saved = record.read_bytes()
                self.assertIn(str(Path(installed["HOME"]) / ".local/share/t3-team/route.py"),
                              json.loads(saved)["hashes"])
                self.env = checked
                self.command(sys.executable, "-B", "install.py", "doctor")
                self.assertEqual(record.read_bytes(), saved)
        path.write_bytes(b"modified")
        self.command(sys.executable, "-B", "install.py", "doctor", fails=True)
        self.assertIn("route.py", self.stderr)
        path.write_bytes((ROOT / "core/route.py").read_bytes())
        self.command(sys.executable, "-B", "install.py", "doctor")
        # Only the spelling is forgiven: any other difference in the record still shows.
        record.write_bytes(saved.replace(b'"version": "', b'"version": "0'))
        self.command(sys.executable, "-B", "install.py", "doctor", fails=True)
        self.assertIn("install.json", self.stderr)

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_conflicting_records_and_shared_folders_are_refused(self):
        # Two skills that resolve to one folder cannot both be installed.
        (self.codex / "skills/t3-team").mkdir(parents=True)
        (self.codex / "skills/t3-team-check").symlink_to(self.codex / "skills/t3-team",
                                                         target_is_directory=True)
        self.command(sys.executable, "install.py", fails=True)
        self.assertIn("같은 위치", self.stderr)
        self.assertFalse(self.data.exists())
        (self.codex / "skills/t3-team-check").unlink()
        # A second record of the same file with another hash must not unlock a user edit.
        self.command(sys.executable, "install.py")
        manifest = self.manifest()
        (self.data / "session.py").write_bytes(b"mine")
        manifest["hashes"][f"{self.data}/../t3-team/session.py"] = install.digest(b"mine")
        (self.data / "install.json").write_text(json.dumps(manifest))
        for action in ("install", "doctor", "uninstall"):
            self.command(sys.executable, "install.py", action, fails=True)
        self.assertEqual((self.data / "session.py").read_bytes(), b"mine")

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_moved_home_behind_a_link_and_dotdot_paths(self):
        self.command(sys.executable, "install.py")
        moved = self.base / "moved codex"
        self.codex.rename(moved)
        self.codex.symlink_to(moved, target_is_directory=True)
        self.command(sys.executable, "install.py")
        self.command(sys.executable, "install.py", "doctor")
        # "link/.." must be followed, not collapsed, when creating temporary files.
        (self.home / "child").mkdir()
        (self.base / "hop").symlink_to(self.home / "child", target_is_directory=True)
        self.env.update(HOME=f"{self.base}/hop/..", USERPROFILE=f"{self.base}/hop/..")
        (self.data / "workflow.md").unlink()
        self.command(sys.executable, "install.py")
        self.command(sys.executable, "install.py", "doctor")
        self.assertTrue((self.data / "workflow.md").is_file())
        self.assertFalse((self.base / ".local").exists())

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_broken_link_with_dotdot_never_reaches_user_files(self):
        skills = self.codex / "skills"
        (skills / "actual").mkdir(parents=True)
        (skills / "actual/SKILL.md").write_bytes(b"user")
        (skills / "t3-team").symlink_to("absent/../actual", target_is_directory=True)
        self.command(sys.executable, "install.py", fails=True)
        self.assertIn("끊어진 링크", self.stderr)
        self.assertEqual((skills / "actual/SKILL.md").read_bytes(), b"user")
        self.assertFalse(self.data.exists())
        (skills / "t3-team").unlink()
        self.command(sys.executable, "install.py")
        (self.data / "session.py").write_bytes(b"mine")
        broken = f"{self.base}/absent/../{self.home.name}"
        self.env.update(HOME=broken, USERPROFILE=broken)
        for action in ("install", "doctor", "uninstall"):
            self.command(sys.executable, "install.py", action, fails=True)
            self.assertIn("끊어진 링크", self.stderr)
        self.assertEqual((self.data / "session.py").read_bytes(), b"mine")
        self.assertFalse((self.base / "absent").exists())

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_unreachable_provider_home_or_shared_spelling_is_refused(self):
        actual = self.base / "actual"
        actual.mkdir()
        (actual / "AGENTS.md").write_bytes(b"mine\n")
        (self.base / "link").symlink_to("absent/../actual", target_is_directory=True)
        self.env["CODEX_HOME"] = str(self.base / "link")
        self.command(sys.executable, "install.py", fails=True)
        self.assertIn("끊어진 링크", self.stderr)
        self.assertEqual((actual / "AGENTS.md").read_bytes(), b"mine\n")
        self.assertFalse(self.data.exists())
        # Claude listed last and unable to reach the skills it shares with Codex.
        self.env["CODEX_HOME"] = str(self.codex)
        self.command(sys.executable, "install.py")
        manifest = self.manifest()
        manifest["homes"] = {key: manifest["homes"][key] for key in ("claude", "codex")}
        (self.data / "install.json").write_text(json.dumps(manifest))
        shutil.rmtree(self.claude / "skills")
        (self.claude / "skills").symlink_to(f"missing/../../{self.codex.name}/skills",
                                            target_is_directory=True)
        for skill in install.SKILLS:
            (self.codex / "skills" / skill / "SKILL.md").unlink()
        self.command(sys.executable, "install.py", fails=True)
        self.assertFalse((self.codex / "skills/t3-team/SKILL.md").exists())

    def test_failed_write_leaves_no_temporary_file(self):
        target = self.home / "file"
        target.write_bytes(b"kept")
        with self.assertRaises(TypeError):
            install.write(target, "not bytes")
        self.assertEqual([p.name for p in self.home.iterdir() if p.is_file()], ["file"])
        self.assertEqual(target.read_bytes(), b"kept")
        # Removal keeps text typed on the marker line apart from what follows the region.
        self.assertEqual(install.instructions(b"head" + BLOCK + b"tail\n", RULES, True),
                         b"head\ntail\n")

    def test_manual_rules_are_folded_into_marked_block(self):
        pre, post = b"pre\n", b"tail\n"
        manual = pre + BODY + b"\n" + post
        folded = pre + BLOCK + post
        crlf = pre.replace(b"\n", b"\r\n") + BODY.replace(b"\n", b"\r\n") + b"\r\n" + post
        stale_block = install.START + b"\n" + b"old rules\n" + install.END + b"\n"
        for old, new in ((b"", BLOCK), (b"mine", b"mine\n" + BLOCK),
                         (manual, folded), (BODY, BLOCK),
                         (crlf, pre.replace(b"\n", b"\r\n") + BLOCK + post),
                         (pre + BODY + b"\n" + stale_block + post, pre + BLOCK + post),
                         (stale_block + pre + BODY + b"\n", BLOCK + pre)):
            result = install.instructions(old, RULES, False)
            self.assertEqual(result, new)
            self.assertEqual(install.instructions(result, RULES, False), result)
            self.assertEqual(result.count(BODY), 1)
        self.assertEqual(install.instructions(manual, RULES, True), manual)
        self.assertEqual(install.instructions(folded, RULES, True), pre + post)
        title = BODY.split(b"\n")[0]
        for old in (title + b"\nchanged\n", manual + manual, manual + title + b"\n",
                    stale_block + title + b"\n", BODY + b" except here.\n",
                    b"example: " + BODY + b"\nend\n", BLOCK + b"> " + BODY + b"\n",
                    b"# My rules\n" + BODY.split(b"\n", 1)[1] + b"\n"):
            with self.assertRaises(ValueError):
                install.instructions(old, RULES, False)

    def test_doctor_reports_manual_rules(self):
        self.command(sys.executable, "install.py")
        (self.codex / "AGENTS.md").write_bytes(b"pre\n" + BODY + b"\n")
        self.command(sys.executable, "install.py", "doctor", fails=True)
        self.command(sys.executable, "install.py")
        self.assertEqual((self.codex / "AGENTS.md").read_bytes(), b"pre\n" + BLOCK)
        self.command(sys.executable, "install.py", "doctor")
        (self.codex / "AGENTS.md").write_bytes(BLOCK + BODY + BODY)
        self.command(sys.executable, "install.py", "doctor", fails=True)

    def test_uninstall_restores_the_original_rules_file(self):
        rules = self.codex / "AGENTS.md"
        for old in (None, b"", b"mine", b"mine\n", b"mine\n\n", b"a\r\nb", b"a\r\nb\r\n", b"a\r"):
            with self.subTest(old=old):
                rules.unlink(missing_ok=True)
                if old is not None:
                    rules.write_bytes(old)
                self.main("install")
                first = rules.read_bytes(), (self.data / "install.json").read_bytes()
                for action in ("install", "doctor", "install", "doctor"):
                    self.main(action)
                self.assertEqual(first, (rules.read_bytes(),
                                         (self.data / "install.json").read_bytes()))
                self.main("uninstall")
                self.assertEqual(rules.read_bytes() if rules.exists() else None, old)
                self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_uninstall_keeps_later_edits_to_the_rules_file(self):
        rules = self.codex / "AGENTS.md"
        for edited, left in ((b"mine\n" + BLOCK + b"tail\n", b"mine\ntail\n"),
                             (b"mine\r\n" + BLOCK.replace(b"\n", b"\r\n"), b"mine"),
                             (b"rewritten\n", b"rewritten\n"),  # block already gone
                             (BLOCK, b""), (None, None)):
            with self.subTest(edited=edited):
                rules.write_bytes(b"mine")
                self.main("install")
                rules.unlink()
                if edited is not None:
                    rules.write_bytes(edited)
                self.main("uninstall")
                self.assertEqual(rules.read_bytes() if rules.exists() else None, left)
        # A block deleted by the user is inserted anew, so the record is taken anew.
        rules.write_bytes(b"mine")
        self.main("install")
        rules.write_bytes(b"")
        self.main("install")
        self.assertEqual(self.manifest()["rules"][str(rules)], {"created": False, "padded": False})
        rules.write_bytes(BODY)  # a manual copy is swapped in place
        self.main("install")
        self.assertEqual(self.manifest()["rules"][str(rules)], {"created": False, "padded": False})

    def test_rules_file_without_a_record_keeps_previous_behavior(self):
        rules = self.codex / "AGENTS.md"
        for old, left in ((b"mine", b"mine\n"), (b"", b"")):  # the user's empty file stays
            with self.subTest(old=old):
                rules.write_bytes(old)
                self.main("install")
                manifest = self.manifest()
                del manifest["rules"]
                manifest["version"] = "1.0.1"
                (self.data / "install.json").write_text(json.dumps(manifest))
                self.main("install")
                self.assertEqual(self.manifest()["rules"], {})
                self.main("doctor")
                self.main("uninstall")
                self.assertEqual(rules.read_bytes() if rules.exists() else None, left)

    def test_first_install_to_several_homes(self):
        other = self.base / "codex b"
        out = self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        self.assertEqual(out, f"install {install.VERSION} OK codex x2, claude\n")
        self.assertEqual(self.manifest()["homes"],
                         {"codex": [str(self.codex), str(other)], "claude": str(self.claude)})
        for home in (self.codex, other):
            self.assertEqual((home / "AGENTS.md").read_bytes(), BLOCK)
            for skill in install.SKILLS:
                self.assertTrue((home / "skills" / skill / "SKILL.md").is_file())
                self.assertTrue((home / "skills" / skill / "agents/openai.yaml").is_file())
        self.assertEqual((self.claude / "CLAUDE.md").read_bytes(), BLOCK)
        first = self.snapshot()
        self.main("install")
        self.main("install", "--codex-home", str(other), "--codex-home", str(self.codex))
        self.main("doctor")
        self.assertEqual(self.snapshot(), first)
        (other / "skills/t3-team/SKILL.md").unlink()
        self.refused("다릅니다", "doctor")
        self.main("install")
        self.assertEqual(self.snapshot(), first)
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {})

    def test_home_is_added_once_and_removed_alone(self):
        other = self.base / "codex b"
        self.main("install")
        self.assertEqual(self.manifest()["homes"],  # the form that v1.0.x reads
                         {"codex": str(self.codex), "claude": str(self.claude)})
        alone = self.snapshot()
        for old in (None, b"mine", b"mine\r\n"):
            with self.subTest(old=old):
                if old is not None:
                    other.mkdir(exist_ok=True)
                    (other / "AGENTS.md").write_bytes(old)
                self.main("install", "--codex-home", str(other))
                self.assertEqual(self.manifest()["homes"]["codex"], [str(self.codex), str(other)])
                self.assertTrue((other / "skills/t3-team/SKILL.md").is_file())
                self.main("doctor")
                if os.name != "nt":
                    alias = self.base / "alias"
                    alias.symlink_to(other, target_is_directory=True)
                    added = self.snapshot()
                    self.main("install", "--codex-home", str(alias))
                    self.assertEqual(self.snapshot(), added)
                    alias.unlink()
                skill = other / "skills/t3-team/SKILL.md"
                kept = skill.read_bytes()
                skill.write_bytes(b"custom")
                self.refused("보존", "uninstall", "--codex-home", str(other))
                skill.write_bytes(kept)
                out = self.main("uninstall", "--codex-home", str(other))
                self.assertEqual(out, f"uninstall {install.VERSION} OK codex\n")
                self.assertEqual(self.snapshot(),
                                 alone if old is None else {**alone, other / "AGENTS.md": old})
                self.main("doctor")
        self.refused("기록에 없는", "uninstall", "--codex-home", str(other))
        self.main("uninstall", "--codex-home", str(self.codex))
        self.assertEqual(self.manifest()["homes"], {"claude": str(self.claude)})
        self.main("doctor")
        self.main("install", "--codex-home", str(self.codex))  # a provider without a record
        self.main("doctor")
        self.main("uninstall", "--codex-home", str(self.codex), "--claude-home", str(self.claude))
        self.assertEqual(self.snapshot(), {other / "AGENTS.md": b"mine\r\n"})

    def test_partial_uninstall_installs_the_remaining_homes_again(self):
        other = self.codex / "accounts/b"  # inside the home that is removed
        self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        manifest = self.manifest()
        stale = self.codex / "skills/old/SKILL.md"
        stale.parent.mkdir()
        stale.write_bytes(b"old")
        manifest["version"] = "1.0.1"  # what an older version left behind
        for path in (stale, self.data / "workflow.md"):
            path.write_bytes(b"old")
            manifest["hashes"][str(path)] = install.digest(b"old")
        (self.data / "install.json").write_text(json.dumps(manifest))
        skill = other / "skills/t3-team/SKILL.md"
        kept = skill.read_bytes()
        skill.write_bytes(b"edited")
        self.refused("보존", "uninstall", "--codex-home", str(self.codex))
        skill.write_bytes(kept)
        self.main("uninstall", "--codex-home", str(self.codex))
        self.env["CODEX_HOME"] = str(other)  # the variable may not name a home that is gone
        self.main("doctor")
        self.assertEqual([path for path in self.snapshot()
                          if path.is_relative_to(self.codex) and not path.is_relative_to(other)], [])
        rest = self.manifest()
        self.assertEqual((rest["version"], rest["homes"]["codex"]), (install.VERSION, str(other)))
        self.assertEqual(set(rest["rules"]), {str(other / "AGENTS.md"), str(self.claude / "CLAUDE.md")})
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {})

    def test_record_cannot_claim_the_rules_file_of_a_removed_home(self):
        other = self.codex / "skills/sub"  # a home inside the skills folder of another
        other.mkdir(parents=True)
        (other / "AGENTS.md").write_bytes(b"mine\n")
        self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        record, saved = self.data / "install.json", self.manifest()
        # Another spelling of the rules file, with the hash it has once the region is gone.
        forged = json.loads(json.dumps(saved))
        forged["hashes"][str(other / "skills/../AGENTS.md")] = install.digest(b"mine\n")
        record.write_text(json.dumps(forged))
        for home in (other, self.codex):
            self.refused("관리 범위 밖", "uninstall", "--codex-home", str(home))
        record.write_text(json.dumps(saved))
        self.main("uninstall", "--codex-home", str(other))
        self.main("doctor")
        self.assertEqual(self.manifest()["homes"]["codex"], str(self.codex))
        self.assertEqual((other / "AGENTS.md").read_bytes(), b"mine\n")
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {other / "AGENTS.md": b"mine\n"})

    def test_record_cannot_claim_personal_files_in_a_linked_skills_folder(self):
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        record = self.data / "install.json"
        # Both providers in one home whose skills folder is the home itself.
        self.env["CLAUDE_CONFIG_DIR"] = str(self.codex)
        (self.codex / "skills").symlink_to(self.codex, target_is_directory=True)
        rules = self.codex / "AGENTS.md"
        rules.write_bytes(b"mine\n")
        self.main("install")
        self.main("uninstall", "--codex-home", str(self.codex))
        forged = self.manifest()
        forged["hashes"][str(rules)] = install.digest(b"mine\n")
        record.write_text(json.dumps(forged))
        self.refused("관리 범위 밖", "uninstall")
        del forged["hashes"][str(rules)]
        record.write_text(json.dumps(forged))
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {rules: b"mine\n"})
        # A home that was never installed, whose skills folder is the user's home.
        self.env["CLAUDE_CONFIG_DIR"] = str(self.claude)
        (self.codex / "skills").unlink()
        fake, mine = self.base / "fake", self.home / ".config/t3-team/config.json"
        fake.mkdir()
        (fake / "skills").symlink_to(self.home, target_is_directory=True)
        mine.parent.mkdir(parents=True)
        mine.write_bytes(b"{}")
        self.main("install")
        forged = self.manifest()
        forged["homes"]["codex"] = [str(self.codex), str(fake)]
        forged["hashes"][str(mine)] = install.digest(b"{}")
        record.write_text(json.dumps(forged))
        self.refused("관리 범위 밖", "uninstall", "--codex-home", str(self.codex))
        self.refused("관리 범위 밖", "uninstall")

    def test_empty_rules_file_without_a_record_of_its_creation_is_kept(self):
        self.main("install")
        manifest = self.manifest()
        del manifest["rules"]  # as v1.0.1 and older recorded it
        (self.data / "install.json").write_text(json.dumps(manifest))
        (self.codex / "AGENTS.md").write_bytes(b"")  # no region left either
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {self.codex / "AGENTS.md": b"", self.claude / "CLAUDE.md": b""})

    def test_record_without_homes_is_refused(self):
        self.main("install")
        manifest = self.manifest()
        del manifest["homes"]
        (self.data / "install.json").write_text(json.dumps(manifest))
        for args in (("uninstall", "--codex-home", str(self.codex)), ("uninstall",),
                     ("install",), ("doctor",)):
            self.refused("홈 목록이 없어", *args)

    def test_recorded_homes_that_came_to_share_a_folder(self):
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        one, two, moved = self.base / "one", self.base / "two", self.base / "moved"

        def linked():  # one becomes a link to two
            one.rename(moved)
            one.symlink_to(two, target_is_directory=True)
            return two

        def swapped():  # two takes the place of one and becomes a link to it
            one.rename(moved)
            two.rename(one)
            two.symlink_to(one, target_is_directory=True)
            return one

        def chained():  # both become links to where two went
            one.rename(moved)
            two.rename(self.base / "kept")
            two.symlink_to(self.base / "kept", target_is_directory=True)
            one.symlink_to(two, target_is_directory=True)
            return self.base / "kept"

        self.env["CODEX_HOME"] = str(one)
        for change in (linked, swapped, chained):
            for first, second in ((None, b""), (b"no newline", b"personal\n")):
                for order in ((one, two), (two, one)):
                    with self.subTest(change=change.__name__, second=second, order=order):
                        one.mkdir()
                        two.mkdir()
                        if first is not None:
                            (one / "AGENTS.md").write_bytes(first)
                        (two / "AGENTS.md").write_bytes(second)
                        self.main("install", *(arg for home in order for arg in ("--codex-home", str(home))))
                        rules = change() / "AGENTS.md"  # what the user had in two
                        self.main("uninstall", "--codex-home", str(two if change is swapped else one))
                        self.main("uninstall")
                        left = rules.read_bytes()
                        self.assertTrue(left.startswith(second), left)
                        self.assertEqual(left.strip(b"\n"), second.strip(b"\n"))
                        for path in (one, two):
                            path.unlink() if path.is_symlink() else shutil.rmtree(path)
                        for path in (moved, self.base / "kept"):
                            shutil.rmtree(path, ignore_errors=True)

    def test_merged_homes_are_recorded_by_their_real_folder(self):
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        one, two = self.base / "one", self.base / "two"
        two.mkdir()
        (two / "AGENTS.md").write_bytes(b"personal\n")
        self.env["CODEX_HOME"] = str(two)
        self.main("install", "--codex-home", str(one), "--codex-home", str(two))
        one.rename(self.base / "moved")
        one.symlink_to(two, target_is_directory=True)
        self.main("install")
        self.main("doctor")
        self.assertEqual(self.manifest()["homes"]["codex"], str(two))
        one.unlink()  # the link that was recorded first
        self.main("doctor")
        self.main("uninstall", "--codex-home", str(two))
        self.main("uninstall")
        self.assertEqual({path: data for path, data in self.snapshot().items()
                          if not path.is_relative_to(self.base / "moved")},
                         {two / "AGENTS.md": b"personal\n"})

    def test_home_that_became_a_link_keeps_its_place_in_the_record(self):
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        self.main("install")
        self.codex.rename(self.base / "moved")
        self.codex.symlink_to(self.base / "moved", target_is_directory=True)
        self.main("install", "--codex-home", str(self.base / "codex b"))
        self.main("doctor")

    def test_only_a_true_in_the_record_removes_an_emptied_rules_file(self):
        rules = self.codex / "AGENTS.md"
        rules.write_bytes(b"")
        self.main("install")
        manifest = self.manifest()
        manifest["rules"][str(rules)] = {"created": "false", "padded": "false"}
        if os.name != "nt":  # a record that nothing uses, with a path that cannot be resolved
            (self.base / "loop").symlink_to("loop")
            manifest["rules"][str(self.base / "loop/AGENTS.md")] = {"created": False, "padded": False}
        (self.data / "install.json").write_text(json.dumps(manifest))
        self.main("uninstall")
        self.assertEqual(self.snapshot(), {rules: b""})

    def test_home_behind_a_broken_link_is_refused(self):
        self.refused("없는 폴더", "install", "--codex-home", str(self.base / "missing/../target"))
        (self.base / "file").write_bytes(b"")
        self.env["CODEX_HOME"] = str(self.base / "file/../target")
        self.refused("없는 폴더", "install")
        self.refused("없는 폴더", "install", "--codex-home", self.env["CODEX_HOME"])
        (self.base / "file").unlink()
        self.env["CODEX_HOME"] = str(self.codex)
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        link = self.base / "link"
        link.symlink_to("missing/../target", target_is_directory=True)
        for home in (link, link / "sub"):
            self.refused("끊어진 링크", "install", "--codex-home", str(home))
        self.main("install")
        self.env["CODEX_HOME"] = str(link)  # resolves to nothing that the link reaches
        for action in ("install", "doctor"):
            self.refused("끊어진 링크", action)

    def test_remaining_home_cannot_keep_skills_in_a_removed_home(self):
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        other = self.base / "codex b"
        (other / "skills").mkdir(parents=True)
        (other / "skills/t3-team").symlink_to(self.codex / "skills/t3-team", target_is_directory=True)
        self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        self.main("doctor")
        self.refused("관리 범위 밖", "uninstall", "--codex-home", str(self.codex))
        self.main("uninstall", "--codex-home", str(other))
        self.main("doctor")
        self.assertTrue((self.codex / "skills/t3-team/SKILL.md").is_file())

    def test_partial_uninstall_keeps_files_shared_with_another_home(self):
        # Codex and Claude in one folder: only the Codex metadata and rules go.
        self.env["CLAUDE_CONFIG_DIR"] = str(self.codex)
        for gone, rules in (("codex", "AGENTS.md"), ("claude", "CLAUDE.md")):
            with self.subTest(gone=gone):
                self.main("install")
                self.main("uninstall", f"--{gone}-home", str(self.codex))
                self.main("doctor")
                self.assertFalse((self.codex / rules).exists())
                self.assertTrue((self.codex / "skills/t3-team/SKILL.md").is_file())
                self.assertEqual((self.codex / "skills/t3-team/agents/openai.yaml").exists(),
                                 gone == "claude")
                self.main("uninstall")
                self.assertEqual(self.snapshot(), {})
        if os.name == "nt":  # symlinks need extra rights on Windows
            return
        # Two accounts sharing one skills folder, whichever of them really holds it.
        self.env["CLAUDE_CONFIG_DIR"] = str(self.claude)
        other = self.base / "codex b"
        other.mkdir()
        (other / "skills").symlink_to(self.codex / "skills", target_is_directory=True)
        for gone, left in ((other, self.codex), (self.codex, other)):
            with self.subTest(gone=gone):
                self.env["CODEX_HOME"] = str(left)
                self.main("install", "--codex-home", str(gone), "--codex-home", str(left))
                self.main("doctor")
                self.main("uninstall", "--codex-home", str(gone))
                self.main("doctor")
                self.assertTrue((left / "skills/t3-team/agents/openai.yaml").is_file())
                self.assertFalse((gone / "AGENTS.md").exists())
                self.main("uninstall")
                self.assertEqual(self.snapshot(), {})

    def test_failed_partial_uninstall_is_rolled_back(self):
        other = self.base / "codex b"
        self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        before, write = self.snapshot(), install.write

        def failing(path, *args):
            if path.name == "install.json":
                raise OSError("apply failed")
            write(path, *args)

        with mock.patch.object(install, "write", failing), \
                self.assertRaisesRegex(OSError, "apply failed"):
            self.main("uninstall", "--codex-home", str(other))
        self.assertEqual(self.snapshot(), before)

    def test_environment_must_name_a_recorded_home(self):
        other = self.base / "codex b"
        self.main("install")
        self.env["CODEX_HOME"] = str(other)
        for action in ("install", "doctor"):
            self.refused(f'--codex-home "{re.escape(str(other))}"', action)
        self.refused("설치 경로가 바뀌었습니다", "install", "--codex-home", str(self.base / "c"))
        self.main("uninstall")
        self.refused("설치 경로가 바뀌었습니다", "install", "--codex-home", str(self.codex))  # first install
        self.main("install", "--codex-home", str(self.codex), "--codex-home", str(other))
        for home in (other, self.codex):
            self.env["CODEX_HOME"] = str(home)
            self.main("install")
            self.main("doctor")

    def test_conflicting_home_options_are_refused(self):
        home = str(self.claude)
        self.refused("함께 쓸 수 없습니다", "install", "--provider", "codex", "--claude-home", home)
        self.refused("비어 있습니다", "install", "--codex-home", "")
        self.main("install", "--provider", "codex")
        self.refused("경로를 받지 않습니다", "doctor", "--codex-home", str(self.codex))
        self.refused("기존 설치를 제거", "install", "--provider", "both", "--claude-home", home)
        self.main("install", "--claude-home", home)
        self.main("doctor", "--provider", "both")

    def test_failed_install_restores_contents_and_modes(self):
        self.command(sys.executable, "install.py")
        rules = self.codex / "AGENTS.md"
        rules.write_bytes(b"mine")
        (self.data / "route.py").unlink()
        manifest = self.manifest()
        stale, stuck = (self.codex / "skills" / name / "SKILL.md" for name in ("old", "stuck"))
        for path in (self.data / "workflow.md", stale, stuck):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"old")
            path.chmod(0o644)
            manifest["hashes"][str(path)] = install.digest(b"old")
        record = self.data / "install.json"
        record.write_text(json.dumps(manifest))
        saved = record.read_bytes()
        write, seen = install.write, []

        def failing(path, content, *args):
            if path == record.resolve():
                raise OSError("apply failed")
            if path == stuck.resolve() and content is not None:
                raise OSError("restore failed")
            seen.append((path, content))
            write(path, content, *args)

        err = io.StringIO()
        with mock.patch.multiple(install, DATA=self.data, MANIFEST=record, write=failing), \
                redirect_stderr(err), self.assertRaisesRegex(OSError, "apply failed"):
            install.configure("install", manifest["homes"], manifest["hashes"], manifest["rules"])
        self.assertIn((stale.resolve(), None), seen)  # it was deleted, then brought back
        self.assertEqual(err.getvalue(), f"복구하지 못한 파일: {stuck.resolve()}\n")
        self.assertFalse(stuck.exists())
        self.assertEqual(rules.read_bytes(), b"mine")
        self.assertFalse((self.data / "route.py").exists())
        self.assertEqual(record.read_bytes(), saved)
        for path in (self.data / "workflow.md", stale):
            self.assertEqual(path.read_bytes(), b"old")
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
