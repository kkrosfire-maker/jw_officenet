"""1편 「AI 사용 습관 3가지」 — 실제 클로드 화면으로 만든 움직이는 슬라이드 8장 (MP4)
비용 없음: Pillow + numpy + ffmpeg
"""
import subprocess, os, math
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

CAP = "/home/claude/caps"
OUTDIR = "/home/claude/series1_video"
W, H, FPS = 1080, 1350, 30
NAVY, BLUE, GRAY, WHITE, RED = (22, 36, 71), (47, 111, 222), (95, 102, 118), (255, 255, 255), (232, 80, 64)
STAGE_BG = (232, 235, 242)
YELLOW = (255, 214, 0, 105)
FD = "/usr/share/fonts/opentype/noto/"
F = lambda w, s: ImageFont.truetype(FD + f"NotoSansCJK-{w}.ttc", s, index=1)
TOP = 760
CARD = (40, 150, W - 40, TOP - 40)
INNER_W = CARD[2] - CARD[0] - 60
INNER_H = CARD[3] - CARD[1] - 46 - 30
TOTAL = 8


def ease(t):
    t = max(0.0, min(1.0, t)); return 0.5 - 0.5 * math.cos(math.pi * t)


# ---------- 화면 처리 ----------
def diff_mask(a, b, thr=60):
    return np.abs(np.asarray(a, int) - np.asarray(b, int)).sum(axis=2) > thr


def line_of_rows(mask):
    """글자 있는 줄 묶음 → 각 행의 줄 번호(-1은 빈 행), 줄별 (위,아래)"""
    rows = mask.any(axis=1)
    idx = -np.ones(len(rows), int); lines = []; cur = None
    for y, r in enumerate(rows):
        if r and cur is None:
            cur = y
        if (not r) and cur is not None:
            if y - cur >= 3:
                lines.append((cur, y - 1))
            cur = None
    if cur is not None:
        lines.append((cur, len(rows) - 1))
    # 줄 사이 빈칸도 가까운 줄로 배정
    for y in range(len(rows)):
        best = min(range(len(lines)), key=lambda i: 0 if lines[i][0] <= y <= lines[i][1] else min(abs(y - lines[i][0]), abs(y - lines[i][1])))
        idx[y] = best
    return idx, lines


def typing(a, b, steps, text_area, line_idx, first=False):
    if first:  # 안내 문구(placeholder)는 첫 글자 입력과 함께 사라지게
        a = a.copy(); y0, y1, x0, x1 = text_area
        ImageDraw.Draw(a).rectangle((x0 + 14, y0 + 6, x1, y1), fill=WHITE)
    B = np.asarray(b)
    full = diff_mask(a, b)
    ta = np.zeros_like(full); y0, y1, x0, x1 = text_area; ta[y0:y1, x0:x1] = True
    A = np.where((full & ~ta)[..., None], B, np.asarray(a))
    m = full & ta
    m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
    hh, ww = m.shape
    key = line_idx[:, None] * 10000 + np.arange(ww)[None, :]
    ks = np.sort(key[m]); out = []
    for s in range(1, steps + 1):
        lim = ks[min(len(ks) - 1, int(len(ks) * s / steps) - 1)] if len(ks) else -1
        show = m & (key <= lim)
        out.append((Image.fromarray(np.where(show[..., None], B, A).astype(np.uint8)), (lim % 10000) - 90 if lim >= 0 else 0))
    return out


def band_rects(mask, line_idx, lines, pad=4):
    """형광펜용: 줄마다 곧은 사각형 (x 범위 = 그 줄에서 바뀐 글자 범위)"""
    rects = []
    for i, (t, b) in enumerate(lines):
        sub = mask[t:b + 1]
        cols = np.nonzero(sub.any(axis=0))[0]
        if len(cols):
            rects.append((cols[0] - pad, t - pad, cols[-1] + pad, b + pad))
    return rects


def draw_hl(img, rects, t):
    """rects를 줄 순서·왼쪽부터 t(0~1)만큼 칠하기"""
    total = sum(r[2] - r[0] for r in rects) or 1
    left = total * t
    im = img.convert("RGBA"); ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    for x0, y0, x1, y1 in rects:
        w = x1 - x0
        if left <= 0:
            break
        d.rounded_rectangle((x0, y0, x0 + min(w, left), y1), radius=4, fill=YELLOW)
        left -= w
    return Image.alpha_composite(im, ov).convert("RGB")


def view(img, z, cx, cy=None, mode="h"):
    vw = img.width / z
    vh = img.height if mode == "h" else img.height / z
    x0 = max(0, min(img.width - vw, cx - vw / 2))
    cy = img.height / 2 if cy is None else cy
    y0 = max(0, min(img.height - vh, cy - vh / 2))
    crop = img.crop((int(x0), int(y0), int(x0 + vw), int(y0 + vh)))
    ow = INNER_W; oh = int(vh * ow / vw)
    if oh > INNER_H:
        oh = INNER_H; ow = int(vw * oh / vh)
    return crop.resize((ow, oh), Image.LANCZOS)


# ---------- 화면 틀 + 글 영역 ----------
def stage(content, panel, page, label="AI 사용 습관"):
    fr = Image.new("RGB", (W, H), STAGE_BG)
    x0, y0, x1, y1 = CARD
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0 + 4, y0 + 14, x1 + 4, y1 + 14), radius=28, fill=(20, 30, 60, 45))
    sh = sh.filter(ImageFilter.GaussianBlur(16)); fr.paste(sh, (0, 0), sh)
    card = Image.new("RGB", (x1 - x0, y1 - y0), WHITE)
    d = ImageDraw.Draw(card)
    d.rectangle((0, 0, card.width, 46), fill=(246, 247, 250))
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        d.ellipse((22 + i * 26, 15, 38 + i * 26, 31), fill=c)
    if content is not None:
        card.paste(content, ((card.width - content.width) // 2, 46 + (card.height - 46 - content.height) // 2))
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, card.width - 1, card.height - 1), radius=26, fill=255)
    fr.paste(card, (x0, y0), mask)
    d = ImageDraw.Draw(fr); f = F("Bold", 30)
    lw = d.textlength(label, font=f)
    d.rounded_rectangle((40, 60, 40 + lw + 44, 116), radius=28, fill=NAVY)
    d.text((62, 88), label, font=f, fill=WHITE, anchor="lm")
    d.text((W - 40, 88), f"{page} / {TOTAL}", font=F("Medium", 28), fill=GRAY, anchor="rm")
    fr.paste(panel, (0, TOP))
    return fr


def panel(num=None, head=(), lead=None, body=(), sub=None, head_size=60):
    p = Image.new("RGB", (W, H - TOP), WHITE)
    d = ImageDraw.Draw(p); y = 75
    if sub:
        d.text((60, y), sub, font=F("Bold", 38), fill=GRAY); y += 62
    x = 60
    if num:
        d.ellipse((60, y + 8, 124, y + 72), fill=NAVY)
        d.text((92, y + 40), num, font=F("Black", 38), fill=WHITE, anchor="mm"); x = 145
    for i, ln in enumerate(head):
        d.text((x if i == 0 else 60, y), ln, font=F("Black", head_size), fill=NAVY); y += int(head_size * 1.3)
    y += 18
    if lead:
        d.text((60, y), lead, font=F("Bold", 42), fill=BLUE); y += 80
    for ln in body:
        d.text((60, y), ln, font=F("Regular", 38), fill=GRAY); y += 58
    return p


class Writer:
    def __init__(self, path):
        self.p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                   "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                                   "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", path], stdin=subprocess.PIPE)
        self.last = None

    def put(self, fr, n=1):
        b = fr.tobytes(); self.last = fr
        for _ in range(n):
            self.p.stdin.write(b)

    def close(self):
        self.p.stdin.close(); self.p.wait()


# ---------- 화면 시연 슬라이드 ----------
def screen_slide(out, page, pnl, shots, text_area, hl_from=None, answer=None, ans_box=None, ans_hl=None, zin=1.7, label="AI 사용 습관"):
    shots = [Image.open(os.path.join(CAP, s)).convert("RGB") for s in shots]
    last = shots[-1]
    allm = diff_mask(shots[0], last)
    ta = np.zeros_like(allm); y0, y1, x0, x1 = text_area; ta[y0:y1, x0:x1] = True
    line_idx, lines = line_of_rows(allm & ta)
    wr = Writer(out); S = lambda c: stage(c, pnl, page, label)
    cam = 0.0
    wr.put(S(view(shots[0], zin, cam)), int(FPS * 0.5))
    for i, (a, b) in enumerate(zip(shots, shots[1:])):
        for im, cx in typing(a, b, int(FPS * 0.7), text_area, line_idx, first=(i == 0)):
            cam += (cx - cam) * 0.25
            wr.put(S(view(im, zin, cam)))
    wr.put(S(view(last, zin, cam)), int(FPS * 0.3))
    final = last
    if hl_from is not None:
        rm = diff_mask(shots[hl_from], last) & ta
        rects = band_rects(rm, line_idx, lines)
        n = int(FPS * 0.9)
        xmax = np.nonzero((allm & ta).any(axis=0))[0].max() + 50
        zout = max(1.0, min(zin, last.width / xmax)); target = xmax / 2
        for s in range(1, n + 1):
            t = s / n
            cam += (target - cam) * 0.2
            wr.put(S(view(draw_hl(last, rects, t), zin + (zout - zin) * ease(t), cam)))
        final = draw_hl(last, rects, 1.0)
        wr.put(S(view(final, zout, target)), int(FPS * 0.7))
    if answer:
        ans = Image.open(os.path.join(CAP, answer)).convert("RGB").crop(ans_box)
        prev = wr.last
        def reveal(t):
            im = ans.copy(); y = int(ans.height * ease(t))
            ImageDraw.Draw(im).rectangle((0, y, im.width, im.height), fill=WHITE); return im
        k = int(FPS * 0.35)
        for s in range(1, k + 1):
            wr.put(Image.blend(prev, S(view(reveal(0.0), 1.0, ans.width / 2, mode="xy")), s / k))
        n = int(FPS * 1.3)
        for s in range(1, n + 1):
            wr.put(S(view(reveal(s / n), 1.0, ans.width / 2, mode="xy")))
        if ans_hl:
            rects = [(r[0] - ans_box[0], r[1] - ans_box[1], r[2] - ans_box[0], r[3] - ans_box[1]) for r in ans_hl]
            cx = np.mean([(r[0] + r[2]) / 2 for r in rects]); cy = np.mean([(r[1] + r[3]) / 2 for r in rects])
            n = int(FPS * 1.3)
            for s in range(1, n + 1):
                t = s / n
                z = 1.0 + 0.3 * ease(t)
                wr.put(S(view(draw_hl(ans, rects, min(1, t * 1.4)), z, ans.width / 2 + (cx - ans.width / 2) * ease(t),
                              ans.height / 2 + (cy - ans.height / 2) * ease(t), mode="xy")))
            wr.put(wr.last, int(FPS * 2.0))
        else:
            wr.put(wr.last, int(FPS * 2.2))
    else:
        wr.put(wr.last, int(FPS * 2.0))
    wr.close(); print(out)


# ---------- 화면 없는 슬라이드 ----------
def stat_slide(out, page, pnl):
    wr = Writer(out)
    def content(t1, t2):
        im = Image.new("RGB", (INNER_W, INNER_H), WHITE); d = ImageDraw.Draw(im)
        cx = INNER_W // 2
        d.text((cx, 70), "Anthropic 신입 개발자 적응 기간", font=F("Bold", 40), fill=GRAY, anchor="mm")
        d.text((cx - 260, 250), "2~3주", font=F("Black", 110), fill=NAVY, anchor="mm")
        if t1 > 0:  # 취소선
            d.line((cx - 400, 255, cx - 400 + 280 * ease(t1), 255), fill=RED, width=10)
        a = ease(t2)
        if a > 0:
            d.text((cx - 10, 250), "→", font=F("Black", 80), fill=GRAY, anchor="mm")
            f = F("Black", int(50 + 60 * a))
            d.text((cx + 250, 250), "2~3일", font=f, fill=BLUE, anchor="mm")
        d.text((cx, 420), "Claude Code를 만든 보리스 체르니 발표 내용", font=F("Regular", 30), fill=GRAY, anchor="mm")
        return im
    S = lambda c: stage(c, pnl, page)
    wr.put(S(content(0, 0)), int(FPS * 0.8))
    n = int(FPS * 0.6)
    for s in range(1, n + 1):
        wr.put(S(content(s / n, 0)))
    for s in range(1, n + 1):
        wr.put(S(content(1, s / n)))
    wr.put(wr.last, int(FPS * 3.0)); wr.close(); print(out)


def cta_slide(out, page, pnl):
    wr = Writer(out)
    word = "습관"
    def content(chars, t_arrow, t_dm):
        im = Image.new("RGB", (INNER_W, INNER_H), WHITE); d = ImageDraw.Draw(im)
        # 댓글 입력창 (일반적인 모양, 특정 앱 화면 아님)
        d.rounded_rectangle((60, 60, INNER_W - 60, 150), radius=45, fill=(244, 245, 248), outline=(220, 223, 230), width=2)
        d.ellipse((80, 75, 140, 135), fill=(205, 212, 226))
        txt = word[:chars]
        d.text((165, 105), txt if txt else "댓글 달기...", font=F("Bold" if txt else "Regular", 40), fill=NAVY if txt else (160, 166, 178), anchor="lm")
        if chars and chars <= len(word):
            tw = d.textlength(txt, font=F("Bold", 40)); d.line((168 + tw, 82, 168 + tw, 128), fill=NAVY, width=3)
        if t_arrow > 0:
            y = 170 + int(90 * ease(t_arrow))
            d.line((INNER_W // 2, 170, INNER_W // 2, y), fill=GRAY, width=6)
            if t_arrow >= 1:
                d.polygon([(INNER_W // 2 - 18, 255), (INNER_W // 2 + 18, 255), (INNER_W // 2, 280)], fill=GRAY)
        if t_dm > 0:
            a = ease(t_dm); x = 60 + int(30 * (1 - a))
            d.rounded_rectangle((x, 300, INNER_W - 60, 470), radius=28, fill=(235, 242, 255))
            d.text((x + 40, 340), "DM 도착", font=F("Black", 40), fill=BLUE)
            d.text((x + 40, 405), "바로 쓰는 요청 문장 3개", font=F("Bold", 36), fill=NAVY)
        return im
    S = lambda c: stage(c, pnl, page)
    wr.put(S(content(0, 0, 0)), int(FPS * 0.6))
    for c in range(1, len(word) + 1):
        wr.put(S(content(c, 0, 0)), int(FPS * 0.35))
    n = int(FPS * 0.5)
    for s in range(1, n + 1):
        wr.put(S(content(len(word) + 1, s / n, 0)))
    for s in range(1, n + 1):
        wr.put(S(content(len(word) + 1, 1, s / n)))
    wr.put(wr.last, int(FPS * 3.0)); wr.close(); print(out)


# ---------- 8장 구성 ----------
NEW = (0, 66, 0, 640)       # 새 대화 입력창의 글자 영역 (y0, y1, x0, x1)
BOTTOM = (8, 62, 0, 720)    # 대화 중 아래 입력창의 글자 영역

if __name__ == "__main__":
    os.makedirs(OUTDIR, exist_ok=True)
    o = lambda n: os.path.join(OUTDIR, f"slide_{n:02d}.mp4")
    A = ["A0.png", "A1.png", "A2.png", "A3.png"]
    screen_slide(o(1), 1, panel(sub="Claude Code를 만든 사람이 직접 알려준", head=("AI 사용 습관 3가지",), head_size=72,
                                body=("AI한테 일 시키기 전에 꼭 보세요",)), A, NEW)
    screen_slide(o(2), 2, panel(head=("“다 만들어줘” 한 줄이면",), lead="AI는 결국 다시 물어봐요",
                                body=("정보 없이 시키면 되묻거나 엉뚱한 결과가 나와요.", "처음부터 다시 하게 되는 이유예요.")),
                 A, NEW, answer="A_ans.png", ans_box=(0, 115, 759, 429), ans_hl=[(16, 131, 745, 154), (16, 156, 318, 179)])
    screen_slide(o(3), 3, panel(num="1", head=("시키기 전에 먼저 물어보세요",), head_size=56,
                                lead="“여기서 내가 놓치기 쉬운 게 뭐야?”",
                                body=("질문부터 하면 AI가 핵심을 먼저 짚어 주고,", "뭘 잘하고 뭘 못하는지 감이 잡혀요.")),
                 ["B0.png", "B1.png", "B2.png", "B3.png", "B4.png", "B5.png", "B6.png"], NEW, hl_from=3,
                 answer="B_ans.png", ans_box=(0, 140, 759, 429), ans_hl=[(16, 152, 332, 176)])
    screen_slide(o(4), 4, panel(num="2", head=("바로 만들게 하지 말고",), head_size=56, lead="“계획부터 보여주고 확인받아”",
                                body=("요청 끝에 이 한 줄만 붙이면", "엉뚱한 방향으로 가기 전에 바로잡을 수 있어요.")),
                 ["C0.png", "C1.png", "C2.png", "C3.png", "C4.png"], NEW, hl_from=1,
                 answer="C_ans.png", ans_box=(0, 120, 759, 453), ans_hl=[(16, 132, 362, 156)])
    screen_slide(o(5), 5, panel(num="3", head=("다 만들면 스스로 검토하게",), head_size=56, lead="“빠진 거 없는지 직접 점검하고 고쳐줘”",
                                body=("AI가 자기 답의 실수를 스스로 찾아 고쳐요.", "한 번보다 2~3번 고친 결과가 훨씬 좋아요.")),
                 ["D0.png", "D1.png", "D2.png", "D3.png", "D4.png"], BOTTOM, hl_from=0,
                 answer="D_ans.png", ans_box=(0, 125, 759, 453), ans_hl=[(16, 130, 345, 160)], zin=2.0)
    stat_slide(o(6), 6, panel(head=("이 방식으로 실제로", "시간이 줄었어요"), head_size=56,
                              body=("코드에 대해 먼저 묻는 것부터 시작하게 했더니", "적응 기간이 확 줄었다고 해요.")))
    screen_slide(o(7), 7, panel(head=("한 문장으로 기억하세요",), head_size=60, lead="요청 끝에 그대로 복사해서 붙이세요",
                                body=("① 먼저 물어보기  ② 계획부터 받기", "③ 스스로 검토시키기")),
                 ["E0.png", "E1.png", "E2.png", "E3.png", "E4.png"], NEW, hl_from=0, label="저장해 두세요")
    cta_slide(o(8), 8, panel(head=("댓글에 “습관” 남기면",), head_size=60, lead="바로 쓰는 요청 문장을 DM으로 보내드려요",
                             body=("출처: Anthropic 보리스 체르니 발표를", "일반 업무에 맞게 정리")))
