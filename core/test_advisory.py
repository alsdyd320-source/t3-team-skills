import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Advisory(unittest.TestCase):
    def cli(self, command, *, config=None, error=False):
        with tempfile.TemporaryDirectory() as home:
            if config is not None:
                path = Path(home) / ".config/t3-team/config.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(config))
            result = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("route.py")), *command.split()],
                capture_output=True, text=True, env=dict(os.environ, HOME=home, USERPROFILE=home))
            if error:
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_one_advisory_after_reply_and_evidence(self):
        cmd = "dispute --author opus --reviewer astra --issue security --available-models neon"
        for flags, action in [("", "reply"), (" --response contest", "test"),
                              (" --response contest --evidence confirmed", "fix"),
                              (" --response contest --evidence refuted", "dismiss"),
                              (" --response contest --evidence inconclusive --mediated", "lead")]:
            plan = self.cli(cmd + flags)
            self.assertEqual(plan["action"], action)
            self.assertNotIn("target", plan)
        plan = self.cli(cmd + " --response contest --evidence inconclusive")
        self.assertEqual(plan["action"], "mediate")
        self.assertTrue(plan["blocked"] and plan["advisory_only"] and plan["read_only"])
        self.assertEqual(plan["final_decision"], "lead")
        self.assertEqual(plan["target"], {"providerInstanceId": "antigravity",
                                         "model": "gemini-4-neon", "options": {}})

    def test_no_substitution_or_self_mediation(self):
        cmd = "dispute --issue data --response contest --evidence inconclusive --author sol --reviewer astra"
        for args, config in [(cmd, None), (cmd + " --available-models sol", None),
                             (cmd + " --available-models neon", {"providers": ["codex"]}),
                             (cmd + " --available-models neon", {"models": {"neon": "other"}}),
                             (cmd.replace("sol", "neon") + " --available-models neon", None)]:
            plan = self.cli(args, config=config)
            self.assertEqual(plan["action"], "lead")
            self.assertIn("advisory_unavailable", plan)
            self.assertTrue(plan["blocked"])
            self.assertNotIn("target", plan)

    def test_previous_participation_excludes_neon(self):
        for command in ("verify --scope design", "dispute --issue requirements --response contest --evidence inconclusive"):
            plan = self.cli(command + " --author opus --reviewer astra --neon-involved --available-models neon")
            self.assertEqual(plan["advisory_unavailable"], "neon_already_involved")
            self.assertNotIn("target", plan)

    def test_supplemental_verification_only(self):
        for scope in ("requirements", "design", "docs"):
            plan = self.cli(f"verify --author sol --scope {scope} --available-models neon")
            self.assertEqual(plan["action"], "verify")
            self.assertTrue(plan["advisory_only"])
        self.cli("verify --author sol --scope code", error=True)
        self.cli("dispute --issue data --author sol", error=True)
        self.cli("dispute --issue bogus --author sol --reviewer sonnet", error=True)
        self.cli("feature --worker neon", error=True)
        self.cli("risk --review-only --author astra --reviewer neon", error=True)
