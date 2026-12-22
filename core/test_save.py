import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from route import MODELS, route


def worker(result):
    return next(role for role, (_, slug) in MODELS.items() if slug == result["target"]["model"])


class Save(unittest.TestCase):
    def cli(self, *args):
        with TemporaryDirectory() as home:
            return subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("route.py")), *args],
                capture_output=True, text=True, env=dict(os.environ, HOME=home, USERPROFILE=home))

    def test_neon_work_is_reviewed_outside_the_saved_family(self):
        for save, model in ((None, "gpt-6.2-sol"), ("gpt", "claude-sonnet-5-6"), ("claude", "gpt-6.2-sol")):
            with self.subTest(save=save):
                for r in (route("docs", mode="check", save=save),
                          route("docs", review_only=True, author="neon", save=save)):
                    self.assertEqual(r["review"]["target"]["model"], model)
        r = route("docs", mode="check", save="gpt", available_models=["neon", "sol"])
        self.assertEqual(r["review"]["target"]["model"], "gpt-6.2-sol")

    def test_builders_come_from_the_other_family(self):
        for lead, save, kind, expected in (
                ("astra", "gpt", "feature", "sonnet"), ("astra", "gpt", "build", "opus"),
                ("opus", "gpt", "feature", "sonnet"), ("opus", "gpt", "build", "opus"),
                ("astra", "claude", "feature", "sol"), ("astra", "claude", "build", "astra"),
                ("astra", "gpt", "docs", "neon"), ("astra", "claude", "docs", "neon")):
            with self.subTest(lead=lead, save=save, kind=kind):
                self.assertEqual(worker(route(kind, lead=lead, save=save)), expected)

    def test_saved_family_is_still_used_when_nothing_else_is_available(self):
        result = route("feature", save="gpt", available_models=["sol", "astra"])
        self.assertEqual(worker(result), "sol")

    def test_tiny_auto_keeps_the_lead(self):
        result = route("tiny", lead="sol", review=True, save="gpt")
        self.assertEqual(worker(result), "sol")

    def test_decisions_and_explicit_worker_are_unchanged(self):
        for kind, args in (("risk", {}), ("complex", {}), ("feature", {"worker": "sol"})):
            for lead in ("astra", "opus"):
                with self.subTest(kind=kind, lead=lead):
                    result = route(kind, lead=lead, save="gpt", **args)
                    del result["saving"]
                    self.assertEqual(result, route(kind, lead=lead, **args))

    def test_review_stays_cross_family(self):
        for save, saved in (("gpt", "codex"), ("claude", "claudeAgent")):
            for kind in ("feature", "build"):
                with self.subTest(save=save, kind=kind):
                    result = route(kind, mode="check", save=save)
                    review = result["review"]["target"]["providerInstanceId"]
                    self.assertNotEqual(result["target"]["providerInstanceId"], saved)
                    self.assertEqual(review, saved)

    def test_review_only_changes_only_by_saving(self):
        for save in ("gpt", "claude"):
            result = route("build", author="opus", review_only=True, save=save)
            del result["saving"]
            self.assertEqual(result, route("build", author="opus", review_only=True))

    def test_saving_contents(self):
        self.assertEqual(route("tiny", save="gpt")["saving"],
                         {"provider": "codex", "lead_uses_saved_provider": True})
        self.assertEqual(route("feature", lead="opus", save="gpt")["saving"],
                         {"provider": "codex", "lead_uses_saved_provider": False})
        self.assertEqual(route("feature", save="claude")["saving"],
                         {"provider": "claudeAgent", "lead_uses_saved_provider": False})
        self.assertNotIn("saving", route("feature"))
        self.assertNotIn("saving", route("tiny"))

    def test_invalid_value(self):
        with self.assertRaisesRegex(ValueError, "save must be gpt or claude"):
            route("feature", save="codex")

    def test_cli(self):
        process = self.cli("build", "--save", "claude")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout), route("build", save="claude"))
        self.assertEqual(self.cli("build", "--save", "codex").returncode, 2)
        self.assertEqual(self.cli("--show-config", "--save", "gpt").returncode, 0)


if __name__ == "__main__":
    unittest.main()
