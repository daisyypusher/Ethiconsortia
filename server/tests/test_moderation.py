import unittest

from app.moderation import BAD_WORDS, _censor, _suspicious


class ModerationRuleTests(unittest.TestCase):
    def test_profanity_is_censored_case_insensitively(self):
        censored, flagged = _censor("That is SHIT.", set(BAD_WORDS))
        self.assertTrue(flagged)
        self.assertEqual(censored, "That is ****.")

    def test_word_boundaries_avoid_partial_matches(self):
        censored, flagged = _censor("class assignment", {"ass"})
        self.assertFalse(flagged)
        self.assertEqual(censored, "class assignment")

    def test_longer_filipino_phrase_is_matched_before_shorter_word(self):
        censored, flagged = _censor("Putang ina mo", set(BAD_WORDS))
        self.assertTrue(flagged)
        self.assertTrue(censored.startswith("**********"))

    def test_suspicious_phrase_is_detected(self):
        self.assertTrue(_suspicious("I will leak the exam answers"))
        self.assertFalse(_suspicious("The exam schedule is posted"))


if __name__ == "__main__":
    unittest.main()
