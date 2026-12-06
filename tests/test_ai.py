import unittest

from app import ai


class PreviewBoundaryTest(unittest.TestCase):
    def test_preview_keeps_tail_and_digest_matches_exact_messages(self):
        tail = "TAIL-MUST-BE-VISIBLE-" + "q" * 80
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "x" * 5000 + "\n" + tail},
        ]
        preview = ai.preview_messages(messages)
        self.assertIn(tail, preview)
        self.assertNotIn("预览截断", preview)
        self.assertEqual(ai.messages_digest(messages), ai.messages_digest(messages))
        modified = [dict(message) for message in messages]
        modified[1]["content"] += "!"
        self.assertNotEqual(ai.messages_digest(messages), ai.messages_digest(modified))


if __name__ == "__main__":
    unittest.main()
