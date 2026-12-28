import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from route import resolve_models, route, validate_config


class Catalog(unittest.TestCase):
    def cli(self, *args, config=None):
        with TemporaryDirectory() as home:
            if config is not None:
                path = Path(home) / ".config/t3-team/config.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(config), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("route.py")), *args],
                capture_output=True, text=True, env=dict(os.environ, HOME=home, USERPROFILE=home))

    def test_newest_stable_per_family(self):
        expected = {
            "sol": "gpt-6.10-sol", "astra": "gpt-7.1-astra", "sonnet": "claude-sonnet-6-1",
            "opus": "claude-opus-5-10", "fable": "claude-fable-6", "neon": "gemini-5.0-neon",
        }
        catalog = ["codex:gpt-6.10-sol", "codex:gpt-7.1-astra", "claudeAgent:claude-sonnet-6-1",
                   "claudeAgent:claude-opus-5-10", "claudeAgent:claude-fable-6", "antigravity:gemini-5.0-neon",
                   "codex:gpt-6.9-sol", "claudeAgent:claude-opus-5-9", "antigravity:gemini-5-neon"]
        models, updates, sources = resolve_models(validate_config({}), catalog)
        self.assertEqual(models, expected)
        self.assertEqual({role: change["to"] for role, change in updates.items()}, expected)
        self.assertEqual(set(sources.values()), {"catalog"})

    def test_unrelated_and_unstable_ids_leave_availability_and_defaults_intact(self):
        catalog = ["claudeAgent:claude-opus-5-6-preview", "claudeAgent:claude-opus-5-6-20261220",
                   "antigravity:claude-opus-5-5", "other:claude-sonnet-9-1", "codex:unrelated",
                   "antigravity:gemini-4-neon-high", "antigravity:gemini-pro-orchestrator-neon"]
        for kind in ("feature", "build", "docs"):
            with self.subTest(kind=kind):
                self.assertEqual(route(kind, catalog=catalog), route(kind))

    def test_pin_wins_and_is_not_reported_as_a_catalog_update(self):
        result = route("build", config={"models": {"opus": "custom-opus"}},
                       catalog=["claudeAgent:claude-opus-7-1"])
        self.assertEqual(result["target"]["model"], "custom-opus")
        self.assertNotIn("model_updates", result)

    def test_opt_out_ignores_entire_catalog(self):
        config = {"auto_update_models": False, "models": {"sonnet": "custom-sonnet"}}
        result = route("build", config=config, catalog=["claudeAgent:claude-opus-7-1", "bad"])
        self.assertEqual(result, route("build", config=config))

    def test_older_catalog_match_is_reported(self):
        result = route("build", catalog=["claudeAgent:claude-opus-5-5"])
        self.assertEqual(result["target"]["model"], "claude-opus-5-5")
        self.assertEqual(result["model_updates"], {"opus": {"from": "claude-opus-5-6", "to": "claude-opus-5-5"}})

    def test_equal_versions_keep_bundled_spelling_in_any_order(self):
        for catalog in (["claudeAgent:claude-sonnet-5.6", "claudeAgent:claude-sonnet-5-6"],
                        ["claudeAgent:claude-sonnet-5-6", "claudeAgent:claude-sonnet-5.6"]):
            models, updates, _ = resolve_models(validate_config({}), catalog)
            self.assertEqual(models["sonnet"], "claude-sonnet-5-6")
            self.assertEqual(updates, {})

    def test_unrelated_id_with_extra_colon_is_ignored(self):
        models, _, _ = resolve_models(validate_config({}), [
            "claudeAgent:claude-sonnet-5-7", "opencode:openrouter/x/y:free"])
        self.assertEqual(models["sonnet"], "claude-sonnet-5-7")

    def test_malformed_entries_raise_value_error(self):
        for entry in ("bad", "", "codex:", ":slug", "co dex:slug", "codex:sl ug", "codex:slug\t", None):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "Catalog entry"):
                route("tiny", catalog=[entry])

    def test_malformed_catalog_cli_uses_parser_error(self):
        for args in (("feature",), ("--show-config",), ("verify", "--author", "sol", "--scope", "design"),
                     ("dispute", "--author", "sol", "--reviewer", "opus", "--issue", "style")):
            with self.subTest(args=args):
                result = self.cli(*args, "--catalog", "codex:gpt-6.2-sol,")
                self.assertEqual(result.returncode, 2)
                self.assertIn("Catalog entry", result.stderr)

    def test_opt_out_requires_boolean(self):
        for value in (0, 1, None, "false", []):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "auto_update_models"):
                route("tiny", config={"auto_update_models": value})

    def test_updates_absent_without_catalog(self):
        self.assertNotIn("model_updates", route("build", config={"models": {"opus": "custom-opus"}}))

    def test_cli_worker_and_review_only_use_catalog(self):
        catalog = "claudeAgent:claude-sonnet-5-10"
        result = self.cli("feature", "--catalog", catalog)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["target"]["model"], "claude-sonnet-5-10")
        result = route("feature", review_only=True, author="astra", catalog=[catalog])
        self.assertEqual(result["review"]["target"]["model"], "claude-sonnet-5-10")
        self.assertIn("sonnet", result["model_updates"])

    def test_same_family_review_compares_effective_ids(self):
        config = {"providers": ["claudeAgent"], "models": {"sonnet": "claude-opus-5-10"}}
        result = route("feature", mode="check", config=config,
                       catalog=["claudeAgent:claude-opus-5-10", "claudeAgent:claude-fable-6"])
        self.assertTrue(result["review"]["same_family"])
        # Sonnet is pinned to Opus's ID and Fable does not stand in by itself.
        self.assertEqual(result["review"]["target"]["model"], "claude-opus-5-10")

    def test_show_config_sources(self):
        result = self.cli("--show-config", "--catalog", "codex:gpt-6.2-sol,claudeAgent:claude-opus-5-9",
                          config={"models": {"opus": "custom-opus"}})
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        self.assertIs(config["auto_update_models"], True)
        for role, slug, source in (("sol", "gpt-6.2-sol", "catalog"), ("opus", "custom-opus", "pinned"),
                                   ("sonnet", "claude-sonnet-5-6", "bundled")):
            with self.subTest(role=role):
                self.assertEqual(config["models"][role]["model"], slug)
                self.assertEqual(config["models"][role]["source"], source)

    def test_advisory_uses_catalog_neon(self):
        for args in (("verify", "--scope", "design"),
                     ("dispute", "--reviewer", "opus", "--issue", "requirements",
                      "--response", "contest", "--evidence", "inconclusive")):
            with self.subTest(args=args):
                result = self.cli(*args, "--author", "sol", "--available-models", "neon",
                                  "--catalog", "antigravity:gemini-5-neon")
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertEqual(plan["target"]["model"], "gemini-5-neon")
                self.assertEqual(plan["model_updates"], {"neon": {"from": "gemini-4-neon", "to": "gemini-5-neon"}})

    def test_catalog_does_not_confirm_neon_availability(self):
        result = self.cli("verify", "--scope", "design", "--author", "sol",
                          "--catalog", "antigravity:gemini-5-neon")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["advisory_unavailable"], "neon_not_confirmed")

    def test_pinned_nondefault_neon_stays_unconfirmed(self):
        result = self.cli("verify", "--scope", "design", "--author", "sol", "--available-models", "neon",
                          "--catalog", "antigravity:gemini-5-neon", config={"models": {"neon": "gemini-5-neon"}})
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["advisory_unavailable"], "neon_identity_unconfirmed")
        self.assertNotIn("target", plan)


if __name__ == "__main__":
    unittest.main()
