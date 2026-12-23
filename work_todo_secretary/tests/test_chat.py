import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chat
import history


class ChatTest(unittest.TestCase):
    def test_todo_request(self):
        for s in ("오늘 할일 보여줘", "오늘의 할 일 알려주세요", "남은 일 뭐야?", "할 일"):
            self.assertTrue(chat.is_todo_request(s), s)
        for s in ("할 일 관리 잘하는 법 알려줘", "오늘 날씨 알려줘", "일 잘하는 법"):
            self.assertFalse(chat.is_todo_request(s), s)

    def test_clean_drops_sources(self):
        self.assertEqual(chat.clean("**맑음**이야.\n\n출처:\n- [뉴스](https://a.com/1)"), "맑음이야.")
        self.assertEqual(chat.clean("[날씨누리](https://weather.go.kr) 참고"), "날씨누리 참고")

    def test_app_link_encodes_question(self):
        self.assertEqual(chat.app_link("a b&c?"), "claude://claude.ai/new?q=a%20b%26c%3F")

    def test_history_keeps_recent(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "data", "history.json")
            self.assertEqual(history.load(path), [])
            for i in range(history.KEEP + 2):
                history.add(path, f"q{i}", "a")
            rows = history.load(path)
            self.assertEqual((len(rows), rows[0]["q"]), (history.KEEP, "q2"))

    def test_prompt_keeps_recent_history(self):
        self.assertEqual(chat.build_prompt([], "안녕"), "안녕")
        p = chat.build_prompt([(f"q{i}", f"a{i}") for i in range(10)], "다음")
        self.assertNotIn("q3", p)
        self.assertIn("q4", p)
        self.assertTrue(p.endswith("이어지는 질문: 다음"))


if __name__ == "__main__":
    unittest.main()
