"""Рисует анимированную новогоднюю ёлку с игрушками друзей и музыкой."""
import math
import os
import random
import subprocess
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
FONT = str(HERE / "font.ttf")
W, H = 1080, 1350          # размер холста
OUT_W, OUT_H = 864, 1080   # размер видео
FPS, SECONDS = 15, 15.4

# код: (название, цвет неба сверху, снизу, цвет сугроба)
BACKGROUNDS = {
    "night": ("🌌 Синяя ночь", (8, 14, 42), (30, 60, 110), (232, 240, 252)),
    "warm": ("🏮 Тёплый вечер", (40, 14, 20), (150, 70, 35), (255, 232, 214)),
    "park": ("🌇 Золотой парк", (95, 70, 55), (210, 145, 75), (255, 244, 225)),
    "city": ("🌆 Сиреневый город", (30, 38, 95), (150, 100, 160), (235, 228, 250)),
}
TREES = {
    "green": ("🌲 Зелёная", (16, 92, 60)),
    "snow": ("❄️ Заснеженная", (95, 140, 150)),
    "pink": ("🌸 Розовая", (170, 62, 115)),
    "blue": ("💙 Голубая", (24, 80, 135)),
}
BALLS = {
    "red": ("🔴 Красный", (214, 40, 57)), "orange": ("🟠 Оранжевый", (232, 112, 35)),
    "gold": ("🟡 Золотой", (224, 160, 20)), "green": ("🟢 Зелёный", (35, 160, 90)),
    "blue": ("🔵 Синий", (40, 105, 220)), "purple": ("🟣 Фиолетовый", (145, 70, 200)),
    "pink": ("🌸 Розовый", (230, 85, 160)), "black": ("⚫ Чёрный", (35, 35, 48)),
}
SHAPES = {"ball": "⚪ Шарик", "heart": "❤️ Сердце", "star": "⭐ Звезда", "bell": "🔔 Колокольчик"}

# (y, игрушек в ряду, шаг)
ROWS = [(375, 1, 0), (490, 2, 160), (605, 3, 160), (720, 4, 156),
        (835, 5, 152), (950, 6, 148), (1062, 6, 150)]
SLOTS = [(W / 2 + (i - (n - 1) / 2) * step, y + (12 if i % 2 else 0))
         for y, n, step in ROWS for i in range(n)]
CAPACITY = len(SLOTS)


def font(size):
    return ImageFont.truetype(FONT, size)


def clean(label):
    """Оставляет только то, что умеет нарисовать шрифт."""
    return "".join(c for c in label if c.isalnum() or c in " -_.@").strip()[:33]


def star_points(cx, cy, outer, inner):
    pts = []
    for i in range(10):
        r = outer if i % 2 == 0 else inner
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def background(title, bg, tree):
    """Неподвижная часть картинки и координаты лампочек."""
    _, top_c, bottom_c, snow = BACKGROUNDS[bg]
    base = TREES[tree][1]
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top_c, bottom_c)))
    d.ellipse([-200, 1185, 1280, 1600], fill=snow)
    d.rectangle([495, 1100, 585, 1230], fill=(100, 62, 38))
    bulbs = []
    tiers = [(690, 1150, 500), (490, 930, 410), (330, 700, 310), (215, 500, 205)]
    for k, (top, bottom, half) in enumerate(tiers):
        pts = [(540, top), (540 + half, bottom)]
        for i in range(1, 18):
            pts.append((540 + half - i * half / 9, bottom + (26 if i % 2 == 0 else -18)))
        pts.append((540 - half, bottom))
        d.polygon(pts, fill=tuple(min(255, c + k * 11) for c in base))
        d.line([(540 - half, bottom), (540, top), (540 + half, bottom)], fill=(225, 245, 240),
               width=14 if tree == "snow" else 5)
    for y0, half in [(470, 110), (660, 205), (890, 300), (1100, 400)]:
        line = [(540 - half + 2 * half * i / 24, y0 - 45 + 65 * math.sin(math.pi * i / 24)) for i in range(25)]
        d.line(line, fill=(190, 160, 80), width=3)
        bulbs += line[1::2]
    for x, color in [(150, (200, 45, 60)), (265, (45, 100, 190)), (815, (150, 70, 180)), (930, (215, 140, 30))]:
        d.rounded_rectangle([x - 50, 1170, x + 50, 1260], 10, fill=color)
        d.rectangle([x - 9, 1170, x + 9, 1260], fill=(255, 228, 140))
        for dx in (-17, 17):
            d.ellipse([x + dx - 15, 1145, x + dx + 15, 1175], outline=(255, 228, 140), width=7)
    d.text((540, 70), "Кто меня знает лучше?", font=font(56), fill=(255, 224, 120), anchor="mm",
           stroke_width=3, stroke_fill=(30, 15, 30))
    d.text((540, 132), title[:36], font=font(36), fill="white", anchor="mm",
           stroke_width=2, stroke_fill=(30, 15, 30))
    d.text((540, 1305), "С Новым 2027 годом!", font=font(44), fill=(190, 40, 55), anchor="mm")
    return img, bulbs


def split_label(label, f, width):
    """Делит длинный юз на две строки."""
    if f.getlength(label) <= width:
        return [label]
    cuts = [i + 1 for i, c in enumerate(label[:-1]) if c in "_ .-"]
    mid = len(label) // 2
    cut = min(cuts, key=lambda i: abs(i - mid)) if cuts else mid
    return [label[:cut], label[cut:]]


def ornament(player):
    """player: (подпись, баллы, всего, цвет, форма) -> картинка игрушки."""
    label, score, total, color, shape = player
    fill = BALLS.get(color, BALLS["red"])[1]
    img = Image.new("RGBA", (320, 320))
    d = ImageDraw.Draw(img)
    c = 160  # центр
    edge = (255, 236, 170)
    d.line([(c, c - 80), (c, c - 52)], fill=(255, 225, 140), width=3)
    d.rectangle([c - 11, c - 62, c + 11, c - 47], fill=(230, 190, 80))
    if shape == "heart":
        pts = []
        for i in range(100):
            t = i / 100 * 2 * math.pi
            x = 16 * math.sin(t) ** 3
            y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
            pts.append((c + x * 3.6, c - 4 - y * 3.6))
        d.polygon(pts, fill=fill, outline=edge, width=4)
    elif shape == "star":
        d.polygon(star_points(c, c + 4, 72, 46), fill=fill, outline=edge, width=4)
    elif shape == "bell":
        d.pieslice([c - 44, c - 52, c + 44, c + 40], 180, 360, fill=fill)
        d.polygon([(c - 44, c - 7), (c + 44, c - 7), (c + 60, c + 38), (c - 60, c + 38)], fill=fill)
        d.line([(c - 60, c + 38), (c + 60, c + 38)], fill=edge, width=6)
        d.ellipse([c - 11, c + 36, c + 11, c + 58], fill=edge)
    else:
        d.ellipse([c - 55, c - 55, c + 55, c + 55], fill=fill, outline=edge, width=4)
    d.ellipse([c - 31, c - 36, c - 17, c - 22], fill=(255, 255, 255))

    label = clean(label) or "Друг"
    size = 24
    while size > 17 and font(size).getlength(label) > 140:
        size -= 1
    f = font(size)
    lines = split_label(label, f, 140)
    while size > 11 and max(f.getlength(s) for s in lines) > 142:
        size -= 1
        f = font(size)
    y = c - 6 - (len(lines) - 1) * size / 2
    for i, s in enumerate(lines):
        d.text((c, y + i * (size + 1)), s, font=f, fill="white", anchor="mm",
               stroke_width=3, stroke_fill=(35, 18, 35))
    d.text((c, c + 24), f"{score}/{total}", font=font(19), fill=(255, 240, 180), anchor="mm",
           stroke_width=3, stroke_fill=(35, 18, 35))
    return img


def frames(title, players, bg, tree):
    base, bulbs = background(title, bg, tree)
    toys = [ornament(p) for p in players[:CAPACITY]]
    glows = []
    for color in [(255, 220, 90), (255, 110, 110), (120, 220, 255), (170, 255, 140)]:
        g = Image.new("RGBA", (56, 56))
        ImageDraw.Draw(g).ellipse([12, 12, 44, 44], fill=color + (190,))
        g = g.filter(ImageFilter.GaussianBlur(7))
        ImageDraw.Draw(g).ellipse([21, 21, 35, 35], fill=color + (255,))
        glows.append(g)
    rnd = random.Random(7)
    # снежинки: x, y, радиус, скорость (целое число пролётов за ролик, чтобы цикл был без скачка)
    flakes = [(rnd.uniform(0, W), rnd.uniform(0, H), r, 1 if r < 3.5 else 2)
              for r in (rnd.choice([2, 2.5, 3, 4, 5]) for _ in range(190))]
    total = int(FPS * SECONDS)
    for n in range(total):
        phase = n / total
        t = n / FPS
        img = base.copy()
        for i, (x, y) in enumerate(bulbs):
            if (i + int(t * 3)) % 4:  # гирлянда мигает
                g = glows[(i + int(t * 1.5)) % 4]
                img.paste(g, (int(x) - 28, int(y) - 28), g)
        for i, (toy, (x, y)) in enumerate(zip(toys, SLOTS)):
            angle = 7 * math.sin(2 * math.pi * 6 * phase + i * 1.3)  # игрушки качаются
            r = toy.rotate(angle, resample=Image.BICUBIC, center=(160, 80))
            img.paste(r, (int(x) - 160, int(y) - 160), r)
        d = ImageDraw.Draw(img)
        pulse = 1 + 0.12 * math.sin(2 * math.pi * 12 * phase)
        d.polygon(star_points(540, 222, 70 * pulse, 30 * pulse), fill=(255, 210, 60),
                  outline=(255, 244, 180), width=4)
        for i, (x, y, r, speed) in enumerate(flakes):
            fx = (x + 25 * math.sin(2 * math.pi * 3 * phase + i)) % W
            fy = (y + phase * speed * H) % H
            d.ellipse([fx - r, fy - r, fx + r, fy + r], fill=(240, 246, 255))
        yield img.resize((OUT_W, OUT_H), Image.BILINEAR)


def find_music():
    for name in ("music.m4a", "music.mp3"):
        if (HERE / name).exists():
            return HERE / name
    return None


def render_video(path, title, players, bg="night", tree="green"):
    """players: список (подпись, баллы, всего, цвет, форма), лучшие первыми."""
    music = find_music()
    tmp = Path(path).with_suffix(".part.mp4")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{OUT_W}x{OUT_H}", "-r", str(FPS), "-i", "-"]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music), "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p",
            "-t", str(SECONDS), "-movflags", "+faststart", str(tmp)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for img in frames(title, players, bg, tree):
            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code:
        raise RuntimeError("ffmpeg не смог собрать видео")
    os.replace(tmp, path)
