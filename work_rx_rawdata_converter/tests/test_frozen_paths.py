"""exe(dist\정산알림.exe)로 실행해도 저장 위치가 임시 폴더가 아니라 원래 프로젝트 폴더인지."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


class FrozenPathTest(unittest.TestCase):
    def test_exe_uses_project_folder(self):
        exe = HERE.parent / "work_settlement_checker" / "dist" / "정산알림.exe"
        with tempfile.TemporaryDirectory() as tmp:        # exe 가 모듈을 풀어 두는 임시 폴더 흉내
            for folder in (HERE, HERE.parent / "work_photo_rename"):
                for src in folder.glob("*.py"):
                    if not (Path(tmp) / src.name).exists():
                        shutil.copy(src, tmp)
            code = (f"import sys; sys.frozen = True; sys.executable = {str(exe)!r}; sys.path.insert(0, {tmp!r})\n"
                    "import reader, managers, total_stats\n"
                    "print(reader.RAW_DIR, managers.MASTER, total_stats.TOTAL_FILE, sep='\\n')")
            run = subprocess.run([sys.executable, "-P", "-X", "utf8", "-c", code], capture_output=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [str(HERE), str(HERE / "담당자_기준.xlsx"),
                                                   str(HERE / "전체통계" / "전체통계_통합.xlsx")])


if __name__ == "__main__":
    unittest.main()
