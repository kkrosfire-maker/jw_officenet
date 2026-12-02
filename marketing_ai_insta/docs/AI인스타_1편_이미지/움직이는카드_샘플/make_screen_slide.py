"""실제 화면 캡처로 '컴퓨터 쓰는' 느낌의 슬라이드 MP4 (비용 없음: Pillow + ffmpeg)
- 카메라가 입력창을 확대해서 글자가 써지는 위치를 따라감 → 반복 조건 형광펜 → 전체 보기 → 답변 표가 나타남
"""
import subprocess, os, math
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

D = "/tmp/claude-tool-results/93620c46-192d-5923-a5ef-aca4d26d552b/mcp-claude-in-chrome-blob-"
SHOTS = [D + s for s in ["1795755896408-h7v36h-194d5544.png", "1795755896408-oz9og7-a25552d9.png",
                         "1795755896408-ka7gc5-467730c2.png", "1795755896408-oec43t-4e153693.png",
                         "1795755896408-nuquk8-17563b77.png", "1795755896408-s2u2to-d8a4056d.png",
                         "1795755896409-mypfvx-a1528901.png"]]
RULE_FROM = 3   # 이 캡처 이후에 입력된 글자 = "표로, 3줄 이내로, 존댓말로 정리해줘"
ANSWER = D + "1795755912704-qsve6v-5bdf4a76.png"
OUT = "/home/claude/motion/part2_slide02.mp4"

W, H, FPS = 1080, 1350, 30
NAVY, BLUE, GRAY, WHITE = (22, 36, 71), (47, 111, 222), (95, 102, 118), (255, 255, 255)
STAGE_BG = (232, 235, 242)
FD = "/usr/share/fonts/opentype/noto/"
F = lambda w, s: ImageFont.truetype(FD + f"NotoSansCJK-{w}.ttc", s, index=1)
TOP = 760
CARD = (40, 150, W - 40, TOP - 40)
LINE_H = 25  # 입력창 한 줄 높이(px, 캡처 기준)


def ease(t):
    t = max(0.0, min(1.0, t)); return 0.5 - 0.5 * math.cos(math.pi * t)


def diff_mask(a, b):
    return (np.abs(np.asarray(a, int) - np.asarray(b, int)).sum(axis=2) > 60)


def typing(a, b, steps):
    """바뀐 글자 픽셀을 줄 순서·왼쪽부터 드러내고, 매 프레임 커서 x 위치도 돌려줌"""
    B = np.asarray(b)
    full = diff_mask(a, b)
    text_area = np.zeros_like(full); text_area[:66, :645] = True
    A = np.where((full & ~text_area)[..., None], B, np.asarray(a))  # 버튼 등은 바로 바뀜
    m = full & text_area
    m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
    hh, ww = m.shape
    key = (np.arange(hh)[:, None] // LINE_H) * 10000 + np.arange(ww)[None, :]
    keys = np.sort(key[m])
    out = []
    for s in range(1, steps + 1):
        lim = keys[min(len(keys) - 1, int(len(keys) * s / steps) - 1)] if len(keys) else -1
        show = m & (key <= lim)
        C = np.where(show[..., None], B, A)
        cx = (lim % 10000) if lim >= 0 else 0
        cx = cx - 90  # 커서보다 조금 왼쪽을 화면 중심으로 (읽은 글자가 보이게)
        out.append((Image.fromarray(C.astype(np.uint8)), cx))
    return out


def view(img, zoom, cx):
    """img에서 zoom 배율로 cx 중심을 잘라 카드 폭에 맞춤"""
    vw = img.width / zoom
    x0 = max(0, min(img.width - vw, cx - vw / 2))
    crop = img.crop((int(x0), 0, int(x0 + vw), img.height))
    cw = CARD[2] - CARD[0] - 60
    return crop.resize((cw, int(img.height * cw / vw)), Image.LANCZOS)


def frame(content, panel):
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
    card.paste(content, ((card.width - content.width) // 2, 46 + (card.height - 46 - content.height) // 2))
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, card.width - 1, card.height - 1), radius=26, fill=255)
    fr.paste(card, (x0, y0), mask)
    d = ImageDraw.Draw(fr)
    lab, f = "AI 사용 습관 2편", F("Bold", 30)
    lw = d.textlength(lab, font=f)
    d.rounded_rectangle((40, 60, 40 + lw + 44, 116), radius=28, fill=NAVY)
    d.text((62, 88), lab, font=f, fill=WHITE, anchor="lm")
    d.text((W - 40, 88), "2 / 8", font=F("Medium", 28), fill=GRAY, anchor="rm")
    fr.paste(panel, (0, TOP))
    return fr


def make_panel():
    p = Image.new("RGB", (W, H - TOP), WHITE)
    d = ImageDraw.Draw(p)
    d.text((60, 50), "매번 이렇게 쓰고 계신가요?", font=F("Black", 62), fill=NAVY)
    d.text((60, 160), "“표로, 3줄 이내로, 존댓말로…”", font=F("Bold", 40), fill=BLUE)
    d.text((60, 245), "대화를 새로 열 때마다 같은 조건을", font=F("Regular", 36), fill=GRAY)
    d.text((60, 300), "반복해서 쓰고 있다면, 이제 한 번만 알려 주세요.", font=F("Regular", 36), fill=GRAY)
    return p


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    panel = make_panel()
    shots = [Image.open(p).convert("RGB") for p in SHOTS]
    ans = Image.open(ANSWER).convert("RGB")
    ZIN = 1.7
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                             "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT], stdin=subprocess.PIPE)
    put = lambda im: proc.stdin.write(frame(im, panel).tobytes())

    # 1) 빈 입력창
    cam = 0.0
    for _ in range(int(FPS * 0.6)):
        put(view(shots[0], ZIN, cam))
    # 2) 타이핑 + 카메라가 커서를 따라감
    for a, b in zip(shots, shots[1:]):
        for im, cx in typing(a, b, int(FPS * 0.75)):
            cam += (cx - cam) * 0.25
            put(view(im, ZIN, cam))
    last = shots[-1]
    for _ in range(int(FPS * 0.3)):
        put(view(last, ZIN, cam))
    # 3) 반복 조건에 형광펜
    rule = diff_mask(shots[RULE_FROM], last)
    rule = np.asarray(Image.fromarray(rule.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(9))) > 0
    hl = last.copy().convert("RGBA")
    ov = np.zeros((last.height, last.width, 4), np.uint8)
    ov[rule] = (255, 210, 0, 95)
    hl = Image.alpha_composite(hl, Image.fromarray(ov)).convert("RGB")
    # 형광펜을 줄/왼쪽 순서로 칠하기 + 카메라를 뒤로 빼서 전체 보이기
    n = int(FPS * 1.0)
    for s in range(1, n + 1):
        t = s / n
        hh, ww = rule.shape
        key = (np.arange(hh)[:, None] // LINE_H) * 10000 + np.arange(ww)[None, :]
        ks = np.sort(key[rule]); lim = ks[int((len(ks) - 1) * t)]
        show = rule & (key <= lim)
        im = Image.fromarray(np.where(show[..., None], np.asarray(hl), np.asarray(last)).astype(np.uint8))
        z = ZIN + (1.2 - ZIN) * ease(t)
        cam += (last.width * 0.6 - cam) * 0.15
        put(view(im, z, cam))
    for _ in range(int(FPS * 1.0)):
        put(view(hl, 1.2, cam))
    # 4) 답변 화면으로 전환 → 표가 위에서부터 나타남
    table = ans.crop((0, 112, 520, 238))
    a_full = view(table, 1.0, table.width / 2)
    bubble_h = int(a_full.height * 0.30)  # 표 머리글은 먼저 보이고 행이 차례로
    def ans_reveal(t):
        im = a_full.copy()
        y = bubble_h + int((im.height - bubble_h) * ease(t))
        ImageDraw.Draw(im).rectangle((0, y, im.width, im.height), fill=WHITE)
        return im
    prev = frame(view(hl, 1.2, cam), panel)
    k = int(FPS * 0.4)
    for s in range(1, k + 1):
        proc.stdin.write(Image.blend(prev, frame(ans_reveal(0), panel), s / k).tobytes())
    n = int(FPS * 1.3)
    for s in range(1, n + 1):
        put(ans_reveal(s / n))
    end = frame(a_full, panel).tobytes()
    for _ in range(int(FPS * 2.2)):
        proc.stdin.write(end)
    proc.stdin.close(); proc.wait()
    print(OUT)


if __name__ == "__main__":
    main()
