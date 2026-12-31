import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from route import route, validate_config


class Routing(unittest.TestCase):
    def test_opus_lead_keeps_its_own_decisions(self):
        for kind in ("complex", "risk"):
            for lead, available, model in (("opus", None, "claude-opus-5-6"),
                                           ("sonnet", None, "claude-opus-5-6"),
                                           ("fable", None, "claude-fable-5-2")):
                with self.subTest(kind=kind, lead=lead, available=available):
                    r = route(kind, lead=lead, available_models=available)
                    self.assertEqual(r["target"]["model"], model)
                    self.assertEqual(r["review"]["target"]["model"], "gpt-6.3-astra")

    def test_fable_only_when_named(self):
        fable = "claude-fable-5-2"
        for kind in ("tiny", "repeat", "feature", "build", "complex", "risk", "docs"):
            for lead in (None, "astra", "sol", "opus", "sonnet", "fable"):
                for save in (None, "gpt", "claude"):
                    for providers in (["codex", "claudeAgent", "antigravity"], ["claudeAgent"]):
                        with self.subTest(kind=kind, lead=lead, save=save, providers=providers):
                            r = route(kind, lead=lead, mode="check", save=save, config={"providers": providers})
                            self.assertEqual(r["target"]["model"] == fable,
                                             lead == "fable" and kind in ("complex", "risk"))
                            self.assertNotEqual(r["review"]["target"]["model"], fable)
        # Not as a stand-in either: without Opus a risky review of Codex work waits for the user.
        r = route("risk", review_only=True, author="astra", available_models=["astra", "sonnet", "fable"])
        self.assertIs(r["review"]["blocked"], True)
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("build", available_models=["fable", "sol"])
        self.assertEqual(route("risk", worker="fable")["target"]["model"], fable)
        self.assertEqual(route("risk", review_only=True, author="astra", reviewer="fable")
                         ["review"]["target"]["model"], fable)

    def test_explicit_modes(self):
        for kind in ("tiny", "repeat", "feature", "build", "complex", "risk", "docs", "image"):
            with self.subTest(kind=kind):
                self.assertNotIn("review", route(kind, mode="team"))
                r = route(kind, mode="check")
                self.assertNotIn("runtimeMode", r["review"])  # supervision only when the user asks
                self.assertEqual(r["review"]["max_rounds"], 3)
                self.assertNotEqual(r["review"]["target"]["providerInstanceId"],
                                    r["target"]["providerInstanceId"])

    def test_images_stay_with_codex(self):
        for lead in (None, "astra", "sol", "opus", "sonnet", "fable"):
            for save in (None, "gpt", "claude"):
                with self.subTest(lead=lead, save=save):
                    r = route("image", lead=lead, save=save, mode="check")
                    self.assertEqual(r["target"], {"providerInstanceId": "codex", "model": "gpt-6.2-sol",
                                                   "options": {"reasoningEffort": "medium"}})
                    self.assertEqual(r["review"]["target"]["providerInstanceId"], "claudeAgent")
        self.assertNotIn("review", route("image"))
        self.assertEqual(route("image", available_models=["astra", "opus"])["target"]["model"], "gpt-6.3-astra")
        self.assertEqual(route("image", worker="astra", level="high")["target"],
                         {"providerInstanceId": "codex", "model": "gpt-6.3-astra",
                          "options": {"reasoningEffort": "high"}})

    def test_images_have_no_stand_in(self):
        for worker in ("sonnet", "opus", "fable", "neon"):
            with self.subTest(worker=worker), self.assertRaisesRegex(ValueError, "Codex"):
                route("image", worker=worker)
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("image", available_models=["sonnet", "opus", "neon"])
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("image", config={"providers": ["claudeAgent", "antigravity"]})
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("image", reviewer="astra")  # a Codex reviewer leaves no cross-family builder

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

    def test_review_only(self):
        for kind in ("tiny", "feature", "risk"):
            with self.subTest(kind=kind):
                r = route(kind, review_only=True, author="sonnet")
                self.assertEqual(set(r), {"action", "review"})
                self.assertEqual(r["action"], "review")
                self.assertEqual(r["review"],
                                 route(kind, author="sonnet", review=True,
                                       worker="fable" if kind == "risk" else "sol")["review"])
        self.assertTrue(route("tiny", review_only=True, review=True, author="astra"))
        for args in ({}, {"author": None, "lead": "astra"}, {"author": "sol", "worker": "sol"},
                     {"author": "sol", "level": "low"}, {"author": "sol", "mode": "team"},
                     {"author": "sol", "mode": "check"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                route("feature", review_only=True, **args)

    def test_review_only_cli(self):
        output = self.run_cli("risk", "--review-only", "--author", "astra",
                              "--providers", "codex", "--review-level", "xhigh")
        self.assertEqual(output.returncode, 0, output.stderr)
        r = json.loads(output.stdout)
        self.assertEqual(set(r), {"action", "review"})
        self.assertIs(r["review"]["blocked"], True)
        self.assertEqual(r["review"]["target"]["options"], {"reasoningEffort": "xhigh"})
        for extra in ((), ("--author", "sol", "--worker", "sol"), ("--author", "sol", "--level", "low"),
                      ("--author", "sol", "--mode", "team"), ("--author", "sol", "--mode", "check")):
            with self.subTest(extra=extra):
                output = self.run_cli("feature", "--review-only", *extra)
                self.assertEqual(output.returncode, 2)
                self.assertEqual(output.stdout, "")
                self.assertIn("--review-only", output.stderr)

    def test_risk_without_any_reviewer(self):
        output = self.run_cli("risk", "--review-only", "--author", "astra",
                              "--providers", "antigravity")
        self.assertEqual(output.returncode, 0, output.stderr)
        review = json.loads(output.stdout)["review"]
        self.assertIs(review["blocked"], True)
        self.assertNotIn("target", review)

    def test_blocked_only_for_same_family_risk(self):
        for providers in (["codex"], ["claudeAgent"]):
            config = {"providers": providers}
            self.assertIs(route("risk", config=config)["review"]["blocked"], True)
            for kind in ("complex", "feature"):
                self.assertNotIn("blocked", route(kind, mode="check", config=config)["review"])
        self.assertNotIn("blocked", route("risk")["review"])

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
        self.assertEqual(r["review"]["target"]["model"], "claude-sonnet-5-6")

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
        self.assertEqual(r["review"]["target"]["model"], "claude-opus-5-6")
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
                expected = "claude-sonnet-5-6" if lead in (None, "astra", "sol") else "gpt-6.2-sol"
                for kind in ("feature", "repeat", "tiny"):
                    self.assertEqual(route(kind, mode="team", lead=lead)["target"]["model"], expected)
        self.assertEqual(route("feature")["target"]["model"], "claude-sonnet-5-6")

    def test_astra_keeps_design_and_risk_decisions(self):
        for lead in (None, "astra", "sol"):
            for kind, level in (("complex", "medium"), ("risk", "high")):
                with self.subTest(lead=lead, kind=kind):
                    r = route(kind, lead=lead)
                    self.assertEqual(r["action"], "lead")
                    self.assertEqual(r["target"]["model"], "gpt-6.3-astra")
                    self.assertEqual(r["target"]["options"], {"reasoningEffort": level})
                    self.assertEqual(r["review"]["author"], "astra")
                    self.assertEqual(r["review"]["target"]["model"], "claude-opus-5-6")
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
        self.assertEqual(r["target"]["model"], "claude-opus-5-6")
        self.assertEqual(r["review"]["author"], "opus")

    def test_codex_lead_respects_providers_and_explicit_worker(self):
        config = {"providers": ["codex", "claudeAgent"]}
        self.assertEqual(route("docs", lead="astra")["target"]["model"], "gemini-4-neon")
        self.assertEqual(route("docs", lead="astra", config=config)["target"]["model"],
                         "claude-sonnet-5-6")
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
        self.assertEqual(json.loads(output.stdout)["target"]["model"], "claude-sonnet-5-6")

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

    def test_direct_route_validates_config(self):
        for config in ({"max_parallel_builders": -2}, {"providers": []}, [], {"unknown": 1}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                route("feature", git=True, config=config)

    def test_show_config_builder_limit(self):
        for configured in (2, 4, 8):
            result = self.run_cli("--show-config", config_text=json.dumps({"max_parallel_builders": configured}))
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["max_parallel_builders"], configured)
            self.assertEqual(data["effective_max_parallel_builders"], min(configured, 4))

    def test_review_only_rejects_builder_flags(self):
        for flags in (("--pieces", "3"), ("--pieces", "1"), ("--git",)):
            result = self.run_cli("tiny", "--review-only", "--author", "sol", *flags)
            self.assertEqual(result.returncode, 2, flags)
            self.assertIn(flags[0], result.stderr)
            self.assertFalse(result.stdout)
        with self.assertRaises(ValueError):
            route("tiny", review_only=True, author="sol", pieces=2)

    def test_config_limits(self):
        for builders in (2, 8):
            config = {"max_parallel_builders": builders, "max_review_rounds": 5}
            with self.subTest(builders=builders):
                for pieces in (3, 10):
                    r = route("repeat", git=True, pieces=pieces, mode="check", config=config)
                    self.assertEqual(r["max_parallel_builders"], min(pieces, builders, 4))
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
                                       ("risk", "opus", "sonnet"),
                                       ("complex", "opus", "sonnet")):
            with self.subTest(kind=kind):
                r = route(kind, mode="check", config=config)
                self.assertEqual(r["target"], route(kind, worker=worker)["target"])
                self.assertEqual(r["review"]["target"]["model"], f"claude-{reviewer}-5-6")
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
        for providers, kind, slug in ((["antigravity", "claudeAgent"], "docs", "claude-sonnet-5-6"),
                                      (["claudeAgent"], "docs", "claude-sonnet-5-6"),
                                      (["claudeAgent"], "risk", "claude-opus-5-6"),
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
                         {"providerInstanceId": "codex", "model": "custom", "source": "pinned", "enabled": True})
        self.assertFalse(config["models"]["sonnet"]["enabled"])

    def roles(self, result):
        """(worker, reviewer) model slugs of a recommendation."""
        return tuple(part and part["target"]["model"] for part in (result, result.get("review")))

    def test_build(self):
        astra, opus = "gpt-6.3-astra", "claude-opus-5-6"
        for lead, available, expected in (
            (None, None, (opus, astra)), ("astra", None, (opus, astra)), ("sol", None, (opus, astra)),
            ("fable", None, (astra, opus)), ("opus", None, (astra, opus)), ("sonnet", None, (astra, opus)),
            ("astra", ["opus", "sol"], (opus, "gpt-6.2-sol")),
            ("fable", ["astra", "sonnet"], (astra, "claude-sonnet-5-6")),
        ):
            with self.subTest(lead=lead, available=available):
                r = route("build", lead=lead, git=True, available_models=available)
                self.assertEqual(self.roles(r), expected)
                self.assertEqual((r["action"], r["isolation"], r["builder_isolation"]),
                                 ("implement", "worktree", "worktree"))
                self.assertEqual(list(r["target"]["options"].values()), ["high"])
                self.assertEqual(list(r["review"]["target"]["options"].values()), ["high"])
        self.assertEqual(route("build")["isolation"], "shared")
        r = route("build", level="medium", review_level="xhigh")
        self.assertEqual(r["target"]["options"], {"effort": "medium"})
        self.assertEqual(r["review"]["target"]["options"], {"reasoningEffort": "xhigh"})
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("build", available_models=["sol", "sonnet"])

    def test_available_models_limit_every_recommendation(self):
        for kind, args, available, expected in (
            ("feature", {"mode": "check"}, ["astra", "opus", "sol"], ("gpt-6.2-sol", "claude-opus-5-6")),
            ("feature", {"worker": "sonnet", "review": True}, ["sonnet", "astra"],
             ("claude-sonnet-5-6", "gpt-6.3-astra")),
            ("feature", {"mode": "check"}, ["astra", "opus"], ("claude-opus-5-6", "gpt-6.3-astra")),
            ("feature", {"lead": "fable"}, ["astra", "opus"], ("gpt-6.3-astra", None)),
            ("docs", {}, ["sonnet", "sol"], ("claude-sonnet-5-6", None)),
            ("complex", {}, ["opus", "astra"], ("gpt-6.3-astra", "claude-opus-5-6")),
            ("risk", {"lead": "fable"}, ["opus", "astra"], ("gpt-6.3-astra", "claude-opus-5-6")),
        ):
            with self.subTest(kind=kind, available=available):
                r = route(kind, available_models=available, **args)
                self.assertEqual(self.roles(r), expected)
                self.assertNotIn("blocked", r.get("review", {}))
        # The past author and the current lead need not be available.
        r = route("tiny", review=True, lead="astra", available_models=["opus"])
        self.assertEqual(r["review"]["author"], "opus")
        self.assertTrue(r["review"]["same_family"])
        r = route("risk", review_only=True, author="fable", available_models=["astra"])
        self.assertEqual(r["review"]["target"]["model"], "gpt-6.3-astra")
        # Intersected with providers, and risk stays blocked without a cross-family reviewer.
        config = {"providers": ["codex"]}
        r = route("risk", available_models=["astra", "opus"], config=config)
        self.assertEqual(self.roles(r), ("gpt-6.3-astra", "gpt-6.3-astra"))
        self.assertIs(r["review"]["blocked"], True)
        r = route("risk", review_only=True, author="sol", available_models=["neon"])
        self.assertEqual(r["review"]["reason"], "no_reviewer")
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("feature", available_models=["opus"], config=config)

    def test_invalid_available_models(self):
        for available in ([], "astra", ["other"], ["astra", ""], [["astra"]]):
            with self.subTest(available=available), self.assertRaisesRegex(ValueError, "available models"):
                route("tiny", available_models=available)

    def test_explicit_worker_must_be_available(self):
        with self.assertRaisesRegex(ValueError, "Worker 'opus'.*available models"):
            route("build", worker="opus", available_models=["astra", "fable"])

    def test_named_reviewer_constrains_automatic_worker(self):
        self.assertEqual(self.roles(route("build", reviewer="opus")),
                         ("gpt-6.3-astra", "claude-opus-5-6"))

    def test_risk_does_not_silently_downgrade_review(self):
        for author, available in (("astra", ["astra", "sonnet"]), ("opus", ["sol"])):
            r = route("risk", review_only=True, author=author, available_models=available)
            self.assertTrue(r["review"]["blocked"])

    def test_explain(self):
        r = self.run_cli("build", "--reviewer", "opus", "--level", "medium",
                         "--available-models", "astra,opus", "--explain")
        details = json.loads(r.stdout)["selection"]
        self.assertEqual(details["worker"]["effort_source"], "explicit")
        self.assertEqual(details["reviewer"]["model_source"], "explicit")
        self.assertEqual(details["reviewer"]["effort_source"], "task_default")
        self.assertEqual(details["availability"], "provided")
        r = self.run_cli("risk", "--review-only", "--author", "astra", "--explain",
                         "--available-models", "sonnet")
        self.assertEqual(json.loads(r.stdout)["selection"]["reviewer"]["blocked"], "no_reviewer")

    def test_reviewer_does_not_reassign_decisions(self):
        for kind in ("risk", "complex"):
            for lead, reviewer in (("astra", "astra"), ("fable", "opus")):
                with self.subTest(kind=kind, lead=lead), self.assertRaisesRegex(ValueError, "same family"):
                    route(kind, lead=lead, reviewer=reviewer, available_models=["astra", "fable", "opus"])

    def test_tiny_reviewer_uses_actual_implementation(self):
        with self.assertRaisesRegex(ValueError, "No worker"):
            route("tiny", lead="astra", reviewer="opus", available_models=["opus"])
        r = route("tiny", lead="astra", reviewer="opus", available_models=["opus", "sol"])
        self.assertEqual(r["review"]["author"], "sol")
        self.assertEqual(self.roles(r), ("gpt-6.2-sol", "claude-opus-5-6"))

    def test_explicit_reviewer(self):
        r = route("build", worker="astra", reviewer="fable")
        self.assertEqual(self.roles(r), ("gpt-6.3-astra", "claude-fable-5-2"))
        r = route("feature", reviewer="astra", review_level="low")  # requests the review by itself
        self.assertEqual(r["review"]["target"],
                         {"providerInstanceId": "codex", "model": "gpt-6.3-astra",
                          "options": {"reasoningEffort": "low"}})
        r = route("risk", review_only=True, author="astra", reviewer="opus")
        self.assertEqual(r["review"]["target"]["model"], "claude-opus-5-6")
        self.assertNotIn("blocked", r["review"])
        r = route("tiny", lead="astra", reviewer="opus")
        self.assertEqual(r["action"], "implement")
        self.assertEqual(r["review"]["author"], "astra")
        for kind, args, message in (
            ("feature", {"mode": "team", "reviewer": "sol"}, "--mode check"),
            ("feature", {"worker": "sol", "reviewer": "astra"}, "same family"),
            ("risk", {"review_only": True, "author": "opus", "reviewer": "fable"}, "same family"),
            ("feature", {"reviewer": "neon"}, "Neon"),
            ("build", {"worker": "astra", "reviewer": "opus", "available_models": ["astra", "fable"]},
             "Reviewer 'opus'.*available models"),
            ("feature", {"worker": "sol", "reviewer": "opus", "config": {"providers": ["codex"]}},
             "Reviewer 'opus'.*disabled"),
            ("tiny", {"reviewer": "opus"}, "--author"),
        ):
            with self.subTest(kind=kind, args=args), self.assertRaisesRegex(ValueError, message):
                route(kind, **args)

    def test_available_models_and_reviewer_cli(self):
        output = self.run_cli("build", "--git", "--lead", "fable", "--available-models", "astra,opus,sol")
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(self.roles(json.loads(output.stdout)), ("gpt-6.3-astra", "claude-opus-5-6"))
        output = self.run_cli("risk", "--review-only", "--author", "astra", "--reviewer", "opus")
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(json.loads(output.stdout)["review"]["target"]["model"], "claude-opus-5-6")
        output = self.run_cli("--show-config", "--providers", "codex", "--available-models", "astra,opus")
        self.assertEqual(output.returncode, 0, output.stderr)
        models = json.loads(output.stdout)["models"]
        self.assertEqual([role for role in models if models[role]["enabled"]], ["astra"])
        for args, message in (
            (("feature", "--available-models", ""), "available models"),
            (("--show-config", "--available-models", "astra,other"), "other"),
            (("feature", "--mode", "team", "--reviewer", "sol"), "--mode check"),
            (("feature", "--worker", "sol", "--reviewer", "astra"), "same family"),
        ):
            with self.subTest(args=args):
                output = self.run_cli(*args)
                self.assertEqual(output.returncode, 2)
                self.assertEqual(output.stdout, "")
                self.assertIn(message, output.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
