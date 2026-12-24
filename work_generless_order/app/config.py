"""경로/설정 관리."""
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller onefile로 빌드된 경우 __file__은 매 실행마다 새로 만들어지는
    # 임시 압축해제 폴더를 가리켜서, 그 안에 DB를 두면 재실행할 때마다
    # 마스터 DB가 초기화되고 별칭/가격수정 이력이 사라진다.
    # exe 파일이 실제로 위치한 폴더를 기준으로 삼아야 데이터가 영구 보존된다.
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "generless.db"
# 예전 철자로 만든 DB. 남아 있으면 처음 실행할 때 새 이름으로 바꾼다.
OLD_DB_PATH = DATA_DIR / "genelis.db"
EXPORT_DIR = DATA_DIR / "exports"
# 저장할 때마다 전체 주문 이력으로 새로 만드는 기록 엑셀
ORDER_LOG_XLSX = DATA_DIR / "주문기록.xlsx"

# 한 달에 주문할 수 있는 낱개 수량(마스터의 '항목' 분류 기준).
# 주문 화면의 수량은 박스 단위라서 PIECES_PER_BOX를 곱해 낱개로 바꿔 비교한다.
COUNTED_CATEGORIES = ("니들", "시린지")  # 낱개 수로 환산해 기록하는 항목
PIECES_PER_BOX = 100

# 최초 실행 시 읽어들이는 기본 마스터 엑셀. 사용자가 교체하면 그 경로를
# settings 테이블(MASTER_PATH_SETTING)에 저장해 이후부터는 그쪽을 쓴다.
SOURCE_MASTER_XLSX = Path(r"C:\Users\JW\Desktop\제너리스연신내점\01.제너리스_주문 최종.xlsx")
SOURCE_MASTER_SHEET = "품목별 단가"
MASTER_PATH_SETTING = "master_xlsx_path"

# 매칭 후보 유사도 임계값
AUTO_MATCH_THRESHOLD = 0.92  # 1등 후보 점수가 이 이상이면 match_type을 "자동확인"으로 기록(후보 개수는 보지 않음)
CANDIDATE_THRESHOLD = 0.45   # 이 이상만 후보 리스트에 노출
MAX_CANDIDATES = 5
# 검색 결과 정렬: 유사도가 이 폭(%) 구간 안이면 같은 수준으로 보고 최근 출고일 순
SIMILARITY_BAND = 5

# 마스터 DB 가격 기준일자가 이만큼(일) 지나면 "가격 확인 필요" 경고
STALE_PRICE_DAYS = 60


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists() and OLD_DB_PATH.exists():
        OLD_DB_PATH.rename(DB_PATH)
