import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import critic
from route import validate_config

MODELS_TEXT = "Fetching available models...\ngemini-4-neon-high\tGemini Neon (High)\ngemini-helium-high\tGemini Helium (High)\n"
RESET = "2026-12-26T10:54:02Z"


def usage(*buckets, description="Models within this group: Gemini Neon, Gemini Carbon"):
    """The shape of `agy usage --json`, with a second group that has nothing to do with Neon."""
    return json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "description": description, "buckets": [
            {"window": window, "remaining_fraction": left, "reset_time": RESET} for window, left in buckets]},
        {"name": "Claude and GPT models", "description": "Models within this group: Claude Opus 5.5",
         "buckets": [{"window": "5h", "remaining_fraction": 0, "reset_time": RESET}]}]}}})


FULL = usage(("weekly", 0.4), ("5h", 0.9))


class Critic(unittest.TestCase):
    def choose(self, author="opus", models=MODELS_TEXT, quota=FULL, **options):
        answers = {("models",): models, ("usage", "--json"): quota}
        with patch.object(critic, "ask", side_effect=lambda *command: answers[command]) as ask:
            result = critic.choose(author, **options)
        self.asked = ask.call_count
        return result

    def test_neon_while_listed_and_in_quota(self):
        for author in ("opus", "astra", "sol", "sonnet", "fable"):
            r = self.choose(author)
            self.assertEqual((r["use"], r["reason"]), ("neon", "confirmed"))
            self.assertEqual(r["target"], {"providerInstanceId": "antigravity",
                                           "model": "gemini-4-neon", "options": {}})
            self.assertEqual(r["remaining_percent"], {"weekly": 40.0, "5h": 90.0})

    def test_substitute_is_never_from_the_authors_family(self):
        for author, provider, model in (
                ("opus", "codex", "gpt-6.3-astra"), ("sonnet", "codex", "gpt-6.3-astra"),
                ("fable", "codex", "gpt-6.3-astra"), ("astra", "claudeAgent", "claude-opus-5-6"),
                ("sol", "claudeAgent", "claude-opus-5-6")):
            with self.subTest(author=author):
                r = self.choose(author, models="gemini-helium-high\tGemini Helium (High)\n")
                self.assertEqual((r["use"], r["reason"]), ("substitute", "not_offered"))
                self.assertEqual((r["target"]["providerInstanceId"], r["target"]["model"]), (provider, model))

    def test_quota_limits(self):
        for weekly, five, use in ((0.05, 0.20, "neon"), (0.049, 0.9, "substitute"), (0.9, 0.199, "substitute"),
                                  (0, 0, "substitute"), (1, 1, "neon")):
            with self.subTest(weekly=weekly, five=five):
                self.assertEqual(self.choose(quota=usage(("weekly", weekly), ("5h", five)))["use"], use)
        r = self.choose(quota=usage(("weekly", 0.5), ("5h", 0.1)))
        self.assertEqual((r["reason"], r["refills_at"]), ("quota_low", {"5h": RESET}))

    def test_quota_limits_from_config(self):
        quota = usage(("weekly", 0.5), ("5h", 0.1))
        self.assertEqual(self.choose(quota=quota, config={"neon_min_remaining": {"5h": 10}})["use"], "neon")
        self.assertEqual(self.choose(config={"neon_min_remaining": {"weekly": 50}})["use"], "substitute")
        self.assertEqual(validate_config({"neon_min_remaining": {"5h": 0}})["neon_min_remaining"],
                         {"5h": 0, "weekly": 5})
        for value in ([], {"daily": 5}, {"5h": 101}, {"5h": -1}, {"5h": 2.5}, {"5h": True}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "neon_min_remaining"):
                validate_config({"neon_min_remaining": value})

    def test_unknown_window_and_repeated_window_are_read_strictly(self):
        self.assertEqual(self.choose(quota=usage(("daily", 0.19)))["reason"], "quota_low")
        self.assertEqual(self.choose(quota=usage(("5h", 0.9), ("5h", 0.1)))["reason"], "quota_low")

    def test_any_doubt_picks_the_substitute(self):
        broken = json.dumps({"command": {"data": {"groups": [{"description": "Gemini Neon", "buckets": [{}]}]}}})
        for quota in (None, "", "Please sign in", "null", "[]", "{}", broken, usage(),
                      usage(("5h", None)), usage(("5h", "1")), usage(("5h", 1.5)), usage(("5h", float("nan"))),
                      usage(("5h", True)), usage(("5h", 1), description="Gemini Helium")):
            with self.subTest(quota=quota):
                r = self.choose(quota=quota)
                self.assertEqual((r["use"], r["reason"]), ("substitute", "unconfirmed"))
        self.assertEqual(self.choose(models=None)["reason"], "unconfirmed")
        for models in ("", "\n\n", "Please sign in", "gemini-4-neon-preview\tx", "gemini-3-neon-high\tx"):
            with self.subTest(models=models):
                self.assertEqual(self.choose(models=models)["reason"], "not_offered")

    def test_no_question_when_the_answer_cannot_matter(self):
        for options, reason in (({"neon_failed": True}, "neon_failed"),
                                ({"available_models": ["astra", "opus"]}, "not_enabled"),
                                ({"config": {"providers": ["codex", "claudeAgent"]}}, "not_enabled"),
                                ({"author": "neon"}, "author_is_neon")):
            with self.subTest(options=options):
                r = self.choose(**options)
                self.assertEqual((r["use"], r["reason"], self.asked), ("substitute", reason, 0))

    def test_stops_instead_of_using_the_authors_family(self):
        for author, available in (("opus", ["opus", "sonnet"]), ("astra", ["astra", "sol"])):
            r = self.choose(author, available_models=available)
            self.assertEqual(r["use"], "none")
            self.assertNotIn("target", r)

    def test_catalog_and_pins_name_the_models(self):
        r = self.choose(models="gemini-5-neon-high\tx", catalog=["antigravity:gemini-5-neon"])
        self.assertEqual((r["use"], r["target"]["model"]), ("neon", "gemini-5-neon"))
        self.assertEqual(r["model_updates"], {"neon": {"from": "gemini-4-neon", "to": "gemini-5-neon"}})
        r = self.choose(neon_failed=True, config={"models": {"astra": "custom"}})
        self.assertEqual(r["target"]["model"], "custom")

    def test_ask_survives_a_missing_failing_or_hanging_program(self):
        with patch.object(critic.shutil, "which", return_value=None):
            self.assertIsNone(critic.ask("models"))
        with patch.object(critic.shutil, "which", return_value=sys.executable):
            self.assertEqual(critic.ask("-c", "print('ok')").strip(), "ok")
            self.assertIsNone(critic.ask("-c", "print('partial'); raise SystemExit(1)"))
            for error in (OSError(), subprocess.TimeoutExpired("agy", 30)):
                with patch.object(critic.subprocess, "run", side_effect=error):
                    self.assertIsNone(critic.ask("models"))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as home:
            def run(*args):
                return subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("critic.py")), *args],
                                      env=dict(os.environ, HOME=home, USERPROFILE=home, PATH=home),
                                      cwd=home, text=True, capture_output=True)
            done = run("--author", "opus")  # no agy on this PATH
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["reason"], "unconfirmed")
            self.assertEqual(json.loads(run("--author", "sol", "--neon-failed").stdout)["target"]["model"],
                             "claude-opus-5-6")
            self.assertEqual(os.listdir(home), [])  # asking leaves nothing behind
            for args in ((), ("--author", "other"), ("--author", "opus", "--available-models", "x")):
                done = run(*args)
                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
