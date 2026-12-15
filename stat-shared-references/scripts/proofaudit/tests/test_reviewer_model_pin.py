"""The reviewer-model pin: new reviews use review_fixed.model; reviews already accepted
under a legacy pin stay valid, so switching the pin does not invalidate existing audits."""
import unittest

try:
    import common  # noqa: F401  (sets sys.path when run as a script)
except ImportError:
    from . import common  # noqa: F401

from proofaudit import schemas
from proofaudit.registry import ENUMS

MSG = "accepted review must be"


def _accepted_call(model, reasoning="medium"):
    return {"state": "RETURNED", "acceptance_status": "accepted", "model": model, "reasoning": reasoning}


def _pin_errors(model, reasoning="medium"):
    return [e for e in schemas.validate_review_call(_accepted_call(model, reasoning)) if MSG in e]


class ReviewerModelPinTests(unittest.TestCase):
    def test_current_pin(self):
        self.assertEqual(ENUMS["review_fixed"]["model"], "gpt-6.3-astra")
        self.assertEqual(ENUMS["review_fixed"]["reasoning"], "medium")
        self.assertEqual(_pin_errors("gpt-6.3-astra"), [])

    def test_legacy_accepted_model_still_valid(self):
        for m in ("gpt-6.2-sol", "gpt-5.6-sol"):
            self.assertIn(m, ENUMS["review_legacy_accepted_models"])
            self.assertEqual(_pin_errors(m, reasoning="xhigh"), [])
        self.assertTrue(_pin_errors("gpt-6.2-sol", reasoning="medium"))

    def test_legacy_pin_pair_still_valid(self):
        self.assertIn(["gpt-6.3-astra", "xhigh"], ENUMS["review_legacy_accepted_pins"])
        self.assertEqual(_pin_errors("gpt-6.3-astra", reasoning="xhigh"), [])
        self.assertTrue(schemas.pin_accepted("gpt-6.3-astra", "xhigh"))

    def test_other_models_and_wrong_effort_rejected(self):
        self.assertTrue(_pin_errors("gpt-5.6"))
        self.assertTrue(_pin_errors("gpt-6.3-astra", reasoning="high"))
        self.assertTrue(_pin_errors("gpt-5.6-sol", reasoning="medium"))
        self.assertFalse(schemas.pin_accepted("gpt-6.3-astra", "high"))


if __name__ == "__main__":
    unittest.main()
