"""할 일 앱과 비서가 같은 파일을 함께 쓸 때."""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ledger import JsonStore, Ledger  # noqa: E402


class Shared(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "data", "todos.json")

    def open(self):
        return Ledger(JsonStore(self.path))

    def test_other_writers_check_survives(self):
        app = self.open()
        app.add("견적서")
        other = self.open()
        tid = other.tasks[0]["id"]
        other.set_done(tid, True)
        app.add("새 일")  # 앱은 옛 목록을 들고 있었다
        done = {t["text"]: bool(t["done_at"]) for t in self.open().tasks}
        self.assertEqual(done, {"견적서": True, "새 일": False})

    def test_set_done_twice_keeps_first_time(self):
        lg = self.open()
        lg.add("a")
        tid = lg.tasks[0]["id"]
        lg.set_done(tid, True)
        first = lg.tasks[0]["done_at"]
        lg.set_done(tid, True)
        self.assertEqual(lg.tasks[0]["done_at"], first)

    def test_simultaneous_writes_lose_nothing(self):
        self.open()
        work = lambda n: [self.open().add(f"{n}-{i}") for i in range(20)]
        threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.open().tasks), 80)

    def test_broken_file_is_kept_aside(self):
        self.open().add("a")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(self.open().tasks, [])
        self.assertTrue([n for n in os.listdir(os.path.dirname(self.path)) if ".broken_" in n])


if __name__ == "__main__":
    unittest.main()
