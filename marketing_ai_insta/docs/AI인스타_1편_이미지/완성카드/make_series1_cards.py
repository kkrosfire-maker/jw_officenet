"""AI 인스타 1편 「Claude Code 만든 사람의 AI 사용 습관 3가지」 카드 8장 합성.
사용법: python3 make_series1_cards.py <그림폴더> <출력폴더>
그림 파일: scene_cover, scene_mistake, scene_ask, scene_plan, scene_review, scene_time, scene_dm (.png)
"""
import sys, os
from PIL import Image, ImageDraw, ImageFont

SRC = sys.argv[1] if len(sys.argv) > 1 else "."
OUT = sys.argv[2] if len(sys.argv) > 2 else "cards"
os.makedirs(OUT, exist_ok=True)

W, H = 1080, 1350
BG = (229, 229, 231)
NAVY = (22, 36, 71)
RED = (238, 72, 62)
GRAY = (110, 116, 130)
WHITE = (255, 255, 255)
FD = "/usr/share/fonts/opentype/noto/"
TOTAL = 8


def F(weight, size):
    return ImageFont.truetype(FD + f"NotoSansCJK-{weight}.ttc", size, index=1)


def scene_bg(name):
    a = Image.open(os.path.join(SRC, name + ".png")).convert("RGB")
    px = [a.getpixel((x, y)) for x in (5, a.width - 6) for y in (5, a.height - 6)]
    return tuple(sorted(c[i] for c in px)[1] for i in range(3))


def base(label, page, scene=None):
    im = Image.new("RGB", (W, H), scene_bg(scene) if scene else BG)
    d = ImageDraw.Draw(im)
    if label:
        f = F("Bold", 30)
        lw = d.textlength(label, font=f)
        d.rounded_rectangle((70, 70, 70 + lw + 44, 126), radius=28, fill=NAVY)
        d.text((92, 98), label, font=f, fill=WHITE, anchor="lm")
    d.text((W - 70, 98), f"{page} / {TOTAL}", font=F("Medium", 28), fill=GRAY, anchor="rm")
    return im, d


def title(d, lines, y=165, size=64, color=NAVY):
    f = F("Black", size)
    for i, ln in enumerate(lines):
        d.text((70, y + i * int(size * 1.32)), ln, font=f, fill=color)


def art(im, name, y, width):
    a = Image.open(os.path.join(SRC, name + ".png")).convert("RGB")
    h = int(a.height * width / a.width)
    a = a.resize((width, h), Image.LANCZOS)
    im.paste(a, ((W - width) // 2, y))
    return y + h


def art_fit(im, name, x0, y0, x1, y1, pad=30):
    """빈 배경만 잘라내고(그림은 자르지 않음) 지정 영역에 맞춰 넣기"""
    from PIL import ImageChops
    a = Image.open(os.path.join(SRC, name + ".png")).convert("RGB")
    bg = Image.new("RGB", a.size, a.getpixel((5, 5)))
    diff = ImageChops.difference(a, bg).convert("L").point(lambda v: 255 if v > 25 else 0)
    l, t, r, b = diff.getbbox()
    a = a.crop((max(0, l - pad), max(0, t - pad), min(a.width, r + pad), min(a.height, b + pad)))
    sc = min((x1 - x0) / a.width, (y1 - y0) / a.height)
    a = a.resize((int(a.width * sc), int(a.height * sc)), Image.LANCZOS)
    im.paste(a, (x0 + (x1 - x0 - a.width) // 2, y0 + (y1 - y0 - a.height) // 2))


def box(d, y0, y1, main, sub=None, main_color=NAVY):
    d.rounded_rectangle((78, y0 + 8, W - 62, y1 + 8), radius=28, fill=(200, 202, 208))
    d.rounded_rectangle((70, y0, W - 70, y1), radius=28, fill=WHITE, outline=NAVY, width=4)
    if sub:
        cy = (y0 + y1) // 2
        d.text((W // 2, cy - 30), main, font=F("Bold", 38), fill=main_color, anchor="mm")
        d.text((W // 2, cy + 32), sub, font=F("Regular", 31), fill=GRAY, anchor="mm")
    else:
        d.text((W // 2, (y0 + y1) // 2), main, font=F("Bold", 38), fill=main_color, anchor="mm")


cards = []

# 1. 표지
im, d = base("AI 사용 습관", 1, "scene_cover")
d.text((70, 165), "Claude Code를 만든 사람이", font=F("Bold", 44), fill=GRAY)
title(d, ["직접 알려준", "AI 사용 습관 3가지"], y=230, size=72)
art(im, "scene_cover", 450, 760)
cards.append(im)

# 2. 흔한 실수
im, d = base("흔한 실수", 2, "scene_mistake")
title(d, ["“이거 다 만들어줘”", "이렇게만 쓰고 계신가요?"])
art(im, "scene_mistake", 360, 760)
box(d, 1150, 1290, "엉뚱한 결과 → 처음부터 다시", None, RED)
cards.append(im)

# 3. 습관 1
im, d = base("습관 ①", 3, "scene_ask")
title(d, ["시키기 전에", "먼저 물어보세요"])
art(im, "scene_ask", 360, 740)
box(d, 1120, 1290, "예) “이 자료에서 중요한 게 뭐야?”", "AI가 뭘 잘하고 못하는지 감이 잡혀요")
cards.append(im)

# 4. 습관 2
im, d = base("습관 ②", 4, "scene_plan")
title(d, ["바로 만들게 하지 말고", "계획부터 받으세요"])
art(im, "scene_plan", 360, 740)
box(d, 1120, 1290, "“시작 전에 계획부터 보여주고 확인받아”", "요청 끝에 이 한 줄만 붙이면 됩니다")
cards.append(im)

# 5. 습관 3
im, d = base("습관 ③", 5, "scene_review")
title(d, ["다 만들면", "스스로 검토하게 하세요"])
art(im, "scene_review", 360, 740)
box(d, 1120, 1290, "“빠진 거 없는지 직접 점검하고 고쳐줘”", "한 번보다 2~3번 고친 결과가 훨씬 좋아요")
cards.append(im)

# 6. 근거
im, d = base("실제 효과", 6, "scene_time")
title(d, ["Anthropic은 이 방식으로", "신입 적응 기간을 줄였어요"], size=58)
art(im, "scene_time", 330, 720)
d.rounded_rectangle((70, 1110, W - 70, 1290), radius=28, fill=NAVY)
d.text((W // 2, 1175), "2~3주  →  2~3일", font=F("Black", 66), fill=WHITE, anchor="mm")
d.text((W // 2, 1250), "Claude Code 개발자 보리스 체르니 발표 내용", font=F("Regular", 28), fill=(200, 208, 225), anchor="mm")
cards.append(im)

# 7. 정리 (저장용)
im, d = base("저장해 두세요", 7, "scene_summary")
title(d, ["AI에게 일 시킬 때", "이 3가지만 기억하세요"])
art_fit(im, "scene_summary", 70, 330, W - 70, 815)
rows = [
    ("1", "먼저 물어보기", "\u201c이 자료에서 중요한 게 뭐야?\u201d"),
    ("2", "계획부터 받기", "\u201c시작 전에 계획부터 보여주고 확인받아\u201d"),
    ("3", "스스로 검토시키기", "\u201c빠진 거 없는지 직접 점검하고 고쳐줘\u201d"),
]
y = 835
for num, head, ex in rows:
    d.rounded_rectangle((78, y + 6, W - 62, y + 135 + 6), radius=24, fill=(200, 202, 208))
    d.rounded_rectangle((70, y, W - 70, y + 135), radius=24, fill=WHITE, outline=NAVY, width=4)
    d.ellipse((100, y + 37, 160, y + 97), fill=NAVY)
    d.text((130, y + 67), num, font=F("Black", 34), fill=WHITE, anchor="mm")
    d.text((185, y + 45), head, font=F("Black", 40), fill=NAVY, anchor="lm")
    d.text((185, y + 98), ex, font=F("Regular", 29), fill=GRAY, anchor="lm")
    y += 152
cards.append(im)

# 8. CTA
im, d = base("", 8, "scene_dm")
title(d, ["댓글에 “습관” 남기면", "바로 쓰는 요청 문장을", "DM으로 보내드려요"], size=62)
art(im, "scene_dm", 430, 680)
d.text((W // 2, 1290), "출처: Anthropic 보리스 체르니 발표를 일반 업무에 맞게 정리", font=F("Regular", 26), fill=GRAY, anchor="mm")
cards.append(im)

for i, c in enumerate(cards, 1):
    p = os.path.join(OUT, f"card_{i:02d}.png")
    c.save(p)
    print(p)
