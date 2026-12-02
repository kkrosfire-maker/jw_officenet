"""움직이는 카드 슬라이드(MP4) 만들기 — 위: 살짝 움직이는 그림 / 아래: 글 영역
사용법: python3 make_motion_slide.py  (아래 SLIDE 설정만 바꿔서 사용)
비용 없음: Python(Pillow) + ffmpeg
"""
import math, subprocess, os
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SEC = 1080, 1350, 30, 6
NAVY, BLUE, GRAY, WHITE = (22, 36, 71), (47, 111, 222), (95, 102, 118), (255, 255, 255)
FD = "/usr/share/fonts/opentype/noto/"
F = lambda w, s: ImageFont.truetype(FD + f"NotoSansCJK-{w}.ttc", s, index=1)

SLIDE = dict(
    scene="/home/claude/scenes/scene_ask.png",
    label="AI 사용 습관",
    num="1",
    head="시키기 전에 먼저 물어보세요",
    lead="예) “이 자료에서 중요한 게 뭐야?”",
    body=["질문부터 하면 AI가 뭘 잘하고", "뭘 못하는지 감이 잡혀요."],
    out="/home/claude/motion/slide_03.mp4",
)
TOP = 720  # 그림 영역 높이

def ease(t):  # 0~1 → 부드러운 곡선
    return 0.5 - 0.5 * math.cos(math.pi * t)

def render(s):
    os.makedirs(os.path.dirname(s["out"]), exist_ok=True)
    src = Image.open(s["scene"]).convert("RGB")
    bg = src.getpixel((5, 5))
    # 그림을 그림 영역에 맞추기 (잘림 없이)
    # 빈 배경만 잘라내고(그림은 안 자름) 그림 영역에 크게 맞추기
    from PIL import ImageChops
    diff = ImageChops.difference(src, Image.new("RGB", src.size, bg)).convert("L").point(lambda v: 255 if v > 25 else 0)
    l, t_, r, b = diff.getbbox(); pad = 30
    src = src.crop((max(0, l - pad), max(0, t_ - pad), min(src.width, r + pad), min(src.height, b + pad)))
    sc = min((W - 120) / src.width, (TOP - 150) / src.height)
    art = src.resize((int(src.width * sc), int(src.height * sc)), Image.LANCZOS)

    # 글 영역(정적) 미리 그리기
    panel = Image.new("RGB", (W, H - TOP), WHITE)
    d = ImageDraw.Draw(panel)
    d.ellipse((70, 60, 140, 130), fill=NAVY)
    d.text((105, 95), s["num"], font=F("Black", 40), fill=WHITE, anchor="mm")
    d.text((70, 165), s["head"], font=F("Black", 62), fill=NAVY)
    d.text((70, 280), s["lead"], font=F("Bold", 38), fill=BLUE)
    for i, ln in enumerate(s["body"]):
        d.text((70, 355 + i * 56), ln, font=F("Regular", 36), fill=GRAY)

    lab_f = F("Bold", 30)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", s["out"]]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = FPS * SEC
    for f in range(n):
        t = f / n
        z = 1.0 + 0.06 * ease(t * 2 if t < 0.5 else 2 - t * 2)  # 천천히 확대 후 원위치 (끊김 없는 반복)
        bob = 8 * math.sin(2 * math.pi * t * 2)                 # 위아래로 살짝 둥실
        frame = Image.new("RGB", (W, H), bg)
        aw, ah = int(art.width * z), int(art.height * z)
        a = art.resize((aw, ah), Image.BILINEAR)
        frame.paste(a, ((W - aw) // 2, (TOP - ah) // 2 + int(bob) + 30))
        # 라벨
        fd = ImageDraw.Draw(frame)
        lw = fd.textlength(s["label"], font=lab_f)
        fd.rounded_rectangle((60, 50, 60 + lw + 44, 106), radius=28, fill=NAVY)
        fd.text((82, 78), s["label"], font=lab_f, fill=WHITE, anchor="lm")
        frame.paste(panel, (0, TOP))
        # 그림과 글 영역 경계 부드럽게
        fd.rounded_rectangle((0, TOP - 30, W, TOP + 30), radius=30, fill=WHITE)
        p.stdin.write(frame.tobytes())
    p.stdin.close(); p.wait()
    print(s["out"])

if __name__ == "__main__":
    render(SLIDE)
