"""저장 모듈 — 사진 한 장을 저장하는 순서를 한곳에 둔다 (한 장 저장·전체 저장이 같은 길을 쓴다).

  문구 만들기 → 최근 제약사 표기 기억 → 문구·박스(·정산불가 도장) 그리기 → 겹치지 않는 이름으로 JPG 저장
  → 지웠던 제약사 복귀 → 장부(엑셀)에 입력완료/정산불가 반영 맡기기
물어보기(통계기간 경고·저장 폴더 지정)와 메시지창은 화면(main)의 몫이다.
"""
import datetime
from collections import namedtuple
from pathlib import Path

import labeling
import ledger as ledger_mod
import rxmonth
from names import hospital_key, norm

SaveResult = namedtuple("SaveResult", "path excel")     # path: 저장한 JPG 경로, excel: 장부 반영 상태 문구


def save_photo(img, source_path, hospital, pharma, rects, month, *, out_dir, ledger, settings,
               status=ledger_mod.DONE, today=None, note=None, work=None, previous=None,
               replace=None, stamp_baked=False):
    """사진 한 장을 JPG로 저장하고 장부에 반영하도록 맡긴다. month 는 '10월' 같은 처방월.
    note: 엑셀 특이사항 칸에 옮길 글자 (None = 건드리지 않음, "" = 지움). JPG 저장에 실패하면 OSError. 엑셀 반영은 백그라운드라 결과 문구만 돌려준다.
    work/previous: 이번 달·지난달 작업 엑셀(closing.place 가 정함). work 가 없으면 JPG 폴더의 1.통계입력_yymm.xlsx.
    replace: 이미 만든 결과 사진을 고쳐 저장하는 경우 {"path", "hospital", "month", "pharma", "status"} — 새로 저장한 뒤 옛 JPG를 지우고,
             엑셀은 틀린 이름의 줄을 바로잡는다 (이름이 그대로면 엑셀은 건드리지 않는다). stamp_baked: 정산불가 도장이 이미 찍힌 사진."""
    today = today or datetime.date.today()
    label = labeling.build_label(hospital, month, pharma)
    settings.remember_pharma(pharma)
    stamp = ledger_mod.NOSETTLE if status == ledger_mod.NOSETTLE and not stamp_baked else None     # 정산불가는 사진 가운데 빨간 글씨
    result = labeling.render(img, label, rects, stamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = labeling.safe_filename(label)
    if status == ledger_mod.NOSETTLE:      # 정산불가는 이름 맨 앞에 정산불가_ (겹치면 끝에 2, 3 ...) — 이름이 달라 일반 번호 세기에서 빠진다
        stem = ledger_mod.NOSETTLE + "_" + stem
    out = labeling.numbered_path(out_dir, stem, ".jpg")
    if not labeling.save_jpg(result, out):
        raise OSError("JPG 인코딩 실패")
    old = None
    if replace:
        out = _replace_old(Path(replace["path"]), out, out_dir, stem + ".jpg")
        old = (replace.get("hospital"), replace.get("month"), replace.get("pharma"))
        same = (old[0] and old[1] and old[2] and hospital_key(old[0]) == hospital_key(hospital)
                and rxmonth.same(old[1], month) and norm(old[2]) == norm(pharma))
        if not all(old):
            old = None                                   # 옛 이름을 모르면 보통 저장처럼 새 줄 반영
        elif same and replace.get("status") == status:
            settings.unhide_pharma(hospital, pharma)
            return SaveResult(out, "옛 파일을 새로 저장함 (이름이 같아 엑셀은 그대로)")
    work = work or ledger_mod.work_excel_path(out_dir, today)
    return SaveResult(out, _record(source_path, hospital, pharma, month, status, (work, previous), ledger, settings, today, note, old))


def _replace_old(old_path, out, out_dir, plain_name):
    """새 JPG 저장이 끝난 뒤 옛 JPG를 지운다. 이름이 같았다면 번호('2')가 붙지 않도록 옛 이름으로 되돌린다. 최종 경로를 돌려준다."""
    try:
        if old_path.exists() and old_path != out:
            old_path.unlink()
    except OSError:
        return out
    plain = Path(out_dir) / plain_name
    if out != plain and not plain.exists():
        try:
            out.rename(plain)
            return plain
        except OSError:
            pass
    return out


def _record(source_path, hospital, pharma, month, status, excel, ledger, settings, today, note=None, old=None):
    if not ledger.master:
        return "엑셀 미연결"
    ledger.set_work_path(*excel)
    settings.unhide_pharma(hospital, pharma)                 # 지웠던 제약사를 다시 저장하면 목록에 복귀
    m = rxmonth.parse(month)
    if not ledger.record_done(source_path, hospital, month, rxmonth.year_for(m, today), pharma,
                              rxmonth.label(today.month), status, note, old):
        return "엑셀: 이미 반영됨"
    return "엑셀 반영 중…"
