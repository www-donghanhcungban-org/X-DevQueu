"""Cảnh thiên nhiên động phủ cả taskbar: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng.

Năm cảnh luân phiên đúng mốc mỗi `natureMinutes` phút (mặc định 5): dưới nước, bờ biển, rừng, bầu trời,
đồng cỏ; chuyển cảnh bằng hoà tan. Mọi hình là vector (đường cong Bézier, dải màu, đổ bóng) vẽ bằng GDI+,
không cần ảnh hay thư viện ngoài. Mỗi biểu tượng của taskbar (ứng dụng, khay, đồng hồ) được khoét thành một ô
trong suốt để biểu tượng thật vẫn hiện và vẫn bấm được; con vật ở xa lượn sau các ô, con vật ở gần lướt trước. Phần mô tả cảnh (hình dạng, chuyển động) chỉ nói chuyện với lớp `Canvas`
nên test được trên mọi hệ điều hành; phần vẽ thật (`GdipCanvas`, `Panel`) chỉ chạy trên Windows.

    python widget_nature.py preview out.png [--scene ocean] [--width 900] [--height 50] [--time 12]
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from collections import namedtuple
from pathlib import Path

TAU = math.tau
SCENES = ("ocean", "shore", "forest", "sky", "meadow")
TITLES = {"ocean": "Dưới nước", "shore": "Bờ biển", "forest": "Rừng", "sky": "Bầu trời", "meadow": "Đồng cỏ"}
FADE_SECONDS = 2.5

Linear = namedtuple("Linear", "x1 y1 x2 y2 stops")  # dải màu thẳng; stops = ((vị trí 0..1, màu), ...)
Radial = namedtuple("Radial", "cx cy rx ry stops")  # dải màu toả từ tâm (0) ra mép elip (1)


# ---------------------------------------------------------------- toán và màu

def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


def smooth(value: float) -> float:
    value = clamp(value)
    return value * value * (3 - 2 * value)


def lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def mix(c1: tuple, c2: tuple, k: float) -> tuple:
    """Trộn màu; giữ kênh alpha của `c1` nếu `c2` không có."""
    return tuple(round(lerp(a, b, k)) for a, b in zip(c1, c2)) + tuple(c1[len(c2):])


def shade(color: tuple, k: float) -> tuple:
    """k > 0 làm sáng về trắng, k < 0 làm tối về đen."""
    return mix(color, (255, 255, 255) if k > 0 else (0, 0, 0), abs(k))


def fade(color: tuple, a: float) -> tuple:
    return (*color[:3], round(clamp(a, 0, 255)))


def schedule(now: float, minutes: int, offset: int = 0) -> tuple[int, int, float]:
    """(chu kỳ, chỉ số cảnh, giây đã vào chu kỳ). Cảnh đổi đúng mốc đồng hồ mỗi `minutes` phút."""
    period = max(1, minutes) * 60
    cycle = int(now // period) + offset
    return cycle, cycle % len(SCENES), now % period


def busy_runs(busy: list[bool], gap: int, pad: int) -> list[tuple[int, int]]:
    """Các đoạn cột có biểu tượng trên taskbar: khe hẹp hơn `gap` coi như liền (chữ, cụm icon khay), nới mỗi bên
    `pad` rồi gộp các đoạn chồng nhau. Trả về [(đầu, cuối)) trong khoảng 0..len(busy)."""
    runs: list[list[int]] = []
    for x, filled in enumerate(busy):
        if filled:
            if runs and x - runs[-1][1] <= gap:
                runs[-1][1] = x + 1
            else:
                runs.append([x, x + 1])
    merged: list[tuple[int, int]] = []
    for start, end in runs:
        start, end = max(0, start - pad), min(len(busy), end + pad)
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def dominant(pixels: bytes, width: int, row: int, step: int) -> tuple[int, int, int]:
    """Màu xuất hiện nhiều nhất trên một hàng của ảnh BGRA (màu nền taskbar), trả về RGB."""
    counts: dict[tuple[int, int, int], int] = {}
    base = row * width * 4
    for x in range(0, width, max(1, step)):
        i = base + x * 4
        color = (pixels[i + 2], pixels[i + 1], pixels[i])
        counts[color] = counts.get(color, 0) + 1
    return max(counts, key=counts.get)


def busy_columns(pixels: bytes, width: int, rows: list[int], reference: tuple, threshold: int = 54) -> list[bool]:
    """Cột nào khác màu nền taskbar (`reference` RGB) trên các hàng `rows` của ảnh BGRA rộng `width`."""
    busy = [False] * width
    red, green, blue = reference
    for row in rows:
        base = row * width * 4
        for x in range(width):
            if not busy[x]:
                i = base + x * 4
                if abs(pixels[i] - blue) + abs(pixels[i + 1] - green) + abs(pixels[i + 2] - red) > threshold:
                    busy[x] = True
    return busy


# ---------------------------------------------------------------- hình

def blob(points, closed: bool = True, tension: float = 1.0) -> tuple:
    """Đường cong mượt đi qua các điểm (Catmull-Rom đổi sang Bézier bậc ba)."""
    n = len(points)
    cmds = [("M", *points[0])]
    for i in range(n if closed else n - 1):
        p0 = points[(i - 1) % n] if closed or i else points[i]
        p1, p2 = points[i], points[(i + 1) % n]
        p3 = points[(i + 2) % n] if closed or i + 2 < n else p2
        k = tension / 6
        cmds.append(("C", p1[0] + (p2[0] - p0[0]) * k, p1[1] + (p2[1] - p0[1]) * k,
                     p2[0] - (p3[0] - p1[0]) * k, p2[1] - (p3[1] - p1[1]) * k, p2[0], p2[1]))
    if closed:
        cmds.append(("Z",))
    return tuple(cmds)


def area(points, bottom: float) -> tuple:
    """Vùng dưới một đường viền mượt (đồi, sóng, mặt cát) kéo xuống tới `bottom`."""
    return blob(points, closed=False) + (("L", points[-1][0], bottom), ("L", points[0][0], bottom), ("Z",))


def ellipse(cx: float, cy: float, rx: float, ry: float) -> tuple:
    return (("E", cx, cy, rx, ry),)


def ellipses(items) -> tuple:
    """Nhiều elip trong một hình: tô một lần, chỗ chồng nhau hợp lại (mây, tán lá)."""
    return tuple(("E", *item) for item in items)


def poly(points, closed: bool = True) -> tuple:
    cmds = [("M", *points[0])] + [("L", *p) for p in points[1:]]
    return tuple(cmds + [("Z",)] if closed else cmds)


def rect(x: float, y: float, w: float, h: float) -> tuple:
    return poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])


def ribbon(points, widths) -> tuple:
    """Dải mềm có bề rộng thay đổi dọc theo đường đi qua `points` (thân rong, cổ, đuôi)."""
    left, right, n = [], [], len(points)
    for i, (x, y) in enumerate(points):
        ax, ay = points[max(i - 1, 0)]
        bx, by = points[min(i + 1, n - 1)]
        length = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny, half = -(by - ay) / length, (bx - ax) / length, widths[i] / 2
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    return blob(left + right[::-1])


def ik(hip, foot, a: float, b: float, forward: bool):
    """Khớp giữa của chân hai đoạn dài a, b nối `hip` tới `foot`; trả về (khớp, bàn chân thật)."""
    dx, dy = foot[0] - hip[0], foot[1] - hip[1]
    d = clamp(math.hypot(dx, dy), abs(a - b) + 1e-3, a + b - 1e-3)
    angle = math.atan2(dy, dx) + (-1 if forward else 1) * math.acos(clamp((a * a + d * d - b * b) / (2 * a * d), -1, 1))
    joint = (hip[0] + a * math.cos(angle), hip[1] + a * math.sin(angle))
    reach = math.atan2(foot[1] - joint[1], foot[0] - joint[0])
    return joint, (joint[0] + b * math.cos(reach), joint[1] + b * math.sin(reach))


# ---------------------------------------------------------------- bề mặt vẽ

class Canvas:
    """Bề mặt vẽ trừu tượng; `fog` = (màu sương, độ đậm) làm nhạt màu vật ở xa."""

    fog = None

    def tint(self, color: tuple) -> tuple:
        if self.fog and self.fog[1] > 0:
            color = mix(color, self.fog[0], self.fog[1])
        return color if len(color) == 4 else (*color, 255)

    def paint(self, paint):
        if isinstance(paint, (Linear, Radial)):
            return paint._replace(stops=tuple((pos, self.tint(color)) for pos, color in paint.stops))
        return self.tint(paint)

    def fill(self, shape: tuple, paint) -> None:
        self._fill(shape, self.paint(paint))

    def stroke(self, shape: tuple, color: tuple, width: float) -> None:
        self._stroke(shape, self.tint(color), width)

    def oval(self, cx: float, cy: float, rx: float, ry: float, paint) -> None:
        self.fill(ellipse(cx, cy, rx, ry), paint)

    def sprite(self, owner, key, painter, bounds, x: float, y: float, size: float = 100.0, face: float = 1.0,
               angle: float = 0.0) -> None:
        """Vẽ `painter` trong hệ toạ độ riêng (xem `place`). Bản GDI+ lưu đệm thành ảnh theo (owner, key):
        `key` phải mô tả đủ tư thế, `bounds` = (x0, y0, x1, y1) bao trọn hình khi size = 100."""
        place(self, x, y, size, face, angle)
        painter(self)
        self.restore()

    # Lớp con cài đặt: save, restore, translate, rotate, scale, clip, _fill, _stroke.


class Recorder(Canvas):
    """Canvas ghi lại lệnh vẽ, dùng cho test và đo độ phức tạp của cảnh."""

    def __init__(self):
        self.ops, self.depth, self.max_depth = [], 0, 0

    def save(self):
        self.depth += 1
        self.max_depth = max(self.max_depth, self.depth)
        self.ops.append(("save",))

    def restore(self):
        self.depth -= 1
        self.ops.append(("restore",))

    def translate(self, x, y):
        self.ops.append(("translate", x, y))

    def rotate(self, degrees):
        self.ops.append(("rotate", degrees))

    def scale(self, sx, sy):
        self.ops.append(("scale", sx, sy))

    def clip(self, shape):
        self.ops.append(("clip", shape))

    def _fill(self, shape, paint):
        self.ops.append(("fill", shape, paint))

    def _stroke(self, shape, color, width):
        self.ops.append(("stroke", shape, color, width))


def place(c: Canvas, x: float, y: float, size: float, face: float = 1.0, angle: float = 0.0) -> None:
    """Đặt hệ toạ độ riêng của con vật (dài 100 đơn vị, quay mặt sang phải); nhớ gọi `c.restore()`."""
    c.save()
    c.translate(x, y)
    if angle:
        c.rotate(angle)
    k = size / 100
    c.scale(k * (face if abs(face) > 0.04 else math.copysign(0.04, face or 1.0)), k)


def quant(value: float, steps: int, period: float = TAU) -> int:
    """Lượng tử hoá pha để tái dùng ảnh đệm: số bước trong một chu kỳ."""
    return int(value / period * steps) % steps


def pitch(vy: float, vx: float, face: float, limit: float = 25.0) -> float:
    """Góc nghiêng theo hướng bay/bơi (độ), đúng chiều cả khi con vật quay mặt sang trái."""
    angle = clamp(math.degrees(math.atan2(vy, abs(vx) + 1e-6)), -limit, limit)
    return angle if face >= 0 else -angle


# ---------------------------------------------------------------- con vật: nền chung

class Creature:
    z = 0.0  # 0 = gần, 1 = xa: vật xa nhỏ hơn, nhạt theo màu sương và vẽ trước

    def update(self, dt: float, scene: Scene) -> None:  # pragma: no cover - lớp con thay
        pass

    def draw(self, c: Canvas) -> None:  # pragma: no cover - lớp con thay
        pass


class Mover(Creature):
    """Con vật di chuyển ngang: đổi hướng ngẫu nhiên (quay mình mượt), ra khỏi khung thì vào lại từ phía kia."""

    def __init__(self, scene: Scene, z: float, size: float, speed: float, y: float, turn: float = 0.02):
        rng = scene.rng
        self.rng, self.z, self.turn = rng, z, turn
        self.size, self.speed = size * (1 - 0.45 * z), speed * (1 - 0.45 * z)
        self.x, self.y0, self.y = rng.uniform(0, scene.w), y, y
        self.dir = rng.choice((-1, 1))
        self.face = float(self.dir)
        self.t, self.seed = rng.uniform(0, 60), rng.uniform(0, TAU)
        self.margin = self.size * 1.6

    def advance(self, dt: float, scene: Scene, speed: float | None = None) -> None:
        self.t += dt
        if self.rng.random() < self.turn * dt:
            self.dir = -self.dir
        self.face += clamp(self.dir - self.face, -dt * 2.4, dt * 2.4)
        self.x += self.face * (self.speed if speed is None else speed) * dt
        if self.x > scene.w + self.margin:
            self.x = -self.margin
        elif self.x < -self.margin:
            self.x = scene.w + self.margin


def shadow(c: Canvas, x: float, y: float, rx: float, strength: float = 1.0) -> None:
    c.oval(x, y, rx, rx * 0.16, Radial(x, y, rx, rx * 0.16, ((0, (0, 0, 0, round(70 * strength))), (1, (0, 0, 0, 0)))))


def eye(c: Canvas, x: float, y: float, r: float, iris: tuple = (25, 18, 12)) -> None:
    c.oval(x, y, r, r, iris)
    c.oval(x, y, r * 0.55, r * 0.55, (5, 5, 8))
    c.oval(x + r * 0.35, y - r * 0.35, r * 0.3, r * 0.3, (255, 255, 255, 230))


# ---------------------------------------------------------------- cá

FISH = {
    "clown": dict(depth=0.46, back=(214, 74, 6), mid=(255, 122, 24), belly=(255, 168, 92), fin=(244, 104, 18),
                  edge=(20, 12, 8), tail="round", pattern="clown"),
    "bluetang": dict(depth=0.6, back=(8, 38, 150), mid=(28, 92, 222), belly=(92, 158, 242), fin=(18, 58, 186),
                     tail="lunate", tail_color=(255, 206, 34), pattern="tang"),
    "yellowtang": dict(depth=0.66, back=(232, 186, 0), mid=(255, 222, 24), belly=(255, 240, 128), fin=(250, 210, 10),
                       tail="round", snout=True, pattern="spine"),
    "emperor": dict(depth=0.62, back=(18, 34, 128), mid=(36, 68, 176), belly=(70, 108, 198), fin=(26, 56, 160),
                    tail="round", tail_color=(255, 196, 30), pattern="emperor"),
    "sardine": dict(depth=0.24, back=(34, 78, 108), mid=(150, 182, 198), belly=(236, 243, 248), fin=(176, 198, 210),
                    tail="fork", pattern="spots"),
}


def fish_body(d: float, snout: bool) -> tuple:
    nose = (56, 0.12 * d) if snout else (50, 0.05 * d)
    return blob([nose, (44, -0.45 * d), (28, -0.92 * d), (5, -d), (-18, -0.76 * d), (-34, -0.22 * d), (-36, 0),
                 (-34, 0.22 * d), (-18, 0.72 * d), (5, 0.98 * d), (30, 0.84 * d), (45, 0.42 * d)])


def draw_fish(c: Canvas, sp: dict, phase: float, detail: bool = True) -> None:
    """Cá nhìn ngang, mũi ở x=+50. Vây đuôi co giãn theo nhịp quẫy (cá quẫy đuôi theo chiều ngang)."""
    d = sp["depth"] * 50
    flick = 0.6 + 0.4 * math.cos(phase)
    fin, tail_color = sp["fin"], sp.get("tail_color", sp["fin"])
    px, th = -35.0, d * 0.95
    shapes = {"fork": [(2, -0.16), (-21, -1.0), (-13, -0.22), (-10, 0), (-13, 0.22), (-21, 1.0), (2, 0.16)],
              "lunate": [(2, -0.16), (-18, -1.0), (-10, -0.34), (-8, 0), (-10, 0.34), (-18, 1.0), (2, 0.16)],
              "round": [(2, -0.18), (-12, -0.78), (-20, -0.34), (-21, 0), (-20, 0.34), (-12, 0.78), (2, 0.18)]}
    tail = blob([(px + x * flick, y * (d if abs(y) < 0.2 else th)) for x, y in shapes[sp["tail"]]])
    c.fill(tail, Linear(px, 0, px - 21, 0, ((0, shade(tail_color, -0.2)), (1, fade(tail_color, 225)))))
    if detail:
        c.fill(blob([(20, -0.88 * d), (6, -1.32 * d), (-14, -1.22 * d), (-31, -0.42 * d), (-12, -0.78 * d)]),
               fade(fin, 225))
        c.fill(blob([(-4, 0.8 * d), (-17, 1.16 * d), (-31, 0.42 * d), (-16, 0.74 * d)]), fade(fin, 215))
    body = fish_body(d, sp.get("snout", False))
    c.fill(body, Linear(0, -d, 0, d, ((0, sp["back"]), (0.5, sp["mid"]), (1, sp["belly"]))))
    c.save()
    c.clip(body)
    if detail:
        fish_pattern(c, sp, d)
    c.fill(body, Linear(0, -d, 0, d, ((0, (255, 255, 255, 50)), (0.3, (255, 255, 255, 0)),
                                      (0.75, (0, 0, 0, 0)), (1, (0, 0, 0, 60)))))
    c.restore()
    if detail:
        c.stroke(blob([(31, -0.6 * d), (26, 0), (31, 0.6 * d)], closed=False), (0, 0, 0, 55), 1.4)
        c.save()
        c.translate(24, 0.28 * d)
        c.rotate(18 + 16 * math.sin(phase * 1.5))
        k = d / 22
        c.fill(blob([(0, -2 * k), (-13 * k, -4 * k), (-18 * k, 1.5 * k), (-11 * k, 5 * k), (0, 3 * k)]), fade(fin, 175))
        c.restore()
    eye(c, 39 if not sp.get("snout") else 40, -0.24 * d, max(2.4, d * 0.15), iris=(210, 190, 120))


def fish_pattern(c: Canvas, sp: dict, d: float) -> None:
    kind = sp.get("pattern")
    if kind == "clown":
        for x, w in ((33, 9), (4, 11), (-27, 7)):
            band = blob([(x + w * 0.2, -1.2 * d), (x + w * 0.5, 0), (x + w * 0.25, 1.2 * d),
                         (x - w * 0.5, 1.2 * d), (x - w * 0.6, 0), (x - w * 0.45, -1.2 * d)])
            c.fill(band, (250, 250, 248))
            c.stroke(band, sp["edge"], 1.8)
    elif kind == "tang":
        c.fill(blob([(34, -0.46 * d), (12, -0.86 * d), (-20, -0.66 * d), (-36, -0.12 * d), (-24, -0.2 * d),
                     (-8, -0.06 * d), (10, -0.22 * d), (-2, -0.36 * d), (16, -0.34 * d), (30, -0.24 * d)]), (6, 8, 22))
    elif kind == "emperor":
        for i in range(7):
            y = -0.8 * d + i * 0.27 * d
            c.stroke(blob([(28, y + 4), (0, y - 2), (-34, y + 2)], closed=False), (255, 212, 70, 230), 1.9)
        c.fill(blob([(44, -0.7 * d), (36, -0.2 * d), (38, 0.4 * d), (32, 0.4 * d), (30, -0.3 * d), (36, -0.8 * d)]),
               (10, 12, 28))
    elif kind == "spine":
        c.oval(-30, 0, 3.5, 1.4, (250, 250, 240))
    elif kind == "spots":
        c.stroke(blob([(30, -0.1 * d), (0, -0.05 * d), (-34, 0)], closed=False), (255, 255, 255, 120), 1.6)
        for i in range(4):
            c.oval(18 - i * 9, -0.36 * d, 1.6, 1.6, (20, 40, 60, 180))


class Fish(Mover):
    def __init__(self, scene: Scene, kind: str, z: float, size: float, y: float, speed: float, home: float | None = None):
        super().__init__(scene, z, size, speed, y, turn=0.04 if home is None else 0.0)
        self.sp, self.home = FISH[kind], home
        self.phase, self.amp, self.tilt = self.rng.uniform(0, TAU), self.rng.uniform(2, 6), 0.0
        if home is not None:
            self.x = home + self.rng.uniform(-14, 14)

    def update(self, dt, scene):
        burst = 1 + 0.6 * max(0.0, math.sin(self.t * 0.37 + self.seed)) ** 6
        if self.home is not None and abs(self.x - self.home) > 18 and (self.x - self.home) * self.dir > 0:
            self.dir = -self.dir
        self.advance(dt, scene, self.speed * burst)
        self.phase += dt * (5 + 5 * burst)
        self.y = self.y0 + self.amp * math.sin(self.t * 0.5 + self.seed)
        self.tilt = pitch(self.amp * 0.5 * math.cos(self.t * 0.5 + self.seed), self.speed * burst, self.face, 14)

    def draw(self, c):
        q, d = quant(self.phase, 16), self.sp["depth"] * 50
        c.sprite(self, q, lambda k: draw_fish(k, self.sp, q * TAU / 16), (-60, -1.4 * d - 3, 60, 1.3 * d + 3),
                 self.x, self.y, self.size, self.face, self.tilt)


class School(Mover):
    """Đàn cá mòi bơi cùng nhịp, mỗi con lệch một chút."""

    def __init__(self, scene: Scene, z: float, count: int, size: float, y: float, speed: float):
        super().__init__(scene, z, size, speed, y, turn=0.015)
        rng = self.rng
        self.members = [(rng.uniform(-60, 60), rng.uniform(-11, 11), rng.uniform(0, TAU), rng.uniform(0.8, 1.15))
                        for _ in range(count)]
        self.margin, self.phase = 90 + self.size, 0.0

    def update(self, dt, scene):
        self.advance(dt, scene)
        self.phase += dt * 9
        self.y = self.y0 + 5 * math.sin(self.t * 0.3 + self.seed)

    def draw(self, c):
        d = FISH["sardine"]["depth"] * 50
        for ox, oy, ph, s in self.members:
            x = self.x + ox + 4 * math.sin(self.t * 0.9 + ph)
            y = self.y + oy + 2.5 * math.sin(self.t * 1.3 + ph)
            q = quant(self.phase + ph, 12)
            c.sprite(self, q, lambda k, q=q: draw_fish(k, FISH["sardine"], q * TAU / 12, detail=False),
                     (-60, -d - 3, 60, d + 3), x, y, self.size * s, self.face)


def draw_turtle(c: Canvas, phase: float) -> None:
    """Rùa biển nhìn ngang: mai vòm, vây trước dài quạt chậm."""
    stroke = math.sin(phase)
    skin, dark = (124, 118, 72), (78, 76, 44)

    def flipper(x, y, angle, length, color):
        c.save()
        c.translate(x, y)
        c.rotate(angle)
        c.fill(blob([(2, -3), (-10, -3.5), (-length, 5), (-length - 4, 10), (-length * 0.55, 8), (-6, 5)]),
               Linear(0, 0, -length, 0, ((0, color), (1, shade(color, -0.25)))))
        c.restore()

    flipper(22, 4, -20 + 38 * stroke, 34, shade(skin, -0.3))
    flipper(-30, 7, 10 + 10 * stroke, 14, shade(skin, -0.3))
    c.fill(blob([(-42, 6), (-36, 9), (0, 12), (32, 9), (38, 6), (0, 8)]), (214, 198, 140))
    shell = blob([(-44, 4), (-38, -12), (-18, -24), (10, -26), (32, -16), (42, -2), (36, 7), (0, 9), (-30, 8)])
    c.fill(shell, Radial(-4, -14, 54, 34, ((0, (160, 132, 74)), (0.55, (112, 88, 46)), (1, (52, 42, 22)))))
    c.save()
    c.clip(shell)
    for scute in ([(-14, -22), (8, -24), (12, -10), (-10, -8)], [(-36, -10), (-14, -22), (-10, -8), (-32, 0)],
                  [(8, -24), (30, -14), (36, 0), (12, -10)], [(-10, -8), (12, -10), (14, 6), (-12, 6)]):
        c.stroke(poly(scute), (214, 180, 112, 110), 1.3)
    c.fill(shell, Linear(0, -26, 0, 9, ((0, (255, 240, 200, 60)), (0.4, (255, 255, 255, 0)), (1, (0, 0, 0, 60)))))
    c.restore()
    head = blob([(32, -2), (46, -9), (58, -9), (65, -4), (61, 2), (47, 4), (33, 6)])
    c.fill(head, Linear(48, -10, 48, 5, ((0, skin), (1, (196, 184, 126)))))
    for x, y in ((44, -5), (50, -6), (55, -4), (47, -1)):
        c.oval(x, y, 1.6, 1.2, fade(dark, 120))
    eye(c, 57, -5, 1.8)
    flipper(24, 6, 20 + 42 * stroke, 40, skin)
    flipper(-30, 8, 18 + 12 * stroke, 16, skin)


class Turtle(Mover):
    def __init__(self, scene: Scene, z: float, size: float, speed: float, y: float):
        super().__init__(scene, z, size, speed, y, turn=0.004)
        self.phase = self.seed

    def update(self, dt, scene):
        self.advance(dt, scene)
        self.phase += dt * 1.7
        self.y = self.y0 + 4 * math.sin(self.t * 0.25 + self.seed)

    def draw(self, c):
        q = quant(self.phase, 24)
        c.sprite(self, q, lambda k: draw_turtle(k, q * TAU / 24), (-62, -42, 72, 52), self.x, self.y, self.size,
                 self.face, -3 * math.sin(self.phase) * (1 if self.face > 0 else -1))


class Jelly(Creature):
    """Sứa trong suốt co bóp để bơi lên rồi chìm chậm, xúc tu lượn theo nước."""

    def __init__(self, scene: Scene, z: float, size: float):
        rng = scene.rng
        self.z, self.size = z, size * (1 - 0.4 * z)
        self.x, self.y = rng.uniform(0, scene.w), rng.uniform(30, 60)
        self.phase, self.drift = rng.uniform(0, TAU), rng.uniform(-3, 3)
        self.color = rng.choice(((240, 170, 215), (190, 200, 255), (255, 200, 170)))

    def update(self, dt, scene):
        self.phase += dt * 1.4
        push = max(0.0, math.sin(self.phase)) ** 2
        self.y += (2.5 - 11 * push) * dt
        self.y = clamp(self.y, 18, 66)
        self.x += self.drift * dt
        if not -20 < self.x < scene.w + 20:
            self.drift = -self.drift
            self.x = clamp(self.x, -19, scene.w + 19)

    def draw(self, c):
        q = quant(self.phase, 20)
        c.sprite(self, q, lambda k: self.paint(k, q * TAU / 20), (-46, -36, 46, 112), self.x, self.y, self.size)

    def paint(self, c, phase):
        pulse = 0.5 + 0.5 * math.sin(phase)
        bw, bh = 30 * (1 + 0.14 * pulse), 26 * (1 - 0.12 * pulse)
        for i in range(7):
            x0 = lerp(-bw * 0.85, bw * 0.85, i / 6)
            pts = [(x0 + 5 * math.sin(phase - j * 0.7 + i) * j / 6, 3 + j * 15) for j in range(7)]
            c.stroke(blob(pts, closed=False), fade(self.color, 80), 1.3)
        for i in (-1, 0, 1):
            pts = [(i * 8 + 7 * math.sin(phase - j * 0.8 + i) * j / 4, 2 + j * 11) for j in range(5)]
            c.fill(ribbon(pts, [6, 7, 6, 4, 1.5]), fade(shade(self.color, -0.1), 120))
        bell = blob([(-bw, 4), (-bw * 0.92, -bh * 0.5), (-bw * 0.55, -bh), (0, -bh * 1.06), (bw * 0.55, -bh),
                     (bw * 0.92, -bh * 0.5), (bw, 4), (bw * 0.5, 0.5), (0, 2), (-bw * 0.5, 0.5)])
        c.fill(bell, Radial(0, -bh * 0.55, bw * 1.25, bh * 1.35, ((0, fade(shade(self.color, 0.7), 200)),
                                                                   (0.65, fade(self.color, 120)), (1, fade(self.color, 50)))))
        for i in range(4):
            c.oval(lerp(-bw * 0.45, bw * 0.45, i / 3), -bh * 0.35, bw * 0.13, bh * 0.16, fade(shade(self.color, -0.35), 90))
        c.stroke(blob([(-bw * 0.8, -bh * 0.6), (0, -bh * 0.98), (bw * 0.8, -bh * 0.6)], closed=False),
                 (255, 255, 255, 110), 1.6)


# ---------------------------------------------------------------- chim bay

BIRDS = {
    "gull": dict(span=92, chord=22, sweep=0.5, body=(246, 247, 250), belly=(255, 255, 255), wing=(170, 180, 192),
                 tip=(24, 24, 28), tip_at=0.72, beak=(246, 196, 40), tail="fan", flap=5.0),
    "eagle": dict(span=118, chord=34, sweep=0.3, body=(70, 46, 26), belly=(56, 36, 20), wing=(72, 48, 28),
                  tip=(30, 22, 16), tip_at=0.8, beak=(250, 196, 30), head=(248, 248, 244), tail="fan",
                  tail_color=(250, 250, 246), fingers=True, flap=2.6),
    "goose": dict(span=96, chord=26, sweep=0.4, body=(126, 112, 96), belly=(214, 206, 192), wing=(110, 98, 84),
                  tip=(52, 46, 40), tip_at=0.75, beak=(26, 26, 26), neck=True, tail="fan", flap=4.2),
    "swallow": dict(span=80, chord=16, sweep=0.75, body=(22, 40, 92), belly=(244, 236, 226), wing=(20, 32, 70),
                    tip=(14, 20, 44), tip_at=0.8, beak=(20, 20, 20), throat=(196, 84, 40), tail="fork", flap=8.0),
    "sparrow": dict(span=66, chord=20, sweep=0.35, body=(138, 98, 62), belly=(224, 210, 186), wing=(118, 82, 50),
                    tip=(70, 50, 34), tip_at=0.75, beak=(60, 48, 40), tail="fan", flap=11.0),
}


def draw_wing(c: Canvas, sp: dict, root, f: float, f2: float, far: bool) -> None:
    """Cánh hai đoạn (cánh tay + bàn cánh trễ nhịp), nhìn ngang: f = 1 cánh giơ cao, -1 cánh hạ thấp."""
    span, chord = sp["span"], sp["chord"]
    rx, ry = root
    wrist = (rx - span * 0.08, ry - span * 0.42 * f)
    tip = (wrist[0] - span * 0.58 * sp["sweep"], wrist[1] - span * 0.58 * f2)
    trail = (wrist[0] - chord * 0.9, wrist[1] + chord * 0.12)
    mid = (lerp(tip[0], trail[0], 0.55) - chord * 0.15, lerp(tip[1], trail[1], 0.55))
    pts = [(rx + 3, ry), wrist, tip, mid, trail, (rx - chord * 1.05, ry + 2)]
    base = shade(sp["wing"], -0.25) if far else mix(sp["wing"], shade(sp["wing"], 0.25), clamp(-f))
    c.fill(blob(pts), Linear(rx, ry, tip[0], tip[1], ((0, base), (sp["tip_at"], base), (1, sp["tip"]))))
    if sp.get("fingers"):
        angle = math.atan2(tip[1] - wrist[1], tip[0] - wrist[0])
        for i in range(5):
            a = angle - 0.45 + i * 0.2
            sx, sy = lerp(tip[0], mid[0], i * 0.12), lerp(tip[1], mid[1], i * 0.12)
            c.stroke(poly([(sx, sy), (sx + math.cos(a) * span * 0.14, sy + math.sin(a) * span * 0.14)], False),
                     shade(sp["tip"], -0.2) if far else sp["tip"], 3.2)


def draw_flyer(c: Canvas, sp: dict, phase: float, glide: float) -> None:
    """Chim bay nhìn ngang, mỏ ở phải. `glide` 0..1: chuyển dần sang tư thế liệng cánh dang."""
    f, f2 = lerp(math.cos(phase), -0.3, glide), lerp(math.cos(phase - 0.75), -0.22, glide)
    draw_wing(c, sp, (10, -6), lerp(math.cos(phase) * 0.85, 0.55, glide),
              lerp(math.cos(phase - 0.75) * 0.85, 0.42, glide), far=True)
    tail_color = sp.get("tail_color", sp["body"])
    if sp["tail"] == "fork":
        c.fill(blob([(-36, -3), (-82, -5), (-58, 0), (-84, 6), (-36, 3)]), shade(tail_color, -0.1))
    else:
        c.fill(blob([(-36, -4), (-62, -8), (-66, 0), (-62, 7), (-36, 4)]), shade(tail_color, -0.05))
    body = blob([(50, 0), (40, -7), (18, -10), (-12, -9), (-38, -4), (-42, 0), (-34, 5), (-8, 10), (20, 10), (40, 6)])
    c.fill(body, Linear(0, -10, 0, 10, ((0, sp["body"]), (0.55, mix(sp["body"], sp["belly"], 0.5)), (1, sp["belly"]))))
    if sp.get("throat"):
        c.oval(40, 3, 9, 5, sp["throat"])
    if sp.get("neck"):
        c.fill(ribbon([(36, -2), (56, -5), (76, -8)], [12, 7, 6]), (26, 24, 22))
        c.oval(83, -8, 9, 5.5, (24, 22, 20))
        c.oval(82, -5.5, 4.5, 2.6, (238, 236, 230))
        c.fill(poly([(90, -10), (100, -7.5), (90, -5)]), sp["beak"])
        eye(c, 85, -10, 1.3)
    else:
        if sp.get("head"):
            c.fill(blob([(52, 0), (44, -8), (30, -9), (24, 0), (32, 7), (46, 6)]), sp["head"])
        c.fill(poly([(48, -3), (62, 0.5), (48, 3.5)]), sp["beak"])
        eye(c, 40, -3, 2.0)
    draw_wing(c, sp, (8, -3), f, f2, far=False)


def flyer_bounds(sp: dict) -> tuple:
    reach = sp["span"] * 1.08 + sp["chord"] * 0.3 + 6
    return (-90, -reach, 106 if sp.get("neck") else 66, reach)


class Flyer(Mover):
    def __init__(self, scene: Scene, kind: str, z: float, size: float, y: float, speed: float, soar: float = 0.3):
        super().__init__(scene, z, size, speed, y, turn=0.008)
        self.sp, self.soar = BIRDS[kind], soar
        self.phase, self.glide, self.gliding, self.angle = self.rng.uniform(0, TAU), 0.0, False, 0.0

    def update(self, dt, scene):
        if self.rng.random() < dt * (0.25 if self.gliding else 0.25 * self.soar):
            self.gliding = not self.gliding
        self.glide += clamp((1.0 if self.gliding else 0.0) - self.glide, -dt * 1.5, dt * 1.5)
        self.advance(dt, scene, self.speed * (1 - 0.15 * self.glide))
        self.phase += dt * self.sp["flap"] * TAU / 2 * (1 - 0.9 * self.glide)
        amp = 6 + 4 * self.glide
        vy = amp * 0.4 * math.cos(self.t * 0.4 + self.seed) - 3 * math.sin(self.phase) * (1 - self.glide)
        self.y = self.y0 + amp * math.sin(self.t * 0.4 + self.seed) + 1.2 * math.cos(self.phase) * (1 - self.glide)
        self.angle = pitch(vy, self.speed, self.face, 12)

    def draw(self, c):
        q, g = quant(self.phase, 16), round(self.glide * 4) / 4
        c.sprite(self, (q, g), lambda k: draw_flyer(k, self.sp, q * TAU / 16, g), flyer_bounds(self.sp),
                 self.x, self.y, self.size, self.face, self.angle)


class Flock(Mover):
    """Đàn chim bay hình chữ V, vỗ cánh lệch nhịp."""

    def __init__(self, scene: Scene, kind: str, z: float, count: int, size: float, y: float, speed: float):
        super().__init__(scene, z, size, speed, y, turn=0.0)
        self.sp = BIRDS[kind]
        self.members = [(-abs(i) * 18 - (i > 0) * 0, i * 7, self.rng.uniform(0, 1.2)) for i in range(-(count // 2), count - count // 2)]
        self.margin, self.phase = 160 + self.size, 0.0

    def update(self, dt, scene):
        self.advance(dt, scene)
        self.phase += dt * self.sp["flap"] * TAU / 2
        self.y = self.y0 + 3 * math.sin(self.t * 0.3 + self.seed)

    def draw(self, c):
        for ox, oy, lag in self.members:
            q = quant(self.phase - lag, 16)
            c.sprite(self, q, lambda k, q=q: draw_flyer(k, self.sp, q * TAU / 16, 0.0), flyer_bounds(self.sp),
                     self.x + ox * self.face, self.y + oy + math.sin(self.t + lag), self.size, self.face)


class Butterfly(Creature):
    """Bướm bay chập chờn: đường bay lắc ngẫu nhiên, cánh vỗ nhanh."""

    KINDS = (((250, 140, 20), (20, 16, 12)), ((60, 140, 250), (12, 24, 60)), ((255, 236, 120), (60, 50, 20)),
             ((250, 250, 245), (90, 90, 90)))

    def __init__(self, scene: Scene, z: float, size: float, ylo: float, yhi: float):
        rng = scene.rng
        self.z, self.size, self.ylo, self.yhi = z, size * (1 - 0.4 * z), ylo, yhi
        self.x, self.y = rng.uniform(0, scene.w), rng.uniform(ylo, yhi)
        self.vx, self.vy = rng.uniform(-14, 14), 0.0
        self.phase, self.t, self.rng = rng.uniform(0, TAU), rng.uniform(0, 50), rng
        self.color, self.edge = rng.choice(self.KINDS)

    def update(self, dt, scene):
        self.t += dt
        self.phase += dt * 28
        self.vx = clamp(self.vx + self.rng.uniform(-30, 30) * dt, -18, 18)
        self.vy = clamp(self.vy + self.rng.uniform(-60, 60) * dt, -14, 14)
        if not self.ylo < self.y < self.yhi:
            self.vy = -abs(self.vy) if self.y > self.yhi else abs(self.vy)
        self.x += self.vx * dt
        self.y += (self.vy + 4 * math.sin(self.phase * 0.5)) * dt
        if self.x > scene.w + 10:
            self.x = -10
        elif self.x < -10:
            self.x = scene.w + 10

    def draw(self, c):
        q = quant(self.phase, 10)
        c.sprite(self, q, lambda k: self.paint(k, math.cos(q * TAU / 10)), (-36, -62, 48, 12), self.x, self.y,
                 self.size, 1.0 if self.vx >= 0 else -1.0)

    def paint(self, c, f):
        for far in (True, False):
            k = (0.8 if far else 1.0) * (0.15 + 0.85 * f)
            color = shade(self.color, -0.3) if far else self.color
            ox = 6 if far else 0
            fore = blob([(ox, 0), (ox + 10, -26 * k), (ox + 34, -46 * k), (ox + 18, -54 * k), (ox - 6, -36 * k), (ox - 4, -8 * k)])
            hind = blob([(ox - 2, 0), (ox - 12, -18 * k), (ox - 30, -30 * k), (ox - 26, -14 * k), (ox - 12, -2 * k)])
            for wing in (hind, fore):
                c.fill(wing, Linear(ox, 0, ox, -50 * k, ((0, shade(color, -0.2)), (0.6, color), (1, self.edge))))
                c.stroke(wing, self.edge, 3.0)
        c.fill(ribbon([(28, -2), (10, 0), (-24, 2)], [9, 10, 5]), (40, 30, 20))


# ---------------------------------------------------------------- thú bốn chân

QUADS = {
    "deer": dict(leg=68, th=18, stride=36, lift=18, upper=0.5, w1=12, w2=5.5, back=(132, 82, 44), side=(176, 118, 68),
                 belly=(238, 222, 198), neck=56, neck_w=(22, 13), head=30, ear=14, tail="deer", hoof=(30, 24, 20)),
    "horse": dict(leg=60, th=25, stride=54, lift=24, upper=0.5, w1=15, w2=7, back=(92, 44, 20), side=(150, 78, 38),
                  belly=(170, 98, 56), neck=56, neck_w=(34, 18), head=42, ear=9, tail="horse", mane=(30, 20, 14),
                  hoof=(30, 26, 24), blaze=True),
    "fox": dict(leg=36, th=15, stride=30, lift=14, upper=0.48, w1=9, w2=4.5, back=(186, 74, 18), side=(226, 116, 42),
                belly=(246, 238, 226), neck=20, neck_w=(22, 16), head=28, ear=12, tail="fox", hoof=(28, 22, 20),
                socks=(40, 28, 22)),
}
GAITS = {"walk": (0.65, (0.0, 0.5, 0.75, 0.25)), "trot": (0.5, (0.0, 0.5, 0.5, 0.0)),
         "gallop": (0.38, (0.55, 0.65, 0.0, 0.1))}  # (thời gian chạm đất, pha chân trước-xa, trước-gần, sau-xa, sau-gần)


def leg_foot(phase: float, duty: float, stride: float, lift: float) -> tuple[float, float]:
    """Vị trí bàn chân so với hông theo pha bước: chạm đất lùi dần, nhấc lên vung về trước."""
    u = phase % 1.0
    if u < duty:
        return stride / 2 - stride * u / duty, 0.0
    s = (u - duty) / (1 - duty)
    return -stride / 2 + stride * smooth(s), -lift * math.sin(math.pi * s)


def draw_quad(c: Canvas, sp: dict, gait: str, phase: float, neck_angle: float, coat: tuple | None = None,
              antlers: bool = False) -> None:
    """Thú bốn chân nhìn ngang, đầu bên phải, mặt đất ở y = 0."""
    back, side, belly = coat or (sp["back"], sp["side"], sp["belly"])
    th, leg = sp["th"], sp["leg"]
    duty, offsets = GAITS[gait]
    bob = (3.5 if gait == "gallop" else 1.6) * math.sin(phase * TAU * 2)
    cy = -leg - th * 0.45 + bob
    a, b = leg * sp["upper"] * 1.05, leg * (1 - sp["upper"]) * 1.05

    def draw_leg(hip_x, ph, front, far):
        hip = (hip_x, cy + th * 0.3)
        fx, fy = leg_foot(phase + ph, duty, sp["stride"] * (1.25 if gait == "gallop" else 1.0), sp["lift"])
        joint, foot = ik(hip, (hip_x + fx, fy), a, b, forward=front)
        color = shade(side, -0.32) if far else side
        lower = sp.get("socks", shade(color, -0.12))
        if far:
            lower = shade(lower, -0.25)
        c.stroke(poly([hip, joint], False), color, sp["w1"])
        c.stroke(poly([joint, foot], False), lower, sp["w2"])
        c.oval(foot[0] + 1.5, foot[1] - 1.5, sp["w2"] * 0.75, sp["w2"] * 0.55, sp["hoof"])

    draw_leg(30, offsets[0], True, True)
    draw_leg(-34, offsets[2], False, True)
    sway = math.sin(phase * TAU)
    if sp["tail"] == "fox":
        c.fill(ribbon([(-50, cy - 6), (-68, cy + 2 + 3 * sway), (-86, cy + 10 + 5 * sway), (-100, cy + 12 + 7 * sway)],
                      [8, 18, 16, 6]), Linear(0, cy - 6, 0, cy + 20, ((0, back), (0.7, side), (1, side))))
        c.oval(-98, cy + 12 + 7 * sway, 6, 4.5, (250, 248, 240))
    elif sp["tail"] == "horse":
        for i in range(5):
            pts = [(-52, cy - 8), (-62 - i, cy + 10 + 4 * sway), (-64 - 2 * i + 4 * sway, cy + 36 + i * 3),
                   (-60 - 3 * i + 7 * sway, cy + 58 + i * 2)]
            c.stroke(blob(pts, closed=False), shade(sp["mane"], 0.08 * i), 5 - i * 0.6)
    torso = blob([(50, cy - 0.3 * th), (36, cy - 0.95 * th), (2, cy - 0.85 * th), (-30, cy - 0.98 * th),
                  (-48, cy - 0.72 * th), (-56, cy), (-47, cy + 0.78 * th), (-24, cy + 0.92 * th), (10, cy + th),
                  (36, cy + 0.88 * th), (50, cy + 0.42 * th)])
    c.fill(torso, Linear(0, cy - th, 0, cy + th, ((0, back), (0.5, side), (1, belly))))
    c.save()
    c.clip(torso)
    c.fill(torso, Linear(0, cy - th, 0, cy + th, ((0, (255, 255, 255, 46)), (0.35, (255, 255, 255, 0)),
                                                   (0.7, (0, 0, 0, 0)), (1, (0, 0, 0, 70)))))
    c.oval(-38, cy, 16, th * 0.9, Radial(-38, cy - 2, 16, th * 0.9, ((0, (255, 255, 255, 34)), (1, (255, 255, 255, 0)))))
    if sp["tail"] == "deer":
        c.oval(-54, cy - 2, 7, 10, (246, 240, 230))
    c.restore()
    if sp["tail"] == "deer":
        c.fill(blob([(-52, cy - 10), (-62, cy - 14 + 2 * sway), (-60, cy - 4), (-53, cy - 2)]), (246, 240, 230))
    draw_leg(26, offsets[1], True, False)
    draw_leg(-38, offsets[3], False, False)
    # cổ và đầu
    rad = math.radians(neck_angle)
    base = (38, cy - th * 0.35)
    end = (base[0] + math.cos(rad) * sp["neck"], base[1] - math.sin(rad) * sp["neck"])
    midp = (lerp(base[0], end[0], 0.5) + 4, lerp(base[1], end[1], 0.5))
    neck = ribbon([base, midp, end], [sp["neck_w"][0], lerp(*sp["neck_w"], 0.5), sp["neck_w"][1]])
    c.fill(neck, Linear(base[0], base[1], end[0] + 10, end[1], ((0, side), (1, back))))
    if sp.get("mane"):
        c.fill(ribbon([(base[0] - 6, base[1] - 10), (midp[0] - 7, midp[1] - 6), (end[0] - 4, end[1] - 6)], [8, 9, 5]),
               sp["mane"])
    head_angle = neck_angle * 0.35 - 38
    c.save()
    c.translate(*end)
    c.rotate(-head_angle)
    hl, hh = sp["head"], sp["neck_w"][1] * 0.6
    head = blob([(-4, -hh), (hl * 0.45, -hh * 0.95), (hl * 0.85, -hh * 0.5), (hl, hh * 0.1), (hl * 0.9, hh * 0.65),
                 (hl * 0.45, hh * 0.75), (-4, hh)])
    c.fill(head, Linear(0, -hh, 0, hh, ((0, back), (0.6, side), (1, belly))))
    if sp.get("blaze"):
        c.fill(blob([(hl * 0.2, -hh * 0.95), (hl * 0.75, -hh * 0.55), (hl * 0.92, -hh * 0.1), (hl * 0.7, -hh * 0.35)]),
               (242, 236, 226))
    if sp["tail"] == "fox":
        c.fill(blob([(hl * 0.35, hh * 0.2), (hl * 0.95, hh * 0.15), (hl * 0.6, hh * 0.75), (hl * 0.2, hh * 0.8)]),
               (248, 244, 236))
    c.oval(hl * 0.98, hh * 0.05, 2.6, 2.2, (20, 16, 14))
    eye(c, hl * 0.42, -hh * 0.35, 2.3)
    ear = sp["ear"]
    flick = 4 * math.sin(phase * TAU * 0.5)
    c.fill(blob([(hl * 0.05, -hh * 0.7), (-ear * 0.35, -hh - ear + flick * 0.2), (-ear * 0.05, -hh * 0.75)]),
           shade(back, -0.1))
    if antlers:
        for s in (-1, 1):
            x0 = hl * 0.12 + s * 2
            pts = [(x0, -hh * 0.8), (x0 - 6 + s * 2, -hh - 16), (x0 - 2 + s * 3, -hh - 32), (x0 + 6 + s * 2, -hh - 42)]
            c.stroke(blob(pts, closed=False), (120, 98, 70) if s < 0 else (150, 124, 90), 3.0)
            for t in (0.35, 0.65):
                px_, py_ = lerp(pts[1][0], pts[2][0], t), lerp(pts[1][1], pts[2][1], t)
                c.stroke(poly([(px_, py_), (px_ + 10, py_ - 9)], False), (150, 124, 90), 2.4)
    c.restore()


class Quad(Mover):
    """Thú bốn chân: đi, chạy; hươu dừng lại gặm cỏ rồi ngẩng lên."""

    def __init__(self, scene: Scene, kind: str, z: float, size: float, ground: float, speed: float, gait: str,
                 grazer: bool = False, coat: tuple | None = None, antlers: bool = False):
        super().__init__(scene, z, size, speed, ground, turn=0.01)
        self.sp, self.gait, self.grazer, self.coat, self.antlers = QUADS[kind], gait, grazer, coat, antlers
        self.phase, self.moving, self.timer, self.neck = self.rng.uniform(0, 1), True, self.rng.uniform(4, 12), 0.0
        self.neck_up = {"deer": 62, "horse": 48, "fox": 18}[kind]
        self.neck = self.neck_up
        self.go = 1.0

    def update(self, dt, scene):
        self.timer -= dt
        if self.grazer and self.timer <= 0:
            self.moving = not self.moving
            self.timer = self.rng.uniform(8, 18) if self.moving else self.rng.uniform(5, 10)
        self.go += clamp((1.0 if self.moving else 0.0) - self.go, -dt * 1.2, dt * 1.2)
        self.advance(dt, scene, self.speed * self.go)
        stride = self.sp["stride"] * (1.25 if self.gait == "gallop" else 1.0) * self.size / 100
        self.phase += dt * self.speed * self.go / max(stride * 2.0, 1e-3)
        target = self.neck_up if self.moving or (self.t % 9) > 6.5 else -48
        self.neck += clamp(target - self.neck, -dt * 60, dt * 60)

    def draw(self, c):
        shadow(c, self.x, self.y, self.size * 0.55)
        q, neck = quant(self.phase, 20, 1.0), round(self.neck / 10) * 10
        c.sprite(self, (q, neck), lambda k: draw_quad(k, self.sp, self.gait, q / 20, neck, self.coat, self.antlers),
                 (-112, -190, 128, 8), self.x, self.y, self.size, self.face)


def draw_rabbit(c: Canvas, crouch: float, stretch: float, ear: float, colors: tuple, ears: float = 1.0) -> None:
    """Thỏ (gốc toạ độ ở mặt đất): `crouch` 0..1 ngồi thu mình, `stretch` 0..1 duỗi người khi bật nhảy."""
    fur, belly, dark = colors
    c.save()
    c.rotate(-12 * stretch)
    hind_x = -26 - 18 * stretch
    c.fill(ribbon([(-24, -18), (hind_x, -8 + 4 * stretch), (hind_x - 6 - 12 * stretch, -1)], [14, 8, 5]), shade(fur, -0.15))
    body = blob([(28, -30 + 6 * stretch), (8, -40 + 8 * stretch), (-20, -38 + 10 * crouch), (-38, -24),
                 (-36, -8), (-16, -2), (14, -6), (30, -16)])
    c.fill(body, Linear(0, -40, 0, 0, ((0, fur), (0.65, mix(fur, belly, 0.3)), (1, belly))))
    c.oval(-28, -20, 16, 14, Radial(-28, -22, 16, 14, ((0, shade(fur, 0.15)), (1, fade(fur, 0)))))
    c.oval(-40, -24, 6, 6, (248, 246, 240))
    c.fill(ribbon([(20, -14), (26 + 14 * stretch, -4 + 2 * stretch), (32 + 20 * stretch, -2)], [7, 5, 4]), fur)
    hx, hy = 34 + 6 * stretch, -40 + 6 * stretch + 4 * crouch
    for s, col in ((-1, shade(fur, -0.25)), (1, fur)):
        c.save()
        c.translate(hx - 4 + s * 2, hy - 8)
        c.rotate(-18 + ear * 16 + 30 * stretch + s * 6)
        c.scale(1, ears)
        c.fill(blob([(0, 2), (-4, -16), (-2, -34), (3, -36), (5, -18), (4, 2)]), col)
        if ears > 0.5:
            c.fill(blob([(0.5, -2), (-1.5, -16), (0, -30), (2, -18), (2, -2)]), fade((220, 160, 160), 160))
        c.restore()
    c.fill(blob([(hx - 12, hy), (hx - 6, hy - 10), (hx + 6, hy - 10), (hx + 14, hy - 2), (hx + 12, hy + 6),
                 (hx, hy + 9), (hx - 10, hy + 6)]), Linear(hx, hy - 10, hx, hy + 9, ((0, fur), (1, mix(fur, belly, 0.4)))))
    eye(c, hx + 3, hy - 3, 2.6)
    c.oval(hx + 13, hy + 1, 1.6, 1.3, dark)
    c.restore()


class Hopper(Mover):
    """Thỏ, sóc: nhảy từng cú, nghỉ đánh hơi rồi nhảy tiếp."""

    def __init__(self, scene: Scene, z: float, size: float, ground: float, speed: float, colors: tuple, squirrel=False):
        super().__init__(scene, z, size, speed, ground, turn=0.02)
        self.colors, self.squirrel = colors, squirrel
        self.hop, self.rest, self.height = 0.0, self.rng.uniform(0, 3), 0.0

    def update(self, dt, scene):
        if self.rest > 0:
            self.rest -= dt
            self.t += dt
            self.face += clamp(self.dir - self.face, -dt * 3, dt * 3)
            return
        self.hop += dt * (2.6 if self.squirrel else 1.8)
        self.advance(dt, scene)
        if self.hop >= 1:
            self.hop = 0.0
            if self.rng.random() < (0.25 if self.squirrel else 0.35):
                self.rest = self.rng.uniform(1.0, 4.0)
        self.height = math.sin(math.pi * self.hop) * self.size * 0.5

    def draw(self, c):
        air = math.sin(math.pi * self.hop) if self.rest <= 0 else 0.0
        shadow(c, self.x, self.y, self.size * 0.35, 1 - 0.5 * air)
        air = round(air * 6) / 6
        ear = round(math.sin(self.t * 3) * 3) / 3 if self.rest > 0 else 0.0
        wave = round(math.sin(self.t * 4) * (0.3 if self.rest > 0 else 1.0) * 4) / 4
        resting = self.rest > 0
        c.sprite(self, (air, ear, wave, resting), lambda k: self.paint(k, air, ear, wave, resting),
                 (-72, -96, 72, 6), self.x, self.y - self.height, self.size, self.face)

    def paint(self, c, air, ear, wave, resting):
        crouch = 1.0 if resting else 1 - air
        if self.squirrel:
            fur = self.colors[0]
            c.fill(ribbon([(-30, -12), (-50, -30 - 6 * air), (-46, -58 + 4 * wave), (-30, -66 + 6 * wave)], [10, 20, 22, 10]),
                   Linear(-40, -66, -40, -10, ((0, shade(fur, 0.2)), (1, fur))))
        draw_rabbit(c, crouch, air, ear, self.colors, 0.4 if self.squirrel else 1.0)


# ---------------------------------------------------------------- chim đi trên cát

def draw_wader(c: Canvas, sp: dict, step: float, peck: float, moving: float) -> None:
    """Chim đứng/chạy trên cát (gốc ở mặt đất, đầu bên phải)."""
    leg, back, belly = sp["leg"], sp["back"], sp["belly"]
    hip = (0.0, -leg)
    for i, far in ((0.5, True), (0.0, False)):
        swing = math.sin((step + i) * TAU) * moving
        foot = (swing * leg * 0.45, -max(0.0, math.cos((step + i) * TAU)) * leg * 0.25 * moving)
        knee, foot = ik(hip, foot, leg * 0.55, leg * 0.55, forward=False)
        color = shade(sp["legs"], -0.3) if far else sp["legs"]
        c.stroke(poly([hip, knee, foot], False), color, 3.2)
    c.save()
    c.translate(*hip)
    c.rotate(peck * 28)
    body = blob([(30, -12), (14, -22), (-14, -20), (-40, -10), (-54, -4), (-36, 4), (-6, 8), (22, 4)])
    c.fill(body, Linear(0, -22, 0, 8, ((0, back), (0.55, mix(back, belly, 0.5)), (1, belly))))
    c.fill(blob([(14, -18), (-12, -18), (-44, -8), (-20, -4), (8, -8)]), Linear(0, -20, 0, -4, ((0, sp["wing"]), (1, shade(sp["wing"], -0.15)))))
    if sp.get("tip"):
        c.fill(blob([(-30, -10), (-56, -6), (-40, -2)]), sp["tip"])
    hx, hy = 30 + peck * 6, -26 + peck * 10
    c.fill(ribbon([(20, -12), (hx - 4, hy + 2)], [16, 10]), mix(back, belly, 0.6))
    c.oval(hx, hy, 9, 8, Linear(hx, hy - 8, hx, hy + 8, ((0, sp.get("head", back)), (1, belly))))
    c.fill(poly([(hx + 6, hy - 2), (hx + 6 + sp["bill"], hy + 1.5), (hx + 6, hy + 3)]), sp["beak"])
    eye(c, hx + 2, hy - 2, 1.8)
    c.restore()


WADERS = {
    "gull": dict(leg=26, back=(236, 238, 242), belly=(255, 255, 255), wing=(168, 178, 190), tip=(26, 26, 30),
                 legs=(232, 170, 90), beak=(246, 196, 40), bill=12),
    "sandpiper": dict(leg=30, back=(150, 126, 96), belly=(250, 248, 242), wing=(124, 102, 76), head=(140, 118, 90),
                      legs=(40, 36, 32), beak=(30, 28, 26), bill=18),
}


class Wader(Mover):
    def __init__(self, scene: Scene, kind: str, z: float, size: float, ground: float, speed: float):
        super().__init__(scene, z, size, speed, ground, turn=0.05)
        self.sp, self.step, self.state, self.timer, self.peck, self.move = WADERS[kind], 0.0, "run", 2.0, 0.0, 1.0

    def update(self, dt, scene):
        self.timer -= dt
        if self.timer <= 0:
            self.state = self.rng.choice(("run", "run", "peck", "stand"))
            self.timer = self.rng.uniform(1.0, 3.5)
        running = self.state == "run"
        self.move += clamp((1.0 if running else 0.0) - self.move, -dt * 4, dt * 4)
        self.advance(dt, scene, self.speed * self.move)
        self.step += dt * self.speed * self.move / max(self.size * 0.35, 1e-3)
        pecking = self.state == "peck" and math.sin(self.t * 6) > 0.2
        self.peck += clamp((1.0 if pecking else 0.0) - self.peck, -dt * 8, dt * 8)

    def draw(self, c):
        shadow(c, self.x, self.y, self.size * 0.3)
        q, peck, move = quant(self.step, 12, 1.0), round(self.peck * 4) / 4, round(self.move * 4) / 4
        c.sprite(self, (q, peck, move), lambda k: draw_wader(k, self.sp, q / 12, peck, move),
                 (-60, -self.sp["leg"] - 52, 64, 6), self.x, self.y, self.size, self.face)


def draw_crab(c: Canvas, step: float, wave: float) -> None:
    """Cua nhìn trước mặt (gốc ở mặt đất): tám chân bước so le, hai càng giơ."""
    shell, dark = (214, 78, 38), (150, 44, 20)
    for s in (-1, 1):
        for i in range(4):
            lift = max(0.0, math.sin((step + i * 0.25 + (s > 0) * 0.5) * TAU)) * 6
            hip = (s * (14 + i * 3), -14 + i * 1.5)
            knee = (s * (30 + i * 5), -24 + i * 3 - lift)
            foot = (s * (38 + i * 6), -lift * 0.3)
            c.stroke(poly([hip, knee, foot], False), shade(dark, -0.1 * i), 3.2)
        claw = wave if s > 0 else 0.3 * wave
        arm = [(s * 16, -20), (s * 30, -30 - 8 * claw), (s * 30, -42 - 10 * claw)]
        c.stroke(poly(arm, False), dark, 5)
        cx, cy = arm[-1]
        c.oval(cx, cy - 6, 8, 9, Radial(cx - 2, cy - 9, 9, 10, ((0, shade(shell, 0.25)), (1, shell))))
        c.stroke(poly([(cx - s * 2, cy - 14), (cx + s * 6, cy - 22 - 4 * claw)], False), shell, 4)
    body = blob([(-28, -14), (-22, -28), (0, -32), (22, -28), (28, -14), (14, -8), (-14, -8)])
    c.fill(body, Radial(0, -26, 34, 22, ((0, shade(shell, 0.3)), (0.6, shell), (1, dark))))
    for s in (-1, 1):
        c.stroke(poly([(s * 6, -30), (s * 8, -40)], False), dark, 2.2)
        c.oval(s * 8, -41, 2.6, 2.6, (20, 14, 12))


class Crab(Mover):
    def __init__(self, scene: Scene, z: float, size: float, ground: float, speed: float):
        super().__init__(scene, z, size, speed, ground, turn=0.15)
        self.step, self.wave, self.pause = 0.0, 0.0, 0.0

    def update(self, dt, scene):
        if self.pause > 0:
            self.pause -= dt
            self.t += dt
            self.wave = 0.5 + 0.5 * math.sin(self.t * 5)
            return
        if self.rng.random() < dt * 0.2:
            self.pause = self.rng.uniform(1, 3)
        self.wave = 0.0
        self.dir = self.dir if self.rng.random() > dt * 0.1 else -self.dir
        self.face = float(self.dir)
        self.advance(dt, scene)
        self.step += dt * 3.2

    def draw(self, c):
        shadow(c, self.x, self.y, self.size * 0.45)
        q, wave = quant(self.step, 12, 1.0), round(self.wave * 4) / 4
        c.sprite(self, (q, wave), lambda k: draw_crab(k, q / 12, wave), (-50, -72, 50, 6), self.x, self.y, self.size)


# ---------------------------------------------------------------- cảnh

def cloud_shape(x: float, y: float, w: float, h: float, rng: random.Random) -> tuple:
    items, n = [], max(4, int(w / (h * 0.7)))
    for i in range(n):
        t = i / (n - 1)
        r = h * (0.45 + 0.55 * math.sin(math.pi * t)) * rng.uniform(0.8, 1.1)
        items.append((x + t * w, y - r * 0.55, r, r * 0.8))
    items.append((x + w * 0.5, y - h * 0.1, w * 0.55, h * 0.35))
    return ellipses(items)


class Cloud:
    def __init__(self, scene: Scene, rng: random.Random, y: float, h: float, speed: float, alpha: int):
        self.x, self.y, self.h, self.speed, self.alpha = rng.uniform(-40, scene.w), y, h, speed, alpha
        self.w = h * rng.uniform(2.5, 5)
        self.shape = cloud_shape(0, 0, self.w, h, rng)

    def update(self, dt, scene):
        self.x += self.speed * dt
        if self.x > scene.w + 10:
            self.x = -self.w - 10

    def draw(self, c, lit=(255, 255, 255), dark=(196, 206, 222)):
        paint = Linear(0, -self.h * 1.2, 0, self.h * 0.4, ((0, fade(lit, self.alpha)), (0.55, fade(lit, self.alpha)),
                                                          (1, fade(dark, self.alpha))))
        c.sprite(self, 0, lambda k: k.fill(self.shape, paint),
                 (-self.h * 1.2, -self.h * 1.6, self.w + self.h * 1.2, self.h * 0.7), self.x, self.y)


class Scene:
    """Một cảnh: nền tĩnh (vẽ một lần vào ảnh đệm), lớp động phía sau, các con vật, lớp động phía trước."""

    name = ""
    haze = (200, 210, 220)
    fog = 0.5

    def __init__(self, width: float, seed: int):
        self.w, self.seed, self.t = width, seed, 0.0
        self.rng = random.Random(seed)
        self.creatures: list[Creature] = []
        self.count = max(1, round(width / 700))
        self.build()

    def build(self) -> None:  # pragma: no cover - lớp con thay
        pass

    def backdrop(self, c: Canvas) -> None:  # pragma: no cover - lớp con thay
        pass

    def behind(self, c: Canvas) -> None:
        pass

    def front(self, c: Canvas) -> None:
        pass

    def tick(self, dt: float) -> None:
        pass

    def update(self, dt: float) -> None:
        self.t += dt
        self.tick(dt)
        for creature in self.creatures:
            creature.update(dt, self)

    def draw(self, c: Canvas, between=None, front_z: float = 0.25) -> None:
        """Vẽ lớp sau, con vật (xa trước), lớp trước. Có `between` thì con vật gần (z < front_z) vẽ sau khi gọi
        nó: Stage dùng để con vật xa bị các ô biểu tượng che, con vật gần lướt qua trước biểu tượng."""
        self.behind(c)
        ordered = sorted(self.creatures, key=lambda k: -k.z)
        near = [k for k in ordered if between is not None and k.z < front_z]
        for creature in ordered:
            if creature not in near:
                c.fog = (self.haze, creature.z * self.fog)
                creature.draw(c)
        c.fog = None
        self.front(c)
        if between is not None:
            between()
            for creature in near:
                c.fog = (self.haze, creature.z * self.fog)
                creature.draw(c)
            c.fog = None


class Ocean(Scene):
    name = "ocean"
    haze = (24, 104, 150)
    fog = 0.75

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.kelp = [[rng.uniform(0, w), rng.uniform(40, 75), rng.uniform(0, TAU), rng.uniform(3, 5.5),
                      rng.choice(((70, 120, 40), (96, 128, 44), (52, 104, 52))), rng.random() < 0.35]
                     for _ in range(int(w / 110))]
        self.anemones = [[rng.uniform(60, w - 60), rng.choice(((236, 120, 170), (190, 120, 230), (250, 160, 110)))]
                         for _ in range(max(1, n))]
        self.rays = [(rng.uniform(0, w), rng.uniform(14, 34), rng.uniform(10, 30), rng.uniform(0, TAU))
                     for _ in range(int(w / 260) + 2)]
        self.bubbles = [[rng.uniform(0, w), rng.uniform(0, 100), rng.uniform(0.8, 2.2), rng.uniform(0, TAU)]
                        for _ in range(int(w / 130))]
        for ax, _ in self.anemones:
            for _ in range(2):
                self.creatures.append(Fish(self, "clown", 0.0, rng.uniform(18, 22), rng.uniform(70, 76), 10, home=ax))
        for _ in range(n):
            self.creatures.append(Fish(self, "bluetang", rng.uniform(0, 0.4), rng.uniform(28, 34), rng.uniform(30, 62), 22))
            self.creatures.append(Fish(self, "yellowtang", rng.uniform(0.1, 0.5), rng.uniform(24, 30), rng.uniform(28, 64), 20))
        self.creatures.append(Fish(self, "emperor", rng.uniform(0.1, 0.3), rng.uniform(30, 36), rng.uniform(40, 60), 16))
        self.creatures.append(School(self, 0.6, 18 + 4 * n, 13, rng.uniform(25, 45), 26))
        self.creatures.append(Turtle(self, 0.25, 60, 9, rng.uniform(30, 50)))
        for _ in range(n):
            self.creatures.append(Jelly(self, rng.uniform(0.5, 0.9), 34))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 100, ((0, (72, 182, 212)), (0.35, (26, 120, 168)),
                                                                (0.75, (10, 70, 120)), (1, (6, 44, 84)))))
        for tone, base, amp in (((20, 92, 132), 82, 22), ((16, 76, 112), 88, 14)):
            pts = [(x, base - amp * rng.random() ** 2) for x in range(-40, int(w) + 80, 46)]
            c.fill(area(pts, 102), tone)
        sand = [(x, 88 + 2.5 * math.sin(x * 0.02) + rng.uniform(-1, 1)) for x in range(-30, int(w) + 60, 30)]
        c.fill(area(sand, 102), Linear(0, 84, 0, 100, ((0, (176, 178, 138)), (1, (112, 118, 92)))))
        for _ in range(int(w / 25)):
            x, y = rng.uniform(0, w), rng.uniform(91, 99)
            c.stroke(blob([(x - 6, y), (x, y - 1), (x + 6, y)], closed=False), (210, 206, 160, 90), 0.8)
        for _ in range(int(w / 160) + 1):
            x, r = rng.uniform(0, w), rng.uniform(8, 16)
            c.fill(blob([(x - r, 92), (x - r * 0.7, 92 - r * 0.6), (x, 92 - r * 0.85), (x + r * 0.8, 92 - r * 0.5),
                         (x + r, 92), (x, 94)]), Radial(x - r * 0.3, 92 - r * 0.6, r * 1.4, r, ((0, (100, 112, 104)),
                                                                                                    (1, (40, 52, 54)))))
        for _ in range(int(w / 180) + 1):
            x, h = rng.uniform(0, w), rng.uniform(14, 26)
            color = rng.choice(((214, 92, 120), (236, 140, 70), (170, 90, 200)))
            self.coral(c, x, 90, h, color, rng, 4)
        for x, width, slant, ph in self.rays:  # tia nắng xuyên nước
            a = 30 + 14 * math.sin(ph)
            c.fill(poly([(x - width / 2, -2), (x + width / 2, -2), (x + width * 1.4 + slant, 100), (x - width * 0.6 + slant, 100)]),
                   Linear(0, 0, 0, 100, ((0, (230, 250, 255, round(a))), (1, (230, 250, 255, 0)))))
        for _ in range(int(w / 260) + 1):
            x, r = rng.uniform(0, w), rng.uniform(5, 8)
            c.oval(x, 90 - r * 0.4, r * 1.3, r, Radial(x - 2, 88 - r * 0.6, r * 1.6, r * 1.2, ((0, (226, 196, 120)), (1, (150, 120, 60)))))
            for i in range(4):
                c.stroke(blob([(x - r, 90 - i * 2), (x, 87 - i * 2.4 - r * 0.3), (x + r, 90 - i * 2)], closed=False),
                         (120, 96, 50, 120), 0.8)

    def coral(self, c, x, y, h, color, rng, depth):
        if depth == 0 or h < 2:
            return
        lean = rng.uniform(-25, 25)
        ex, ey = x + math.sin(math.radians(lean)) * h, y - math.cos(math.radians(lean)) * h
        c.stroke(poly([(x, y), (ex, ey)], False), shade(color, -0.1 * depth), 0.6 + depth * 0.7)
        for _ in range(2):
            self.coral(c, ex, ey, h * rng.uniform(0.55, 0.75), color, rng, depth - 1)

    def tick(self, dt):
        for b in self.bubbles:
            b[1] -= dt * (6 + b[2] * 5)
            b[3] += dt * 2.5
            if b[1] < -3:
                b[0], b[1] = self.rng.uniform(0, self.w), 102

    def behind(self, c):
        t = self.t
        wave = [(x, 3 + 1.6 * math.sin(x * 0.045 + t * 1.3) + math.sin(x * 0.11 - t * 0.7)) for x in range(-40, int(self.w) + 80, 40)]
        c.fill(blob(wave, closed=False) + (("L", wave[-1][0], -2), ("L", wave[0][0], -2), ("Z",)),
               Linear(0, 0, 0, 7, ((0, (220, 248, 255, 150)), (1, (190, 236, 255, 30)))))
        for i in range(int(self.w / 150)):
            x = (i * 150 + 40 * math.sin(t * 0.3 + i)) % self.w
            c.oval(x, 92 + 3 * math.sin(i * 1.7), 9 + 3 * math.sin(t + i), 1.6, (230, 250, 230, 40))
        for kelp in self.kelp:
            if not kelp[5]:
                self.draw_kelp(c, kelp)
        for anemone in self.anemones:
            q = quant(self.t * 1.1, 24)
            c.sprite(anemone, q, lambda k, a=anemone, q=q: self.paint_anemone(k, a[1], q * TAU / 24), (-24, -32, 24, 2),
                     anemone[0], 92)

    def draw_kelp(self, c, kelp):
        x, height, ph, width, color, _ = kelp
        q = quant(self.t * 0.8 + ph, 20)
        c.sprite(kelp, q, lambda k: self.paint_kelp(k, height, q * TAU / 20, width, color),
                 (-24, -height - 14, 34, 3), x, 92)

    def paint_kelp(self, c, height, sway, width, color):
        n, pts = 8, []
        for i in range(n):
            k = i / (n - 1)
            pts.append((math.sin(sway + k * 2.2) * 7 * k * k + k * 4, -height * k))
        c.fill(ribbon(pts, [width * (1.1 - 0.7 * i / (n - 1)) for i in range(n)]),
               Linear(-width, 0, width, 0, ((0, shade(color, -0.25)), (0.5, color), (1, shade(color, 0.15)))))
        for i in range(2, n, 2):
            px_, py_ = pts[i]
            s = 1 if i % 4 else -1
            c.fill(blob([(px_, py_), (px_ + s * width * 1.8, py_ - 5), (px_ + s * width * 2.4, py_ - 9), (px_ + s * 1, py_ - 3)]),
                   fade(shade(color, 0.1), 220))

    def paint_anemone(self, c, color, phase):
        for i in range(14):
            k = i / 13
            base = (-9 + k * 18, -7)
            sway = math.sin(phase + i * 0.6) * 3
            tip = (base[0] + (k - 0.5) * 14 + sway, -22 + abs(k - 0.5) * 8)
            c.stroke(blob([base, (lerp(base[0], tip[0], 0.5) + sway * 0.5, lerp(base[1], tip[1], 0.5)), tip], closed=False),
                     color, 2.4)
            c.oval(tip[0], tip[1], 1.4, 1.4, shade(color, 0.45))
        c.fill(blob([(-10, 0), (-9, -8), (9, -8), (10, 0)]), shade(color, -0.35))

    def front(self, c):
        for kelp in self.kelp:
            if kelp[5]:
                self.draw_kelp(c, kelp)
        for x, y, r, ph in self.bubbles:
            x += math.sin(ph) * 1.5
            c.stroke(ellipse(x, y, r, r), (220, 244, 255, 150), 0.5)
            c.oval(x - r * 0.35, y - r * 0.35, r * 0.3, r * 0.3, (255, 255, 255, 200))


class Shore(Scene):
    name = "shore"
    haze = (236, 222, 200)
    fog = 0.45

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.clouds = [Cloud(self, rng, rng.uniform(10, 26), rng.uniform(6, 10), rng.uniform(1.5, 3), 220) for _ in range(n + 2)]
        self.sparkles = [(rng.uniform(0, w), rng.uniform(44, 58), rng.uniform(0, TAU)) for _ in range(int(w / 25))]
        for _ in range(n + 1):
            z = rng.uniform(0, 0.6)
            self.creatures.append(Crab(self, z, 22, lerp(96, 80, z), 10))
        for _ in range(n):
            z = rng.uniform(0.2, 0.7)
            self.creatures.append(Wader(self, "sandpiper", z, 28, lerp(94, 78, z), 36))
        z = rng.uniform(0, 0.4)
        self.creatures.append(Wader(self, "gull", z, 42, lerp(96, 82, z), 12))
        for _ in range(n + 1):
            self.creatures.append(Flyer(self, "gull", rng.uniform(0.1, 0.8), 34, rng.uniform(14, 34), 40, soar=0.7))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 46), Linear(0, 0, 0, 44, ((0, (86, 150, 214)), (0.6, (162, 204, 234)), (1, (250, 226, 196)))))
        sx = rng.uniform(w * 0.2, w * 0.8)
        c.oval(sx, 30, 60, 30, Radial(sx, 30, 60, 30, ((0, (255, 250, 230, 200)), (0.25, (255, 236, 190, 90)), (1, (255, 230, 180, 0)))))
        c.oval(sx, 30, 6, 6, (255, 252, 236))
        hx = rng.uniform(0, w)
        c.fill(blob([(hx - 120, 44), (hx - 60, 38), (hx, 33), (hx + 50, 37), (hx + 110, 44)]), (120, 150, 170))
        c.fill(rect(-1, 42, w + 2, 22), Linear(0, 42, 0, 64, ((0, (60, 130, 170)), (0.5, (40, 140, 168)), (1, (90, 180, 190)))))
        c.fill(rect(-1, 42, w + 2, 1.2), (150, 190, 210, 160))
        sand = [(x, 62 + 1.5 * math.sin(x * 0.013)) for x in range(-30, int(w) + 60, 30)]
        c.fill(area(sand, 102), Linear(0, 60, 0, 100, ((0, (176, 150, 112)), (0.25, (204, 178, 134)), (1, (236, 214, 170)))))
        for _ in range(int(w / 12)):
            x, y = rng.uniform(0, w), rng.uniform(72, 100)
            c.oval(x, y, rng.uniform(0.4, 1.0), 0.4, fade(rng.choice(((160, 130, 96), (250, 240, 220))), 150))
        for _ in range(int(w / 140) + 1):
            x, y = rng.uniform(0, w), rng.uniform(80, 98)
            c.fill(blob([(x - 3, y), (x, y - 3), (x + 3, y), (x, y + 1)]), Linear(x, y - 3, x, y + 1, ((0, (252, 236, 226)), (1, (214, 170, 150)))))
        for _ in range(max(1, int(w / 900))):
            self.palm(c, rng.choice((rng.uniform(10, 60), rng.uniform(w - 60, w - 10))), 90, rng)

    def palm(self, c, x, y, rng):
        pts = [(x, y), (x + 4, y - 25), (x + 12, y - 50), (x + 22, y - 72)]
        c.fill(ribbon(pts, [7, 5.5, 4.5, 3.5]), Linear(x - 4, 0, x + 6, 0, ((0, (90, 66, 40)), (1, (150, 116, 72)))))
        for i in range(1, 12):
            k = i / 12
            px_, py_ = lerp(x, x + 22, k ** 1.4), lerp(y, y - 72, k)
            c.stroke(poly([(px_ - 3, py_), (px_ + 3, py_ - 1)], False), (70, 50, 30, 150), 0.8)
        top = pts[-1]
        for angle in (-160, -130, -100, -60, -25, 5, 30, 150):
            r = math.radians(angle)
            end = (top[0] + math.cos(r) * 34, top[1] + math.sin(r) * 18 + 12)
            midp = (lerp(top[0], end[0], 0.5), min(top[1], end[1]) - 6)
            c.fill(ribbon([top, midp, end], [3, 6, 1]), Linear(top[0], top[1], end[0], end[1], ((0, (40, 100, 40)), (1, (90, 150, 50)))))

    def tick(self, dt):
        for cloud in self.clouds:
            cloud.update(dt, self)

    def behind(self, c):
        for cloud in self.clouds:
            cloud.draw(c, dark=(214, 206, 214))
        t = self.t
        for x, y, ph in self.sparkles:
            a = max(0.0, math.sin(t * 2.2 + ph)) ** 6
            if a > 0.05:
                c.oval(x, y, 1.6, 0.5, (255, 255, 240, round(220 * a)))
        for i in range(2):
            y = 48 + i * 7 + (t * 1.5 + i * 3) % 7
            c.stroke(poly([(-2, y), (self.w + 2, y)], False), (190, 225, 235, 60), 0.6)
        run = 0.5 - 0.5 * math.cos(t * TAU / 9)
        front = [(x, 62 + run * (8 + 3 * math.sin(x * 0.01 + t * 0.2)) + math.sin(x * 0.06 + t) * 0.8)
                 for x in range(-60, int(self.w) + 120, 60)]
        c.fill(blob(front, closed=False) + (("L", front[-1][0], 60), ("L", front[0][0], 60), ("Z",)),
               Linear(0, 60, 0, 74, ((0, (120, 196, 204, 200)), (1, (200, 236, 236, 90)))))
        c.stroke(blob(front, closed=False), (255, 255, 255, 230), 1.6)


class Forest(Scene):
    name = "forest"
    haze = (170, 196, 176)
    fog = 0.6

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.leaves = [[rng.uniform(0, w), rng.uniform(-10, 100), rng.uniform(0, TAU), rng.choice(((200, 140, 40), (170, 90, 30), (130, 150, 50)))]
                       for _ in range(int(w / 150))]
        self.shafts = [(rng.uniform(0, w), rng.uniform(12, 30), rng.uniform(0, TAU)) for _ in range(int(w / 220) + 1)]
        coats = (None, ((120, 74, 40), (164, 110, 62), (232, 214, 190)))
        for i in range(n):
            z = rng.uniform(0.05, 0.5)
            self.creatures.append(Quad(self, "deer", z, 42, lerp(97, 84, z), 14, "walk", grazer=True,
                                       coat=coats[i % 2], antlers=i == 0))
        z = rng.uniform(0, 0.5)
        self.creatures.append(Quad(self, "fox", z, 30, lerp(97, 84, z), 26, "trot"))
        for _ in range(n + 1):
            z = rng.uniform(0, 0.6)
            self.creatures.append(Hopper(self, z, 18, lerp(97, 83, z), 22, ((150, 120, 92), (230, 220, 206), (40, 30, 30))))
        z = rng.uniform(0, 0.4)
        self.creatures.append(Hopper(self, z, 16, lerp(97, 84, z), 32, ((170, 84, 36), (236, 214, 190), (30, 20, 16)), squirrel=True))
        for _ in range(n + 1):
            self.creatures.append(Butterfly(self, rng.uniform(0, 0.5), 11, 40, 80))
        self.creatures.append(Flyer(self, "sparrow", 0.3, 16, rng.uniform(20, 40), 50, soar=0.2))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 100, ((0, (196, 222, 196)), (0.5, (146, 182, 148)), (1, (90, 120, 80)))))
        # Nhìn từ mặt đất: tán lá khép kín ở mép trên, thân cây lộ ra, càng xa càng mờ trong sương.
        layers = (((168, 196, 170), (150, 182, 150), 2.5, 22, 30), ((128, 160, 124), (96, 136, 90), 4.5, 34, 22),
                  ((84, 70, 52), (52, 92, 50), 8, 70, 14))
        for trunk_tone, leaf_tone, trunk_w, gap, canopy in layers:
            crowns = [(x, rng.uniform(-6, canopy * 0.6), rng.uniform(14, 26), rng.uniform(8, canopy * 0.6))
                      for x in range(-20, int(w) + 40, 14)]
            x = rng.uniform(-gap, 0)
            while x < w + gap:
                tw = trunk_w * rng.uniform(0.75, 1.25)
                lean = rng.uniform(-2, 2)
                c.fill(poly([(x - tw * 0.4, 0), (x + tw * 0.4, 0), (x + tw * 0.6 + lean, 92), (x - tw * 0.6 + lean, 92)]),
                       Linear(x - tw, 0, x + tw, 0, ((0, shade(trunk_tone, -0.25)), (0.65, shade(trunk_tone, 0.12)),
                                                     (1, shade(trunk_tone, -0.1)))))
                if trunk_w > 6:
                    for _ in range(9):
                        y = rng.uniform(canopy, 88)
                        c.stroke(poly([(x - tw * 0.3, y), (x + tw * 0.2, y + rng.uniform(1, 4))], False),
                                 fade(shade(trunk_tone, -0.4), 120), 0.7)
                    crowns.append((x + rng.uniform(-6, 6), canopy * 0.8, tw * 2.2, canopy * 0.5))
                x += gap * rng.uniform(0.7, 1.4)
            c.fill(ellipses(crowns), Linear(0, -5, 0, canopy * 1.3, ((0, shade(leaf_tone, -0.1)), (0.6, leaf_tone),
                                                                     (1, shade(leaf_tone, 0.18)))))
            for _ in range(int(w / 9)):
                x, y = rng.uniform(0, w), rng.uniform(0, canopy)
                c.oval(x, y, rng.uniform(1.5, 3.5), rng.uniform(1, 2.5), fade(shade(leaf_tone, rng.uniform(-0.2, 0.25)), 200))
            bushes = [(x + rng.uniform(-10, 10), 84 + rng.uniform(-2, 2), rng.uniform(6, 12), rng.uniform(4, 8))
                      for x in range(-10, int(w) + 20, 34)]
            c.fill(ellipses(bushes), Linear(0, 74, 0, 90, ((0, shade(leaf_tone, 0.1)), (1, shade(leaf_tone, -0.2)))))
        ground = [(x, 82 + 2 * math.sin(x * 0.02) + rng.uniform(-1, 1)) for x in range(-30, int(w) + 60, 30)]
        c.fill(area(ground, 102), Linear(0, 80, 0, 100, ((0, (88, 104, 56)), (0.4, (100, 86, 52)), (1, (74, 58, 36)))))
        for _ in range(int(w / 5)):
            x, y = rng.uniform(0, w), rng.uniform(84, 101)
            c.stroke(poly([(x, y), (x + rng.uniform(-2, 2), y - rng.uniform(2, 6))], False),
                     rng.choice(((80, 120, 50), (110, 140, 60), (60, 96, 44))), 0.8)
        for _ in range(int(w / 200) + 1):
            x, y = rng.uniform(0, w), rng.uniform(88, 98)
            c.stroke(poly([(x, y), (x, y - 4)], False), (236, 226, 210), 1.6)
            c.fill(blob([(x - 4, y - 3.5), (x, y - 7), (x + 4, y - 3.5)]), Linear(x, y - 7, x, y - 3, ((0, (210, 50, 40)), (1, (150, 30, 24)))))
            c.oval(x - 1, y - 5.5, 0.6, 0.5, (255, 255, 255))
        for _ in range(int(w / 160) + 1):
            x, y = rng.uniform(0, w), rng.uniform(90, 100)
            for i in range(7):
                a = math.radians(-160 + i * 23)
                end = (x + math.cos(a) * 12, y + math.sin(a) * 10)
                c.fill(ribbon([(x, y), (lerp(x, end[0], 0.5), min(y, end[1]) - 3), end], [1.5, 3.5, 0.5]), (60, 110, 44))

    def tick(self, dt):
        for leaf in self.leaves:
            leaf[1] += dt * 6
            leaf[2] += dt * 1.8
            leaf[0] += math.sin(leaf[2]) * dt * 8
            if leaf[1] > 98:
                leaf[0], leaf[1] = self.rng.uniform(0, self.w), -5

    def behind(self, c):
        for x, width, ph in self.shafts:
            a = 30 + 20 * math.sin(self.t * 0.2 + ph)
            c.fill(poly([(x, -2), (x + width, -2), (x + width * 1.6 + 20, 100), (x + width * 0.4 + 20, 100)]),
                   Linear(0, 0, 0, 100, ((0, (255, 250, 210, round(a))), (1, (255, 250, 210, 0)))))

    def front(self, c):
        for x, y, ph, color in self.leaves:
            c.save()
            c.translate(x, y)
            c.rotate(math.degrees(ph))
            c.scale(1, 0.4 + 0.6 * abs(math.cos(ph)))
            c.fill(blob([(-2.5, 0), (0, -1.4), (2.5, 0), (0, 1.4)]), color)
            c.restore()


class Sky(Scene):
    name = "sky"
    haze = (190, 214, 238)
    fog = 0.65

    def build(self):
        rng, n = self.rng, self.count
        self.clouds = [Cloud(self, rng, rng.uniform(15, 80), h, h * 0.25, a)
                       for h, a in [(rng.uniform(5, 8), 150) for _ in range(n + 3)] + [(rng.uniform(10, 16), 235) for _ in range(n + 1)]]
        self.clouds.sort(key=lambda k: k.h)
        self.creatures.append(Flyer(self, "eagle", 0.0, 46, rng.uniform(30, 50), 34, soar=3.0))
        for _ in range(n):
            self.creatures.append(Flyer(self, "gull", rng.uniform(0.2, 0.6), 28, rng.uniform(20, 70), 46, soar=0.8))
            self.creatures.append(Flyer(self, "swallow", rng.uniform(0, 0.4), 20, rng.uniform(20, 70), 95, soar=0.3))
        self.creatures.append(Flock(self, "goose", 0.75, 7, 22, rng.uniform(18, 35), 50))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 100, ((0, (38, 98, 186)), (0.55, (104, 162, 226)), (1, (206, 228, 246)))))
        sx = rng.uniform(w * 0.15, w * 0.85)
        c.oval(sx, 22, 90, 50, Radial(sx, 22, 90, 50, ((0, (255, 255, 240, 220)), (0.15, (255, 250, 220, 120)), (1, (255, 250, 220, 0)))))
        c.oval(sx, 22, 8, 8, (255, 255, 246))
        for i in range(int(w / 50) + 2):
            x = i * 50 + rng.uniform(-20, 20)
            c.fill(cloud_shape(x - 30, 102, rng.uniform(60, 110), rng.uniform(10, 16), rng),
                   Linear(0, 84, 0, 102, ((0, (255, 255, 255, 230)), (1, (214, 224, 240, 240)))))

    def tick(self, dt):
        for cloud in self.clouds:
            cloud.update(dt, self)

    def behind(self, c):
        for cloud in self.clouds[: len(self.clouds) // 2]:
            cloud.draw(c, dark=(188, 204, 228))

    def front(self, c):
        for cloud in self.clouds[len(self.clouds) // 2:]:
            cloud.draw(c, dark=(198, 210, 230))


class Meadow(Scene):
    name = "meadow"
    haze = (200, 220, 236)
    fog = 0.55

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.clouds = [Cloud(self, rng, rng.uniform(8, 24), rng.uniform(5, 9), rng.uniform(1, 2), 230) for _ in range(n + 2)]
        self.grass = [(rng.uniform(0, w), rng.uniform(94, 103), rng.uniform(5, 11), rng.uniform(0, TAU),
                       rng.choice(((86, 140, 50), (110, 160, 60), (70, 120, 40)))) for _ in range(int(w / 6))]
        coats = (((92, 44, 20), (150, 78, 38), (170, 98, 56)), ((40, 30, 26), (66, 50, 42), (92, 72, 60)),
                 ((206, 202, 196), (232, 228, 222), (246, 244, 240)))
        for i in range(n + 1):
            z = rng.uniform(0.05, 0.55)
            self.creatures.append(Quad(self, "horse", z, 46, lerp(97, 82, z), rng.choice((70, 80)), "gallop",
                                       coat=coats[i % 3]))
        for _ in range(n):
            z = rng.uniform(0, 0.6)
            self.creatures.append(Hopper(self, z, 17, lerp(97, 82, z), 22, ((176, 150, 120), (240, 232, 220), (40, 30, 30))))
        for _ in range(n + 2):
            self.creatures.append(Butterfly(self, rng.uniform(0, 0.5), 11, 50, 88))
        self.creatures.append(Flock(self, "sparrow", 0.6, 5, 14, rng.uniform(15, 30), 60))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 70, ((0, (70, 140, 214)), (0.7, (160, 204, 238)), (1, (226, 238, 244)))))
        peaks = [(x, 52 - rng.uniform(0, 26) ** 1.0) for x in range(-60, int(w) + 120, 60)]
        c.fill(area(peaks, 102), Linear(0, 26, 0, 60, ((0, (150, 170, 196)), (1, (120, 146, 170)))))
        c.save()
        c.clip(area(peaks, 102))
        c.fill(rect(-1, -1, w + 2, 41), Linear(0, 26, 0, 40, ((0, (250, 252, 255, 230)), (1, (240, 246, 252, 0)))))
        c.restore()
        for tone, base, amp, step in (((126, 168, 92), 66, 8, 120), ((100, 152, 66), 74, 6, 90), ((88, 142, 56), 82, 4, 70)):
            pts = [(x, base - amp * math.sin(x * 0.004 + rng.random()) - rng.uniform(0, amp)) for x in range(-step, int(w) + 2 * step, step)]
            c.fill(area(pts, 102), Linear(0, base - amp * 2, 0, 100, ((0, shade(tone, 0.12)), (1, shade(tone, -0.12)))))
        for _ in range(int(w / 70)):
            x, y = rng.uniform(0, w), rng.uniform(60, 72)
            c.fill(ellipses([(x + rng.uniform(-3, 3), y - rng.uniform(2, 6), rng.uniform(3, 5), rng.uniform(3, 5)) for _ in range(3)]),
                   (60, 104, 50))
            c.stroke(poly([(x, y), (x, y - 2)], False), (70, 56, 40), 1)
        for _ in range(int(w / 3)):
            x, y = rng.uniform(0, w), rng.uniform(80, 101)
            c.oval(x, y, 0.7, 0.7, rng.choice(((250, 250, 250), (250, 220, 60), (230, 90, 120), (170, 120, 230))))

    def tick(self, dt):
        for cloud in self.clouds:
            cloud.update(dt, self)

    def behind(self, c):
        for cloud in self.clouds:
            cloud.draw(c)

    def front(self, c):
        q = quant(self.t * 1.4, 32)
        c.sprite(self, ("grass", q), lambda k: self.paint_grass(k, q * TAU / 32), (-2, 80, self.w + 2, 104), 0, 0)

    def paint_grass(self, c, sway_phase):
        shape = ()
        for x, y, h, ph, _ in self.grass[::2]:
            sway = math.sin(sway_phase + ph + x * 0.01) * h * 0.25
            shape += blob([(x - 0.8, y), (x + sway * 0.5, y - h * 0.6), (x + sway, y - h), (x + 0.8, y)])
        c.fill(shape, Linear(0, 90, 0, 102, ((0, (130, 180, 70)), (1, (60, 110, 36)))))
        shape = ()
        for x, y, h, ph, _ in self.grass[1::2]:
            sway = math.sin(sway_phase + ph + x * 0.01) * h * 0.25
            shape += blob([(x - 0.8, y), (x + sway * 0.5, y - h * 0.6), (x + sway, y - h), (x + 0.8, y)])
        c.fill(shape, Linear(0, 90, 0, 102, ((0, (160, 196, 80)), (1, (80, 130, 44)))))


SCENE_TYPES = {cls.name: cls for cls in (Ocean, Shore, Forest, Sky, Meadow)}


def make_scene(name: str, width: float, seed: int) -> Scene:
    return SCENE_TYPES[name](width, seed)


# ---------------------------------------------------------------- GDI+ (chỉ Windows)

def gdiplus():  # pragma: no cover - chỉ có trên Windows
    """Thư viện GDI+ với kiểu tham số cho mọi hàm cảnh thiên nhiên dùng."""
    import ctypes

    gp = ctypes.windll.gdiplus
    P, I, F, UI, W = ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_uint, ctypes.c_wchar_p
    signatures = {
        "GdiplusStartup": [P, P, P], "GdiplusShutdown": [P], "GdipCreatePath": [I, P], "GdipDeletePath": [P],
        "GdipStartPathFigure": [P], "GdipClosePathFigure": [P], "GdipAddPathLine": [P, F, F, F, F],
        "GdipAddPathBezier": [P, F, F, F, F, F, F, F, F], "GdipAddPathEllipse": [P, F, F, F, F],
        "GdipAddPathArc": [P, F, F, F, F, F, F], "GdipFillPath": [P, P, P], "GdipDrawPath": [P, P, P],
        "GdipCreateSolidFill": [UI, P], "GdipCreateLineBrush": [P, P, UI, UI, I, P], "GdipSetLinePresetBlend": [P, P, P, I],
        "GdipCreatePathGradientFromPath": [P, P], "GdipSetPathGradientCenterColor": [P, UI],
        "GdipSetPathGradientSurroundColorsWithCount": [P, P, P], "GdipSetPathGradientCenterPoint": [P, P],
        "GdipSetPathGradientPresetBlend": [P, P, P, I], "GdipDeleteBrush": [P], "GdipCreatePen1": [UI, F, I, P],
        "GdipSetPenStartCap": [P, I], "GdipSetPenEndCap": [P, I], "GdipSetPenLineJoin": [P, I], "GdipDeletePen": [P],
        "GdipSaveGraphics": [P, P], "GdipRestoreGraphics": [P, UI], "GdipTranslateWorldTransform": [P, F, F, I],
        "GdipRotateWorldTransform": [P, F, I], "GdipScaleWorldTransform": [P, F, F, I], "GdipResetWorldTransform": [P],
        "GdipSetClipPath": [P, P, I], "GdipResetClip": [P], "GdipCreateBitmapFromScan0": [I, I, I, I, P, P],
        "GdipGetImageGraphicsContext": [P, P], "GdipDeleteGraphics": [P], "GdipDisposeImage": [P],
        "GdipGraphicsClear": [P, UI], "GdipSetSmoothingMode": [P, I], "GdipSetPixelOffsetMode": [P, I],
        "GdipDrawImageRectI": [P, P, I, I, I, I], "GdipDrawImageRectRectI": [P, P, I, I, I, I, I, I, I, I, I, P, P, P],
        "GdipCreateImageAttributes": [P], "GdipSetImageAttributesColorMatrix": [P, I, I, P, P, I],
        "GdipDisposeImageAttributes": [P], "GdipSaveImageToFile": [P, W, P, P], "GdipAddPathBeziers": [P, P, I],
        "GdipDrawImageRect": [P, P, F, F, F, F], "GdipSetInterpolationMode": [P, I], "GdipSetCompositingMode": [P, I],
    }
    for name, argtypes in signatures.items():
        getattr(gp, name).argtypes = argtypes
    return gp


def argb(color: tuple) -> int:
    r, g, b = (int(clamp(v, 0, 255)) for v in color[:3])
    a = int(clamp(color[3], 0, 255)) if len(color) > 3 else 255
    return a << 24 | r << 16 | g << 8 | b


class Surface:  # pragma: no cover - chỉ có trên Windows
    """Ảnh GDI+ ARGB nhân sẵn alpha; `pixels` là bộ nhớ có sẵn (DIB của cửa sổ) hoặc None để GDI+ tự cấp."""

    def __init__(self, gp, width: int, height: int, pixels=None):
        import ctypes
        self.gp, self.width, self.height = gp, width, height
        self.bitmap, self.gfx = ctypes.c_void_p(), ctypes.c_void_p()
        gp.GdipCreateBitmapFromScan0(width, height, width * 4 if pixels else 0, 0x000E200B, pixels, ctypes.byref(self.bitmap))
        gp.GdipGetImageGraphicsContext(self.bitmap, ctypes.byref(self.gfx))
        gp.GdipSetSmoothingMode(self.gfx, 4)
        gp.GdipSetPixelOffsetMode(self.gfx, 2)
        gp.GdipSetInterpolationMode(self.gfx, 3)  # song tuyến: ảnh đệm con vật trượt mượt dưới mức điểm ảnh
        self.canvas = GdipCanvas(gp, self.gfx)

    def close(self):
        self.gp.GdipDeleteGraphics(self.gfx)
        self.gp.GdipDisposeImage(self.bitmap)


class SpriteCache:  # pragma: no cover - chỉ có trên Windows
    """Ảnh đệm của từng tư thế con vật (LRU). Xoá sạch khi đổi cảnh hay đổi cỡ để id cũ không bị dùng nhầm."""

    def __init__(self, limit: int = 4000):
        from collections import OrderedDict
        self.items, self.limit = OrderedDict(), limit

    def get(self, key):
        image = self.items.get(key)
        if image is not None:
            self.items.move_to_end(key)
        return image

    def put(self, key, image):
        self.items[key] = image
        while len(self.items) > self.limit:
            self.items.popitem(last=False)[1].close()

    def clear(self):
        for image in self.items.values():
            image.close()
        self.items.clear()


class GdipCanvas(Canvas):  # pragma: no cover - chỉ có trên Windows
    def __init__(self, gp, gfx):
        import ctypes
        self.ctypes, self.gp, self.g, self.states = ctypes, gp, gfx, []
        self.sprites: SpriteCache | None = None  # có thì con vật vẽ qua ảnh đệm
        self.unit = 1.0  # điểm ảnh thiết bị trên một đơn vị cảnh

    def sprite(self, owner, key, painter, bounds, x, y, size=100.0, face=1.0, angle=0.0):
        """Phải gọi ở cấp cảnh (biến đổi hiện tại = scale(unit)). Không xoay và quay hẳn một phía thì chép thẳng
        ảnh đệm (đã lật sẵn nếu quay trái) vào toạ độ điểm ảnh nguyên: đường nhanh của GDI+."""
        if self.sprites is None:
            return super().sprite(owner, key, painter, bounds, x, y, size, face, angle)
        s = size / 100
        k = self.unit * s
        x0, y0, x1, y1 = bounds
        fast = not angle and abs(abs(face) - 1) < 1e-3
        mirror = fast and face < 0
        full = (id(owner), key, self.fog, round(k, 3), mirror)
        image = self.sprites.get(full)
        if image is None:
            image = Surface(self.gp, max(1, math.ceil((x1 - x0) * k) + 2), max(1, math.ceil((y1 - y0) * k) + 2))
            image.canvas.fog = self.fog
            image.canvas.translate(1 + x1 * k if mirror else 1 - x0 * k, 1 - y0 * k)
            image.canvas.scale(-k if mirror else k, k)
            painter(image.canvas)
            self.sprites.put(full, image)
        if fast:
            left = (x - x1 * s) if mirror else (x + x0 * s)
            self.save()
            self.gp.GdipResetWorldTransform(self.g)
            self.gp.GdipDrawImageRectI(self.g, image.bitmap, round(left * self.unit) - 1, round((y + y0 * s) * self.unit) - 1,
                                       image.width, image.height)
            self.restore()
            return None
        self.save()
        self.translate(x, y)
        if angle:
            self.rotate(angle)
        self.scale(face if abs(face) > 0.04 else math.copysign(0.04, face or 1.0), 1)
        pad = 1 / self.unit
        self.gp.GdipDrawImageRect(self.g, image.bitmap, x0 * s - pad, y0 * s - pad, image.width / self.unit,
                                  image.height / self.unit)
        self.restore()

    def save(self):
        state = self.ctypes.c_uint()
        self.gp.GdipSaveGraphics(self.g, self.ctypes.byref(state))
        self.states.append(state.value)

    def restore(self):
        self.gp.GdipRestoreGraphics(self.g, self.states.pop())

    def translate(self, x, y):
        self.gp.GdipTranslateWorldTransform(self.g, x, y, 0)

    def rotate(self, degrees):
        self.gp.GdipRotateWorldTransform(self.g, degrees, 0)

    def scale(self, sx, sy):
        self.gp.GdipScaleWorldTransform(self.g, sx, sy, 0)

    def path(self, shape):
        gp, ct = self.gp, self.ctypes
        path = ct.c_void_p()
        gp.GdipCreatePath(1, ct.byref(path))  # FillModeWinding: các hình chồng nhau hợp lại
        x = y = 0.0
        run = None  # các đoạn Bézier liền nhau gửi một lần (GdipAddPathBeziers) cho đỡ tốn lời gọi ctypes
        for cmd in shape:
            op = cmd[0]
            if op == "C":
                if run is None:
                    run = [x, y]
                run.extend(cmd[1:7])
                x, y = cmd[5], cmd[6]
                continue
            if run:
                gp.GdipAddPathBeziers(path, (ct.c_float * len(run))(*run), len(run) // 2)
                run = None
            if op == "M":
                gp.GdipStartPathFigure(path)
                x, y = cmd[1], cmd[2]
            elif op == "L":
                gp.GdipAddPathLine(path, x, y, cmd[1], cmd[2])
                x, y = cmd[1], cmd[2]
            elif op == "Z":
                gp.GdipClosePathFigure(path)
            else:  # "E"
                _, cx, cy, rx, ry = cmd
                gp.GdipStartPathFigure(path)
                gp.GdipAddPathEllipse(path, cx - rx, cy - ry, rx * 2, ry * 2)
        if run:
            gp.GdipAddPathBeziers(path, (ct.c_float * len(run))(*run), len(run) // 2)
        return path

    def brush(self, paint):
        gp, ct = self.gp, self.ctypes
        brush = ct.c_void_p()
        if isinstance(paint, Linear):
            stops = list(paint.stops)
            start, end = (ct.c_float * 2)(paint.x1, paint.y1), (ct.c_float * 2)(paint.x2, paint.y2 + (1e-3 if paint.y1 == paint.y2 and paint.x1 == paint.x2 else 0))
            gp.GdipCreateLineBrush(start, end, argb(stops[0][1]), argb(stops[-1][1]), 3, ct.byref(brush))
            if len(stops) > 2:
                self.blend(gp.GdipSetLinePresetBlend, brush, stops)
        elif isinstance(paint, Radial):
            outline = self.path(ellipse(paint.cx, paint.cy, paint.rx, paint.ry))
            gp.GdipCreatePathGradientFromPath(outline, ct.byref(brush))
            gp.GdipDeletePath(outline)
            gp.GdipSetPathGradientCenterColor(brush, argb(paint.stops[0][1]))
            gp.GdipSetPathGradientCenterPoint(brush, (ct.c_float * 2)(paint.cx, paint.cy))
            gp.GdipSetPathGradientSurroundColorsWithCount(brush, ct.byref(ct.c_uint(argb(paint.stops[-1][1]))), ct.byref(ct.c_int(1)))
            if len(paint.stops) > 2:
                self.blend(gp.GdipSetPathGradientPresetBlend, brush, [(1 - p, col) for p, col in reversed(paint.stops)])
        else:
            gp.GdipCreateSolidFill(argb(paint), ct.byref(brush))
        return brush

    def blend(self, setter, brush, stops):
        ct = self.ctypes
        stops = [(clamp(p), col) for p, col in stops]
        if stops[0][0] > 0:
            stops.insert(0, (0.0, stops[0][1]))
        if stops[-1][0] < 1:
            stops.append((1.0, stops[-1][1]))
        n = len(stops)
        setter(brush, (ct.c_uint * n)(*(argb(col) for _, col in stops)), (ct.c_float * n)(*(p for p, _ in stops)), n)

    def _fill(self, shape, paint):
        path, brush = self.path(shape), self.brush(paint)
        self.gp.GdipFillPath(self.g, brush, path)
        self.gp.GdipDeleteBrush(brush)
        self.gp.GdipDeletePath(path)

    def _stroke(self, shape, color, width):
        gp, ct = self.gp, self.ctypes
        pen, path = ct.c_void_p(), self.path(shape)
        gp.GdipCreatePen1(argb(color), width, 0, ct.byref(pen))  # UnitWorld: nét co giãn theo con vật
        gp.GdipSetPenStartCap(pen, 2)
        gp.GdipSetPenEndCap(pen, 2)
        gp.GdipSetPenLineJoin(pen, 2)
        gp.GdipDrawPath(self.g, pen, path)
        gp.GdipDeletePen(pen)
        gp.GdipDeletePath(path)

    def clip(self, shape):
        path = self.path(shape)
        self.gp.GdipSetClipPath(self.g, path, 1)  # CombineModeIntersect
        self.gp.GdipDeletePath(path)

    def punch(self, shape):
        """Xoá về trong suốt (ghi đè cả alpha) phần nằm trong `shape`: rẻ hơn nhiều so với vẽ cả khung qua vùng cắt."""
        path, brush = self.path(shape), self.brush((0, 0, 0, 0))
        self.gp.GdipSetCompositingMode(self.g, 1)  # SourceCopy
        self.gp.GdipFillPath(self.g, brush, path)
        self.gp.GdipSetCompositingMode(self.g, 0)  # SourceOver
        self.gp.GdipDeleteBrush(brush)
        self.gp.GdipDeletePath(path)

    def image(self, surface: Surface, x: int = 0, y: int = 0, opacity: float = 1.0):
        gp, ct = self.gp, self.ctypes
        if opacity >= 0.999:
            gp.GdipDrawImageRectI(self.g, surface.bitmap, x, y, surface.width, surface.height)
            return
        attributes = ct.c_void_p()
        gp.GdipCreateImageAttributes(ct.byref(attributes))
        matrix = (ct.c_float * 25)(*[1.0 if i in (0, 6, 12, 24) else 0.0 for i in range(25)])
        matrix[18] = clamp(opacity)
        gp.GdipSetImageAttributesColorMatrix(attributes, 0, 1, matrix, None, 0)
        gp.GdipDrawImageRectRectI(self.g, surface.bitmap, x, y, surface.width, surface.height, 0, 0,
                                  surface.width, surface.height, 2, attributes, None, None)
        gp.GdipDisposeImageAttributes(attributes)


def rounded_rect(x: float, y: float, w: float, h: float, r: float) -> tuple:
    k = r * 0.5523  # điều khiển Bézier xấp xỉ cung tròn
    return (("M", x + r, y), ("L", x + w - r, y), ("C", x + w - r + k, y, x + w, y + r - k, x + w, y + r),
            ("L", x + w, y + h - r), ("C", x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h),
            ("L", x + r, y + h), ("C", x + r - k, y + h, x, y + h - r + k, x, y + h - r),
            ("L", x, y + r), ("C", x, y + r - k, x + r - k, y, x + r, y), ("Z",))


class Stage:  # pragma: no cover - chỉ có trên Windows
    """Vẽ cảnh vào một Surface: nền tĩnh lưu đệm theo cảnh, chuyển cảnh hoà tan, khoét ô cho biểu tượng taskbar.

    `radius` > 0 thì vẽ trong khung bo góc (xem trước); 0 thì tràn hết bề mặt, không viền (phủ taskbar).
    """

    def __init__(self, gp, surface: Surface, radius: float = 0.0, line: float = 1.0):
        self.gp, self.surface, self.radius, self.line = gp, surface, radius, line
        self.units = surface.width / surface.height * 100
        self.layers: dict[int, Surface] = {}
        self.current: Scene | None = None
        self.previous: Scene | None = None
        self.fade = 1.0
        self.fader: Surface | None = None
        self.sprites = SpriteCache()
        self.wire(surface)

    def wire(self, target: Surface) -> None:
        target.canvas.sprites, target.canvas.unit = self.sprites, target.height / 100

    def show(self, name: str, seed: int, animate: bool) -> None:
        if self.current and self.current.name == name and self.current.seed == seed:
            return
        if self.previous:
            self.drop(self.previous)
        self.previous = self.current if animate else None
        if self.current and not animate:
            self.drop(self.current)
        self.current, self.fade = make_scene(name, self.units, seed), 0.0 if animate and self.previous else 1.0

    def drop(self, scene: Scene) -> None:
        layer = self.layers.pop(id(scene), None)
        if layer:
            layer.close()
        self.sprites.clear()

    def layer(self, scene: Scene) -> Surface:
        if id(scene) not in self.layers:
            layer = Surface(self.gp, self.surface.width, self.surface.height)
            k = self.surface.height / 100
            layer.canvas.scale(k, k)
            scene.backdrop(layer.canvas)
            self.layers[id(scene)] = layer
        return self.layers[id(scene)]

    def paint_scene(self, target: Surface, scene: Scene, tiles: tuple, solid: tuple = ()) -> None:
        canvas, k = target.canvas, target.height / 100
        canvas.image(self.layer(scene))
        canvas.save()
        canvas.scale(k, k)

        def between():  # khoét ô biểu tượng sau lớp xa, trước khi vẽ con vật gần
            canvas.save()
            canvas.scale(1 / k, 1 / k)
            canvas.punch(tiles)
            canvas.restore()

        scene.draw(canvas, between if tiles else None)
        canvas.restore()
        if solid:  # khay hệ thống, đồng hồ: không con nào được che
            canvas.punch(solid)

    def frame(self, dt: float, border: tuple | None = None, holes=(), solid=()) -> None:
        """Một khung hình. `holes` = [(x0, x1, y0, y1)] điểm ảnh: chỗ để trong suốt cho biểu tượng thật hiện qua;
        con vật gần vẫn lướt qua trước chúng, trừ các ô cũng có trong `solid` (khay, đồng hồ)."""
        s, gp = self.surface, self.gp
        self.current.update(dt)
        gp.GdipGraphicsClear(s.gfx, 0)
        if self.radius:
            frame = rounded_rect(0.5, 0.5, s.width - 1, s.height - 1, self.radius)
        else:
            frame = rect(0, 0, s.width, s.height)
        corner = s.height * 0.12
        tiles = tuple(cmd for x0, x1, y0, y1 in holes for cmd in rounded_rect(x0, y0, x1 - x0, y1 - y0, corner))
        clear = tuple(cmd for x0, x1, y0, y1 in solid for cmd in rounded_rect(x0, y0, x1 - x0, y1 - y0, corner))
        s.canvas.save()
        s.canvas.clip(frame)
        self.paint_scene(s, self.current, tiles, clear)
        if self.previous:
            self.previous.update(dt)
            self.fade = min(1.0, self.fade + dt / FADE_SECONDS)
            if self.fade >= 1.0:
                self.drop(self.previous)
                self.previous = None
            else:
                if self.fader is None:
                    self.fader = Surface(gp, s.width, s.height)
                    self.wire(self.fader)
                gp.GdipGraphicsClear(self.fader.gfx, 0)
                self.paint_scene(self.fader, self.previous, tiles, clear)
                s.canvas.image(self.fader, opacity=1 - smooth(self.fade))
        if self.radius:  # kính lõm nhẹ cho khung xem trước
            s.canvas.fill(frame, Linear(0, 0, 0, s.height, ((0, (0, 0, 0, 70)), (0.18, (0, 0, 0, 0)), (0.8, (0, 0, 0, 0)),
                                                             (1, (0, 0, 0, 40)))))
        s.canvas.restore()
        for x0, x1, y0, y1 in holes:  # viền kính mảnh quanh mỗi ô biểu tượng
            s.canvas.stroke(rounded_rect(x0 - 0.5, y0 - 0.5, x1 - x0 + 1, y1 - y0 + 1, corner), (255, 255, 255, 46), self.line)
        if border:
            s.canvas.stroke(frame, border, self.line)

    def close(self):
        for layer in self.layers.values():
            layer.close()
        self.sprites.clear()
        if self.fader:
            self.fader.close()


class Panel:  # pragma: no cover - cần Windows và GUI thật
    """Lớp phủ trong suốt, bấm xuyên qua, phủ kín taskbar, nằm ngay dưới cửa sổ widget.

    Mỗi 2 giây chụp riêng cửa sổ taskbar (`PrintWindow`, không dính lớp phủ hay widget), tìm các cột có biểu tượng
    và khoét chúng thành ô trong suốt: biểu tượng thật (kể cả hiệu ứng rê chuột, chấm đang chạy) hiện qua ô.
    Không chụp được thì ẩn để không bao giờ che mất biểu tượng. Tạm ẩn khi có ứng dụng toàn màn hình.
    Hoạt ảnh chạy bằng `WM_TIMER` trên luồng giao diện của widget.
    """

    def __init__(self, config: dict, scale: float, above=None):
        import ctypes
        import time
        from ctypes import wintypes as w

        self.ct, self.w, self.clock = ctypes, w, time
        u, g, P, I = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.c_void_p, ctypes.c_int
        self.u, self.g, self.gp = u, g, gdiplus()
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, I, I, I, I, w.HWND, w.HMENU,
                                      w.HINSTANCE, w.LPVOID]
        u.FindWindowW.restype = w.HWND
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, I, I, I, I, w.UINT]
        u.UpdateLayeredWindow.argtypes = [w.HWND, P, P, P, P, P, w.COLORREF, P, w.DWORD]
        u.ShowWindow.argtypes = [w.HWND, I]
        u.SetTimer.restype, u.SetTimer.argtypes = ctypes.c_size_t, [w.HWND, ctypes.c_size_t, w.UINT, P]
        u.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
        u.GetDC.restype, u.GetDC.argtypes = P, [w.HWND]
        u.ReleaseDC.argtypes = [w.HWND, P]
        u.PrintWindow.argtypes = [w.HWND, P, w.UINT]
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowRect.argtypes = [w.HWND, P]
        u.MonitorFromWindow.restype, u.MonitorFromWindow.argtypes = P, [w.HWND, w.DWORD]
        u.GetMonitorInfoW.argtypes = [P, P]
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, I]
        u.DestroyWindow.argtypes = [w.HWND]
        g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = P, [P]
        g.CreateDIBSection.restype, g.CreateDIBSection.argtypes = P, [P, P, w.UINT, P, P, w.DWORD]
        g.SelectObject.restype, g.SelectObject.argtypes = P, [P, P]
        g.DeleteObject.argtypes, g.DeleteDC.argtypes = [P], [P]
        kernel = ctypes.windll.kernel32
        kernel.GetModuleHandleW.restype = w.HINSTANCE

        class BitmapInfo(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                        ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                        ("image", ctypes.c_uint32), ("xppm", ctypes.c_int32), ("yppm", ctypes.c_int32),
                        ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]

        self.BitmapInfo = BitmapInfo
        self.scale, self.minutes, self.above = scale, config["natureMinutes"], above
        self.enabled, self.offset, self.shown, self.paused = True, 0, False, False
        self.rect = self.surface = self.stage = self.dc = self.dib = self.tiles = self.taskbar_color = None
        self.holes: list[tuple[int, int, int, int]] = []
        self.solid: list[tuple[int, int, int, int]] = []
        self.scanned, self.checked, self.raised, self.last = -1e9, 0.0, 0.0, time.monotonic()
        wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.proc = wndproc(self.on_message)

        class WndClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", wndproc), ("cb", I), ("wnd", I), ("inst", w.HINSTANCE),
                        ("icon", w.HANDLE), ("cursor", w.HANDLE), ("bg", w.HANDLE), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        inst = kernel.GetModuleHandleW(None)
        u.RegisterClassW(ctypes.byref(WndClass(0, self.proc, 0, 0, inst, None, None, None, None, "DevqNature")))
        ex_style = 0x80 | 0x08 | 0x08000000 | 0x00080000 | 0x20  # TOOLWINDOW|TOPMOST|NOACTIVATE|LAYERED|TRANSPARENT
        self.hwnd = u.CreateWindowExW(ex_style, "DevqNature", "devq nature", 0x80000000, 0, 0, 1, 1, None, None, inst, None)
        u.SetTimer(self.hwnd, 1, max(16, round(1000 / config["natureFps"])), None)

    def px(self, value: float) -> int:
        return max(1, round(value * self.scale))

    def on_message(self, hwnd, msg, wparam, lparam):
        if msg == 0x0113:  # WM_TIMER
            try:
                self.tick()
            except Exception:  # một khung hình lỗi không được làm sập widget
                pass
            return 0
        return self.u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def scan(self, bar: tuple):
        """([(x0, x1)] cột có biểu tượng tính từ mép trái taskbar, màu nền taskbar RGB); None nếu không chụp được."""
        ct, u, g = self.ct, self.u, self.g
        left, top, right, bottom = bar
        width, height = right - left, bottom - top
        handle = u.FindWindowW("Shell_TrayWnd", None)
        if not handle or width <= 0 or height <= 0:
            return None
        screen = u.GetDC(None)
        memdc, bits = g.CreateCompatibleDC(screen), ct.c_void_p()
        dib = g.CreateDIBSection(memdc, ct.byref(self.BitmapInfo(40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)), 0,
                                 ct.byref(bits), None, 0)
        old = g.SelectObject(memdc, dib)
        ok = u.PrintWindow(handle, memdc, 2)  # PW_RENDERFULLCONTENT: chụp được taskbar vẽ bằng XAML
        data = ct.string_at(bits, width * height * 4) if ok and bits else b""
        g.SelectObject(memdc, old)
        g.DeleteObject(dib)
        g.DeleteDC(memdc)
        u.ReleaseDC(None, screen)
        if not data or not any(data[3::4]):
            return None
        color = dominant(data, width, max(1, int(height * 0.06)), max(1, width // 160))
        rows = list(range(int(height * 0.22), int(height * 0.78), max(1, height // 24)))
        return busy_runs(busy_columns(data, width, rows, color), self.px(9), self.px(5)), color

    def place(self, bar: tuple, light: bool) -> None:
        """Gọi mỗi lần widget làm mới (khoảng 1 giây): phủ lại taskbar, đo lại biểu tượng mỗi 2 giây."""
        if not self.enabled:
            self.hide()
            return
        left, top, right, bottom = bar
        width, height = right - left, bottom - top
        now = self.clock.monotonic()
        if now - self.scanned > 2:
            self.scanned, found = now, self.scan(bar)
            self.tiles, self.taskbar_color = found if found else (None, self.taskbar_color)
        if self.tiles is None or width < 100 or height < 8:
            self.hide()  # không biết biểu tượng nằm đâu thì không phủ, tránh che mất taskbar
            return
        rect = (left, top, width, height)
        if self.rect is None or rect[2:] != self.rect[2:]:
            self.resize(width, height)
        self.rect = rect
        self.holes = [(x0, x1, round(height * 0.1), round(height * 0.9)) for x0, x1 in self.tiles]
        tray = self.w.RECT()
        if self.above and self.u.GetWindowRect(self.above, self.ct.byref(tray)):
            self.solid = [hole for hole in self.holes if hole[0] + left >= tray.left - self.px(4)]
        else:
            self.solid = []
        if not self.shown and not self.paused:
            self.shown = True
            self.tick()
            self.u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        self.raise_()

    def raise_(self) -> None:
        """Nổi trên taskbar (taskbar tự nhô lên mỗi khi được bấm) nhưng luôn nằm dưới widget."""
        if not self.shown or self.paused:
            return
        flags = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
        self.u.SetWindowPos(self.hwnd, self.w.HWND(-1), 0, 0, 0, 0, flags)
        if self.above:
            self.u.SetWindowPos(self.above, self.w.HWND(-1), 0, 0, 0, 0, flags)

    def resize(self, width: int, height: int) -> None:
        self.release()
        ct, g = self.ct, self.g
        screen = self.u.GetDC(None)
        self.dc, pixels = g.CreateCompatibleDC(screen), ct.c_void_p()
        self.dib = g.CreateDIBSection(self.dc, ct.byref(self.BitmapInfo(40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)), 0,
                                      ct.byref(pixels), None, 0)
        self.u.ReleaseDC(None, screen)
        g.SelectObject(self.dc, self.dib)
        self.surface = Surface(self.gp, width, height, pixels)
        self.stage = Stage(self.gp, self.surface, 0.0, max(1.0, self.scale))

    def release(self) -> None:
        if self.stage:
            self.stage.close()
            self.surface.close()
            self.g.DeleteObject(self.dib)
            self.g.DeleteDC(self.dc)
        self.stage = self.surface = self.dib = self.dc = None

    def fullscreen(self) -> bool:
        """Cửa sổ đang dùng có phủ kín màn hình không (game, video toàn màn hình, trình chiếu)."""
        ct, u, w = self.ct, self.u, self.w
        handle = u.GetForegroundWindow()
        if not handle:
            return False
        name = ct.create_unicode_buffer(64)
        u.GetClassNameW(handle, name, 64)
        if name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "DevqWidget", "DevqNature"):
            return False

        class MonitorInfo(ct.Structure):
            _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

        rect, info = w.RECT(), MonitorInfo(ct.sizeof(MonitorInfo))
        u.GetWindowRect(handle, ct.byref(rect))
        if not u.GetMonitorInfoW(u.MonitorFromWindow(handle, 2), ct.byref(info)):
            return False
        m = info.monitor
        return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom

    def tick(self) -> None:
        now = self.clock.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        if not self.shown or self.stage is None:
            return
        if now - self.checked > 1:
            self.checked = now
            paused = self.fullscreen()
            if paused != self.paused:
                self.paused = paused
                self.u.ShowWindow(self.hwnd, 0 if paused else 4)
        if self.paused:
            return
        if now - self.raised > 0.25:
            self.raised = now
            self.raise_()
        cycle, index, _ = schedule(self.clock.time(), self.minutes, self.offset)
        self.stage.show(SCENES[index], cycle, animate=True)
        self.stage.frame(dt, None, self.holes, self.solid)
        ct = self.ct
        x, y, width, height = self.rect
        blend = (ct.c_ubyte * 4)(0, 0, 255, 1)  # AC_SRC_OVER, alpha từng điểm ảnh
        self.u.UpdateLayeredWindow(self.hwnd, None, ct.byref((ct.c_long * 2)(x, y)), ct.byref((ct.c_long * 2)(width, height)),
                                   self.dc, ct.byref((ct.c_long * 2)(0, 0)), 0, blend, 2)

    def hide(self) -> None:
        if self.shown:
            self.u.ShowWindow(self.hwnd, 0)
            self.shown = False

    def toggle(self) -> None:
        self.enabled = not self.enabled
        if not self.enabled:
            self.hide()
            self.release()
            self.rect, self.scanned = None, -1e9

    def next_scene(self) -> None:
        self.offset += 1

    def scene_title(self) -> str:
        return TITLES[SCENES[schedule(self.clock.time(), self.minutes, self.offset)[1]]]

    def close(self) -> None:
        self.u.KillTimer(self.hwnd, 1)
        self.release()
        self.u.DestroyWindow(self.hwnd)


def render_png(path: Path, scene: str, width: int, height: int, seconds: float, seed: int = 7) -> None:  # pragma: no cover
    """Xem trước một khung hình của cảnh ra PNG (để duyệt thiết kế không cần chạy widget)."""
    import ctypes

    gp = gdiplus()

    class GpInput(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p), ("no_thread", ctypes.c_int),
                    ("no_codecs", ctypes.c_int)]

    token = ctypes.c_size_t()
    gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None)
    surface = Surface(gp, width, height)
    stage = Stage(gp, surface, max(2, height * 0.12), max(1.0, height / 40))  # khung bo góc cho dễ duyệt
    stage.show(scene, seed, animate=False)
    steps = max(1, int(seconds * 30))
    for _ in range(steps - 1):
        stage.current.update(seconds / steps)
    stage.frame(seconds / steps, (255, 255, 255, 78))

    class Guid(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    png = Guid(0x557CF406, 0x1A04, 0x11D3, (ctypes.c_ubyte * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))
    gp.GdipSaveImageToFile(surface.bitmap, str(path), ctypes.byref(png), None)
    stage.close()
    surface.close()
    gp.GdiplusShutdown(token.value)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - công cụ xem trước trên Windows
    parser = argparse.ArgumentParser(prog="widget_nature.py", description="Xem trước cảnh thiên nhiên của widget.")
    sub = parser.add_subparsers(dest="action", required=True)
    preview = sub.add_parser("preview", help="vẽ một khung hình ra PNG")
    preview.add_argument("output", type=Path)
    preview.add_argument("--scene", choices=SCENES, default="ocean")
    preview.add_argument("--width", type=int, default=900)
    preview.add_argument("--height", type=int, default=50)
    preview.add_argument("--time", type=float, default=12.0)
    preview.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)
    render_png(args.output, args.scene, args.width, args.height, args.time, args.seed)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
