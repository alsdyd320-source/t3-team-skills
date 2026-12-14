import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from route import route, validate_config


class Routing(unittest.TestCase):
    def test_explicit_modes(self):
        for kind in ("tiny", "repeat", "feature", "complex", "risk", "docs"):
            with self.subTest(kind=kind):
                self.assertNotIn("review", route(kind, mode="team"))
                r = route(kind, mode="check")
                self.assertNotIn("runtimeMode", r["review"])  # supervision only when the user asks
                self.assertEqual(r["review"]["max_rounds"], 3)
                self.assertNotEqual(r["review"]["target"]["providerInstanceId"],
                                    r["target"]["providerInstanceId"])

    def test_concurrency(self):
        for pieces in (1, 2, 3, 4, 8):
            self.assertEqual(route("repeat", pieces=pieces, git=True)["max_parallel_builders"],
                             min(pieces, 4))
            self.assertEqual(route("repeat", pieces=pieces)["max_parallel_builders"], 1)

    def test_conflicting_arguments(self):
        with self.assertRaises(ValueError):
            route("risk", mode="team", review_level="high")
        with self.assertRaises(ValueError):
            route("feature", pieces=0)

    def test_tiny(self):
        self.assertEqual(route("tiny"), {"action": "direct"})
        self.assertEqual(route("tiny", author="sonnet"), {"action": "direct"})

    def test_plain_folder(self):
        r = route("repeat")
        self.assertEqual(r["isolation"], "shared")
        self.assertEqual(r["builder_isolation"], "shared")
        self.assertNotIn("review", r)
        self.assertEqual(r["target"]["options"], {"effort": "low"})

    def test_sonnet(self):
        r = route("feature", worker="sonnet", review=True, git=True)
        self.assertEqual(r["isolation"], "worktree")
        self.assertEqual(r["builder_isolation"], "worktree")
        self.assertEqual(r["target"]["options"], {"effort": "medium"})
        self.assertEqual(r["review"]["target"]["model"], "gpt-6.2-sol")
        self.assertNotIn("runtimeMode", r["review"])  # supervision only when the user asks

    def test_review_independent_of_worker_effort(self):
        r = route("repeat", worker="sol", level="low", review=True)
        self.assertEqual(r["review"]["target"]["options"], {"effort": "medium"})
        self.assertEqual(r["review"]["target"]["model"], "claude-sonnet-5-5")

    def test_repeat_sonnet_with_codex_review(self):
        r = route("repeat", worker="sonnet", review=True, git=True)
        self.assertEqual(r["target"]["options"], {"effort": "low"})
        self.assertEqual(r["review"]["target"]["options"], {"reasoningEffort": "medium"})

    def test_risky(self):
        for worker in ("fable", "astra", "opus"):
            r = route("risk", worker=worker)
            self.assertNotEqual(r["review"]["target"]["providerInstanceId"],
                                r["target"]["providerInstanceId"])
            self.assertIn("high", r["review"]["target"]["options"].values())

    def test_no_silent_fallback(self):
        with self.assertRaises(ValueError):
            route("risk", worker="sol")
        with self.assertRaises(ValueError):
            route("feature", worker="neon")

    def test_docs(self):
        self.assertEqual(route("docs")["target"]["options"], {})

    def test_docs_neon_rejects_explicit_level(self):
        with self.assertRaises(ValueError):
            route("docs", worker="neon", level="high")

    def test_complex(self):
        r = route("complex", lead="fable", level="xhigh")
        self.assertEqual(r["target"]["options"], {"effort": "xhigh"})
        self.assertEqual(r["review"]["target"]["model"], "gpt-6.3-astra")
        self.assertEqual(r["review"]["author"], "fable")

    def test_actual_author_selects_reviewer(self):
        r = route("complex", lead="fable", author="astra", mode="check")
        self.assertEqual(r["target"]["model"], "claude-fable-5-2")
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "claudeAgent")
        self.assertEqual(r["review"]["target"]["model"], "claude-fable-5-2")
        self.assertEqual(r["review"]["author"], "astra")

        r = route("feature", worker="sol", author="sonnet", review=True)
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
        self.assertEqual(r["review"]["author"], "sonnet")

    def test_small_change_reviewer_needs_author(self):
        with self.assertRaises(ValueError):
            route("tiny", review=True)
        for author_arg in ("worker", "author"):
            with self.subTest(author_arg=author_arg):
                r = route("tiny", review=True, **{author_arg: "sonnet"})
                self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
                self.assertEqual(r["review"]["author"], "sonnet")

    def test_small_change_reviewer_uses_lead_as_author(self):
        for review in ({"review": True}, {"review_level": "high"}):
            with self.subTest(review=review):
                r = route("tiny", lead="astra", **review)
                self.assertEqual(r["review"]["author"], "astra")
                self.assertEqual(r["review"]["target"]["providerInstanceId"], "claudeAgent")
        self.assertEqual(route("tiny", lead="fable", review=True)["review"]["author"], "fable")
        r = route("tiny", lead="astra", author="sonnet", review=True)
        self.assertEqual(r["review"]["author"], "sonnet")

    def test_lead_family_sets_worker_order(self):
        for lead in ("astra", "sol", "fable", "opus", "sonnet", None):
            with self.subTest(lead=lead):
                expected = "claude-sonnet-5-5" if lead in (None, "astra", "sol") else "gpt-6.2-sol"
                for kind in ("feature", "repeat", "tiny"):
                    self.assertEqual(route(kind, mode="team", lead=lead)["target"]["model"], expected)
        self.assertEqual(route("feature")["target"]["model"], "claude-sonnet-5-5")

    def test_astra_keeps_design_and_risk_decisions(self):
        for lead in (None, "astra", "sol"):
            for kind, level in (("complex", "medium"), ("risk", "high")):
                with self.subTest(lead=lead, kind=kind):
                    r = route(kind, lead=lead)
                    self.assertEqual(r["action"], "lead")
                    self.assertEqual(r["target"]["model"], "gpt-6.3-astra")
                    self.assertEqual(r["target"]["options"], {"reasoningEffort": level})
                    self.assertEqual(r["review"]["author"], "astra")
                    self.assertEqual(r["review"]["target"]["model"], "claude-fable-5-2")
                    self.assertEqual(r["review"]["target"]["options"], {"effort": "high"})

    def test_explicit_claude_lead_keeps_decisions(self):
        for kind in ("complex", "risk"):
            with self.subTest(kind=kind):
                r = route(kind, lead="fable")
                self.assertEqual(r["target"]["model"], "claude-fable-5-2")
                self.assertEqual(r["review"]["target"]["model"], "gpt-6.3-astra")

    def test_risk_cli_defaults_to_astra_and_honors_worker(self):
        for args in ((), ("--lead", "astra")):
            with self.subTest(args=args):
                output = self.run_cli("risk", *args)
                self.assertEqual(output.returncode, 0, output.stderr)
                self.assertEqual(json.loads(output.stdout)["target"]["model"], "gpt-6.3-astra")
        r = route("risk", lead="astra", worker="opus")
        self.assertEqual(r["target"]["model"], "claude-opus-5-5")
        self.assertEqual(r["review"]["author"], "opus")

    def test_codex_lead_respects_providers_and_explicit_worker(self):
        config = {"providers": ["codex", "claudeAgent"]}
        self.assertEqual(route("docs", lead="astra")["target"]["model"], "gemini-4-neon")
        self.assertEqual(route("docs", lead="astra", config=config)["target"]["model"],
                         "claude-sonnet-5-5")
        config = {"providers": ["codex"]}
        self.assertEqual(route("feature", lead="astra", config=config)["target"]["model"],
                         "gpt-6.2-sol")
        self.assertEqual(route("feature", lead="astra", worker="sol")["target"]["model"],
                         "gpt-6.2-sol")

    def test_lead_stays_in_own_checkout(self):
        r = route("risk", git=True, pieces=3)
        self.assertEqual(r["isolation"], "shared")
        self.assertEqual(r["builder_isolation"], "worktree")
        self.assertEqual(r["max_parallel_builders"], 3)
        with self.assertRaises(ValueError):
            route("complex", worker="sonnet", author="astra")

    def test_docs_review(self):
        r = route("docs", review_level="low")
        self.assertEqual(r["review"]["target"]["options"], {"reasoningEffort": "low"})

    def test_review_level_cli(self):
        output = self.run_cli(
            "repeat", "--worker", "sol", "--git", "--review-level", "high",
        )
        self.assertEqual(output.returncode, 0, output.stderr)
        r = json.loads(output.stdout)
        self.assertEqual(r["target"]["options"], {"reasoningEffort": "low"})
        self.assertEqual(r["review"]["target"]["options"], {"effort": "high"})

    def test_author_cli(self):
        output = self.run_cli("tiny", "--author", "sonnet", "--review")
        self.assertEqual(output.returncode, 0, output.stderr)
        r = json.loads(output.stdout)
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
        self.assertEqual(r["review"]["author"], "sonnet")

    def test_lead_cli(self):
        output = self.run_cli("feature", "--lead", "astra")
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(json.loads(output.stdout)["target"]["model"], "claude-sonnet-5-5")

    def run_cli(self, *args, config_text=None):
        with TemporaryDirectory() as home:
            path = Path(home) / ".config/t3-team/config.json"
            if config_text is not None:
                path.parent.mkdir(parents=True)
                path.write_text(config_text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("route.py")), *args],
                env={**os.environ, "HOME": home, "USERPROFILE": home},
                capture_output=True, text=True,
            )

    def test_config_limits(self):
        for builders in (2, 8):
            config = {"max_parallel_builders": builders, "max_review_rounds": 5}
            with self.subTest(builders=builders):
                for pieces in (3, 10):
                    r = route("repeat", git=True, pieces=pieces, mode="check", config=config)
                    self.assertEqual(r["max_parallel_builders"], min(pieces, builders))
                    self.assertEqual(r["review"]["max_rounds"], 5)
                self.assertEqual(route("repeat", pieces=10, config=config)["max_parallel_builders"], 1)

    def test_model_overrides(self):
        config = {"models": {"sol": "custom-sol", "sonnet": "custom-sonnet"}}
        r = route("feature", mode="check", config=config)
        self.assertEqual(r["target"]["model"], "custom-sonnet")
        self.assertEqual(r["review"]["target"]["model"], "custom-sol")

    def test_claude_only(self):
        config = {"providers": ["claudeAgent"]}
        for kind, worker, reviewer in (("feature", "sonnet", "opus"),
                                       ("risk", "fable", "opus"),
                                       ("complex", "fable", "opus")):
            with self.subTest(kind=kind):
                r = route(kind, mode="check", config=config)
                self.assertEqual(r["target"], route(kind, worker=worker)["target"])
                self.assertEqual(r["review"]["target"]["model"], f"claude-{reviewer}-5-5")
                self.assertIs(r["review"]["same_family"], True)
        with self.assertRaisesRegex(ValueError, "sol.*disabled.*codex"):
            route("feature", worker="sol", config=config)
        r = route("feature", author="astra", mode="check", config=config)
        self.assertEqual(r["review"]["author"], "astra")
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "claudeAgent")
        self.assertNotIn("same_family", r["review"])

    def test_codex_only(self):
        config = {"providers": ["codex"]}
        for kind, worker, reviewer in (("feature", "sol", "astra"), ("risk", "astra", "sol"),
                                       ("complex", "astra", "sol"), ("docs", "sol", "astra")):
            with self.subTest(kind=kind):
                r = route(kind, mode="check", config=config)
                self.assertEqual(r["target"], route(kind, worker=worker)["target"])
                self.assertEqual(r["review"]["target"], route("feature", worker=reviewer,
                                                             level="high" if kind in ("risk", "complex")
                                                             else "medium")["target"])
                self.assertIs(r["review"]["same_family"], True)
        self.assertEqual(route("docs", config=config)["target"]["options"], {"reasoningEffort": "low"})
        with self.assertRaisesRegex(ValueError, "sonnet.*disabled.*claudeAgent"):
            route("feature", worker="sonnet", config=config)
        r = route("complex", author="fable", config=config)
        self.assertEqual(r["review"]["author"], "fable")
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
        self.assertNotIn("same_family", r["review"])

    def test_no_available_candidate(self):
        config = {"providers": ["antigravity"]}
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("feature", config=config)
        with self.assertRaisesRegex(ValueError, "No reviewer"):
            route("docs", mode="check", config=config)

    def test_neon_author_is_reviewed_by_either_other_family(self):
        for providers, kind, slug in ((["antigravity", "claudeAgent"], "docs", "claude-sonnet-5-5"),
                                      (["claudeAgent"], "docs", "claude-sonnet-5-5"),
                                      (["claudeAgent"], "risk", "claude-fable-5-2"),
                                      (["codex", "claudeAgent"], "docs", "gpt-6.2-sol")):
            with self.subTest(providers=providers, kind=kind):
                worker = None if "antigravity" in providers or kind != "docs" else "sonnet"
                r = route(kind, mode="check", worker=worker, author="neon",
                          config={"providers": providers})
                self.assertEqual(r["review"]["target"]["model"], slug)
                self.assertNotIn("same_family", r["review"])

    def test_same_model_reviewer_when_model_ids_match(self):
        config = {"providers": ["codex"], "models": {"sol": "custom", "astra": "custom"}}
        r = route("feature", mode="check", config=config)
        self.assertEqual(r["review"]["target"], r["target"])
        self.assertIs(r["review"]["same_family"], True)

    def test_invalid_config(self):
        for config, key in (
            ([], "config"),
            ({"unknown": True}, "unknown"),
            ({"max_parallel_builders": 9}, "max_parallel_builders"),
            ({"max_parallel_builders": True}, "max_parallel_builders"),
            ({"max_review_rounds": 0}, "max_review_rounds"),
            ({"max_review_rounds": 2.0}, "max_review_rounds"),
            ({"providers": []}, "providers"),
            ({"providers": "codex"}, "providers"),
            ({"providers": ["other"]}, "other"),
            ({"providers": ["codex", "codex"]}, "more than once"),
            ({"models": {"sol": " gpt-6.2-sol"}}, "models.sol"),
            ({"models": {"sol": "gpt 6.2"}}, "models.sol"),
            ({"models": []}, "models"),
            ({"models": {"other": ""}}, "other"),
            ({"models": {"sol": ""}}, "models.sol"),
            ({"models": {"sol": 7}}, "models.sol"),
        ):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, key):
                validate_config(config)

    def test_cli_reads_config(self):
        output = self.run_cli("feature", "--git", "--pieces", "4", "--mode", "check",
                              config_text='{"max_parallel_builders": 2, "providers": ["claudeAgent"]}')
        self.assertEqual(output.returncode, 0, output.stderr)
        r = json.loads(output.stdout)
        self.assertEqual(r["max_parallel_builders"], 2)
        self.assertEqual(r["target"]["providerInstanceId"], "claudeAgent")
        self.assertIs(r["review"]["same_family"], True)

    def test_cli_invalid_input(self):
        for args, config_text, message in (
            (("feature",), "{", "Invalid config"),
            (("feature", "--providers", ""), None, "providers"),
            ((), None, "required: kind"),
        ):
            with self.subTest(args=args, config_text=config_text):
                output = self.run_cli(*args, config_text=config_text)
                self.assertNotEqual(output.returncode, 0)
                self.assertEqual(output.stdout, "")
                self.assertIn(message, output.stderr)
                self.assertNotIn("Traceback", output.stderr)

    def test_cli_provider_override(self):
        output = self.run_cli("feature", "--providers", "codex,claudeAgent", "--mode", "check",
                              config_text='{"providers": ["claudeAgent"]}')
        self.assertEqual(output.returncode, 0, output.stderr)
        r = json.loads(output.stdout)
        self.assertEqual(r["target"]["providerInstanceId"], "claudeAgent")
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
        self.assertNotIn("same_family", r["review"])

    def test_cli_show_config(self):
        output = self.run_cli("--show-config")
        self.assertEqual(output.returncode, 0, output.stderr)
        config = json.loads(output.stdout)
        self.assertFalse(config["exists"])
        self.assertEqual(Path(config["path"]).parts[-3:], (".config", "t3-team", "config.json"))
        self.assertEqual(config["max_parallel_builders"], 4)
        self.assertEqual(config["max_review_rounds"], 3)
        self.assertEqual(config["providers"], ["codex", "claudeAgent", "antigravity"])
        self.assertTrue(all(model["enabled"] for model in config["models"].values()))

        output = self.run_cli("--show-config", "--providers", "codex",
                              config_text='{"providers": ["claudeAgent"], "models": {"sol": "custom"}}')
        self.assertEqual(output.returncode, 0, output.stderr)
        config = json.loads(output.stdout)
        self.assertTrue(config["exists"])
        self.assertEqual(config["providers"], ["codex"])
        self.assertEqual(config["models"]["sol"],
                         {"providerInstanceId": "codex", "model": "custom", "enabled": True})
        self.assertFalse(config["models"]["sonnet"]["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
