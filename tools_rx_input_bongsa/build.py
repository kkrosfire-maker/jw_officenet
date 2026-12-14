"""실행파일 만들기: python build.py  → dist/진료기록.exe (dist/data 의 환자 자료는 건드리지 않는다)"""
import sys

import PyInstaller.__main__

PyInstaller.__main__.run([
    "main.py", "--name", "진료기록", "--onefile", "--noconsole", "--noconfirm", "--distpath", sys.argv[1] if len(sys.argv) > 1 else "dist",
    "--add-data", "static;static",
    "--add-data", "인천의료사회봉사회 진료기록부.docx;.",
    "--collect-data", "docx",
    "--hidden-import", "win32com.client", "--hidden-import", "pythoncom",
])
