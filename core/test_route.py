import json
from pathlib import Path
import subprocess
import sys
import unittest
from route import route


class Routing(unittest.TestCase):
    def test_explicit_modes(self):
        for kind in ("tiny", "repeat", "feature", "complex", "risk", "docs"):
            with self.subTest(kind=kind):
                self.assertNotIn("review", route(kind, mode="team"))
                r = route(kind, mode="check")
                self.assertNotIn("runtimeMode", r["review"])  # supervision only when the user asks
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
        self.assertEqual(r["target"]["options"], {"reasoningEffort": "low"})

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
        r = route("complex", level="xhigh")
        self.assertEqual(r["target"]["options"], {"effort": "xhigh"})
        self.assertEqual(r["review"]["target"]["model"], "gpt-6.3-astra")
        self.assertEqual(r["review"]["author"], "fable")

    def test_actual_author_selects_reviewer(self):
        r = route("complex", author="astra", mode="check")
        self.assertEqual(r["target"], route("complex", mode="check")["target"])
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
        output = subprocess.check_output([
            sys.executable, "-B", str(Path(__file__).with_name("route.py")),
            "repeat", "--worker", "sol", "--git", "--review-level", "high",
        ])
        r = json.loads(output)
        self.assertEqual(r["target"]["options"], {"reasoningEffort": "low"})
        self.assertEqual(r["review"]["target"]["options"], {"effort": "high"})

    def test_author_cli(self):
        output = subprocess.check_output([
            sys.executable, "-B", str(Path(__file__).with_name("route.py")),
            "tiny", "--author", "sonnet", "--review",
        ])
        r = json.loads(output)
        self.assertEqual(r["review"]["target"]["providerInstanceId"], "codex")
        self.assertEqual(r["review"]["author"], "sonnet")


if __name__ == "__main__":
    unittest.main(verbosity=2)
