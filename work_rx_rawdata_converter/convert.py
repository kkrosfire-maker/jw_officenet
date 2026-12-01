"""처방 rawdata 정리 (1단계, 화면 없음).

  python -X utf8 convert.py <원본.xlsx> [--master 담당자파일] [--save | --out 결과파일]

반영 전에 보는 요약(처방월·병원 수·줄 수·총금액)과 확인이 필요한 것을 출력한다.
정리 엑셀은 요청할 때만 만든다: --save 는 바탕화면, --out 은 지정한 위치. 둘 다 없으면 아무것도 저장하지 않는다.
"""
import argparse
import sys
from pathlib import Path

import managers
import reader
import result


def main(argv=None):
    ap = argparse.ArgumentParser(description="처방 rawdata 정리·담당자 연결")
    ap.add_argument("raw", help="받은 원본 엑셀")
    ap.add_argument("--master", help="담당자 기준 파일 (기본: 이 폴더의 담당자_기준.xlsx)")
    ap.add_argument("--save", action="store_true", help="정리 엑셀을 바탕화면\\처방정리_(yymmdd).xlsx 로 저장")
    ap.add_argument("--out", help="정리 엑셀을 이 위치에 저장")
    a = ap.parse_args(argv)
    try:
        raw = reader.read(a.raw)
        book = managers.load(a.master or managers.MASTER)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    linked = managers.link(raw.lines, book)

    print(f"원본: {raw.path.name} (시트 {raw.sheet})\n담당자: {book.path.name} — 거래처 {len(book.clients)}곳\n")
    print(f"{'처방월':<8} {'병원':>4} {'줄':>6} {'총금액':>14}")
    for month, hos, n, amt in result.monthly(linked):
        print(f"{month:<10} {hos:>4} {n:>6} {amt:>16,.0f}")
    found = result.checks(raw, linked, book)
    print(f"\n확인 필요 {len(found)}건" if found else "\n확인할 것 없음")
    for kind, what, n, amt in found:
        print(f"  [{kind}] {what}" + (f" — {n}줄" if n else "") + (f" {amt:,.0f}원" if amt is not None else ""))
    for sheet_name, raw_name in managers.renamed(raw.lines, book):
        print(f"  (참고) 이름 표기 다름, 사업자번호로 연결: 시트 '{sheet_name}' / 원본 '{raw_name}'")

    if a.save or a.out:
        out = Path(a.out) if a.out else result.free_path(Path.home() / "Desktop")
        try:
            result.write(out, raw, linked, book)
        except OSError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
