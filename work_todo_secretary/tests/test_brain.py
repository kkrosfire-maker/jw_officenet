import json, os, sys, tempfile, unittest
from datetime import datetime as D, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import brain

HERE = os.path.dirname(os.path.abspath(brain.__file__))
TODO = os.environ.get("TODO_DIR") or brain.find_todo_dir("", HERE)


def task(i, text, due, repeat=None, done=None, date=None):
    return {"id": str(i), "text": text, "date": date or due, "created_at": due + "T09:00:00", "done_at": done, "note": "", "parent": None, "due": due, "repeat": repeat}


class Speak(unittest.TestCase):
    def setUp(self):
        self.now = D(2026, 12, 22, 9, 30)  # 화요일
        self.tasks = [task(1, "밀린 일", "2026-12-16"), task(2, "분리수거", "2026-12-22", "day"), task(3, "주문", "2026-12-22", "week:1", "2026-12-22T09:10:00"),
                      task(4, "리뷰", "2026-12-23", "week:2"), task(5, "정산 안내", "2026-12-26", "month:26"), task(6, "먼 일", "2027-01-01")]
        self.dir = tempfile.mkdtemp()
        os.makedirs(self.dir + "/data")
        with open(TODO + "/ledger.py", encoding="utf-8") as a, open(self.dir + "/ledger.py", "w", encoding="utf-8") as b:
            b.write(a.read())
        self.file = self.dir + "/data/todos.json"
        self.write()
        self.r = brain.TodoReader(self.dir)

    def write(self):
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump({"tasks": self.tasks}, f, ensure_ascii=False)
        os.utime(self.file, (1e9 + len(json.dumps(self.tasks)),) * 2)

    def say(self, kind, now=None):
        self.r.refresh()
        return brain.speech(kind, self.r.tasks(now or self.now), now or self.now)

    def test_morning(self):
        s = self.say("morning")
        self.assertIn("2건", s["title"]); self.assertIn("밀린 일 1건", s["title"])
        self.assertEqual([(l[1], l[2]) for l in s["lines"]], [("밀린 일", "6일 밀림"), ("분리수거", "오늘"), ("리뷰", "내일")])

    def test_next_day_rolls_without_writing(self):
        before = open(self.file, "rb").read()
        s = self.say("lunch", D(2026, 12, 23, 13, 0))  # 할 일 앱을 안 켠 다음 날에도 수요일 루틴이 나온다
        self.assertIn("리뷰", [l[1] for l in s["lines"]])
        self.assertEqual(before, open(self.file, "rb").read())
        self.assertEqual(sorted(os.listdir(self.dir)), ["data", "ledger.py"])

    def test_praise(self):
        self.r.refresh(); ids = {t["id"] for t in self.r.tasks(self.now) if not t["done_at"]}
        self.tasks[1]["done_at"] = "2026-12-22T09:29:00"; self.write(); self.r.refresh()
        self.assertEqual(brain.praise(ids, self.r.tasks(self.now), self.now)["title"], "'분리수거' 완료! 이제 1건 남았어요.")

    def test_check_from_bubble(self):
        line = next(l for l in self.say("ask")["lines"] if l[1] == "분리수거")
        self.assertTrue(self.r.set_done(line[3], True, self.now))
        self.assertNotIn("분리수거", [l[1] for l in self.say("ask")["lines"]])
        self.assertTrue(self.r.set_done(line[3], False, self.now))
        self.assertIn("분리수거", [l[1] for l in self.say("ask")["lines"]])
        self.assertFalse(self.r.set_done("없는 일", True, self.now))

    def test_broken_file_keeps_last(self):
        self.say("ask")
        with open(self.file, "w") as f: f.write("{")
        os.utime(self.file, (5, 5))
        self.assertIn("2건", self.say("ask")["title"])

    def test_all_done(self):
        for t in self.tasks: t["done_at"] = "2026-12-22T09:00:00"
        self.write()
        self.assertIn("모두 끝냈어요", self.say("evening")["title"])


class When(unittest.TestCase):
    def day(self, start, cfg=None, left=True, s=None):
        cfg, s, out = {**brain.DEFAULTS, **(cfg or {})}, s or brain.Scheduler(), []
        t = start
        while t.date() == start.date():
            k = s.due(t, cfg, left)
            if k: out.append((t.strftime("%H:%M"), k))
            t += timedelta(minutes=1)
        return out

    def test_day(self):
        self.assertEqual(self.day(D(2026, 12, 22, 8, 0)), [("09:20", "morning"), ("11:20", "every"), ("13:00", "lunch"), ("15:00", "every"), ("17:30", "evening")])

    def test_late_start_says_only_latest(self):
        self.assertEqual(self.day(D(2026, 12, 22, 14, 0), {"every_min": 0}), [("14:00", "lunch"), ("17:30", "evening")])

    def test_nothing_left_no_nagging(self):
        self.assertEqual([k for _, k in self.day(D(2026, 12, 22, 8, 0), left=False)], ["morning", "lunch", "evening"])

    def test_weekend_quiet_again(self):
        self.assertEqual(self.day(D(2026, 12, 26, 8, 0)), [])
        s = brain.Scheduler(); s.quiet_today(D(2026, 12, 22, 8, 0)); s.again_in(D(2026, 12, 22, 8, 0), 30)
        self.assertEqual(self.day(D(2026, 12, 22, 8, 0), s=s), [("08:30", "again")])
        self.assertTrue(self.day(D(2026, 12, 23, 8, 0), s=s))


if __name__ == "__main__":
    unittest.main()
