from itertools import product
import unittest
from route import dispute_plan

ISSUES = ("style", "implementation", "requirements", "architecture", "security", "data")
RESPONSES = ("pending", "accept", "contest", "unavailable")
EVIDENCE = ("untested", "confirmed", "refuted", "inconclusive")


class Dispute(unittest.TestCase):
    def test_reply_comes_first(self):
        for issue, evidence, mediated in product(ISSUES, EVIDENCE, (False, True)):
            with self.subTest(issue=issue, evidence=evidence, mediated=mediated):
                self.assertEqual(dispute_plan(issue, "pending", evidence, mediated=mediated)["action"], "reply")

    def test_evidence_and_response(self):
        expected = {
            "accept": ("fix", "fix", "dismiss", "fix"),
            "contest": ("test", "fix", "dismiss", "lead"),
            "unavailable": ("test", "fix", "dismiss", "lead"),
        }
        for response, actions in expected.items():
            for evidence, action in zip(EVIDENCE, actions):
                for mediated in (False, True):
                    with self.subTest(response=response, evidence=evidence, mediated=mediated):
                        self.assertEqual(
                            dispute_plan("implementation", response, evidence, mediated=mediated)["action"], action)

    def test_inconclusive(self):
        for issue, response in product(ISSUES, ("contest", "unavailable")):
            for severity, repeated in product(("normal", "major"), (False, True)):
                with self.subTest(issue=issue, response=response, severity=severity, repeated=repeated):
                    flags = {"severity": severity, "repeated": repeated}
                    minor = severity == "normal" and (issue == "style" or (issue == "implementation" and not repeated))
                    self.assertEqual(dispute_plan(issue, response, "inconclusive", **flags)["action"],
                                     "lead" if minor else "mediate")
                    after = dispute_plan(issue, response, "inconclusive", mediated=True, **flags)
                    self.assertEqual((after["action"], after["reason"]), ("lead", "already_mediated"))

    def test_blocked_until_dismissed(self):
        for issue, response, evidence, severity, mediated in product(
                ISSUES, RESPONSES, EVIDENCE, ("normal", "major"), (False, True)):
            with self.subTest(issue=issue, response=response, evidence=evidence,
                              severity=severity, mediated=mediated):
                important = severity == "major" or issue in ("security", "data")
                dismissed = response != "pending" and evidence == "refuted"
                plan = dispute_plan(issue, response, evidence, severity=severity, mediated=mediated)
                self.assertIs(plan["blocked"], important and not dismissed)

    def test_invalid_values(self):
        valid = {"issue": "style", "response": "contest", "evidence": "untested"}
        for bad in ({"issue": "typo"}, {"response": None}, {"evidence": ["confirmed"]},
                    {"severity": "minor"}, {"repeated": "no"}, {"mediated": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dispute_plan(**(valid | bad))


if __name__ == "__main__":
    unittest.main()
