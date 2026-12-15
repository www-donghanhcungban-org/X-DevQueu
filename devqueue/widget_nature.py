"""Cảnh thiên nhiên động phủ cả taskbar: cá bơi, chim bay, thú chạy nhảy luồn qua các biểu tượng ứng dụng.

Bộ ảnh 4K, sáu cảnh GDI+ và ba lựa chọn ánh sáng của hồ núi OpenGL.
Hình vector và lưới 3D chiếu phối cảnh được vẽ bằng GDI+,
cảnh 4K dùng ảnh cục bộ và OpenGL. Biểu tượng ứng dụng trên taskbar được khoét đúng hình (không ô, không
viền) để biểu tượng thật vẫn hiện và vẫn bấm được; chữ và biểu tượng trắng (khay, đồng hồ) được vẽ lại bằng màu
xanh. Con vật ở xa lượn sau biểu tượng, con vật ở gần lướt trước. Phần mô tả cảnh (hình dạng, chuyển động) chỉ
nói chuyện với lớp `Canvas` nên test được trên mọi hệ điều hành; phần vẽ thật (`GdipCanvas`, `Panel`) chỉ chạy
trên Windows.

    python widget_nature.py preview out.png [--scene ocean] [--width 900] [--height 50] [--time 12]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from array import array
from bisect import bisect_left
from collections import namedtuple
from functools import lru_cache
from pathlib import Path

TAU = math.tau
SCENES = ("ocean", "shore", "forest", "sky", "meadow", "savanna")
TITLES = {"ocean": "Dưới nước", "shore": "Bờ biển", "forest": "Rừng", "sky": "Bầu trời", "meadow": "Đồng cỏ",
          "savanna": "Thảo nguyên"}
FADE_SECONDS = 2.5
LAKES = ("alpine", "dawn", "moon")
CLASSICS = {"alpine": "Hoàng hôn", "dawn": "Ban mai", "moon": "Trăng xanh", **TITLES}


def read_vistas(folder: Path) -> dict:
    try:
        path = folder / "stills.json"
        if not path.is_file():
            path = folder / "catalog.json"
        rows = json.loads(path.read_text(encoding="utf-8"))
        return {row["id"]: row["title"] for row in rows}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


VISTAS = read_vistas(Path(__file__).with_name("vistas"))
GALLERY = {**CLASSICS, **VISTAS}


def rotation(config):
    if config.get("natureScene") == "cinema" and VISTAS:
        ids = config.get("naturePlaylist", "").split(",")
        return tuple(dict.fromkeys(k for k in ids if k in VISTAS)) or tuple(VISTAS)
    return SCENES + LAKES + tuple(VISTAS)


def shuffled(config):
    return config.get("natureScene") == "cinema" and config.get("natureShuffle", False)


def shuffle_step(config, now, advance=False, rng=None):
    """Widget là nơi duy nhất tăng vị trí. Khi máy ngủ, không bỏ qua ảnh."""
    if not shuffled(config) or not VISTAS:
        return {}
    ids = rotation(config)
    order = config.get("natureOrder", "").split(",")
    cursor = config.get("natureOffset", 0)
    start = config.get("natureEpoch", 0)
    period = max(1, config["natureMinutes"])*60
    valid = len(order) == len(ids) and set(order) == set(ids) and 0 <= cursor < len(ids)
    if valid and not advance and start <= now < start+period:
        return {}
    rng = rng or random.SystemRandom()
    if not valid:
        # Giữ các ảnh đã xem ở đầu danh sách khi thư viện được bổ sung.
        if order != [""] and 0 <= cursor < len(order) and order[cursor] in ids:
            seen = list(dict.fromkeys(key for key in order[:cursor+1] if key in ids))
            seen.remove(order[cursor])
            seen.append(order[cursor])
        else:
            seen = [ids[cursor % len(ids)]]
        displayed = set(seen)
        remaining = [key for key in ids if key not in displayed]
        rng.shuffle(remaining)
        order, cursor = seen+remaining, len(seen)-1
    elif advance or now >= start+period:
        cursor += 1
        if cursor == len(order):
            last = order[-1]
            rng.shuffle(order)
            if len(order) > 1 and order[0] == last:
                swap = rng.randrange(1, len(order))
                order[0], order[swap] = order[swap], order[0]
            cursor = 0
    return {"natureOrder": ",".join(order), "natureOffset": cursor, "natureEpoch": int(now)}


def scene_choice(config: dict, now: float) -> tuple[str, int]:
    """Cùng nguồn thời gian cho desktop và taskbar, cảnh ghim có hạt giống riêng cố định."""
    key = config.get("natureScene", "auto")
    if key in GALLERY:
        return key, 7 + tuple(GALLERY).index(key)
    if shuffled(config):
        order = config.get("natureOrder", "").split(",")
        index = config.get("natureOffset", 0)
        if 0 <= index < len(order) and order[index] in VISTAS:
            return order[index], index
        playlist = rotation(config)
        return playlist[index % len(playlist)], index
    epoch = config.get("natureEpoch", 0)
    cycle, _, _ = schedule(max(0, now-epoch), config["natureMinutes"], config.get("natureOffset", 0))
    playlist = rotation(config)
    return playlist[cycle % len(playlist)], cycle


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


@lru_cache(maxsize=8192)
def _mix_cached(c1: tuple, c2: tuple, k: float) -> tuple:
    return tuple(round(lerp(a, b, k)) for a, b in zip(c1, c2)) + tuple(c1[len(c2):])


def mix(c1: tuple, c2: tuple, k: float) -> tuple:
    """Trộn màu; giữ alpha và tái dùng những màu lặp lại trong ảnh sprite."""
    return _mix_cached(tuple(c1), tuple(c2), k)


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


INK = (16, 52, 120)  # xanh đậm thay cho chữ và biểu tượng trắng khi nền taskbar không phải màu xanh
GLOW = (236, 244, 255)  # quầng sáng mờ quanh chữ xanh để vẫn đọc được trên cảnh tối (biển đêm, rừng)
ICE = (246, 250, 255)


def ink_color(background: tuple | None) -> tuple:
    """Màu vẽ lại chữ/biểu tượng trắng: chính màu nền taskbar nếu nó là xanh đậm, không thì xanh `INK`."""
    if background:
        red, green, blue = background
        if blue >= red + 16 and blue >= green and 0.299 * red + 0.587 * green + 0.114 * blue < 110:
            return tuple(background)
    return INK


def cut_rects(spans: list[list[tuple[int, int]]]) -> list[tuple[int, int, int, int]]:
    """Gộp các đoạn ngang theo từng hàng thành hình chữ nhật (x, y, rộng, cao): đoạn giống hệt ở hàng kế tiếp
    thì kéo dài hình chữ nhật xuống thay vì thêm hình mới."""
    done: list[tuple[int, int, int, int]] = []
    open_: dict[tuple[int, int], list[int]] = {}
    for y, row in enumerate(spans + [[]]):
        keep = {}
        for span in row:
            if span in open_:
                keep[span] = open_.pop(span)
                keep[span][1] += 1
            else:
                keep[span] = [y, 1]
        done.extend((a, top, b - a, height) for (a, b), (top, height) in open_.items())
        open_ = keep
    return sorted(done, key=lambda r: (r[1], r[0]))


def cut_cluster(pixels: bytes, width: int, x0: int, x1: int, y0: int, y1: int, background: tuple, ink: tuple,
                lo: int = 46, core: int = 56, white: float = 0.8, spread: int = 1) -> tuple[list, bytearray]:
    """Tách một cụm biểu tượng của ảnh chụp taskbar (BGRA rộng `width`, nền `background` RGB) trong khung
    [x0, x1) × [y0, y1). Trả về (lỗ khoét [(x, y, rộng, cao)], ảnh BGRA nhân sẵn alpha cỡ khung), toạ độ tính
    từ góc khung.

    Cụm chia thành mảnh theo các cột liền nhau khác nền (lệch tổng ba kênh ≥ `lo`; ô sáng khi rê chuột thấp hơn).
    Mảnh gần như toàn trắng/xám (chữ, đồng hồ, biểu tượng khay) không khoét mà vẽ lại bằng màu `ink` với quầng
    sáng mờ loang `spread` điểm ảnh; mảnh có màu (biểu tượng ứng dụng) khoét đúng phần lõi (lệch ≥ `core`) để biểu tượng thật hiện qua
    và vẫn đổi trạng thái tức thì, viền chống răng cưa mỏng vẽ lại từ ảnh chụp cho mép mượt."""
    w, h = x1 - x0, y1 - y0
    br, bgr, bb = background
    room = (max(1, 255 - br), max(1, 255 - bgr), max(1, 255 - bb))
    dist, cover, neutral = [0] * (w * h), [0.0] * (w * h), [False] * (w * h)
    used = [False] * w
    for y in range(h):
        base = ((y0 + y) * width + x0) * 4
        row = pixels[base:base + w * 4]
        blues, greens, reds = row[0::4], row[1::4], row[2::4]
        if (max(abs(max(blues) - bb), abs(min(blues) - bb)) + max(abs(max(greens) - bgr), abs(min(greens) - bgr)) +
                max(abs(max(reds) - br), abs(min(reds) - br))) < lo:
            continue  # cả hàng là nền: bỏ qua nhanh
        for x in range(w):
            b, g, r = blues[x], greens[x], reds[x]
            d = abs(b - bb) + abs(g - bgr) + abs(r - br)
            if d < lo // 3:
                continue
            k = y * w + x
            cr, cg, cb = (r - br) / room[0], (g - bgr) / room[1], (b - bb) / room[2]
            low, high = min(cr, cg, cb), max(cr, cg, cb)
            cover[k] = (cr + cg + cb) / 3
            if low > 0 and high - low < 0.05 and high < 0.2:
                continue  # lớp trắng rất mờ: ô sáng và viền ô khi rê chuột hay ứng dụng đang mở, không phải biểu tượng
            dist[k], neutral[k] = d, low > 0.1 and high - low < 0.2
            if d >= lo:
                used[x] = True
    rects: list[tuple[int, int, int, int]] = []
    image = bytearray(w * h * 4)
    x = 0
    while x < w:
        if not used[x]:
            x += 1
            continue
        start = x
        while x < w and used[x]:
            x += 1
        weight = whiteish = 0
        for y in range(h):
            for k in range(y * w + start, y * w + x):
                if dist[k] >= lo:
                    weight += dist[k]
                    whiteish += dist[k] if neutral[k] else 0
        if whiteish >= white * weight:
            _glyph(image, w, h, max(0, start - spread), min(w, x + spread), cover, ink, spread)
        else:
            rects.extend(_icon(image, pixels, width, x0, y0, w, h, start, x, dist, lo, core))
    return rects, image


def _glyph(image: bytearray, w: int, h: int, a: int, b: int, cover: list, ink: tuple, spread: int) -> None:
    """Vẽ lại chữ trắng bằng màu `ink` (độ phủ = độ trắng) trên quầng sáng `GLOW` loang `spread` điểm ảnh."""
    halo = (9, 21, 36) if ink == ICE else GLOW
    alpha = [[clamp((cover[y * w + x] - 0.1) / 0.75) for x in range(a, b)] for y in range(h)]
    n = b - a
    halos = []
    for reach in range(1, spread + 1):  # loang ngang rồi dọc, mỗi vòng xa hơn mờ hơn
        wide = [[max(row[max(0, i - reach):i + reach + 1]) for i in range(n)] for row in alpha]
        halos.append((0.62 * (spread + 1 - reach) / spread,
                      [[max(row[i] for row in wide[max(0, y - reach):y + reach + 1]) for i in range(n)] for y in range(h)]))
    for y in range(h):
        for i in range(n):
            ia, ga = alpha[y][i], max(level * grid[y][i] for level, grid in halos)
            if ga <= 0:
                continue
            out, k = ia + ga * (1 - ia), (y * w + a + i) * 4
            image[k:k + 4] = bytes((round(ink[2] * ia + halo[2] * ga * (1 - ia)), round(ink[1] * ia + halo[1] * ga * (1 - ia)),
                                    round(ink[0] * ia + halo[0] * ga * (1 - ia)), round(out * 255)))


def _icon(image: bytearray, pixels: bytes, width: int, x0: int, y0: int, w: int, h: int, a: int, b: int,
          dist: list, lo: int, core: int) -> list:
    """Lõi biểu tượng có màu thành lỗ khoét. Mép mờ chép từ ảnh chụp, nửa trong suốt: điểm lệch giữa `lo` và
    `core`, và điểm lệch ít hơn nhưng nằm sát lõi (răng cưa ngoài cùng)."""
    spans: list[list[tuple[int, int]]] = []
    faint, a, b = lo // 3, max(0, a - 1), min(w, b + 1)  # thêm một cột mỗi bên: răng cưa ngoài cùng của mảnh
    for y in range(h):
        row, start = [], None
        for x in range(a, b + 1):
            d = dist[y * w + x] if x < b else 0
            if d >= core and start is None:
                start = x
            elif d < core and start is not None:
                row.append((start, x))
                start = None
            if faint <= d < core and (d >= lo or any(
                    0 <= xx < w and 0 <= yy < h and dist[yy * w + xx] >= core
                    for xx, yy in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)))):
                alpha = 0.6 * (d - faint) / (core - faint)
                i, j = (y * w + x) * 4, ((y0 + y) * width + x0 + x) * 4
                image[i:i + 4] = bytes((round(pixels[j] * alpha), round(pixels[j + 1] * alpha),
                                        round(pixels[j + 2] * alpha), round(alpha * 255)))
        spans.append(row)
    return cut_rects(spans)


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


def ribbon_outline(points, widths) -> tuple:
    """Hai mép của dải có bề rộng thay đổi, dùng cả cho đường cong và mặt cắt 3D."""
    left, right, n = [], [], len(points)
    for i, (x, y) in enumerate(points):
        ax, ay = points[max(i - 1, 0)]
        bx, by = points[min(i + 1, n - 1)]
        length = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny, half = -(by - ay) / length, (bx - ax) / length, widths[i] / 2
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    return tuple(left + right[::-1])


def ribbon(points, widths) -> tuple:
    """Dải mềm có bề rộng thay đổi dọc theo đường đi qua `points` (thân rong, cổ, đuôi)."""
    return blob(ribbon_outline(points, widths))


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
    return math.floor(value / period * steps) % steps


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


def merge_mesh_faces(faces: list, convex: bool = False) -> list[tuple[tuple, float]]:
    """Gộp mặt cùng sáng; chỉ gộp toàn cục khi mặt trước của lưới lồi không chồng nhau."""
    groups = []
    indices = {}
    for z, shape, light in sorted(faces, key=lambda face: face[0]):
        key = round(light, 6)
        if convex and key in indices:
            groups[indices[key]][0] += shape
        elif groups and not convex and key == groups[-1][2]:
            groups[-1][0] += shape
        else:
            indices[key] = len(groups)
            groups.append([shape, light, key])
    return [(shape, light) for shape, light, _ in groups]


@lru_cache(maxsize=512)
def fish_mesh(depth: float, phase: float) -> tuple[tuple[tuple, float], ...]:
    """Lưới thân cá 3D: mặt cắt elip, quay nhẹ theo nhịp bơi rồi chiếu phối cảnh.

    Trả mặt đa giác theo thứ tự xa đến gần và hệ số sáng Lambert; camera ở phía +z.
    """
    rings, sides = 6, 8
    yaw = 0.26 * math.sin(phase)
    cy, sy = math.cos(yaw), math.sin(yaw)
    vertices = []
    for i in range(rings + 1):
        x = -39 + 84 * i / rings
        profile = max(0.02, math.sin(math.pi * i / rings) ** 0.65)
        ring = []
        for j in range(sides):
            angle = TAU * j / sides
            y = depth * profile * math.sin(angle)
            z = depth * 0.55 * profile * math.cos(angle)
            ring.append((x * cy + z * sy, y, -x * sy + z * cy))
        vertices.append(ring)
    faces = []
    for i in range(rings):
        for j in range(sides):
            points = [vertices[i][j], vertices[i + 1][j], vertices[i + 1][(j + 1) % sides], vertices[i][(j + 1) % sides]]
            # Chỉ vẽ nửa hướng về camera; mặt còn lại bị thân che.
            angle = TAU * (j + 0.5) / sides
            if math.cos(angle) <= 0:
                continue
            light = clamp(0.70 - 0.25 * math.sin(angle) + 0.22 * math.cos(angle) * (cy - 0.5 * sy), 0.35, 1.15)
            projected = [(x * 220 / (220 - z), y * 220 / (220 - z)) for x, y, z in points]
            faces.append((sum(p[2] for p in points) / 4, poly(projected), light))
    return tuple(merge_mesh_faces(faces, convex=True))


@lru_cache(maxsize=128)
def marked_fish_mesh(depth: float, phase: float, pattern: str) -> tuple[tuple[tuple, float, str], ...]:
    """Lưới cá gắn hoa văn theo vị trí trên bề mặt, không phụ thuộc mặt phẳng màn hình."""
    rings, sides = 24, 32 if pattern == "emperor" else 16
    yaw = 0.26 * math.sin(phase)
    cy, sy = math.cos(yaw), math.sin(yaw)
    vertices = []
    for i in range(rings + 1):
        x = -39 + 84 * i / rings
        profile = max(0.02, math.sin(math.pi * i / rings) ** 0.65)
        row = []
        for j in range(sides):
            a = TAU * j / sides
            y, z = depth * profile * math.sin(a), depth * 0.55 * profile * math.cos(a)
            row.append((x * cy + z * sy, y, -x * sy + z * cy))
        vertices.append(row)
    groups = {}
    for i in range(rings):
        x = -39 + 84 * (i + 0.5) / rings
        for j in range(sides):
            angle = TAU * (j + 0.5) / sides
            if math.cos(angle) <= 0:
                continue
            points = [vertices[i][j], vertices[i + 1][j], vertices[i + 1][(j + 1) % sides], vertices[i][(j + 1) % sides]]
            if pattern == "clown":
                distance = min(abs(x - center) for center in (-27, 4, 33))
                material = "white" if distance < 3.8 else "edge" if distance < 5.5 else "body"
            elif pattern == "tang":  # dải tối dọc lưng, để lại mảng xanh giữa thân
                y = math.sin(angle)
                material = "mark" if -0.82 < y < -0.1 and -32 < x < 32 else "body"
                if -24 < x < 9 and -0.68 < y < -0.38:
                    material = "body"
            elif pattern == "spine":  # cá đuôi gai vàng: gai trắng nhỏ gần cuống đuôi
                material = "mark" if -35 < x < -28 and abs(math.sin(angle)) < 0.25 else "body"
            else:  # cá thiên thần hoàng đế: sọc vàng chạy quanh thân và mặt nạ tối
                material = "mark" if -35 < x < 30 and j % 2 == 0 else "body"
                if x > 30 and -0.85 < math.sin(angle) < 0.35:
                    material = "edge"
            light = round(clamp(0.70 - 0.25 * math.sin(angle) + 0.22 * math.cos(angle) * (cy - 0.5 * sy), 0.35, 1.15) * 4) / 4
            projected = [(px * 220 / (220 - pz), py * 220 / (220 - pz)) for px, py, pz in points]
            key = (material, round(light, 6))
            if key not in groups:
                groups[key] = [(), light]
            groups[key][0] += poly(projected)
    return tuple((shape, light, material) for (material, _), (shape, light) in groups.items())


def coral_mesh(height: float, rng, depth: int) -> list[tuple[tuple, float]]:
    """Các nhánh san hô là ống 3D thuôn dần, chiếu lên mặt phẳng theo camera +z."""
    segments = []

    def branch(start, length, level, lean):
        if level == 0 or length < 2:
            return
        end = (start[0] + math.sin(lean) * length, start[1] - math.cos(lean) * length,
               start[2] + rng.uniform(-0.35, 0.35) * length)
        index = len(segments)
        segments.append(None)
        for side in (-1, 1):
            angle = clamp(lean + side * math.radians(rng.uniform(15, 35)), -1.2, 1.2)
            branch(end, length * rng.uniform(0.55, 0.75), level - 1, angle)
        segments[index] = (start, end, 0.6 + level * 0.7, len(segments) == index + 1)

    branch((0.0, 0.0, 0.0), height, depth, math.radians(rng.uniform(-12, 12)))
    faces = []
    sides = 8
    for start, end, radius, terminal in segments:
        dx, dy, dz = (end[i] - start[i] for i in range(3))
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        # Hai vector đơn vị vuông góc với trục nhánh.
        horizontal = math.hypot(dx, dy)
        u = (-dy / horizontal, dx / horizontal, 0.0)
        v = (-dz * u[1] / length, dz * u[0] / length, horizontal / length)
        rings = []
        for center, r in ((start, radius), (end, radius * 0.62)):
            ring = []
            for j in range(sides):
                angle = TAU * j / sides
                normal = tuple(u[k] * math.cos(angle) + v[k] * math.sin(angle) for k in range(3))
                ring.append(tuple(center[k] + r * normal[k] for k in range(3)))
            rings.append(ring)
        for j in range(sides):
            angle = TAU * (j + 0.5) / sides
            normal = tuple(u[k] * math.cos(angle) + v[k] * math.sin(angle) for k in range(3))
            if normal[2] <= 0:  # mặt sau của ống đặc bị chính nhánh che
                continue
            points = [rings[0][j], rings[1][j], rings[1][(j + 1) % sides], rings[0][(j + 1) % sides]]
            projected = [(x * 240 / (240 - z), y * 240 / (240 - z)) for x, y, z in points]
            light = round(clamp(0.7 + (-normal[0] - normal[1] + normal[2]) * 0.24, 0.32, 1.2) * 8) / 8
            faces.append((sum(p[2] for p in points) / 4, poly(projected), light))
        if terminal:
            # Bán cầu thuôn khép miệng ống ở đầu nhánh, cùng trục và ánh sáng với thân.
            axis = (dx / length, dy / length, dz / length)
            r = radius * 0.62
            mid = [tuple(end[k] + axis[k] * r * 0.7 + (p[k] - end[k]) * 0.7 for k in range(3))
                   for p in rings[1]]
            tip = tuple(end[k] + axis[k] * r for k in range(3))
            for j in range(sides):
                angle = TAU * (j + 0.5) / sides
                radial = tuple(u[k] * math.cos(angle) + v[k] * math.sin(angle) for k in range(3))
                for low, high, a in ((rings[1], mid, math.pi / 8), (mid, (tip,) * sides, 3 * math.pi / 8)):
                    normal = tuple(radial[k] * math.cos(a) + axis[k] * math.sin(a) for k in range(3))
                    if normal[2] <= 0:
                        continue
                    points = (low[j], high[j], high[(j + 1) % sides], low[(j + 1) % sides])
                    projected = [(x * 240 / (240 - z), y * 240 / (240 - z)) for x, y, z in points]
                    light = round(clamp(0.7 + (-normal[0] - normal[1] + normal[2]) * 0.24, 0.32, 1.2) * 8) / 8
                    faces.append((sum(p[2] for p in points) / 4, poly(projected), light))
    return merge_mesh_faces(faces)


@lru_cache(maxsize=32)
def sponge_tube_mesh(height: float) -> tuple:
    """Ống bọt biển thuôn về gốc, nhìn từ phía trước và hơi từ trên xuống."""
    sides = 12
    rings = []
    for y, radius in ((0, 1.5), (-height, 2.5)):
        rings.append([(radius * math.cos(TAU * j / sides),
                       y + radius * 0.52 * math.sin(TAU * j / sides)) for j in range(sides)])
    faces = []
    for j in range(sides // 2):
        a = TAU * (j + 0.5) / sides
        light = round((0.72 + 0.2 * math.cos(a) + 0.12 * math.sin(a)) * 8) / 8
        faces.append((poly((rings[0][j], rings[0][j + 1], rings[1][j + 1], rings[1][j])), light))
    return tuple(faces)


def starfish_mesh(angle: float) -> tuple:
    """Sao biển năm tay: mặt nổi, gờ tay và cạnh dày nằm trên mặt cát."""
    boundary = []
    for i in range(30):
        theta = angle + (i - 3) * TAU / 30
        radius = (0.43, 0.57, 0.9, 1, 0.9, 0.57)[i % 6]
        boundary.append((radius * math.cos(theta), radius * math.sin(theta), 0.06))

    def project(point):
        x, depth, height = point
        return x, depth * 0.42 - height

    def face(points):
        return poly([project(point) for point in points])

    outline = blob([project(point) for point in boundary], tension=0.3)
    sides = []
    for a, b in zip(boundary, boundary[1:] + boundary[:1]):
        if b[0] < a[0]:  # cạnh quay về camera nằm phía trước
            sides.extend(face((a, b, (b[0], b[1], 0), (a[0], a[1], 0))))

    groups = {}
    center = (0.0, 0.0, 0.24)
    for arm in range(5):
        tip = 6 * arm + 3
        theta = angle + arm * TAU / 5
        ridge = (0.53 * math.cos(theta), 0.53 * math.sin(theta), 0.19)
        for k in range(6):
            a, b = boundary[(tip - 3 + k) % 30], boundary[(tip - 2 + k) % 30]
            u, v = tuple(a[i] - ridge[i] for i in range(3)), tuple(b[i] - ridge[i] for i in range(3))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            length = math.sqrt(sum(component * component for component in normal)) or 1
            light = round(clamp(0.88 + (-0.4 * normal[0] - 0.6 * normal[1] + 0.7 * normal[2]) / length * 0.3,
                                0.5, 1.2) * 8) / 8
            groups.setdefault(light, []).extend(face((ridge, a, b)))
        groups.setdefault(1.0, []).extend(face((center, boundary[tip - 3], ridge)))
        groups[1.0].extend(face((center, ridge, boundary[(tip + 3) % 30])))
    return outline, tuple(sides), tuple((tuple(shape), light) for light, shape in groups.items())


def paint_volume(c: Canvas, outline: tuple, color: tuple, depth: float, phase: float,
                 x: float = 0, y: float = 0, width: float = 1) -> None:
    """Chiếu lưới thể tích trong biên dạng riêng của loài; các chi tiết được vẽ tiếp ở phía trước."""
    c.save()
    c.clip(outline)
    c.translate(x, y)
    c.scale(width, 1)
    for face, light in fish_mesh(depth, phase):
        c.fill(face, shade(color, light - 1))
    c.restore()


@lru_cache(maxsize=64)
def jelly_mesh(width: float, height: float) -> tuple[tuple[tuple, float], ...]:
    """Nửa cầu 3D trong suốt của sứa, nhìn hơi từ trên xuống."""
    rings, sides = 4, 8
    points = []
    for i in range(rings + 1):
        theta = math.pi * 0.5 * i / rings
        row = []
        for j in range(sides):
            phi = TAU * j / sides
            x = width * math.sin(theta) * math.cos(phi)
            z = width * 0.7 * math.sin(theta) * math.sin(phi)
            y = -height * math.cos(theta) + z * 0.16
            row.append((x, y, z))
        points.append(row)
    faces = []
    for i in range(rings):
        for j in range(sides):
            quad = [points[i][j], points[i + 1][j], points[i + 1][(j + 1) % sides], points[i][(j + 1) % sides]]
            projected = [(x * 220 / (220 - z), y * 220 / (220 - z)) for x, y, z in quad]
            light = clamp(0.7 + 0.25 * math.cos(TAU * (j + 0.5) / sides), 0.4, 1.0)
            faces.append((sum(p[2] for p in quad) / 4, poly(projected), light))
    # Mặt trong suốt phải vẽ riêng từng lớp để alpha ở vùng giao được cộng đúng thứ tự.
    return tuple((shape, light) for _, shape, light in sorted(faces, key=lambda face: face[0]))


@lru_cache(maxsize=128)
def tube_mesh(spine: tuple, widths: tuple) -> tuple[tuple[tuple, float], ...]:
    """Quét mặt cắt tròn 3D dọc một sống cong và chiếu phần quay về camera."""
    sides = 8
    rings = []
    normals = []
    for i, (x, y) in enumerate(spine):
        before, after = spine[max(0, i - 1)], spine[min(len(spine) - 1, i + 1)]
        dx, dy = after[0] - before[0], after[1] - before[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        ring = []
        for j in range(sides):
            angle = TAU * j / sides
            radius = widths[i] / 2
            ring.append((x + nx * radius * math.sin(angle), y + ny * radius * math.sin(angle),
                         radius * math.cos(angle)))
        rings.append(ring)
        normals.append((nx, ny))
    faces = []
    for i in range(len(spine) - 1):
        for j in (0, 1, 6, 7):
            angle = TAU * (j + 0.5) / sides
            points = [rings[i][j], rings[i + 1][j], rings[i + 1][(j + 1) % sides], rings[i][(j + 1) % sides]]
            projected = [(x * 220 / (220 - z), y * 220 / (220 - z)) for x, y, z in points]
            nx, ny = normals[i]
            light = round(clamp(0.75 + (math.cos(angle) - (nx + ny) * math.sin(angle)) * 0.2, 0.4, 1.1) * 8) / 8
            faces.append((sum(p[2] for p in points) / 4, poly(projected), light))
    return tuple(merge_mesh_faces(faces))


def fish_fin(points: tuple, root: float, phase: float) -> tuple:
    """Xoay vây quanh cuống theo nhịp bơi, rồi chiếu về camera."""
    angle = 0.85 * math.sin(phase)
    projected = []
    for x, y in points:
        dx = x - root
        z = -dx * math.sin(angle)
        perspective = 220 / (220 - z)
        projected.append((root + dx * math.cos(angle) * perspective, y * perspective))
    return blob(projected)


def fish_feature(x: float, y: float, depth: float, phase: float) -> tuple[float, float]:
    """Chiếu một điểm bám mặt ngoài thân cá theo cùng góc quay với lưới."""
    yaw = 0.26 * math.sin(phase)
    profile = max(0.02, math.sin(math.pi * clamp((x + 39) / 84)) ** 0.65)
    z = depth * 0.55 * profile
    rotated_x = x * math.cos(yaw) + z * math.sin(yaw)
    rotated_z = -x * math.sin(yaw) + z * math.cos(yaw)
    perspective = 220 / (220 - rotated_z)
    return rotated_x * perspective, y * perspective


def fish_turn_point(point: tuple, yaw: float) -> tuple[float, float, float]:
    """Quay điểm trong không gian quanh trục đứng; camera ở z = 220."""
    x, y, z = point
    return x * math.cos(yaw) - z * math.sin(yaw), y, x * math.sin(yaw) + z * math.cos(yaw)


def fish_project(point: tuple) -> tuple[float, float]:
    x, y, z = point
    k = 220 / (220 - z)
    return x * k, y * k


def fish_bend(x: float, phase: float) -> tuple:
    """Độ lệch ngang và tiếp tuyến của sống cá, tăng dần về cuống đuôi."""
    amount = max(0.0, (34 - x) / 73)
    angle = phase - 2 * amount
    offset = 6 * amount * amount * math.sin(angle)
    slope = 6 / 73 * (-2 * amount * math.sin(angle) + 2 * amount * amount * math.cos(angle))
    return offset, slope


def fish_deform(point: tuple, phase: float) -> tuple:
    x, y, z = point
    return x, y, z + fish_bend(x, phase)[0]


@lru_cache(maxsize=512)
def turning_fish_mesh(depth: float, yaw: float, pattern: str, rings: int = 16, sides: int = 12,
                      phase: float = 0.0) -> tuple:
    """Lưới kín hai mặt của cá khi quay đầu; loại mặt khuất theo pháp tuyến sau khi quay."""
    rows, projected = [], []
    yaw_cos, yaw_sin = math.cos(yaw), math.sin(yaw)
    angles = tuple((math.sin(TAU * j / sides), math.cos(TAU * j / sides)) for j in range(sides))
    for i in range(rings + 1):
        x = -39 + 84 * i / rings
        profile = max(0.02, math.sin(math.pi * i / rings) ** 0.65)
        offset, _ = fish_bend(x, phase)
        row = []
        for sine, cosine in angles:
            z = offset + depth * 0.55 * profile * cosine
            row.append((x * yaw_cos - z * yaw_sin, depth * profile * sine, x * yaw_sin + z * yaw_cos))
        rows.append(row)
        projected.append([fish_project(point) for point in row])
    groups = {}
    latitudes = tuple(math.sin(TAU * (j + 0.5) / sides) for j in range(sides))
    for i in range(rings):
        x = -39 + 84 * (i + 0.5) / rings
        clown_distance = min(abs(x - center) for center in (-27, 4, 33)) if pattern == "clown" else 0
        for j in range(sides):
            next_j = (j + 1) % sides
            p0, p1, p2, p3 = rows[i][j], rows[i + 1][j], rows[i + 1][next_j], rows[i][next_j]
            ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            bx, by, bz = p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2]
            nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
            cx = (p0[0] + p1[0] + p2[0] + p3[0]) / 4
            cy = (p0[1] + p1[1] + p2[1] + p3[1]) / 4
            cz = (p0[2] + p1[2] + p2[2] + p3[2]) / 4
            if nx * -cx + ny * -cy + nz * (220 - cz) <= 0:
                continue
            n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
            light = round(clamp(0.7 + (-0.3 * nx - 0.6 * ny + 0.8 * nz) / n * 0.25, 0.35, 1.1) * 8) / 8
            latitude = latitudes[j]
            if pattern == "clown":
                material = "white" if clown_distance < 4 else "edge" if clown_distance < 6 else "body"
            elif pattern == "tang":
                material = "mark" if -0.82 < latitude < -0.1 and -32 < x < 32 else "body"
            elif pattern == "spine":
                material = "mark" if -35 < x < -28 and abs(latitude) < 0.3 else "body"
            elif pattern == "emperor":
                material = "mark" if j % 2 == 0 and -35 < x < 30 else "body"
            else:
                material = "body"
            key = (material, light)
            groups.setdefault(key, []).extend(poly((projected[i][j], projected[i + 1][j],
                                                    projected[i + 1][next_j], projected[i][next_j])))
    return tuple((tuple(shape), light, material) for (material, light), shape in groups.items())


@lru_cache(maxsize=768)
def turning_fish_tail(kind: str, depth: float, phase: float) -> tuple:
    """Vây đuôi quay theo tiếp tuyến của thân tại cuống."""
    offset, slope = fish_bend(-34, phase)
    ca = 1 / math.sqrt(1 + slope * slope)
    sa = slope * ca
    if kind == "round":
        points = ((0, -3), (-15, -depth * 0.7), (-23, -depth * 0.4), (-25, 0),
                  (-23, depth * 0.4), (-15, depth * 0.7), (0, 3))
    else:
        cut = -14 if kind == "lunate" else -16
        points = ((0, -3), (-22, -depth * 0.85), (cut, 0), (-22, depth * 0.85), (0, 3))
    return tuple((-34 + dx * ca, y, offset + dx * sa) for dx, y in points)


@lru_cache(maxsize=512)
def turning_fish_tail_mesh(kind: str, depth: float, phase: float, yaw: float) -> tuple:
    """Hai mặt vây đuôi có sống nổi và cùng tiếp tuyến với cuống."""
    points = turning_fish_tail(kind, depth, phase)
    offset, slope = fish_bend(-34, phase)
    ca = 1 / math.sqrt(1 + slope * slope)
    sa = slope * ca
    faces = []
    for side in (-1, 1):
        ridge = (-34 - 8 * ca - side * 1.2 * sa, 0, offset - 8 * sa + side * 1.2 * ca)
        outward = fish_turn_point((-side * sa, 0, side * ca), yaw)
        for a, b in zip(points, points[1:] + points[:1]):
            vertices = [fish_turn_point(p, yaw) for p in (ridge, a, b)]
            u = tuple(vertices[1][i] - vertices[0][i] for i in range(3))
            v = tuple(vertices[2][i] - vertices[0][i] for i in range(3))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            if sum(normal[i] * outward[i] for i in range(3)) < 0:
                normal = tuple(-value for value in normal)
            center = tuple(sum(p[i] for p in vertices) / 3 for i in range(3))
            if normal[0] * -center[0] + normal[1] * -center[1] + normal[2] * (220 - center[2]) <= 0:
                continue
            length = math.sqrt(sum(value * value for value in normal)) or 1
            light = round(clamp(0.8 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.7 * normal[2]) / length * 0.25,
                                0.45, 1.1) * 8) / 8
            faces.append((center[2], poly([fish_project(p) for p in vertices]), light))
    return tuple(merge_mesh_faces(faces))


def fish_pectoral_fin_points(depth: float, phase: float, yaw: float) -> tuple:
    """Hai vây ngực đã uốn, theo thứ tự phía xa rồi phía gần camera."""
    offset, slope = fish_bend(24, phase)
    center = fish_turn_point((24, depth * 0.2, offset), yaw)
    normal = fish_turn_point((-slope, 0, 1), yaw)
    near = 1 if normal[0] * -center[0] + normal[2] * (220 - center[2]) >= 0 else -1
    fins = []
    for side in (-near, near):
        z = side * depth * 0.4
        points = ((24, depth * 0.2, z), (10, depth * 0.05, z * 1.5),
                  (3, depth * 0.3, z * (1.8 + 0.3 * math.sin(phase))), (14, depth * 0.46, z * 1.4))
        fins.append(tuple(fish_deform(point, phase) for point in points))
    return tuple(fins)


def fish_pectoral_outline(points: tuple, yaw: float) -> tuple:
    return blob([fish_project(fish_turn_point(point, yaw)) for point in points])


def fish_pectoral_fins(depth: float, phase: float, yaw: float) -> tuple:
    """Biên cong chiếu của hai vây ngực, phía xa trước phía gần."""
    return tuple(fish_pectoral_outline(fin, yaw) for fin in fish_pectoral_fin_points(depth, phase, yaw))


@lru_cache(maxsize=512)
def fish_median_fin_mesh(depth: float, phase: float, yaw: float, dorsal: bool) -> tuple:
    """Hai mặt vây lưng hoặc vây bụng, có sống nổi và uốn cùng thân cá."""
    if dorsal:
        outline = ((-30, -depth * 0.6), (-14, -depth * 1.25),
                   (8, -depth * 1.3), (20, -depth * 0.75))
        center = (-5, -depth * 0.97)
    else:
        outline = ((-31, depth * 0.42), (-17, depth * 1.16), (-4, depth * 0.8))
        center = (-17, depth * 0.78)
    # Lấy mẫu chính đường Catmull-Rom được dùng cho viền vây cũ.
    rim = []
    for i, p1 in enumerate(outline):
        p0, p2, p3 = outline[i - 1], outline[(i + 1) % len(outline)], outline[(i + 2) % len(outline)]
        for step in range(4):
            t = step / 4
            rim.append(tuple(0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t +
                                    (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t +
                                    (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t * t * t)
                             for k in range(2)))
    faces = []
    for side in (-1, 1):
        ridge = (center[0], center[1], side * min(2.0, depth * 0.08))
        outward = fish_turn_point((0, 0, side), yaw)
        for a, b in zip(rim, rim[1:] + rim[:1]):
            vertices = [fish_turn_point(fish_deform(p, phase), yaw)
                        for p in (ridge, (a[0], a[1], 0), (b[0], b[1], 0))]
            u = tuple(vertices[1][i] - vertices[0][i] for i in range(3))
            v = tuple(vertices[2][i] - vertices[0][i] for i in range(3))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            if sum(normal[i] * outward[i] for i in range(3)) < 0:
                normal = tuple(-value for value in normal)
            middle = tuple(sum(p[i] for p in vertices) / 3 for i in range(3))
            if normal[0] * -middle[0] + normal[1] * -middle[1] + normal[2] * (220 - middle[2]) <= 0:
                continue
            length = math.sqrt(sum(value * value for value in normal)) or 1
            light = round(clamp(0.8 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.7 * normal[2]) / length * 0.25,
                                0.45, 1.1) * 8) / 8
            faces.append((middle[2], poly([fish_project(p) for p in vertices]), light))
    return tuple(merge_mesh_faces(faces))


def draw_turning_fish(c: Canvas, sp: dict, phase: float, yaw: float, detail: bool = True) -> None:
    """Vẽ cá lúc quay bằng cùng camera cho thân, vây và mắt hai bên."""
    d, pattern = sp["depth"] * 50, sp.get("pattern", "")
    colors = {"body": sp["mid"], "white": (250, 250, 248), "edge": sp.get("edge", (20, 12, 8)),
              "mark": {"spine": (250, 250, 240), "emperor": (255, 212, 70)}.get(pattern, (6, 8, 22))}
    def projected(points):
        return blob([fish_project(fish_turn_point(fish_deform(point, phase), yaw)) for point in points])
    tail = turning_fish_tail(sp["tail"], d, phase)
    c.fill(blob([fish_project(fish_turn_point(point, yaw)) for point in tail]), sp.get("tail_color", sp["fin"]))
    if detail:
        for shape, light in turning_fish_tail_mesh(sp["tail"], d, phase, yaw):
            c.fill(shape, shade(sp.get("tail_color", sp["fin"]), light - 1))
        # Tia vây bám vào cuống và theo nhịp quẫy trong cùng hệ chiếu 3D.
        for endpoint in (tail[1], tail[-2]):
            root = (-34, 0, fish_bend(-34, phase)[0])
            ray = [fish_project(fish_turn_point(point, yaw)) for point in (root, endpoint)]
            c.stroke(poly(ray, False), fade(shade(sp.get("tail_color", sp["fin"]), -0.45), 130), 0.65)
        c.fill(projected(((-30, -d * 0.6, 0), (-14, -d * 1.25, 0), (8, -d * 1.3, 0), (20, -d * 0.75, 0))), sp["fin"])
        c.fill(projected(((-31, d * 0.42, 0), (-17, d * 1.16, 0), (-4, d * 0.8, 0))), shade(sp["fin"], -0.12))
        for dorsal in (True, False):
            color = sp["fin"] if dorsal else shade(sp["fin"], -0.12)
            for shape, light in fish_median_fin_mesh(d, phase, yaw, dorsal):
                c.fill(shape, shade(color, light - 1))
        fin_points = fish_pectoral_fin_points(d, phase, yaw)
        far_fin, near_fin = (fish_pectoral_outline(points, yaw) for points in fin_points)

        def pectoral(shape, points):
            c.fill(shape, fade(sp["fin"], 190))
            for face, light in aquatic_flipper_mesh(points, yaw):
                c.fill(face, fade(shade(sp["fin"], light - 1), 110))

        pectoral(far_fin, fin_points[0])
    mesh = turning_fish_mesh(d, yaw, pattern, 16, 12, phase) if detail else turning_fish_mesh(d, yaw, "", 8, 8, phase)
    c.fill(tuple(cmd for shape, _, _ in mesh for cmd in shape), sp["mid"])
    for shape, light, material in mesh:
        c.fill(shape, shade(colors[material], light - 1))
    if detail:
        pectoral(near_fin, fin_points[1])
        if sp.get("snout"):
            c.fill(projected(((41, -d * 0.12, -d * 0.06), (54, d * 0.08, 0),
                              (41, d * 0.2, d * 0.06))), sp["mid"])
        for side in (-1, 1):
            eye3 = fish_turn_point(fish_deform((34, -d * 0.23, side * d * 0.2), phase), yaw)
            normal = fish_turn_point((0.65, -0.2, side * 0.75), yaw)
            if normal[0] * -eye3[0] + normal[1] * -eye3[1] + normal[2] * (220 - eye3[2]) > 0:
                # Đường mang nằm trên mặt elipsoid, không trượt khi cá quay.
                gill = []
                for i in range(9):
                    yy = d * (-0.48 + i * 0.12)
                    xx = 23 + 3 * (yy / d) ** 2
                    profile = max(0.02, math.sin(math.pi * clamp((xx + 39) / 84)) ** 0.65)
                    zz = side * d * 0.55 * profile * math.sqrt(max(0, 1 - (yy / (d * profile)) ** 2))
                    gill.append(fish_project(fish_turn_point(fish_deform((xx, yy, zz), phase), yaw)))
                c.stroke(blob(gill, closed=False), fade(shade(sp["mid"], -0.55), 120), 0.7)
                eye(c, *fish_project(eye3), max(2.4, d * 0.15), iris=(210, 190, 120))
                if pattern == "spots":
                    for x in (18, 9, 0, -9):
                        profile = max(0.02, math.sin(math.pi * clamp((x + 39) / 84)) ** 0.65)
                        spot = fish_turn_point(fish_deform((x, -0.36 * d, side * d * 0.48 * profile), phase), yaw)
                        c.oval(*fish_project(spot), 1.6, 1.6, (20, 40, 60, 180))
    else:
        side = 1 if math.cos(yaw) >= 0 else -1
        position = fish_turn_point(fish_deform((34, -d * 0.23, side * d * 0.2), phase), yaw)
        c.oval(*fish_project(position), 1.4, 1.4, (25, 30, 34))


def draw_fish(c: Canvas, sp: dict, phase: float, detail: bool = True) -> None:
    """Cá nhìn ngang, mũi ở x=+50. Vây đuôi co giãn theo nhịp quẫy (cá quẫy đuôi theo chiều ngang)."""
    d = sp["depth"] * 50
    fin, tail_color = sp["fin"], sp.get("tail_color", sp["fin"])
    px, th = -35.0, d * 0.95
    shapes = {"fork": [(2, -0.16), (-21, -1.0), (-13, -0.22), (-10, 0), (-13, 0.22), (-21, 1.0), (2, 0.16)],
              "lunate": [(2, -0.16), (-18, -1.0), (-10, -0.34), (-8, 0), (-10, 0.34), (-18, 1.0), (2, 0.16)],
              "round": [(2, -0.18), (-12, -0.78), (-20, -0.34), (-21, 0), (-20, 0.34), (-12, 0.78), (2, 0.18)]}
    tail = fish_fin(tuple((px + x, y * (d if abs(y) < 0.2 else th)) for x, y in shapes[sp["tail"]]), px, phase)
    c.fill(tail, Linear(px, 0, px - 21, 0, ((0, shade(tail_color, -0.2)), (1, fade(tail_color, 225)))))
    if detail:
        c.fill(fish_fin(((20, -0.88 * d), (6, -1.32 * d), (-14, -1.22 * d), (-31, -0.42 * d), (-12, -0.78 * d)), -12, 0.3 * math.sin(phase)),
               fade(fin, 225))
        c.fill(fish_fin(((-4, 0.8 * d), (-17, 1.16 * d), (-31, 0.42 * d), (-16, 0.74 * d)), -16, 0.3 * math.sin(phase)), fade(fin, 215))
    body = fish_body(d, sp.get("snout", False))
    # Lưới thực sự có toạ độ x/y/z và chiếu phối cảnh; giữ đường viền mượt và hoa văn của từng loài.
    if sp.get("pattern") in ("clown", "tang", "spine", "emperor") and detail:
        colors = {"body": sp["mid"], "white": (250, 250, 248), "edge": sp.get("edge", (20, 12, 8)),
                  "mark": {"spine": (250, 250, 240), "emperor": (255, 212, 70)}.get(sp["pattern"], (6, 8, 22))}
        for face, light, material in marked_fish_mesh(d, phase, sp["pattern"]):
            c.fill(face, shade(colors[material], light - 1))
    else:
        c.fill(body, Linear(0, -d, 0, d, ((0, sp["back"]), (0.5, sp["mid"]), (1, sp["belly"]))))
        paint_volume(c, body, sp["mid"], d, phase)
    c.save()
    c.clip(body)
    if detail and sp.get("pattern") not in ("clown", "tang", "spine", "emperor"):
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
        c.fill(fish_fin(((0, -2 * k), (-13 * k, -4 * k), (-18 * k, 1.5 * k), (-11 * k, 5 * k), (0, 3 * k)), 0, phase), fade(fin, 175))
        c.restore()
    ex, ey = fish_feature(39 if not sp.get("snout") else 40, -0.24 * d, d, phase)
    eye(c, ex, ey, max(2.4, d * 0.15), iris=(210, 190, 120))


def fish_pattern(c: Canvas, sp: dict, d: float) -> None:
    kind = sp.get("pattern")
    if kind == "spots":
        c.stroke(blob([(30, -0.1 * d), (0, -0.05 * d), (-34, 0)], closed=False), (255, 255, 255, 120), 1.6)
        for i in range(4):
            c.oval(18 - i * 9, -0.36 * d, 1.6, 1.6, (20, 40, 60, 180))


class Fish(Mover):
    def __init__(self, scene: Scene, kind: str, z: float, size: float, y: float, speed: float, home: float | None = None):
        super().__init__(scene, z, size, speed, y, turn=0.04 if home is None else 0.0)
        # Sai khác dưới nửa đơn vị cảnh rất khó thấy ở taskbar nhưng tạo thêm nhiều sprite riêng.
        self.size = max(1, round(self.size))
        self.margin = self.size * 1.6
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
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        c.sprite(self.sp, (q, turn), lambda k: draw_turning_fish(k, self.sp, q * TAU / 16, turn * math.pi / 12),
                 (-80, -1.6 * d - 5, 80, 1.6 * d + 5), self.x, self.y, self.size, 1.0, self.tilt)


class School(Mover):
    """Đàn cá mòi bơi cùng nhịp, mỗi con lệch một chút."""

    def __init__(self, scene: Scene, z: float, count: int, size: float, y: float, speed: float):
        super().__init__(scene, z, size, speed, y, turn=0.015)
        rng = self.rng
        # Cá cùng cỡ, tư thế và lớp sương chia sẻ ảnh đệm; vẫn giữ nhiều kích cỡ trong đàn.
        self.members = [(rng.uniform(-60, 60), rng.uniform(-11, 11), rng.uniform(0, TAU),
                         round(rng.uniform(0.8, 1.15) * 10) / 10)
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
            q = quant(self.phase + ph, 6)
            turn = round((1 - clamp(self.face, -1, 1)) * 6)
            c.sprite(self, (q, turn), lambda k, q=q: draw_turning_fish(k, FISH["sardine"], q * TAU / 6,
                                                                       turn * math.pi / 12, detail=False),
                     (-80, -d - 5, 80, d + 5), x, y, self.size * s)


@lru_cache(maxsize=128)
def turning_ellipsoid(center: tuple, axes: tuple, yaw: float, grid: bool = False) -> tuple:
    """Lưới elip khép kín có loại mặt khuất; dùng cho các bộ phận sinh vật biển."""
    rings, sides = 12, 16
    rows = []
    for i in range(rings + 1):
        t = math.pi * i / rings
        x = center[0] - axes[0] * math.cos(t)
        profile = max(0.01, math.sin(t))
        rows.append([fish_turn_point((x, center[1] + axes[1] * profile * math.sin(TAU * j / sides),
                                     center[2] + axes[2] * profile * math.cos(TAU * j / sides)), yaw)
                     for j in range(sides)])
    groups = {}
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            a = tuple(points[1][k] - points[0][k] for k in range(3))
            b = tuple(points[3][k] - points[0][k] for k in range(3))
            normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
            cx, cy, cz = (sum(p[k] for p in points) / 4 for k in range(3))
            if normal[0] * -cx + normal[1] * -cy + normal[2] * (220 - cz) <= 0:
                continue
            n = math.sqrt(sum(v * v for v in normal)) or 1
            light = round(clamp(0.72 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.8 * normal[2]) / n * 0.25, 0.35, 1.1) * 8) / 8
            seam = grid and (i % 3 == 0 or j % 4 == 0)
            groups.setdefault((light, seam), []).extend(poly([fish_project(point) for point in points]))
    return tuple((tuple(shape), light, seam) for (light, seam), shape in groups.items())


@lru_cache(maxsize=32)
def turtle_shell_seams(yaw: float) -> tuple:
    """Đường ráp các tấm mai nằm trên bề mặt elip và bị khuất theo góc nhìn."""
    def vertex(t, a):
        s = math.sin(t)
        point = fish_turn_point((-2 - 43 * math.cos(t), -8 + 18 * s * math.sin(a), 23 * s * math.cos(a)), yaw)
        normal = fish_turn_point((-math.cos(t) / 43, s * math.sin(a) / 18, s * math.cos(a) / 23), yaw)
        visible = normal[0] * -point[0] + normal[1] * -point[1] + normal[2] * (220 - point[2]) > 0
        return fish_project(point) if visible else None

    curves = []
    for t in (math.pi * i / 6 for i in range(1, 6)):
        curves.append([vertex(t, TAU * j / 32) for j in range(33)])
    for a in (TAU * i / 8 for i in range(8)):
        curves.append([vertex(math.pi * j / 24, a) for j in range(1, 24)])
    commands = []
    for curve in curves:
        drawing = False
        for point in curve:
            if point is None:
                drawing = False
            else:
                commands.append(("L" if drawing else "M", *point))
                drawing = True
    return tuple(commands)


@lru_cache(maxsize=32)
def turtle_shell_mottling(yaw: float) -> tuple:
    """Đốm trên các tấm mai bám mặt elipsoid và ẩn đi khi ở phía sau."""
    marks = []
    for i in range(1, 6):
        t = math.pi * (i + 0.5) / 7
        for j in range(8):
            a = TAU * (j + 0.5) / 8
            points = []
            for k in range(8):
                tt = t + 0.09 * math.cos(TAU * k / 8)
                aa = a + 0.12 * math.sin(TAU * k / 8)
                st = math.sin(tt)
                point = fish_turn_point((-2 - 43 * math.cos(tt), -8 + 18 * st * math.sin(aa),
                                         23 * st * math.cos(aa)), yaw)
                normal = fish_turn_point((-math.cos(tt) / 43, st * math.sin(aa) / 18,
                                          st * math.cos(aa) / 23), yaw)
                if normal[0] * -point[0] + normal[1] * -point[1] + normal[2] * (220 - point[2]) <= 0:
                    break
                points.append(fish_project(point))
            if len(points) == 8:
                marks.extend(blob(points))
    return tuple(marks)


@lru_cache(maxsize=3072)
def aquatic_flipper_mesh(points: tuple, yaw: float) -> tuple:
    """Hai mặt vây có sống nổi, loại mặt khuất và xếp theo chiều sâu camera."""
    middle = tuple(lerp(points[0][i], points[2][i], 0.52) for i in range(3))
    faces = []
    for top in (True, False):
        ridge = (middle[0], middle[1] + (-2.5 if top else 1.5), middle[2])
        for a, b in zip(points, points[1:] + points[:1]):
            vertices = [fish_turn_point(point, yaw) for point in (ridge, a, b)]
            u = tuple(vertices[1][i] - vertices[0][i] for i in range(3))
            v = tuple(vertices[2][i] - vertices[0][i] for i in range(3))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            if (normal[1] > 0) == top:
                normal = tuple(-value for value in normal)
            center = tuple(sum(point[i] for point in vertices) / 3 for i in range(3))
            if normal[0] * -center[0] + normal[1] * -center[1] + normal[2] * (220 - center[2]) <= 0:
                continue
            length = math.sqrt(sum(value * value for value in normal)) or 1
            light = round(clamp(0.8 + (-0.3 * normal[0] - 0.7 * normal[1] + 0.5 * normal[2]) / length * 0.25,
                                0.45, 1.1) * 8) / 8
            faces.append((center[2], poly([fish_project(point) for point in vertices]), light))
    return tuple(merge_mesh_faces(faces))


def turtle_fin_color(depth: float, shell_depth: float) -> tuple:
    """Chuyển sáng liên tục khi vây đi qua mặt phẳng giữa mai."""
    return mix((90, 84, 52), (151, 143, 91), clamp(0.5 + (depth - shell_depth) / 30))


@lru_cache(maxsize=128)
def turtle_eye_mark(side: int, yaw: float, radius: float, center: tuple = (57, -3)) -> tuple:
    """Mảng mắt theo mặt đầu elipsoid, cắt phần quay khỏi camera."""
    camera = (220 * math.sin(yaw), 0, 220 * math.cos(yaw))
    vertices = []
    for i in range(16):
        angle = TAU * i / 16
        x, y = center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)
        z = side * 7 * math.sqrt(max(0, 1 - ((x - 48) / 17) ** 2 - ((y + 2) / 7) ** 2))
        point = (x, y, z)
        normal = ((x - 48) / 289, (y + 2) / 49, z / 49)
        visibility = sum(normal[k] * (camera[k] - point[k]) for k in range(3))
        vertices.append((point, visibility))
    clipped = []
    for (a, av), (b, bv) in zip(vertices[-1:] + vertices[:-1], vertices):
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            clipped.append(tuple(lerp(a[k], b[k], t) for k in range(3)))
        if bv >= 0:
            clipped.append(b)
    return poly([fish_project(fish_turn_point(point, yaw)) for point in clipped]) if len(clipped) >= 3 else ()


@lru_cache(maxsize=32)
def turtle_mouth(side: int, yaw: float) -> tuple:
    """Đường miệng bám mặt đầu và dừng tại đường khuất của elipsoid."""
    camera = (220 * math.sin(yaw), 0, 220 * math.cos(yaw))
    vertices = []
    for i in range(13):
        x = 54.5 + i * 0.8
        y = 0.1 + 0.45 * math.sin(math.pi * i / 12)
        z = side * 7 * math.sqrt(max(0.0001, 1 - ((x - 48) / 17) ** 2 - ((y + 2) / 7) ** 2))
        point = (x, y, z)
        normal = ((x - 48) / 289, (y + 2) / 49, z / 49)
        visibility = sum(normal[k] * (camera[k] - point[k]) for k in range(3))
        vertices.append((point, visibility))
    commands, drawing = [], False
    for (a, av), (b, bv) in zip(vertices, vertices[1:]):
        if av < 0 and bv < 0:
            drawing = False
            continue
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            edge = tuple(lerp(a[k], b[k], t) for k in range(3))
            if av < 0:
                a = edge
            else:
                b = edge
        if not drawing:
            commands.append(("M", *fish_project(fish_turn_point(a, yaw))))
        commands.append(("L", *fish_project(fish_turn_point(b, yaw))))
        drawing = bv >= 0
    return tuple(commands)


@lru_cache(maxsize=16)
def turtle_tail_mesh(yaw: float) -> tuple:
    """Đuôi hình nón thuôn quay trong cùng hệ chiếu với mai."""
    tip = fish_turn_point((-52, 10, 0), yaw)
    ring = [fish_turn_point((-39, 5 + 2 * math.sin(TAU * j / 8), 2.5 * math.cos(TAU * j / 8)), yaw)
            for j in range(8)]
    faces = []
    for a, b in zip(ring, ring[1:] + ring[:1]):
        u = tuple(tip[k] - a[k] for k in range(3))
        v = tuple(b[k] - a[k] for k in range(3))
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        center = tuple((a[k] + b[k] + tip[k]) / 3 for k in range(3))
        if normal[0] * -center[0] + normal[1] * -center[1] + normal[2] * (220 - center[2]) <= 0:
            continue
        length = math.sqrt(sum(n * n for n in normal)) or 1
        light = clamp(0.8 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.5 * normal[2]) / length * 0.2, 0.5, 1.1)
        faces.append((center[2], poly([fish_project(p) for p in (a, tip, b)]), light))
    return tuple((shape, light) for _, shape, light in sorted(faces, key=lambda face: face[0]))


def draw_turning_turtle(c: Canvas, phase: float, yaw: float) -> None:
    """Rùa quay với mai, đầu và bốn vây bơi cùng hệ chiếu phối cảnh."""
    beat = math.sin(phase)

    fins = []
    for side in (-1, 1):
        for x, reach in ((20, 36), (-28, 18)):
            lift = beat * (15 if x > 0 else 5)
            points = ((x, 5, side * 12), (x - 6, 17 + lift * 0.35, side * 22),
                      (x - reach, 23 + lift, side * (22 + reach * 0.5)),
                      (x - reach * 0.45, 4 + lift * 0.6, side * 19))
            depth = sum(fish_turn_point(point, yaw)[2] for point in points) / len(points)
            fins.append((depth, points))
    fins.sort(key=lambda item: item[0])

    shell_depth = fish_turn_point((-2, -8, 0), yaw)[2]

    def fin(points, depth):
        projected = [fish_project(fish_turn_point(point, yaw)) for point in points]
        root, tip = projected[0], projected[2]
        base = turtle_fin_color(depth, shell_depth)
        c.fill(blob(projected), Linear(root[0], root[1], tip[0], tip[1],
                                      ((0, shade(base, -0.25)), (0.5, base), (1, shade(base, 0.12)))))
        for shape, light in aquatic_flipper_mesh(points, yaw):
            c.fill(shape, fade(shade(base, light - 1), 125))
        # Sống vây nhô khỏi mặt vây và quay cùng các điểm 3D của nó.
        ridge = tuple(lerp(points[0][i], points[2][i], 0.52) + (-2.5 if i == 1 else 0) for i in range(3))
        mid = fish_project(fish_turn_point(ridge, yaw))
        c.stroke(blob([root, mid, tip], closed=False), fade(shade(base, -0.3), 100), 0.7)

    for depth, points in fins:
        if depth < shell_depth:
            fin(points, depth)
    for shape, light in turtle_tail_mesh(yaw):
        c.fill(shape, shade((120, 112, 70), light - 1))
    shell = turning_ellipsoid((-2, -8, 0), (43, 18, 23), yaw)
    c.fill(tuple(cmd for shape, _, _ in shell for cmd in shape), (132, 108, 62))
    for shape, light, _ in shell:
        c.fill(shape, shade((132, 108, 62), light - 1))
    c.fill(turtle_shell_mottling(yaw), (211, 184, 117, 100))
    c.stroke(turtle_shell_seams(yaw), (78, 61, 37, 155), 0.8)
    head = turning_ellipsoid((48, -2, 0), (17, 7, 7), yaw)
    c.fill(tuple(cmd for shape, _, _ in head for cmd in shape), (151, 143, 91))
    for shape, light, _ in head:
        c.fill(shape, shade((151, 143, 91), light - 1))
    beak = turning_ellipsoid((63, 0, 0), (4.5, 3.2, 4.2), yaw)
    c.fill(tuple(cmd for shape, _, _ in beak for cmd in shape), (140, 132, 81))
    for shape, light, _ in beak:
        c.fill(shape, shade((140, 132, 81), light - 1))
    for side in (-1, 1):
        mouth = turtle_mouth(side, yaw)
        if mouth:
            c.stroke(mouth, (75, 73, 44, 170), 0.65)
        nostril = turtle_eye_mark(side, yaw, 0.55, (61, -4))
        if nostril:
            c.fill(nostril, (65, 64, 40))
        for radius, center, color in ((1.8, (57, -3), (25, 18, 12)), (0.99, (57, -3), (5, 5, 8)),
                                      (0.54, (57.63, -3.63), (255, 255, 255, 230))):
            mark = turtle_eye_mark(side, yaw, radius, center)
            if mark:
                c.fill(mark, color)
    for depth, points in fins:
        if depth >= shell_depth:
            fin(points, depth)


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
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        angle = -3 * math.sin(self.phase) * (1 if self.face > 0 else -1)
        c.sprite(self, (q, turn), lambda k: draw_turning_turtle(k, q * TAU / 24, turn * math.pi / 12),
                 (-100, -70, 100, 70), self.x, self.y, self.size, 1.0, angle)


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
        def tentacle(i):
            angle = TAU * i / 10
            x0, z0 = bw * 0.76 * math.cos(angle), bw * 0.50 * math.sin(angle)
            pts = [fish_project((x0 + 5 * math.sin(phase - j * 0.7 + i) * j / 6,
                                 3 + j * 15, z0 + 3 * math.sin(phase + j * 0.4 + i) * j / 6))
                   for j in range(7)]
            c.stroke(blob(pts, closed=False), fade(self.color, 100 if z0 >= 0 else 65), 1.3)

        for i in range(6, 10):
            tentacle(i)
        for i in (-1, 0, 1):
            center, left, right = [], [], []
            for j, width in enumerate((3, 3.5, 3, 2, 0.75)):
                t = j / 4
                twist = 0.8 * math.sin(phase) - j * 0.55 + i * 0.8
                x = i * 8 + 7 * math.sin(phase - j * 0.8 + i) * t
                y = 2 + j * 11
                z = i * 4 + 4 * math.sin(phase - j * 0.65 + i) * t
                dx, dz = width * math.cos(twist), width * math.sin(twist)
                center.append(fish_project((x, y, z)))
                left.append(fish_project((x - dx, y, z - dz)))
                right.append(fish_project((x + dx, y, z + dz)))
            c.fill(blob(left + center[::-1]), fade(shade(self.color, -0.22), 115))
            c.fill(blob(center + right[::-1]), fade(shade(self.color, 0.12), 115))
            c.stroke(blob(center, closed=False), fade(shade(self.color, 0.55), 95), 0.55)
        bell = blob([(-bw, 4), (-bw * 0.92, -bh * 0.5), (-bw * 0.55, -bh), (0, -bh * 1.06), (bw * 0.55, -bh),
                     (bw * 0.92, -bh * 0.5), (bw, 4), (bw * 0.5, 0.5), (0, 2), (-bw * 0.5, 0.5)])
        c.fill(bell, Radial(0, -bh * 0.55, bw * 1.25, bh * 1.35, ((0, fade(shade(self.color, 0.7), 200)),
                                                                   (0.65, fade(self.color, 120)), (1, fade(self.color, 50)))))
        # Các cấu trúc bên trong nằm sau lớp lưới chuông trong suốt.
        for i in range(4):
            angle = TAU * i / 4
            x, y, z = bw * 0.42 * math.cos(angle), -bh * 0.35, bw * 0.3 * math.sin(angle)
            scale = 220 / (220 - z)
            c.oval(*fish_project((x, y + z * 0.35, z)), bw * 0.11 * scale, bh * 0.12 * scale,
                   fade(shade(self.color, -0.35), 90))
        for face, light in jelly_mesh(bw, bh):
            c.fill(face, fade(shade(self.color, light - 0.5), 30))
        c.stroke(blob([(-bw * 0.8, -bh * 0.6), (0, -bh * 0.98), (bw * 0.8, -bh * 0.6)], closed=False),
                 (255, 255, 255, 110), 1.6)
        for i in range(6):
            tentacle(i)


# ---------------------------------------------------------------- cá heo, cá mập, cá đuối, cá ngựa

def swimmer_bend(x: float, phase: float) -> tuple:
    """Độ lệch và tiếp tuyến của sống thân theo trục dọc con vật."""
    remaining = 1 - (x + 50) / 102
    angle = phase - 2 * remaining
    offset = 7 * remaining * remaining * math.sin(angle)
    slope = 7 / 102 * (-2 * remaining * math.sin(angle) + 2 * remaining * remaining * math.cos(angle))
    return offset, slope


@lru_cache(maxsize=256)
def turning_swimmer_mesh(kind: str, phase: float, yaw: float) -> tuple:
    """Thân 3D cá heo/cá mập; cá heo uốn dọc, cá mập quẫy ngang."""
    rings, sides = 12, 12
    rows = []
    for i in range(rings + 1):
        t = i / rings
        x = -50 + 102 * t
        profile = max(0.02, math.sin(math.pi * t) ** 0.72)
        offset, _ = swimmer_bend(x, phase)
        center_y = offset if kind == "dolphin" else 0
        center_z = offset if kind == "shark" else 0
        rows.append([fish_turn_point((x, center_y + 11 * profile * math.sin(TAU * j / sides),
                                      center_z + 8 * profile * math.cos(TAU * j / sides)), yaw)
                     for j in range(sides)])
    groups = {}
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            a = tuple(points[1][k] - points[0][k] for k in range(3))
            b = tuple(points[3][k] - points[0][k] for k in range(3))
            normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
            cx, cy, cz = (sum(p[k] for p in points) / 4 for k in range(3))
            if normal[0] * -cx + normal[1] * -cy + normal[2] * (220 - cz) <= 0:
                continue
            n = math.sqrt(sum(v * v for v in normal)) or 1
            light = round(clamp(0.72 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.8 * normal[2]) / n * 0.25, 0.35, 1.1) * 8) / 8
            belly = math.sin(TAU * (j + 0.5) / sides) > 0.4
            groups.setdefault((light, belly), []).extend(poly([fish_project(point) for point in points]))
    return tuple((tuple(shape), light, belly) for (light, belly), shape in groups.items())


@lru_cache(maxsize=48)
def swimmer_tail_geometry(kind: str, phase: float) -> tuple:
    """Đuôi nối tiếp tuyến sống thân: cá heo gập dọc, cá mập quẫy ngang."""
    offset, slope = swimmer_bend(-48, phase)
    ca = 1 / math.sqrt(1 + slope * slope)
    sa = slope * ca

    def transform(point):
        dx, y, z = point
        if kind == "dolphin":
            return -48 + dx * ca - y * sa, offset + dx * sa + y * ca, z
        return -48 + dx * ca - z * sa, y, offset + dx * sa + z * ca

    if kind == "dolphin":
        points = ((0, -2, 0), (-14, -4, -18), (-21, 0, -20), (-12, 2, 0),
                  (-21, 0, 20), (-14, -4, 18), (0, 2, 0))
        raised, recessed, normal = (-5, -1.5, 0), (-5, 1.5, 0), (sa, -ca, 0)
    else:
        points = ((0, -2, 0), (-18, -20, 0), (-22, -24, 0), (-11, 0, 0), (-17, 11, 0), (0, 2, 0))
        raised, recessed, normal = (-5, 0, 1.5), (-5, 0, -1.5), (-sa, 0, ca)
    return tuple(transform(point) for point in points), transform(raised), transform(recessed), normal


@lru_cache(maxsize=624)
def swimmer_tail_mesh(kind: str, phase: float, yaw: float) -> tuple:
    """Hai mặt vây đuôi gắn với sống, chọn mặt thấy và xếp theo chiều sâu."""
    outline, raised, recessed, normal = swimmer_tail_geometry(kind, phase)
    faces = []
    for ridge, sign in ((raised, 1), (recessed, -1)):
        target = fish_turn_point(tuple(sign * value for value in normal), yaw)
        for a, b in zip(outline, outline[1:] + outline[:1]):
            points = [fish_turn_point(point, yaw) for point in (ridge, a, b)]
            u = tuple(points[1][i] - points[0][i] for i in range(3))
            v = tuple(points[2][i] - points[0][i] for i in range(3))
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            if sum(n[i] * target[i] for i in range(3)) < 0:
                n = tuple(-value for value in n)
            center = tuple(sum(point[i] for point in points) / 3 for i in range(3))
            if n[0] * -center[0] + n[1] * -center[1] + n[2] * (220 - center[2]) <= 0:
                continue
            length = math.sqrt(sum(value * value for value in n)) or 1
            light = round(clamp(0.8 + (-0.3 * n[0] - 0.6 * n[1] + 0.8 * n[2]) / length * 0.25,
                                0.45, 1.1) * 8) / 8
            faces.append((center[2], poly([fish_project(point) for point in points]), light))
    return tuple(merge_mesh_faces(faces))


@lru_cache(maxsize=624)
def swimmer_pectoral_fins(kind: str, phase: float, yaw: float) -> tuple:
    """Hai vây ngực nghiêng đối xứng quanh gốc theo nhịp bơi và thứ tự chiều sâu."""
    fins = []
    for side in (-1, 1):
        angle = side * (0.18 if kind == "dolphin" else 0.06) * math.sin(phase)
        ca, sa = math.cos(angle), math.sin(angle)
        root_z = side * 5
        points = []
        for x, y, z in ((14, 3, root_z), (4, 10, side * 14), (-12, 16, side * 22), (-3, 5, side * 7)):
            dy, dz = y - 3, z - root_z
            points.append((x, 3 + dy * ca - dz * sa, root_z + dy * sa + dz * ca))
        points = tuple(points)
        depth = sum(fish_turn_point(point, yaw)[2] for point in points) / len(points)
        fins.append((depth, points))
    return tuple(sorted(fins, key=lambda item: item[0]))


def draw_turning_swimmer(c: Canvas, kind: str, phase: float, yaw: float) -> None:
    """Cá heo và cá mập quay với vây, đuôi và thân trong cùng hệ chiếu."""
    back, belly = ((96, 108, 122), (228, 232, 234)) if kind == "dolphin" else ((112, 126, 134), (234, 238, 238))

    def project(points):
        return blob([fish_project(fish_turn_point(point, yaw)) for point in points])

    def pectoral(points, color):
        projected = [fish_project(fish_turn_point(point, yaw)) for point in points]
        root, tip = projected[0], projected[2]
        c.fill(blob(projected), Linear(root[0], root[1], tip[0], tip[1],
                                       ((0, shade(color, -0.18)), (0.55, color), (1, shade(color, 0.15)))))
        for shape, light in aquatic_flipper_mesh(points, yaw):
            c.fill(shape, fade(shade(color, light - 1), 115))
        c.stroke(blob([root, projected[1], tip], closed=False), fade(shade(color, 0.4), 85), 0.6)

    fins = swimmer_pectoral_fins(kind, phase, yaw)
    pectoral(fins[0][1], shade(back, -0.25))
    c.fill(project(((8, -9, 0), (-2, -24, 0), (-8, -25, 0), (-12, -8, 0))), shade(back, -0.15))
    if kind == "shark":
        c.fill(project(((-2, -24, 0), (-8, -25, 0), (-7, -19, 0), (0, -21, 0))), (24, 26, 30))
    tail, _, _, _ = swimmer_tail_geometry(kind, phase)
    c.fill(project(tail), shade(back, -0.12))
    for shape, light in swimmer_tail_mesh(kind, phase, yaw):
        c.fill(shape, fade(shade(back, light - 1), 110))
    mesh = turning_swimmer_mesh(kind, phase, yaw)
    c.fill(tuple(cmd for shape, _, _ in mesh for cmd in shape), back)
    for shape, light, underside in mesh:
        c.fill(shape, shade(belly if underside else back, light - 1))
    if kind == "dolphin":
        snout = turning_ellipsoid((49, 0, 0), (10, 2.5, 3), yaw)
        c.fill(tuple(cmd for shape, _, _ in snout for cmd in shape), back)
        for shape, light, _ in snout:
            c.fill(shape, shade(back, light - 1))
    pectoral(fins[1][1], shade(back, -0.08))
    for side in (-1, 1):
        position = fish_turn_point((35, -2, side * 5), yaw)
        normal = fish_turn_point((0.45, -0.2, side * 0.8), yaw)
        if normal[0] * -position[0] + normal[1] * -position[1] + normal[2] * (220 - position[2]) > 0:
            eye(c, *fish_project(position), 1.4)
            if kind == "shark":
                marks = []
                for k in range(5):
                    points = ((29 - 2.4 * k, -3, side * 5), (28 - 2.4 * k, 0, side * 6),
                              (29 - 2.4 * k, 3, side * 5))
                    marks.extend(blob([fish_project(fish_turn_point(p, yaw)) for p in points], closed=False))
                c.stroke(tuple(marks), (60, 70, 76, 150), 0.7)
            else:
                mouth = ((43, 1.5, side * 2), (50, 1.7, side * 2), (56, 1.2, side))
                c.stroke(blob([fish_project(fish_turn_point(p, yaw)) for p in mouth], closed=False), (40, 46, 52, 170), 0.8)


@lru_cache(maxsize=104)
def seahorse_dorsal_fin(phase: float, yaw: float) -> tuple:
    """Vây lưng và tia vây cùng quay quanh mép bám trên thân cá ngựa."""
    angle = 0.9 * math.sin(phase * 3)
    cs, sn = math.cos(angle), math.sin(angle)

    def point(y, reach):
        return bird_camera(-1 - reach * cs, -y, reach * sn, yaw, 7)

    root_top, root_bottom = point(-21, 0), point(-4, 0)
    tip_top, tip_mid, tip_bottom = point(-19, 7), point(-12, 10), point(-5, 7)
    shape = blob([p[:2] for p in (root_top, tip_top, tip_mid, tip_bottom, root_bottom)])
    rays = []
    for y, reach in ((-19, 7), (-15.5, 9), (-12, 10), (-8.5, 8.5), (-5, 7)):
        rays.extend(poly((point(y, 0)[:2], point(y, reach)[:2]), False))
    depth = tip_mid[2] - point(-12, 0)[2]
    return shape, tuple(rays), depth


@lru_cache(maxsize=16)
def seahorse_crest(yaw: float) -> tuple:
    """Ba gai có bề dày, cùng quay và chiếu theo camera của đầu."""
    faces = []
    for x in (-2, 1, 4):
        points = ((x, -49, 0), (x + 2, -49, 0), (x + 1, -49, -1.2),
                  (x + 1, -49, 1.2), (x + 1, -54, 0))
        for indices, light in (((0, 2, 4), 0.72), ((2, 1, 4), 0.82),
                               ((1, 3, 4), 0.9), ((3, 0, 4), 0.76)):
            projected = [bird_camera(points[i][0], -points[i][1], points[i][2], yaw, 7) for i in indices]
            faces.append((sum(p[2] for p in projected) / 3, poly([p[:2] for p in projected]), light))
    return tuple((shape, light) for _, shape, light in sorted(faces, key=lambda face: face[0]))


@lru_cache(maxsize=128)
def seahorse_eye_mark(side: int, yaw: float, radius: float) -> tuple:
    """Chiếu mắt lên elipsoid đầu và cắt tại đường biên nhìn thấy."""
    e = math.radians(7)
    camera = (450 * math.sin(yaw) * math.cos(e), -450 * math.sin(e), 450 * math.cos(yaw) * math.cos(e))
    vertices = []
    for i in range(16):
        angle = TAU * i / 16
        x, y = 7 + radius * math.cos(angle), -45 + radius * math.sin(angle)
        z = side * 6 * math.sqrt(max(0, 1 - ((x - 5) / 7) ** 2 - ((y + 44) / 6.5) ** 2))
        normal = ((x - 5) / 49, (y + 44) / 42.25, z / 36)
        point = (x, y, z)
        visibility = sum(normal[k] * (camera[k] - point[k]) for k in range(3))
        vertices.append((point, visibility))
    clipped = []
    for (a, av), (b, bv) in zip(vertices[-1:] + vertices[:-1], vertices):
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            clipped.append(tuple(lerp(a[k], b[k], t) for k in range(3)))
        if bv >= 0:
            clipped.append(b)
    return poly([bird_camera(x, -y, z, yaw, 7)[:2] for x, y, z in clipped]) if len(clipped) >= 3 else ()


@lru_cache(maxsize=32)
def seahorse_body_ridges(spine: tuple, widths: tuple, yaw: float) -> tuple:
    """Gờ thân nằm trên các vòng tiết diện, chỉ vẽ phần hướng về camera."""
    e = math.radians(7)
    camera = (450 * math.sin(yaw) * math.cos(e), -450 * math.sin(e), 450 * math.cos(yaw) * math.cos(e))
    commands = []
    for i in range(1, 8):
        x, y, z = spine[i]
        previous, following = spine[i - 1], spine[i + 1]
        dx, dy = following[0] - previous[0], following[1] - previous[1]
        length = math.hypot(dx, dy) or 1
        nx, ny = -dy / length, dx / length
        radius = widths[i] / 2
        ring = []
        for j in range(12):
            angle = TAU * j / 12
            normal = (nx * math.sin(angle), ny * math.sin(angle), math.cos(angle))
            p = (x + radius * normal[0], y + radius * normal[1], z + radius * normal[2])
            visible = sum(normal[k] * (camera[k] - p[k]) for k in range(3))
            ring.append((p, visible))
        for (a, av), (b, bv) in zip(ring, ring[1:] + ring[:1]):
            if av < 0 and bv < 0:
                continue
            if (av >= 0) != (bv >= 0):
                t = av / (av - bv)
                edge = tuple(lerp(a[k], b[k], t) for k in range(3))
                if av < 0:
                    a = edge
                else:
                    b = edge
            commands.extend(poly([bird_camera(p[0], -p[1], p[2], yaw, 7)[:2] for p in (a, b)], False))
    return tuple(commands)


def draw_seahorse(c: Canvas, phase: float, color: tuple, yaw: float = 0.0) -> None:
    """Cá ngựa có thân và mõm dạng ống, cùng quay với vây và mắt."""
    dark = shade(color, -0.35)
    spine = ((4, -42, 0), (8, -28, 0), (9, -16, 0), (6, -4, 0), (0, 6, 0),
             (-2, 15, 0), (2, 22, 0), (8, 24, 0), (10, 18, 0), (6, 15, 0))
    widths = (10, 14, 16, 15, 11, 8, 6, 4.5, 3.4, 1.6)

    def tube(points, sizes, tint):
        mesh = turning_trunk_mesh(points, sizes, yaw)
        c.fill(tuple(cmd for part, _ in mesh for cmd in part), shade(tint, -0.25))
        for part, light in mesh:
            c.fill(part, shade(tint, light - 0.35))

    fin, rays, fin_depth = seahorse_dorsal_fin(phase, yaw)

    def draw_fin():
        c.fill(fin, fade(shade(color, 0.4), 170))
        c.stroke(rays, fade(dark, 120), 0.5)

    if fin_depth < 0:
        draw_fin()
    tube(spine, widths, color)
    if fin_depth >= 0:
        draw_fin()
    muzzle = ((6, -44, 0), (16, -45, 0), (25, -44, 0))
    muzzle_depth = bird_camera(16, 45, 0, yaw, 7)[2]
    head_depth = bird_camera(5, 44, 0, yaw, 7)[2]
    if muzzle_depth < head_depth:
        tube(muzzle, (6, 4, 3.4), color)
    for part, light in seahorse_head(yaw):
        c.fill(part, shade(color, light - 1))
    if muzzle_depth >= head_depth:
        tube(muzzle, (6, 4, 3.4), color)
    for shape, light in seahorse_crest(yaw):
        c.fill(shape, shade(color, light - 1))
    for side in (-1, 1):
        for radius, ink in ((1.4, (25, 18, 12)), (0.75, (5, 5, 8))):
            mark = seahorse_eye_mark(side, yaw, radius)
            if mark:
                c.fill(mark, ink)
    c.stroke(seahorse_body_ridges(spine, widths, yaw), fade(dark, 140), 0.7)


@lru_cache(maxsize=16)
def seahorse_head(yaw: float) -> tuple:
    """Đầu elipsoid dùng cùng camera với thân để không hở cổ khi đổi góc."""
    rings, sides = 12, 16
    rows = []
    for i in range(rings + 1):
        t = math.pi * i / rings
        profile = max(0.01, math.sin(t))
        rows.append([bird_camera(5 - 7 * math.cos(t), 44 - 6.5 * profile * math.sin(TAU * j / sides),
                                 6 * profile * math.cos(TAU * j / sides), yaw, 7)
                     for j in range(sides)])
    groups = {}
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            light = round((0.78 - 0.2 * math.sin(TAU * (j + 0.5) / sides)) * 8) / 8
            groups.setdefault(light, []).extend(poly([p[:2] for p in points]))
    return tuple((tuple(shape), light) for light, shape in groups.items())


@lru_cache(maxsize=288)
def manta_turn_geometry(phase: float, yaw: float) -> tuple:
    """Mặt thân và hai vây manta trong cùng không gian, sắp theo độ sâu camera."""
    elevation = math.radians(50)
    ce, se = math.cos(elevation), math.sin(elevation)

    def camera(point):
        x, y, z = fish_turn_point(point, yaw)
        return x, y * ce + z * se, -y * se + z * ce

    def project(point):
        x, y, z = point
        scale = 240 / (240 - z)
        return x * scale, y * scale

    faces = []

    def face(points, color, gradient=False):
        points = tuple(camera(p) for p in points)
        projected = [project(p) for p in points]
        if gradient:
            root, tip = projected[0], projected[1]
            color = Linear(root[0], root[1], tip[0], tip[1],
                           ((0, shade(color, -0.18)), (0.55, color), (1, shade(color, 0.12))))
        faces.append((sum(p[2] for p in points) / len(points),
                      tuple(poly(projected)), color))

    top, underside = (48, 56, 70), (210, 215, 220)
    beat, trailing = math.sin(phase), math.sin(phase - 0.7)
    for side in (-1, 1):
        def wing(x, radius):
            inner, outer = min(radius, 26), max(0, radius - 26)
            a, b = math.radians(24 * beat), math.radians(34 * trailing)
            return (x, -inner * math.sin(a) - outer * math.sin(b),
                    side * (inner * math.cos(a) + outer * math.cos(b)))

        root = (wing(22, 6), wing(4, 30), wing(-18, 32), wing(-22, 8))
        tip = (wing(4, 30), wing(-12, 58), wing(-16, 56), wing(-18, 32))
        for section in (root, tip):
            a, b, d = (camera(section[i]) for i in (0, 1, 3))
            # Pháp tuyến hướng lên của mặt vây quyết định mặt trên hay mặt bụng nhìn thấy.
            cross_z = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])
            color = top if cross_z * side > 0 else underside
            face(section, shade(color, -0.12 if side < 0 else 0.0), gradient=True)

    rings, sides = 10, 12
    rows = []
    for i in range(rings + 1):
        angle = math.pi * i / rings
        x, radius = -2 - 25 * math.cos(angle), max(0.01, math.sin(angle))
        rows.append([(x, 5 * radius * math.sin(TAU * j / sides),
                      11 * radius * math.cos(TAU * j / sides)) for j in range(sides)])
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            a, b, d = (camera(points[k]) for k in (0, 1, 3))
            if (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]) <= 0:
                continue
            light = 0.09 * math.cos(TAU * (j + 0.5) / sides)
            face(points, shade(top if math.sin(TAU * (j + 0.5) / sides) < 0.4 else underside, light))

    for side in (-1, 1):
        face(((20, -1, side * 5), (32, -2, side * 10), (35, 0, side * 8), (25, 2, side * 3)), top)
        face(((5, -4, side * 3), (13, -3, side * 4), (14, -2, side * 7), (7, -3, side * 6)), (132, 140, 148))
    faces.sort(key=lambda item: item[0])
    tail = tuple(project(camera(p)) for p in ((-23, 0, 0), (-42, 1, 0), (-65, 3, 0)))
    body = tuple(project(camera(p)) for p in ((-27, 0, 0), (-19, 0, -9), (2, 0, -11), (22, 0, -5),
                                               (23, 0, 0), (22, 0, 5), (2, 0, 11), (-19, 0, 9)))
    return tail, body, tuple((shape, color) for _, shape, color in faces)


@lru_cache(maxsize=16)
def manta_tail_mesh(yaw: float) -> tuple:
    """Đuôi manta thuôn thành ống, quay cùng camera nghiêng của thân."""
    ce, se = math.cos(math.radians(50)), math.sin(math.radians(50))
    rings = []
    for x, y, radius in ((-23, 0, 1.8), (-42, 1, 1.15), (-65, 3, 0.18)):
        ring = []
        for j in range(8):
            angle = TAU * j / 8
            px, py, pz = fish_turn_point((x, y + radius * math.sin(angle), radius * math.cos(angle)), yaw)
            ring.append((px, py * ce + pz * se, -py * se + pz * ce))
        rings.append(ring)
    faces = []
    for row in range(2):
        for j in range(8):
            points = (rings[row][j], rings[row + 1][j], rings[row + 1][(j + 1) % 8], rings[row][(j + 1) % 8])
            u = tuple(points[1][k] - points[0][k] for k in range(3))
            v = tuple(points[3][k] - points[0][k] for k in range(3))
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            center = tuple(sum(p[k] for p in points) / 4 for k in range(3))
            if normal[0] * -center[0] + normal[1] * -center[1] + normal[2] * (240 - center[2]) <= 0:
                continue
            length = math.sqrt(sum(n * n for n in normal)) or 1
            light = round(clamp(0.75 + (-0.3 * normal[0] - 0.5 * normal[1] + 0.7 * normal[2]) / length * 0.2, 0.4, 1.1) * 8) / 8
            projected = [(x * 240 / (240 - z), y * 240 / (240 - z)) for x, y, z in points]
            faces.append((center[2], poly(projected), light))
    return tuple(merge_mesh_faces(faces))


def draw_turning_manta(c: Canvas, phase: float, yaw: float) -> None:
    """Manta quay liên tục; vây ngực quạt độc lập theo nhịp trong không gian."""
    tail, body, faces = manta_turn_geometry(phase, yaw)
    c.stroke(poly(tail, closed=False), (33, 39, 49), 1.4)
    for shape, light in manta_tail_mesh(yaw):
        c.fill(shape, shade((48, 56, 70), light - 1))
    c.fill(blob(body), (48, 56, 70))
    for shape, color in faces:
        c.fill(shape, color)

SWIMMERS = {  # nhịp quẫy (rad/giây), biên độ nhấp nhô
    "dolphin": (4.0, 9.0),
    "shark": (2.4, 3.0),
    "manta": (1.5, 5.0),
}


class Swimmer(Mover):
    """Cá heo, cá mập, cá đuối: bơi đường dài, nhấp nhô theo sóng, thân ngóc theo hướng lên xuống. `count` > 1
    là cả bầy bơi cùng nhau, mỗi con lệch chỗ và lệch nhịp (đàn cá heo)."""

    def __init__(self, scene: Scene, kind: str, z: float, size: float, y: float, speed: float, count: int = 1):
        super().__init__(scene, z, size, speed, y, turn=0.006)
        rng = self.rng
        self.kind, self.phase = kind, rng.uniform(0, TAU)
        self.beat, self.bob = SWIMMERS[kind]
        self.members = [(0.0, 0.0, 0.0)] + [(-i * 80 + rng.uniform(-20, 20), (-1) ** i * rng.uniform(6, 16), rng.uniform(0.6, 2.6))
                                            for i in range(1, count)]
        self.margin = self.size * (1.8 + 0.8 * count)

    def update(self, dt, scene):
        self.advance(dt, scene)
        self.phase += dt * self.beat

    def draw(self, c):
        for ox, oy, lag in self.members:
            wave = self.t * 0.7 + self.seed + lag
            y = self.y0 + oy + self.bob * math.sin(wave)
            tilt = pitch(self.bob * 0.7 * math.cos(wave), self.speed, self.face, 22)
            q = quant(self.phase + lag * 2, 24)
            turn = round((1 - clamp(self.face, -1, 1)) * 6)
            x = self.x + ox * self.size / 100 * self.face
            if self.kind == "manta":
                c.sprite(self, (q, turn), lambda k, q=q: draw_turning_manta(k, q * TAU / 24, turn * math.pi / 12),
                         (-100, -90, 100, 90), x, y, self.size, 1.0, tilt)
            else:
                c.sprite(self, (q, turn), lambda k, q=q: draw_turning_swimmer(k, self.kind, q * TAU / 24, turn * math.pi / 12),
                         (-100, -65, 100, 65), x, y, self.size, 1.0, tilt)


class Seahorse(Creature):
    """Cá ngựa đứng thẳng trôi nhè nhẹ quanh một chỗ (thường cạnh rong), vây lưng rung liên tục."""

    def __init__(self, scene: Scene, z: float, size: float, x: float, y: float):
        rng = scene.rng
        self.z, self.size, self.x0, self.y0 = z, size * (1 - 0.4 * z), x, y
        self.x, self.y, self.t, self.seed = x, y, 0.0, rng.uniform(0, TAU)
        self.face = rng.choice((-1.0, 1.0))
        self.color = rng.choice(((236, 170, 60), (232, 120, 70), (214, 196, 120)))

    def update(self, dt, scene):
        self.t += dt
        self.x = self.x0 + 6 * math.sin(self.t * 0.21 + self.seed)
        self.y = self.y0 + 4 * math.sin(self.t * 0.5 + self.seed)

    def draw(self, c):
        q = quant(self.t * 9, 8)
        turn = round((1 - self.face) * 6 + 2 * math.sin(self.t * 0.3 + self.seed))
        turn = max(0, min(12, turn))
        c.sprite(self, (q, turn), lambda k: draw_seahorse(k, q * TAU / 8, self.color, turn * math.pi / 12),
                 (-36, -65, 36, 35), self.x, self.y, self.size, 1.0, 6 * math.sin(self.t * 0.4 + self.seed))


# ---------------------------------------------------------------- chim bay

# Cánh là mặt phẳng ba chiều: cánh tay (vai → cổ tay) và bàn cánh (cổ tay → chót) quay quanh trục thân với độ
# nâng riêng, bàn cánh trễ nhịp sau cánh tay (cánh uốn như sóng). Khi vỗ lên, cánh gập ở khuỷu và cổ tay cho đỡ
# cản gió; chim sẻ gập hẳn cánh giữa các loạt vỗ (bay nhấp nhô). Hình chiếu nhìn ngang hơi cao (hoặc thấp) nên
# cánh gần hạ xuống dưới thân, cánh xa nhô lên trên, thấy mặt trên hay mặt dưới cánh tuỳ góc.
BIRD_FOLD = (-78, 104, -152)  # góc xương cánh tay, cẳng cánh, bàn cánh khi gập kín (độ, 0 = chĩa ra ngoài)

BIRDS = {
    "gull": dict(span=92, bones=(0.2, 0.3, 0.5), chord=0.2, primary=0.26, tip="point", open=(-14, 14, -14),
                 beat=(50, -32), lag=0.08, freq=3.2, down=0.5, fold=0.35, glide=(8, -8, 0.22),
                 top=((196, 202, 212), (178, 186, 198), (24, 24, 28), 0.66), under=((246, 248, 250), (236, 238, 242),
                                                                              (96, 96, 102), 0.78),
                 mirror=True, edge=(255, 255, 255), len=70, depth=12, back=(198, 204, 212), belly=(250, 251, 253),
                 head=(250, 251, 253), hr=8.5, neck=(36, -4), beak=(14, 4.2, (246, 196, 40), "gull"), eye=(230, 220, 160),
                 tail=(22, 14, (250, 251, 253), "fan")),
    "eagle": dict(span=114, bones=(0.22, 0.32, 0.46), chord=0.3, primary=0.32, tip="slots", slots=6,
                  open=(-12, 10, -4), beat=(30, -22), lag=0.1, freq=1.8, down=0.55, fold=0.15, glide=(10, 16, 0.04),
                  top=((80, 54, 30), (52, 36, 24), (34, 26, 20), 0.75), under=((74, 52, 34), (58, 44, 32),
                                                                           (40, 32, 26), 0.8),
                  len=78, depth=15, back=(70, 46, 26), belly=(58, 38, 22), head=(248, 248, 244), hr=9.5, neck=(40, -5),
                  beak=(13, 6.5, (250, 196, 30), "hook"), eye=(240, 200, 60), tail=(26, 16, (250, 250, 246), "fan")),
    "goose": dict(span=96, bones=(0.22, 0.3, 0.48), chord=0.24, primary=0.26, tip="point", open=(-12, 12, -10),
                  beat=(42, -38), lag=0.08, freq=3.0, down=0.5, fold=0.2, glide=(4, 0, 0.1),
                  top=((138, 124, 106), (96, 86, 76), (44, 40, 36), 0.7), under=((160, 150, 138), (120, 112, 102),
                                                                             (60, 56, 50), 0.8),
                  len=74, depth=13, back=(120, 106, 90), belly=(222, 214, 200), head=(24, 22, 20), hr=6.5,
                  neck=(64, -8), neck_color=(26, 24, 22), cheek=(242, 240, 234), beak=(10, 3.6, (26, 24, 22), "flat"),
                  eye=(20, 16, 12), tail=(16, 12, (40, 36, 32), "fan")),
    "swallow": dict(span=80, bones=(0.16, 0.26, 0.58), chord=0.15, primary=0.24, tip="point", open=(-10, 24, -34),
                    beat=(55, -40), lag=0.06, freq=7.0, down=0.5, fold=0.55, glide=(4, -10, 0.45),
                    top=((30, 46, 104), (22, 34, 80), (16, 22, 52), 0.85), under=((214, 204, 190), (176, 168, 158),
                                                                              (120, 116, 110), 0.85),
                    len=62, depth=10, back=(24, 42, 96), belly=(244, 234, 220), head=(24, 42, 96), hr=7, neck=(30, -2),
                    throat=(196, 82, 40), beak=(6, 2.6, (20, 18, 18), "cone"), eye=(20, 16, 12),
                    tail=(40, 9, (24, 36, 84), "fork")),
    "sparrow": dict(span=64, bones=(0.22, 0.3, 0.48), chord=0.26, primary=0.24, tip="round", open=(-10, 14, -8),
                    beat=(72, -52), lag=0.06, freq=12.0, down=0.5, fold=0.6, glide=(-62, -62, 1.0),
                    top=((150, 104, 62), (116, 80, 48), (74, 54, 38), 0.8), under=((206, 192, 172), (170, 156, 138),
                                                                             (120, 108, 96), 0.85),
                    bar=(246, 242, 232), len=60, depth=14, back=(140, 98, 62), belly=(214, 204, 186),
                    head=(130, 124, 120), hr=9, neck=(30, -6), bib=(34, 28, 24), crown=(150, 92, 52),
                    beak=(7, 4.6, (62, 50, 42), "cone"), eye=(20, 16, 12), tail=(26, 11, (100, 72, 46), "fan")),
    "stork": dict(span=112, bones=(0.22, 0.32, 0.46), chord=0.28, primary=0.3, tip="slots", slots=5,
                  open=(-12, 10, -4), beat=(30, -24), lag=0.1, freq=2.0, down=0.55, fold=0.12, glide=(6, 10, 0.04),
                  top=((246, 246, 244), (26, 24, 24), (20, 18, 18), 0.0), under=((240, 240, 238), (40, 38, 38),
                                                                             (30, 28, 28), 0.0),
                  split=0.45, len=72, depth=12, back=(244, 244, 242), belly=(250, 250, 248), head=(250, 250, 248),
                  hr=6.5, neck=(62, -2), neck_color=(246, 246, 244), beak=(30, 4.0, (214, 50, 36), "spear"),
                  eye=(30, 24, 20), tail=(18, 11, (246, 246, 244), "fan"), legs=(52, (214, 70, 50))),
    "pelican": dict(span=120, bones=(0.22, 0.32, 0.46), chord=0.27, primary=0.3, tip="slots", slots=4,
                    open=(-12, 10, -6), beat=(26, -24), lag=0.1, freq=1.6, down=0.55, fold=0.12, glide=(2, 2, 0.05),
                    top=((236, 234, 228), (40, 38, 36), (30, 28, 26), 0.0), under=((232, 230, 224), (56, 52, 50),
                                                                               (40, 38, 36), 0.0),
                    split=0.5, len=84, depth=17, back=(232, 230, 224), belly=(240, 238, 232), head=(244, 242, 236),
                    hr=8, neck=(28, -12), neck_color=(236, 234, 228), beak=(40, 5.0, (236, 180, 90), "pouch"),
                    eye=(40, 30, 24), tail=(16, 12, (220, 218, 212), "fan")),
    "vulture": dict(span=122, bones=(0.22, 0.32, 0.46), chord=0.32, primary=0.34, tip="slots", slots=7,
                    open=(-10, 8, -2), beat=(24, -20), lag=0.1, freq=1.4, down=0.55, fold=0.1, glide=(14, 20, 0.0),
                    top=((96, 74, 52), (52, 40, 30), (36, 28, 22), 0.8), under=((70, 56, 44), (44, 36, 30),
                                                                            (30, 26, 22), 0.8),
                    len=80, depth=16, back=(84, 64, 44), belly=(110, 88, 64), head=(206, 150, 130), hr=6.5,
                    neck=(30, -2), ruff=(236, 228, 214), beak=(9, 5, (210, 196, 170), "hook"), eye=(60, 40, 30),
                    tail=(20, 14, (60, 46, 34), "fan")),
    "macaw": dict(span=82, bones=(0.2, 0.3, 0.5), chord=0.24, primary=0.26, tip="point", open=(-12, 14, -14),
                  beat=(46, -40), lag=0.07, freq=5.0, down=0.5, fold=0.3, glide=(4, -6, 0.15),
                  top=((226, 40, 34), (34, 84, 200), (26, 60, 170), 0.6), under=((220, 60, 40), (196, 140, 40),
                                                                             (150, 100, 30), 0.7),
                  bar=(250, 210, 40), len=62, depth=13, back=(222, 34, 30), belly=(214, 30, 28), head=(226, 40, 34),
                  hr=9, neck=(30, -6), face=(246, 240, 236), beak=(11, 8, (236, 226, 210), "parrot"),
                  eye=(240, 220, 120), tail=(70, 8, (214, 36, 30), "long")),
    "pigeon": dict(span=70, bones=(0.2, 0.3, 0.5), chord=0.24, primary=0.25, tip="point", open=(-12, 14, -12),
                   beat=(62, -46), lag=0.06, freq=6.0, down=0.5, fold=0.4, glide=(20, 10, 0.1),
                   top=((150, 158, 170), (120, 128, 142), (52, 54, 62), 0.75), under=((206, 210, 216),
                                                                                 (176, 180, 188), (120, 122, 130), 0.8),
                   bar=(60, 62, 70), len=62, depth=14, back=(140, 148, 160), belly=(168, 174, 186), head=(120, 128, 142),
                   hr=7.5, neck=(30, -6), sheen=(110, 160, 120), beak=(6, 2.8, (60, 56, 56), "cone"),
                   eye=(230, 120, 40), tail=(24, 12, (100, 106, 118), "fan")),
    "owl": dict(span=88, bones=(0.22, 0.3, 0.48), chord=0.3, primary=0.28, tip="round", open=(-12, 12, -6),
                beat=(40, -36), lag=0.08, freq=2.6, down=0.5, fold=0.3, glide=(4, 0, 0.1),
                top=((214, 170, 104), (196, 150, 90), (150, 112, 70), 0.85), under=((246, 240, 228),
                                                                              (236, 228, 214), (200, 186, 160), 0.85),
                bar=(150, 140, 130), len=58, depth=17, back=(206, 162, 98), belly=(248, 242, 232), head=(206, 162, 98),
                hr=12, neck=(24, -6), disc=(250, 246, 240), beak=(4, 3, (220, 200, 170), "hook"), eye=(16, 12, 10),
                tail=(14, 12, (196, 154, 94), "fan")),
}
BIRD_KINDS = tuple(BIRDS)


def wing_pose(sp: dict, phase: float, glide: float) -> tuple[float, float, float, float]:
    """(độ nâng cánh tay, độ nâng bàn cánh, độ gập 0..1, thân nhấp nhô) ở pha `phase` 0..1 của nhịp vỗ."""
    top, bottom = sp["beat"]
    down = sp["down"]

    def lift(t):
        t %= 1.0
        if t < down:
            return lerp(top, bottom, 0.5 - 0.5 * math.cos(math.pi * t / down))
        return lerp(bottom, top, 0.5 - 0.5 * math.cos(math.pi * (t - down) / (1 - down)))

    arm = lift(phase)
    hand = lift(phase - sp["lag"])
    hand += 0.3 * (hand - (top + bottom) / 2)
    u = phase % 1.0
    flex = sp["fold"] * math.sin(math.pi * (u - down) / (1 - down)) if u >= down else 0.0
    bob = -math.cos(TAU * (u - down)) * (1 - glide)
    ga, gh, gf = sp["glide"]
    return lerp(arm, ga, glide), lerp(hand, gh, glide), lerp(flex, gf, glide), bob


def wing_plan(sp: dict, flex: float) -> dict:
    """Hình cánh nhìn từ trên (x tiến, r ra ngoài) theo độ gập: xương, mép trước, mép sau, lông bay."""
    span = sp["span"]
    angles = [lerp(a, b, flex) for a, b in zip(sp["open"], BIRD_FOLD)]
    lengths = [span * k for k in sp["bones"]]
    dirs = [(math.sin(math.radians(a)), math.cos(math.radians(a))) for a in angles]
    shoulder = (0.0, 0.0)
    elbow = (dirs[0][0] * lengths[0], dirs[0][1] * lengths[0])
    wrist = (elbow[0] + dirs[1][0] * lengths[1], elbow[1] + dirs[1][1] * lengths[1])
    tip = (wrist[0] + dirs[2][0] * lengths[2], wrist[1] + dirs[2][1] * lengths[2])
    chord, primary = span * sp["chord"], span * sp["primary"]
    back1 = (-dirs[1][1], dirs[1][0])  # vuông góc cẳng cánh, chĩa ra sau
    back2 = (-dirs[2][1], dirs[2][0])
    trail = []
    kind, n = sp["tip"], 9
    for k in range(1, n):
        s = k / n
        base = along(wrist, tip, s)
        if kind == "round":
            length = primary * (1 - s ** 2.2) ** 0.5
        else:
            length = primary * (1 - s) ** 0.85
        d = (back2[0] * (1 - s) + dirs[2][0] * s * 0.9, back2[1] * (1 - s) + dirs[2][1] * s * 0.9)
        norm = math.hypot(*d) or 1.0
        if kind == "slots" and s > 0.45:  # lông cánh sơ cấp tách thành ngón (đại bàng, cò, kền kền)
            length *= 1.35 if k % 2 else 0.55
        trail.append((base[0] + d[0] / norm * length, base[1] + d[1] / norm * length))
    lead = (wrist[0] + 1.6, wrist[1])
    return dict(shoulder=shoulder, elbow=elbow, wrist=wrist, tip=tip, lead=lead, root_lead=(3.0, 0.0),
                root_trail=(-chord * 1.05, 0.0), elbow_trail=(elbow[0] + back1[0] * chord, elbow[1] + back1[1] * chord),
                wrist_trail=(wrist[0] + back1[0] * chord * 0.92, wrist[1] + back1[1] * chord * 0.92),
                trail=trail[::-1])


def bird_camera(x: float, height: float, z: float, yaw: float, view: float) -> tuple[float, float, float]:
    """Quay chim quanh trục đứng và chiếu camera nhìn chếch từ trên hoặc dưới."""
    e = math.radians(view)
    screen_x = x * math.cos(yaw) - z * math.sin(yaw)
    depth = x * math.sin(yaw) + z * math.cos(yaw)
    vertical = -height * math.cos(e) + depth * math.sin(e)
    distance = depth * math.cos(e) + height * math.sin(e)
    factor = 450 / (450 - distance)
    return screen_x * factor, vertical * factor, distance


def draw_wing(c: Canvas, sp: dict, plan: dict, arm: float, hand: float, side: int, view: float, root,
              *, yaw: float | None = None) -> None:
    """Chiếu một cánh (side = 1 cánh gần, -1 cánh xa) xuống mặt phẳng hình; tô mặt trên hay mặt dưới tuỳ góc."""
    e = math.radians(view)
    ce, se = math.cos(e), math.sin(e)
    a1, a2 = math.radians(arm), math.radians(hand)
    rx, ry = root
    wr = plan["wrist"][1]
    width = 4.0

    def project(p, outer):
        x, r = p
        if outer:
            y = wr * math.sin(a1) + (r - wr) * math.sin(a2)
            z = width + wr * math.cos(a1) + (r - wr) * math.cos(a2)
        else:
            y, z = r * math.sin(a1), width + r * math.cos(a1)
        z *= side
        if yaw is not None:
            px, py, _ = bird_camera(rx + x, -ry + y, z, yaw, view)
            return px, py
        return (rx + x + 0.34 * z, ry - (y * ce - z * se))  # chim bay chếch về phía người xem chừng 20°

    arm_pts = [project(plan[k], False) for k in ("root_lead", "lead", "wrist_trail", "elbow_trail", "root_trail")]
    hand_pts = [project(plan["lead"], False), project(plan["tip"], True)] + \
               [project(p, True) for p in plan["trail"]] + [project(plan["wrist_trail"], False)]
    if yaw is None:
        top_arm, top_hand = math.sin(e - side * a1) > 0, math.sin(e - side * a2) > 0
    else:
        top_arm = math.sin(e) * math.cos(a1) - side * math.cos(e) * math.cos(yaw) * math.sin(a1) > 0
        top_hand = math.sin(e) * math.cos(a2) - side * math.cos(e) * math.cos(yaw) * math.sin(a2) > 0
    # Khi chim quay, cánh gần đổi phía; chuyển sáng liên tục theo độ sâu thay vì gắn tối cố định vào một bên.
    dim = (-0.11 + 0.11 * side * math.cos(yaw)) if yaw is not None else (0.0 if side > 0 else -0.22)

    def colors(top):
        coverts, flight, tip, at = sp["top"] if top else sp["under"]
        k = dim - (0.0 if top else 0.12)
        return shade(coverts, k), shade(flight, k), shade(tip, k), at

    coverts, flight, tip, at = colors(top_arm)
    lead, trail = along(arm_pts[0], arm_pts[1], 0.5), along(arm_pts[4], arm_pts[2], 0.5)
    split = sp.get("split", 0.5)
    c.fill(blob(arm_pts, tension=0.6), Linear(*lead, *trail, ((0, coverts), (split - 0.04, coverts), (split + 0.06, flight),
                                                               (1, flight))))
    secondary = []
    for i in range(1, 6):
        t = i / 6
        leading = along(arm_pts[0], arm_pts[1], t)
        trailing = along(arm_pts[4], arm_pts[2], t)
        secondary.extend(poly((along(leading, trailing, 0.52), along(leading, trailing, 0.94)), False))
    c.stroke(tuple(secondary), fade(shade(flight, -0.25 if top_arm else 0.12), 85), 0.45)
    if sp.get("bar") and top_arm:
        c.stroke(blob([along(arm_pts[1], arm_pts[2], split), along(arm_pts[0], arm_pts[4], split)], closed=False),
                 fade(sp["bar"], 200), 1.8)
    coverts, flight, tip, at = colors(top_hand)
    shape = blob(hand_pts, tension=0.5)
    wrist, end = hand_pts[0], hand_pts[1]
    if sp.get("split") is not None:  # cò, bồ nông: lông bay đen cả bàn cánh, phủ lông trắng phía trước
        c.fill(shape, flight)
        c.fill(blob([hand_pts[0], along(hand_pts[0], hand_pts[1], 0.35), along(hand_pts[-1], hand_pts[3], 0.3),
                     hand_pts[-1]], tension=0.5), coverts)
    else:
        c.fill(shape, Linear(*wrist, *end, ((0, flight), (at, flight), (min(1.0, at + 0.08), tip), (1, tip))))
        c.fill(blob([hand_pts[0], along(hand_pts[0], hand_pts[1], 0.3), along(hand_pts[-1], hand_pts[3], 0.35),
                     hand_pts[-1]], tension=0.5), fade(coverts, 230))
    lines = fade(shade(flight, -0.35 if top_hand else 0.2), 110)
    trailing = hand_pts[2:-1]
    feathers = tuple(cmd for i, p in enumerate(trailing) for cmd in
                     poly([along(wrist, end, 0.88 - 0.68 * i / len(trailing)), p], False))
    c.stroke(feathers, lines, 0.6)
    if sp.get("mirror") and top_hand:  # mòng biển: đốm trắng gần chót cánh
        c.oval(*along(end, hand_pts[3], 0.35), 1.6, 1.2, (250, 250, 250, 220))
    if sp.get("edge") and side > 0:
        c.stroke(blob(arm_pts[2:5] + [hand_pts[-2]], closed=False), fade(sp["edge"], 120), 1.0)


def bird_body(c: Canvas, sp: dict, glide: float, phase: float) -> None:
    """Thân, đuôi, cổ, đầu, mỏ; gốc toạ độ ở vai."""
    length, depth = sp["len"], sp["depth"]
    back, belly = sp["back"], sp["belly"]
    tail_len, spread, tail_color, tail = sp["tail"]
    tx = -length * 0.5
    fan = spread * (0.7 + 0.5 * glide)
    if tail == "fork":
        c.fill(blob([(tx + 4, -2), (tx - tail_len, -fan * 0.4 - 2), (tx - tail_len * 0.45, 0),
                     (tx - tail_len * 0.95, fan * 0.4 + 2), (tx + 4, 3)], tension=0.4), tail_color)
    elif tail == "long":
        c.fill(blob([(tx + 4, -3), (tx - tail_len, -1), (tx - tail_len - 4, 1), (tx - tail_len, 3), (tx + 4, 4)],
                    tension=0.6), Linear(tx, 0, tx - tail_len, 0, ((0, tail_color), (0.6, tail_color), (1, (40, 80, 200)))))
    else:  # đuôi quạt: nhìn chếch từ trên thấy xoè, liệng thì xoè rộng hơn
        c.fill(blob([(tx + 6, -4), (tx - tail_len * 0.7, -fan * 0.5), (tx - tail_len, -fan * 0.3),
                     (tx - tail_len * 1.06, 0), (tx - tail_len, fan * 0.3), (tx - tail_len * 0.7, fan * 0.5),
                     (tx + 6, 4)]), Linear(tx, 0, tx - tail_len, 0, ((0, shade(tail_color, -0.08)), (1, tail_color))))
        for k in (-0.3, 0.0, 0.3):
            c.stroke(poly([(tx, k * 2), (tx - tail_len * 0.95, k * fan)], False), fade(shade(tail_color, -0.3), 80), 0.5)
    if sp.get("legs"):  # cò: chân dài duỗi về sau
        reach, color = sp["legs"]
        hip = (-length * 0.3, depth * 0.5)
        for dy, tone in ((-1.2, -0.25), (1.2, 0.0)):
            end = (hip[0] - reach, hip[1] + 2 + dy)
            c.stroke(poly([hip, end], False), shade(color, tone), 2.2)
            c.stroke(poly([end, (end[0] - 5, end[1] + 1.5)], False), shade(color, tone), 1.4)
    body = blob([(length * 0.44, -depth * 0.1), (length * 0.32, -depth * 0.78), (length * 0.05, -depth),
                 (-length * 0.3, -depth * 0.78), (-length * 0.52, -depth * 0.28), (-length * 0.55, depth * 0.1),
                 (-length * 0.3, depth * 0.66), (0, depth * 0.98), (length * 0.3, depth * 0.82)])
    c.fill(body, Linear(0, -depth, 0, depth, ((0, back), (0.5, mix(back, belly, 0.55)), (1, belly))))
    paint_volume(c, body, mix(back, belly, 0.4), depth, phase * TAU, width=length / 84)
    c.save()
    c.clip(body)
    c.fill(body, Linear(0, -depth, 0, depth, ((0, (255, 255, 255, 40)), (0.35, (255, 255, 255, 0)), (0.75, (0, 0, 0, 0)),
                                              (1, (0, 0, 0, 50)))))
    if sp.get("throat"):
        c.oval(length * 0.4, depth * 0.3, 8, 6, sp["throat"])
    if sp.get("bib"):
        c.oval(length * 0.42, depth * 0.25, 6, 7, sp["bib"])
    c.restore()
    nx, ny = sp["neck"]
    hx, hy = length * 0.36 + nx * 0.4, ny
    if nx > 40:  # cổ dài vươn thẳng (ngỗng, cò)
        neck_color = sp.get("neck_color", back)
        c.fill(ribbon([(length * 0.3, -depth * 0.1), (length * 0.36 + nx * 0.25, ny * 0.4), (hx - 3, hy)],
                      [depth * 1.1, depth * 0.45, sp["hr"] * 1.0]), neck_color)
    elif sp.get("beak")[3] == "pouch":  # bồ nông: cổ gập chữ S, đầu tựa về sau
        c.fill(ribbon([(length * 0.34, -depth * 0.4), (length * 0.42, -depth * 0.9), (hx, hy)],
                      [depth * 0.9, depth * 0.6, sp["hr"] * 1.2]), sp.get("neck_color", back))
    else:  # cổ ngắn vẫn nối liền phần ngực với đầu (đại bàng, kền kền và chim nhỏ)
        c.fill(ribbon([(length * 0.25, -depth * 0.12), (hx - sp["hr"] * 0.45, hy)],
                      [depth * 0.85, sp["hr"] * 1.25]), sp.get("neck_color", back))
    r = sp["hr"]
    if sp.get("ruff"):
        c.oval(hx - r * 0.9, hy + r * 0.3, r * 1.1, r * 0.9, sp["ruff"])
    head = ellipse(hx, hy, r * 1.08, r * 0.92)
    c.fill(head, Linear(hx, hy - r, hx, hy + r, ((0, shade(sp["head"], 0.08)), (1, shade(sp["head"], -0.08)))))
    paint_volume(c, head, sp["head"], r * 0.92, 0, x=hx, y=hy, width=r * 2.16 / 84)
    if sp.get("disc"):  # cú: đĩa mặt hình tim
        c.fill(blob([(hx + r * 0.2, hy - r * 0.7), (hx + r * 0.95, hy - r * 0.4), (hx + r * 1.0, hy + r * 0.5),
                     (hx + r * 0.4, hy + r * 0.9), (hx - r * 0.1, hy + r * 0.3)]), sp["disc"])
    if sp.get("cheek"):
        c.fill(blob([(hx - r * 0.5, hy - r * 0.1), (hx + r * 0.3, hy + r * 0.1), (hx + r * 0.1, hy + r * 0.7),
                     (hx - r * 0.7, hy + r * 0.6)]), sp["cheek"])
    if sp.get("face"):
        c.oval(hx + r * 0.35, hy, r * 0.6, r * 0.55, sp["face"])
    if sp.get("crown"):
        c.fill(blob([(hx - r * 0.9, hy - r * 0.3), (hx, hy - r * 0.95), (hx + r * 0.7, hy - r * 0.6), (hx, hy - r * 0.4)]),
               sp["crown"])
    if sp.get("sheen"):
        c.oval(hx - r * 1.2, hy + r * 0.9, r * 0.9, r * 0.8, fade(sp["sheen"], 150))
    bl, bd, beak_color, kind = sp["beak"]
    bx, by = hx + r * 0.9, hy + r * 0.05
    if kind == "hook":
        shape = blob([(bx - 1, by - bd * 0.5), (bx + bl * 0.6, by - bd * 0.45), (bx + bl, by + bd * 0.1),
                      (bx + bl * 0.85, by + bd * 0.75), (bx + bl * 0.55, by + bd * 0.3), (bx - 1, by + bd * 0.5)], tension=0.7)
    elif kind == "pouch":
        shape = blob([(bx - 2, by - bd * 0.5), (bx + bl, by - bd * 0.2), (bx + bl, by + bd * 0.2),
                      (bx + bl * 0.55, by + bd * 1.6), (bx + bl * 0.1, by + bd * 1.4), (bx - 2, by + bd * 0.6)], tension=0.7)
    elif kind == "parrot":
        shape = blob([(bx - 1, by - bd * 0.55), (bx + bl * 0.6, by - bd * 0.6), (bx + bl, by + bd * 0.2),
                      (bx + bl * 0.7, by + bd * 0.75), (bx + bl * 0.45, by + bd * 0.2), (bx, by + bd * 0.55)], tension=0.7)
    else:  # mỏ thẳng: mòng biển, cò, chim sẻ
        shape = poly([(bx - 1, by - bd * 0.5), (bx + bl, by + bd * 0.05), (bx - 1, by + bd * 0.5)])
    c.fill(shape, Linear(bx, by - bd, bx, by + bd, ((0, shade(beak_color, 0.15)), (1, shade(beak_color, -0.1)))))
    if kind == "gull":
        c.oval(bx + bl * 0.72, by + bd * 0.25, 1.1, 0.9, (220, 40, 30))
    eye(c, hx + r * 0.45, hy - r * 0.22, max(1.3, r * 0.2), sp["eye"])


def bird_shoulder(sp: dict) -> tuple[float, float]:
    """Vai nằm trong phần ngực, sát gốc cổ nhưng không vượt ra khỏi thân."""
    return sp["len"] * 0.22, -sp["depth"] * 0.45


@lru_cache(maxsize=256)
def turning_bird_mesh(length: float, depth: float, yaw: float, view: float) -> tuple:
    """Thân chim hình khối hai phía trong cùng camera với cánh."""
    rings, sides = 10, 12
    rows = []
    for i in range(rings + 1):
        x = length * (-0.53 + 0.98 * i / rings)
        profile = max(0.02, math.sin(math.pi * i / rings) ** 0.65)
        row = []
        for j in range(sides):
            angle = TAU * j / sides
            row.append(bird_camera(x, depth * profile * math.sin(angle), depth * 0.7 * profile * math.cos(angle), yaw, view))
        rows.append(row)
    groups = {}
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            band = round((1 - math.sin(TAU * (j + 0.5) / sides)) * 2) / 4
            groups.setdefault(band, []).extend(poly([(p[0], p[1]) for p in points]))
    return tuple((tuple(shape), band) for band, shape in groups.items())


@lru_cache(maxsize=512)
def turning_bird_head(hx: float, hy: float, radius: float, yaw: float, view: float) -> tuple:
    """Đầu chim dạng elipsoid, chiếu và tô sáng cùng hệ tọa độ với thân."""
    rings, sides = 6, 8
    rows = []
    for i in range(rings + 1):
        latitude = math.pi * i / rings
        profile = max(0.001, math.sin(latitude))
        rows.append([bird_camera(hx - radius * math.cos(latitude),
                                 -hy + radius * 0.92 * profile * math.sin(TAU * j / sides),
                                 radius * 0.9 * profile * math.cos(TAU * j / sides), yaw, view)
                     for j in range(sides)])
    shape = []
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            shape.extend(poly([point[:2] for point in points]))
    return tuple(shape)


@lru_cache(maxsize=4096)
def bird_head_mark(hx: float, hy: float, radius: float, offset: float, height: float, size: float,
                   side: int, yaw: float, view: float) -> tuple:
    """Mảng màu trên elipsoid đầu, được cắt theo đường chân trời của mặt cong."""
    u0 = math.asin(clamp(offset, -0.95, 0.95))
    elevation = math.asin(clamp(height / (0.92 * math.cos(u0)), -0.95, 0.95))
    v0 = elevation if side > 0 else math.pi - elevation
    cy, sy = math.cos(yaw), math.sin(yaw)
    ce, se = math.cos(math.radians(view)), math.sin(math.radians(view))
    vertices = []
    for i in range(16):
        angle = TAU * i / 16
        u, v = u0 + size * 0.75 * math.cos(angle), v0 + size * 0.9 * math.sin(angle)
        cu, su, cv, sv = math.cos(u), math.sin(u), math.cos(v), math.sin(v)
        point = (hx + radius * su, -hy + radius * 0.92 * cu * sv, radius * 0.9 * cu * cv)
        normal = (su, cu * sv / 0.92, cu * cv / 0.9)
        x, h, z = point
        depth = x * sy + z * cy
        screen_x, screen_y = x * cy - z * sy, -h * ce + depth * se
        distance = depth * ce + h * se
        nx = normal[0] * cy - normal[2] * sy
        nz = normal[0] * sy + normal[2] * cy
        ny, nd = -normal[1] * ce + nz * se, nz * ce + normal[1] * se
        visible = -nx * screen_x - ny * screen_y + nd * (450 - distance)
        vertices.append((point, visible))
    clipped = []
    for previous, current in zip(vertices[-1:] + vertices[:-1], vertices):
        a, av = previous
        b, bv = current
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            clipped.append(tuple(lerp(a[k], b[k], t) for k in range(3)))
        if bv >= 0:
            clipped.append(b)
    return poly([bird_camera(*point, yaw, view)[:2] for point in clipped]) if len(clipped) >= 3 else ()


def bird_beak_mesh(hx: float, hy: float, head_radius: float, beak: tuple, yaw: float, view: float) -> tuple:
    """Các mặt mỏ có thể tích, xếp từ xa đến gần trong cùng camera với đầu chim."""
    length, width, _, kind = beak
    base = hx + head_radius * 0.8
    top = (base, -hy + width * 0.38, 0)
    bottom = (base, -hy - width * 0.38, 0)
    left, right = (base, -hy, -width * 0.5), (base, -hy, width * 0.5)
    tip = (base + length, -hy - width * (0.25 if kind in ("hook", "parrot") else 0.0), 0)
    keel = (base + length * 0.6, -hy - width * (1.5 if kind == "pouch" else 0.4), 0)
    faces = (((top, left, tip), 0.12), ((top, tip, right), 0.04),
             ((bottom, keel, tip, left), -0.18), ((bottom, right, tip, keel), -0.1))
    projected = []
    for vertices, light in faces:
        points = [bird_camera(*vertex, yaw, view) for vertex in vertices]
        projected.append((sum(point[2] for point in points) / len(points),
                          poly([point[:2] for point in points]), light))
    return tuple((shape, light) for _, shape, light in sorted(projected, key=lambda face: face[0]))


@lru_cache(maxsize=512)
def bird_tail_mesh(points: tuple, ridge_x: float, yaw: float, view: float) -> tuple:
    """Quạt đuôi có sống nổi; các mặt lông đổi sáng và được chiếu cùng thân chim."""
    ridge = (ridge_x, 1.8, 0.0)
    faces = []
    for a, b in zip(points, points[1:] + points[:1]):
        vertices = ((a[0], 0, a[1]), (b[0], 0, b[1]), ridge)
        projected = [bird_camera(*vertex, yaw, view) for vertex in vertices]
        u = tuple(vertices[1][i] - vertices[0][i] for i in range(3))
        v = tuple(vertices[2][i] - vertices[0][i] for i in range(3))
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        # Cánh lông mỏng có hai mặt; chọn pháp tuyến hướng về phía camera.
        e = math.radians(view)
        towards = normal[0] * math.sin(yaw) * math.cos(e) + normal[1] * math.sin(e) + \
            normal[2] * math.cos(yaw) * math.cos(e)
        if towards < 0:
            normal = tuple(-value for value in normal)
        length = math.sqrt(sum(value * value for value in normal)) or 1
        light = round(clamp(0.88 + (-0.3 * normal[0] + 0.8 * normal[1] + 0.5 * normal[2]) / length * 0.2,
                            0.5, 1.15) * 8) / 8
        faces.append((sum(point[2] for point in projected) / 3, poly([point[:2] for point in projected]), light))
    return tuple(merge_mesh_faces(faces))


def draw_turning_bird(c: Canvas, sp: dict, phase: float, glide: float, view: float, yaw: float) -> None:
    """Cánh, thân và đầu chim dùng chung camera khi con vật quay đầu."""
    arm, hand, flex, bob = wing_pose(sp, phase, glide)
    plan = wing_plan(sp, flex)
    root = bird_shoulder(sp)
    c.save()
    c.translate(0, bob * sp["span"] * 0.03)
    far = -1 if math.cos(yaw) >= 0 else 1
    draw_wing(c, sp, plan, arm, hand, far, view, root, yaw=yaw)
    length, depth = sp["len"], sp["depth"]
    tail_len, spread, tail_color, tail_kind = sp["tail"]
    tx, fan = -length * 0.5, spread * (0.7 + 0.5 * glide)
    if tail_kind == "fork":
        tail_points = ((tx + 4, -3), (tx - tail_len, -fan * 0.5), (tx - tail_len * 0.45, 0),
                       (tx - tail_len, fan * 0.5), (tx + 4, 3))
    elif tail_kind == "long":
        tail_points = ((tx + 4, -3), (tx - tail_len, -2), (tx - tail_len - 4, 0),
                       (tx - tail_len, 2), (tx + 4, 3))
    else:
        tail_points = ((tx + 4, -3), (tx - tail_len * 0.75, -fan * 0.5),
                       (tx - tail_len, -fan * 0.35), (tx - tail_len * 1.06, 0),
                       (tx - tail_len, fan * 0.35), (tx - tail_len * 0.75, fan * 0.5), (tx + 4, 3))
    tail = [bird_camera(x, 0, z, yaw, view)[:2] for x, z in tail_points]
    c.fill(blob(tail), tail_color)
    for shape, light in bird_tail_mesh(tail_points, tx - tail_len * 0.3, yaw, view):
        c.fill(shape, fade(shade(tail_color, light - 1), 110))
    ridge = bird_camera(tx - tail_len * 0.3, 1.8, 0, yaw, view)[:2]
    feathers = tuple(cmd for point in tail[1:-1] for cmd in poly((ridge, along(ridge, point, 0.9)), False))
    c.stroke(feathers, fade(shade(tail_color, -0.3), 95), 0.55)
    def flying_leg(side):
        reach, color = sp["legs"]
        z = side * depth * 0.2
        points = ((-length * 0.3, depth * 0.5, z), (-length * 0.3 - reach, depth * 0.5 + 2, z),
                  (-length * 0.3 - reach - 5, depth * 0.5 + 3, z))
        color = shade(color, -0.2 if side == far else 0)
        for shape, light in turning_trunk_mesh(points, (2.2, 1.6, 0.7), yaw, view):
            c.fill(shape, shade(color, (0.45 - light) * 0.25))

    if sp.get("legs"):
        flying_leg(far)
    body_mesh = turning_bird_mesh(length, depth, yaw, view)
    c.fill(tuple(cmd for shape, _ in body_mesh for cmd in shape), sp["back"])
    for shape, band in body_mesh:
        c.fill(shape, mix(sp["back"], sp["belly"], band))
    if sp.get("legs"):
        flying_leg(-far)
    side = 1 if math.cos(yaw) >= 0 else -1
    for feature, x, y, radius in (("throat", length * 0.38, -depth * 0.25, 6),
                                   ("bib", length * 0.4, -depth * 0.2, 5),
                                   ("sheen", length * 0.24, -depth * 0.1, 5)):
        if sp.get(feature):
            point = bird_camera(x, y, side * depth * 0.4, yaw, view)
            c.oval(point[0], point[1], radius, radius * 0.7, sp[feature])
    nx, ny = sp["neck"]
    hx, hy = length * 0.36 + nx * 0.4, ny
    head = bird_camera(hx, -hy, 0, yaw, view)
    neck_color = sp.get("neck_color", sp["back"])
    neck_mesh = turning_trunk_mesh(((length * 0.25, -depth * 0.12, 0), (hx, hy, 0)),
                                   (depth * 0.75, sp["hr"] * 1.1), yaw, view)
    c.fill(tuple(cmd for shape, _ in neck_mesh for cmd in shape),
           Linear(0, head[1] - depth, 0, head[1] + depth,
                  ((0, shade(neck_color, 0.12)), (1, shade(neck_color, -0.18)))))
    r = sp["hr"] * 450 / (450 - head[2])

    def draw_beak():
        for face, light in bird_beak_mesh(hx, hy, sp["hr"], sp["beak"], yaw, view):
            c.fill(face, shade(sp["beak"][2], light))

    if math.cos(yaw) < 0:
        draw_beak()
    if sp.get("ruff"):
        collar = bird_camera(hx - sp["hr"] * 0.9, -hy - sp["hr"] * 0.3, 0, yaw, view)
        c.oval(collar[0], collar[1], r * 1.1, r * 0.9, sp["ruff"])
    head_mesh = turning_bird_head(hx, hy, sp["hr"], yaw, view)
    c.fill(head_mesh, Radial(head[0] - r * 0.25, head[1] - r * 0.25, r * 1.2, r * 1.1,
                             ((0, shade(sp["head"], 0.15)), (1, shade(sp["head"], -0.2)))))
    if sp.get("crown"):
        crown = bird_camera(hx, -hy + sp["hr"] * 0.7, 0, yaw, view)
        c.oval(crown[0], crown[1], r * 0.7, r * 0.28, sp["crown"])
    c.save()
    c.clip(head_mesh)  # Lưới thô ở kích thước nhỏ luôn che phần mảng vượt biên.
    for side in (-1, 1):
        for feature, offset, size in (("cheek", -0.25, 0.55), ("face", 0.2, 0.6), ("disc", 0.65, 0.7)):
            if sp.get(feature):
                mark = bird_head_mark(hx, hy, sp["hr"], offset, 0, size, side, yaw, view)
                if mark:
                    c.fill(mark, sp[feature])
        eye_x = 0.8 if sp.get("disc") else 0.25  # cú nhìn về phía trước, đa số chim nhìn sang hai bên
        for offset, height, size, color in ((eye_x, 0.1, 0.21, sp["eye"]), (eye_x, 0.1, 0.12, (5, 5, 8)),
                                            (eye_x + 0.05, 0.16, 0.055, (255, 255, 255, 230))):
            mark = bird_head_mark(hx, hy, sp["hr"], offset, height, size, side, yaw, view)
            if mark:
                c.fill(mark, color)
    c.restore()
    if math.cos(yaw) >= 0:
        draw_beak()
    draw_wing(c, sp, plan, arm, hand, -far, view, root, yaw=yaw)
    c.restore()


def draw_bird(c: Canvas, sp: dict, phase: float, glide: float, view: float = 28.0) -> None:
    """Chim bay nhìn ngang, đầu bên phải, gốc ở vai. `glide` 0..1: chuyển dần sang tư thế liệng (sẻ: gập cánh)."""
    arm, hand, flex, bob = wing_pose(sp, phase, glide)
    plan = wing_plan(sp, flex)
    c.save()
    c.translate(0, bob * sp["span"] * 0.03)
    root = bird_shoulder(sp)
    draw_wing(c, sp, plan, arm, hand, -1, view, root)
    bird_body(c, sp, glide, phase)
    draw_wing(c, sp, plan, arm, hand, 1, view, root)
    c.restore()


def bird_bounds(sp: dict) -> tuple:
    reach = sp["span"] * 1.06 + 8
    front = sp["len"] * 0.36 + sp["neck"][0] * 0.4 + sp["hr"] + sp["beak"][0] + 4
    back = sp["len"] * 0.55 + sp["tail"][0] + sp.get("legs", (0,))[0] + 10
    return (-max(back, reach * 0.45), -reach, max(front, reach * 0.4), reach)


def turning_bird_bounds(sp: dict, turn: int | None = None) -> tuple:
    """Chừa chỗ cho cánh và đuôi dài khi quay, hạn chế ảnh đệm rỗng."""
    reach = max(sp["span"] * 1.25 + 10, (sp["len"] * 0.5 + sp["tail"][0] * 1.1 + 10) * 1.15)
    if turn in (0, 12):
        left, _, right, _ = bird_bounds(sp)
        width = min(reach, max(-left, right) * 1.2 + 8)
    else:
        width = reach
    return (-width, -reach, width, reach)


FLYER_LOOKS: dict = {}


class Flyer(Mover):
    def __init__(self, scene: Scene, kind: str, z: float, size: float, y: float, speed: float, soar: float = 0.3,
                 view: float | None = None):
        super().__init__(scene, round(z, 1), size, speed, y, turn=0.008)
        self.sp, self.soar = BIRDS[kind], soar
        self.view = scene.view if view is None else view
        self.look = FLYER_LOOKS.setdefault((kind, self.view), object())
        self.phase, self.glide, self.gliding, self.angle = self.rng.random(), 0.0, False, 0.0

    def update(self, dt, scene):
        if self.rng.random() < dt * (0.25 if self.gliding else 0.25 * self.soar):
            self.gliding = not self.gliding
        self.glide += clamp((1.0 if self.gliding else 0.0) - self.glide, -dt * 1.5, dt * 1.5)
        self.advance(dt, scene, self.speed * (1 - 0.15 * self.glide))
        self.phase = (self.phase + dt * self.sp["freq"] * (1 - self.glide)) % 1.0
        amp = 6 + 4 * self.glide
        if self.sp["glide"][2] >= 1:  # bay nhấp nhô: gập cánh thì rơi, vỗ thì vọt lên
            self.y0 += (14 * self.glide - 9 * (1 - self.glide)) * dt
            self.y0 = clamp(self.y0, 12, 70)
        vy = amp * 0.4 * math.cos(self.t * 0.4 + self.seed)
        self.y = self.y0 + amp * math.sin(self.t * 0.4 + self.seed)
        self.angle = pitch(vy, self.speed, self.face, 12)

    def draw(self, c):
        q, g = quant(self.phase, 16, 1.0), round(self.glide * 4) / 4
        if g == 1:
            q = 0  # Khi lượn hoàn toàn, hình không còn phụ thuộc pha vỗ cánh.
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        c.sprite(self.look, (q, g, turn), lambda k: draw_turning_bird(k, self.sp, q / 16, g, self.view, turn * math.pi / 12),
                 turning_bird_bounds(self.sp, turn), self.x, self.y, self.size, 1.0, self.angle)


class Flock(Mover):
    """Đàn chim bay hình chữ V, vỗ cánh lệch nhịp."""

    def __init__(self, scene: Scene, kind: str, z: float, count: int, size: float, y: float, speed: float):
        super().__init__(scene, z, size, speed, y, turn=0.0)
        self.sp, self.view = BIRDS[kind], scene.view
        self.members = [(-abs(i) * 18, i * 7, self.rng.uniform(0, 0.4)) for i in range(-(count // 2), count - count // 2)]
        self.margin, self.phase = 160 + self.size, 0.0

    def update(self, dt, scene):
        self.advance(dt, scene)
        self.phase = (self.phase + dt * self.sp["freq"]) % 1.0
        self.y = self.y0 + 3 * math.sin(self.t * 0.3 + self.seed)

    def draw(self, c):
        for ox, oy, lag in self.members:
            q = quant(self.phase - lag, 16, 1.0)
            turn = round((1 - clamp(self.face, -1, 1)) * 6)
            yaw = turn * math.pi / 12
            formation_x = ox * math.cos(yaw) - 2 * oy * math.sin(yaw)
            c.sprite(self, (q, turn), lambda k, q=q: draw_turning_bird(k, self.sp, q / 16, 0.0, self.view, yaw),
                     turning_bird_bounds(self.sp, turn), self.x + formation_x,
                     self.y + oy + math.sin(self.t + lag * 10), self.size)


def butterfly_wing(points: tuple, angle: float, side: int) -> tuple:
    """Xoay mặt cánh trong không gian quanh thân rồi chiếu phối cảnh."""
    projected = []
    for x, y in points:
        z = -y * math.sin(angle) * side
        vertical = y * math.cos(angle) + z * 0.18
        perspective = 180 / (180 - z)
        projected.append((x * perspective, vertical * perspective))
    return blob(projected)


def kelp_leaf_faces(reach: float, angle: float, side: int) -> tuple:
    """Hai nửa lá cong cùng sống nổi, quay theo dòng nước."""
    def project(x, y, ridge=0):
        z = -y * math.sin(angle) * side + ridge
        factor = 180 / (180 - z)
        return x * factor, (y * math.cos(angle) + z * 0.18) * factor

    root = project(0, 0)
    tip = project(side * reach, -12)
    upper = project(side * reach * 0.72, -6)
    lower = project(side, -4)
    ridge = project(side * reach * 0.53, -6.5, 1.4)
    return (blob((root, upper, tip, ridge)), blob((root, ridge, tip, lower)))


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
        self.face = 1.0 if self.vx >= 0 else -1.0
        self.color, self.edge = rng.choice(self.KINDS)

    def update(self, dt, scene):
        self.t += dt
        self.phase += dt * 28
        self.vx = clamp(self.vx + self.rng.uniform(-30, 30) * dt, -18, 18)
        self.face += clamp((1.0 if self.vx >= 0 else -1.0) - self.face, -dt * 3, dt * 3)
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
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        c.sprite(self, (q, turn), lambda k: self.paint(k, q * TAU / 10, turn * math.pi / 12),
                 (-90, -90, 90, 35), self.x, self.y, self.size)

    def paint(self, c, phase, yaw=0.0):
        def project(x, y, z=0):
            return bird_camera(x, -y, z, yaw, 10)[:2]

        def wing(points, angle, side, closed=True):
            return blob([project(x, y * math.cos(angle), -y * math.sin(angle) * side) for x, y in points], closed=closed)

        def draw_wing(side, far):
            angle = 0.72 + 0.68 * math.cos(phase)
            color = shade(self.color, -0.3) if far else self.color
            fore = wing(((0, 0), (10, -26), (34, -46), (18, -54), (-6, -36), (-4, -8)), angle, side)
            hind = wing(((-2, 0), (-12, -18), (-30, -30), (-26, -14), (-12, -2)), angle, side)
            for shape in (hind, fore):
                c.fill(shape, Linear(0, 0, 0, -50, ((0, shade(color, -0.2)), (0.6, color), (1, self.edge))))
                c.stroke(shape, self.edge, 3.0)
            # Gân và đốm nằm trong mặt cánh, cùng gập và quay với phần cánh bên dưới.
            for tip in ((8, -34), (19, -39), (-18, -19)):
                c.stroke(wing(((0, -2), (tip[0] * 0.5, tip[1] * 0.55), tip), angle, side, closed=False),
                         fade(self.edge, 150 if far else 190), 0.8)
            for x, y, radius in ((14, -36, 2.3), (20, -40, 1.8), (-18, -19, 1.7)):
                spot = tuple((x + radius * math.cos(TAU * i / 8), y + radius * math.sin(TAU * i / 8))
                             for i in range(8))
                c.fill(wing(spot, angle, side), fade(shade(color, 0.75), 180 if far else 230))

        antennae = [((25, -3, side * 2), (30, -9, side * 5), (34, -10, side * 8)) for side in (-1, 1)]
        head_depth = bird_camera(28, 2, 0, yaw, 10)[2]

        def antenna_depth(points):
            return sum(bird_camera(x, -y, z, yaw, 10)[2] for x, y, z in points) / len(points)

        def draw_antenna(antenna):
            c.stroke(blob([project(*p) for p in antenna], closed=False), (40, 30, 20), 0.9)
            for face, light in turning_trunk_mesh(antenna, (1.8, 1.2, 0.7), yaw, 10):
                c.fill(face, shade((40, 30, 20), light - 0.35))

        for antenna in antennae:
            if antenna_depth(antenna) < head_depth:
                draw_antenna(antenna)
        far = -1 if math.cos(yaw) >= 0 else 1
        draw_wing(far, True)
        body = ((-24, 2, 0), (10, 0, 0), (28, -2, 0))
        mesh = turning_trunk_mesh(body, (5, 10, 9), yaw)
        c.fill(tuple(cmd for shape, _ in mesh for cmd in shape), (40, 30, 20))
        for shape, light in mesh:
            c.fill(shape, shade((40, 30, 20), light - 0.25))
        draw_wing(-far, False)
        for antenna in antennae:
            if antenna_depth(antenna) >= head_depth:
                draw_antenna(antenna)


# ---------------------------------------------------------------- thú bốn chân: khung xương và dáng đi

def rot(v, degrees: float) -> tuple[float, float]:
    """Xoay vectơ theo chiều kim đồng hồ trên màn hình (trục y hướng xuống)."""
    a = math.radians(degrees)
    ca, sa = math.cos(a), math.sin(a)
    return (v[0] * ca - v[1] * sa, v[0] * sa + v[1] * ca)


def along(p, q, k: float) -> tuple[float, float]:
    return (lerp(p[0], q[0], k), lerp(p[1], q[1], k))


def spline(keys, s: float) -> tuple:
    """Nội suy Catmull-Rom qua các mốc ((s, (giá trị, ...)), ...) với s tăng dần; ngoài khoảng giữ mốc biên."""
    if s <= keys[0][0]:
        return keys[0][1]
    for i in range(len(keys) - 1):
        (s1, v1), (s2, v2) = keys[i], keys[i + 1]
        if s <= s2:
            v0 = keys[i - 1][1] if i else v1
            v3 = keys[i + 2][1] if i + 2 < len(keys) else v2
            t = (s - s1) / (s2 - s1)
            return tuple(b + 0.5 * t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))
                         for a, b, c, d in zip(v0, v1, v2, v3))
    return keys[-1][1]


def chain(root, angles, lengths) -> list[tuple[float, float]]:
    """Các điểm của một chuỗi đốt (đuôi, vòi): góc 0 = chĩa thẳng ra sau, 90 = thõng xuống."""
    pts = [root]
    for angle, length in zip(angles, lengths):
        a = math.radians(angle)
        x, y = pts[-1]
        pts.append((x - math.cos(a) * length, y + math.sin(a) * length))
    return pts


# Dáng đi theo chuỗi ảnh chụp liên tiếp (Muybridge) và số đo sinh cơ học: `duty` = phần chu kỳ mỗi chân chạm
# đất; `feet` = lúc đặt chân (sau-xa, sau-gần, trước-xa, trước-gần); `reach` = quãng bàn chân lùi khi chạm đất
# (theo chiều cao chân); `rise` = (biên độ nhấp nhô, số lần mỗi bước, lúc thấp nhất); `pitch` = (độ chúi, lúc
# ngóc đầu cao nhất); `nod` = (độ gật cổ, số lần, lúc cao nhất); `flex` = (độ cong lưng, lúc gập nhất);
# `head` = đầu vươn ra trước khi chạy nhanh; `speed` 0..1 cho bờm, đuôi bay; `steps` = số tư thế lưu đệm.
GAITS = {
    "stand": dict(duty=1.0, feet=(0, 0, 0, 0), reach=0.0, swing="walk", rise=(0, 1, 0), pitch=(0, 0),
                  nod=(0, 1, 0), neck=0, head=0, speed=0.0, steps=1),
    "walk": dict(duty=0.62, feet=(0.5, 0.0, 0.75, 0.25), reach=0.8, swing="walk", rise=(0.8, 2, 0.1),
                 pitch=(0.8, 0.0), nod=(4, 2, 0.12), neck=0, head=0, speed=0.2, steps=24),
    "pace": dict(duty=0.64, feet=(0.5, 0.0, 0.62, 0.12), reach=0.75, swing="walk", rise=(0.8, 2, 0.1),
                 pitch=(0.6, 0.0), nod=(6, 2, 0.2), neck=0, head=0, speed=0.2, steps=24),
    "trot": dict(duty=0.42, feet=(0.5, 0.0, 0.0, 0.5), reach=0.85, swing="trot", rise=(2.0, 2, 0.21),
                 pitch=(0.6, 0.25), nod=(1.5, 2, 0.3), neck=-4, head=-4, speed=0.45, steps=20),
    "canter": dict(duty=0.4, feet=(0.0, 0.27, 0.3, 0.56), reach=0.95, swing="canter", rise=(2.8, 1, 0.42),
                   pitch=(4.0, 0.12), nod=(7, 1, 0.05), neck=-10, head=-8, speed=0.7, steps=20),
    "gallop": dict(duty=0.27, feet=(0.0, 0.1, 0.32, 0.42), reach=1.1, swing="gallop", rise=(3.2, 1, 0.35),
                   pitch=(5.0, 0.12), nod=(8, 1, 0.05), neck=-18, head=-14, speed=1.0, steps=20),
    "rotary": dict(duty=0.22, feet=(0.08, 0.0, 0.42, 0.5), reach=1.25, swing="gallop", rise=(3.0, 2, 0.2),
                   pitch=(3.0, 0.12), nod=(3, 2, 0.1), neck=-10, head=-6, speed=1.0, steps=20, flex=(18, 0.86)),
    "bound": dict(duty=0.24, feet=(0.0, 0.03, 0.42, 0.47), reach=1.0, swing="gallop", rise=(7, 1, 0.3),
                  pitch=(8, 0.1), nod=(6, 1, 0.0), neck=-8, head=-6, speed=0.9, steps=16, flex=(8, 0.86)),
    "pronk": dict(duty=0.3, feet=(0.0, 0.0, 0.02, 0.02), reach=0.5, swing="pronk", rise=(12, 1, 0.15),
                  pitch=(3, 0.6), nod=(4, 1, 0.6), neck=0, head=0, speed=0.6, steps=16),
}

# Quỹ đạo bàn chân lúc vung: (s, (x theo quãng bước, độ cao theo chiều cao chân, góc đoạn cuối chân)).
# Phi nước đại: chân trước gập gối sát bụng rồi duỗi vươn xa; chân sau đạp duỗi ra sau rồi thu vào dưới bụng.
SWING = {
    "walk": {"fore": ((0, (-0.5, 0, 8)), (0.18, (-0.56, 0.07, -45)), (0.5, (-0.12, 0.2, -85)),
                      (0.8, (0.42, 0.11, -5)), (1, (0.5, 0, 28))),
             "hind": ((0, (-0.5, 0, 8)), (0.25, (-0.46, 0.1, -40)), (0.55, (0.02, 0.15, -35)),
                      (0.85, (0.44, 0.05, 12)), (1, (0.5, 0, 28)))},
    "trot": {"fore": ((0, (-0.5, 0, 8)), (0.2, (-0.6, 0.16, -75)), (0.5, (-0.08, 0.36, -115)),
                      (0.78, (0.5, 0.2, -15)), (1, (0.5, 0, 28))),
             "hind": ((0, (-0.5, 0, 8)), (0.2, (-0.56, 0.14, -55)), (0.5, (0.0, 0.3, -75)),
                      (0.8, (0.48, 0.12, 5)), (1, (0.5, 0, 28)))},
    "canter": {"fore": ((0, (-0.5, 0, 8)), (0.15, (-0.62, 0.17, -75)), (0.42, (-0.25, 0.45, -125)),
                        (0.68, (0.35, 0.33, -30)), (0.86, (0.6, 0.1, 15)), (1, (0.5, 0, 28))),
               "hind": ((0, (-0.5, 0, 8)), (0.15, (-0.6, 0.14, -50)), (0.45, (-0.1, 0.34, -85)),
                        (0.72, (0.45, 0.24, -15)), (0.88, (0.6, 0.08, 15)), (1, (0.5, 0, 28)))},
    "gallop": {"fore": ((0, (-0.5, 0, 8)), (0.15, (-0.66, 0.2, -80)), (0.42, (-0.32, 0.55, -135)),
                        (0.66, (0.3, 0.42, -40)), (0.85, (0.66, 0.14, 15)), (1, (0.5, 0, 28))),
               "hind": ((0, (-0.5, 0, 8)), (0.15, (-0.66, 0.16, -50)), (0.45, (-0.15, 0.42, -95)),
                        (0.72, (0.5, 0.3, -20)), (0.88, (0.66, 0.1, 15)), (1, (0.5, 0, 28)))},
    "pronk": {"fore": ((0, (-0.5, 0, 8)), (0.3, (-0.3, 0.2, -10)), (0.5, (0, 0.26, -20)), (0.7, (0.3, 0.2, -10)),
                       (1, (0.5, 0, 28))),
              "hind": ((0, (-0.5, 0, 8)), (0.3, (-0.3, 0.2, -10)), (0.5, (0, 0.26, -20)), (0.7, (0.3, 0.2, -10)),
                       (1, (0.5, 0, 28)))},
}

# Góc đoạn cuối chân (cổ chân guốc, bàn chân) khi chạm đất: lúc đặt, giữa (chịu lực), sắp nhấc, nhấc; và độ gập
# khi vung (so với guốc). Độ: 0 = thẳng đứng, dương = mũi chân ở trước.
FEET = {"hoof": (28, 46, 30, 8, 1.0), "paw": (64, 76, 58, 18, 0.9), "sole": (82, 88, 72, 22, 0.7),
        "pad": (4, 8, 4, -6, 0.25)}


def beast_pose(sp: dict, gait: str, phase: float, graze: float = 0.0) -> dict:
    """Tư thế ở pha `phase` (0..1) của dáng đi: bàn chân so với hông, nhấp nhô, chúi người, gật cổ, cong lưng."""
    g, height = GAITS[gait], sp["height"]
    reach = g["reach"] * height * sp.get("stride", 1.0)
    feet = []
    for i, start in enumerate(g["feet"]):
        end = "fore" if i > 1 else "hind"
        land, mid, pre, lift, bend = FEET[sp[end]["foot"]]
        u = (phase - start) % 1.0
        if u < g["duty"]:
            s = u / g["duty"] if reach else 0.45
            phi = spline(((0, (land,)), (0.45, (mid,)), (0.85, (pre,)), (1, (lift,))), s)[0]
            feet.append((reach * (0.5 - s), 0.0, phi))
        else:
            s = (u - g["duty"]) / (1 - g["duty"])
            x, y, phi = spline(SWING[g["swing"]][end], s)
            feet.append((x * reach, y * height * sp.get("lift", 1.0),
                         phi * bend + lerp(lift - 8 * bend, land - 28 * bend, s)))
    rise, k, low = g["rise"]
    tilt, top = g["pitch"]
    nod, nk, up = g["nod"]
    flex, fold = g.get("flex", (0.0, 0.0))
    return dict(feet=feet, rise=rise * height / 50 * math.cos(TAU * k * (phase - low)),
                pitch=tilt * math.cos(TAU * (phase - top)), nod=nod * math.cos(TAU * nk * (phase - up)),
                flex=flex * sp.get("spine", 0.0) * math.cos(TAU * (phase - fold)), head=g["head"], neck=g["neck"],
                speed=g["speed"], phase=phase, graze=graze)


def mix_pose(a: dict, b: dict, k: float) -> dict:
    """Pha trộn hai tư thế (đổi dáng đi mượt)."""
    out = {key: lerp(a[key], b[key], k) for key in ("rise", "pitch", "nod", "flex", "head", "neck", "speed", "graze")}
    out["feet"] = [tuple(lerp(p, q, k) for p, q in zip(fa, fb)) for fa, fb in zip(a["feet"], b["feet"])]
    out["phase"] = b["phase"]
    return out


def beast_leg(sp: dict, i: int, foot: tuple, tf) -> tuple:
    """Giải xương một chân: khớp trên (khuỷu, khớp gối sau) theo thân, gối/khoeo theo IK, cổ chân, mũi chân."""
    end, far = ("fore" if i > 1 else "hind"), i % 2 == 0
    leg, (dx, dy, phi) = sp[end], foot
    jx, jy = leg["joint"]
    px, py = leg["pivot"]
    ox, oy = rot((px - jx, py - jy), -leg["rock"] * dx / sp["height"])  # xương cánh tay/đùi xoay theo bước
    pivot = tf((jx + ox, jy + oy))
    a = math.radians(phi)
    ux, uy = math.sin(a), math.cos(a)
    toe = (px + leg["foot_x"] + dx + (2.5 if end == "fore" else -2.5) * far, -dy)
    knee, fet = ik(pivot, (toe[0] - leg["p"] * ux, toe[1] - leg["p"] * uy), leg["a"], leg["b"], leg["bend"] > 0)
    return end, far, pivot, knee, fet, (fet[0] + leg["p"] * ux, fet[1] + leg["p"] * uy), phi


@lru_cache(maxsize=512)
def zebra_leg_stripes(points: tuple, widths: tuple, yaw: float) -> tuple:
    """Các vòng vằn bám ống chân, chỉ vẽ phần mặt quay về camera."""
    sides, rings = 12, []
    for i, (x, y, z) in enumerate(points):
        before, after = points[max(i - 1, 0)], points[min(i + 1, len(points) - 1)]
        dx, dy = after[0] - before[0], after[1] - before[1]
        length = math.hypot(dx, dy) or 1
        rings.append(tuple(bird_camera(x - dy / length * widths[i] * 0.5 * math.sin(TAU * j / sides),
                                       -(y + dx / length * widths[i] * 0.5 * math.sin(TAU * j / sides)),
                                       z + widths[i] * 0.5 * math.cos(TAU * j / sides), yaw, 7)
                           for j in range(sides)))
    commands = []
    for i in range(len(points) - 1):
        for stripe in range(4):
            t = (stripe + 0.5) / 4
            rows = []
            for offset in (-0.001, 0.001):
                u = t + offset
                row = []
                for a, b in zip(rings[i], rings[i + 1]):
                    da, db = 450 - a[2], 450 - b[2]
                    d = lerp(da, db, u)
                    row.append((lerp(a[0] * da, b[0] * db, u) / d, lerp(a[1] * da, b[1] * db, u) / d))
                rows.append(row)
            active = False
            for j in range(sides):
                a, b, c = rows[0][j], rows[1][j], rows[0][(j + 1) % sides]
                if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0:
                    if not active:
                        commands.append(("M", *a[:2]))
                    commands.append(("L", *c[:2]))
                    active = True
                else:
                    active = False
    return tuple(commands)


def turning_hoof_mesh(fet: tuple, toe: tuple, size: float, yaw: float) -> tuple:
    """Móng dạng nêm có bề rộng, quay và chiếu cùng bàn chân."""
    angle = math.atan2(toe[0] - fet[0], toe[1] - fet[1])
    skew = angle - math.radians(118)
    front = (toe[0] - math.sin(angle) * size, toe[1] - math.cos(angle) * size)
    heel = (toe[0] + math.sin(skew) * size * 1.05, toe[1] + math.cos(skew) * size * 1.05)
    back = (heel[0] - math.sin(angle) * size * 0.5, heel[1] - math.cos(angle) * size * 0.5)
    profile = (front, toe[:2], heel, back)
    rows = [tuple(bird_camera(x, -y, toe[2] + side * size * 0.45, yaw, 7) for x, y in profile)
            for side in (-1, 1)]
    faces = [(rows[0], -0.12), (tuple(reversed(rows[1])), 0.06)]
    for i, light in enumerate((0.12, -0.16, -0.22, -0.04)):
        j = (i + 1) % len(profile)
        faces.append(((rows[0][i], rows[0][j], rows[1][j], rows[1][i]), light))
    return tuple((poly([p[:2] for p in face]), light) for face, light in
                 sorted(faces, key=lambda item: sum(p[2] for p in item[0]) / len(item[0])))


@lru_cache(maxsize=512)
def turning_paw_mesh(toe: tuple, width: float, yaw: float) -> tuple:
    """Bàn chân có tiết diện tròn, gắn vào đầu chân và chiếu cùng camera thân."""
    rings, sides = 6, 8
    cx, cy, cz = toe[0] + width * 0.12, toe[1] - width * 0.12, toe[2]
    rows = []
    for i in range(rings + 1):
        angle = math.pi * i / rings
        x = cx - width * 0.65 * math.cos(angle)
        profile = max(0.01, math.sin(angle))
        rows.append(tuple(bird_camera(x, -(cy - width * 0.3 * profile * math.sin(TAU * j / sides)),
                                      cz + width * 0.45 * profile * math.cos(TAU * j / sides), yaw, 7)
                          for j in range(sides)))
    groups = {}
    for i in range(rings):
        for j in range(sides):
            face = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((face[1][0] - face[0][0]) * (face[3][1] - face[0][1]) -
                    (face[1][1] - face[0][1]) * (face[3][0] - face[0][0]))
            if area >= 0:
                continue
            light = round((1 - math.sin(TAU * (j + 0.5) / sides)) * 4) / 8
            groups.setdefault(light, []).extend(poly([point[:2] for point in face]))
    return tuple((tuple(shape), light) for light, shape in groups.items())


def draw_leg(c: Canvas, sp: dict, col: dict, end: str, far: bool, pivot, knee, fet, toe, phi,
             perspective: tuple = (1, 1, 1, 1), rig: tuple | None = None) -> None:
    leg = sp[end]
    p0, p1, p2, p3 = perspective
    w0, w1, w2, w3, w4 = (width * scale for width, scale in
                           zip(leg["w"], (p0, p1, (p1 + p2) / 2, p2, p3)))
    up = (pivot[0] - knee[0], pivot[1] - knee[1])
    n = math.hypot(*up) or 1.0
    top = (pivot[0] + up[0] / n * w0 * 0.6, pivot[1] + up[1] / n * w0 * 0.6)
    kind = leg["foot"]
    last = along(fet, toe, 0.5) if kind == "hoof" else fet if kind == "pad" else toe
    shape = ribbon([top, pivot, along(pivot, knee, 0.4), knee, along(knee, fet, 0.5), fet, last],
                   [w0 * 0.7, w0, lerp(w0, w1, 0.6), w1, w2, w3, w4])
    upper, lower, hoof = col["side"], col.get("legs", col["side"]), col.get("hoof", (40, 34, 30))
    if far:
        upper, lower, hoof = shade(upper, -0.3), shade(lower, -0.3), shade(hoof, -0.3)
    c.fill(shape, Linear(pivot[0], pivot[1], fet[0], fet[1], ((0, upper), (0.5, mix(upper, lower, 0.65)), (1, lower))))
    if rig is None:
        for face, light in tube_mesh((pivot, knee, fet), (w0, w1, w3)):
            c.fill(face, shade(lower, light - 1))
    else:
        points, yaw = rig
        for face, light in turning_trunk_mesh(points[:3], (leg["w"][0], leg["w"][1], leg["w"][3]), yaw):
            c.fill(face, shade(lower, (0.45 - light) * 0.3 - 0.12))
    if not far:  # mép trước bắt sáng: chân tròn trịa
        c.fill(ribbon([(x + w * 0.2, y) for (x, y), w in zip((pivot, knee, fet), (w0, w1, w3))], [w0 * 0.3, w1 * 0.3, w3 * 0.25]),
               (255, 255, 255, 34))
    if sp.get("pattern") == "zebra":
        c.save()
        c.clip(shape)
        if rig is None:
            stripes = []
            for p, q, count in ((pivot, knee, 4), (knee, fet, 4)):
                nx, ny = -(q[1] - p[1]), q[0] - p[0]
                d = math.hypot(nx, ny) or 1.0
                nx, ny = nx / d * 9 * p1, ny / d * 9 * p1
                for j in range(count):
                    m = along(p, q, (j + 0.5) / count)
                    stripes.extend(poly([(m[0] - nx, m[1] - ny + 1), (m[0] + nx, m[1] + ny - 1)], False))
            stripes = tuple(stripes)
        else:
            stripes = zebra_leg_stripes(points[:3], (leg["w"][0], leg["w"][1], leg["w"][3]), yaw)
        c.stroke(stripes, shade(lower, -0.75), 2.0 * (p0 + p1 + p2) / 3)
        c.restore()
    if kind == "hoof" and rig is not None:
        for face, light in turning_hoof_mesh(points[2], points[3], leg["hoof"], yaw):
            c.fill(face, shade(hoof, light))
    elif kind == "hoof":
        a, s = math.radians(phi), math.radians(phi - 118)
        h = leg["hoof"] * p3
        front = (toe[0] - math.sin(a) * h, toe[1] - math.cos(a) * h)
        heel = (toe[0] + math.sin(s) * h * 1.05, toe[1] + math.cos(s) * h * 1.05)
        back = (heel[0] - math.sin(a) * h * 0.5, heel[1] - math.cos(a) * h * 0.5)
        c.fill(poly([front, toe, heel, back]), Linear(front[0], front[1], toe[0], toe[1],
                                                       ((0, shade(hoof, 0.18)), (1, hoof))))
    elif kind in ("paw", "sole") and rig is not None:
        for face, light in turning_paw_mesh(points[3], leg["w"][4], yaw):
            c.fill(face, shade(lower, (0.45 - light) * 0.3))
    elif kind == "pad":
        nx, ny = -(toe[1] - fet[1]), toe[0] - fet[0]
        d = math.hypot(nx, ny) or 1.0
        nx, ny = nx / d * w4 / 2, ny / d * w4 / 2
        c.fill(poly([(fet[0] - nx, fet[1] - ny), (fet[0] + nx, fet[1] + ny), (toe[0] + nx, toe[1] + ny),
                     (toe[0] - nx, toe[1] - ny)]), lower)
        for k in (-0.28, 0.05, 0.36):
            c.oval(toe[0] + w4 * k, toe[1] - 1.4 * p3, 1.7 * p3, 1.2 * p3, shade(lower, 0.4))
    else:  # bàn chân đệm thịt: móng sẫm ở mũi
        c.oval(toe[0] + w4 * 0.15, toe[1] - w4 * 0.3, w4 * 0.3, w4 * 0.22, fade(shade(lower, -0.4), 200))


def draw_tail(c: Canvas, sp: dict, col: dict, tf, pose: dict) -> None:
    kind, root = sp["tail"], tf(sp["tail_root"])
    v, sway = pose["speed"], math.sin(TAU * pose["phase"])
    hair = col.get("mane", shade(col["back"], -0.3))
    if kind == "horse":  # đuôi ngựa: cuống ngắn rồi túm lông dài, phi nhanh thì bay ngang
        pts = chain(root, [lerp(55, 22, v)] * 2 + [lerp(84, 28 + 9 * k, v) + sway * (2 + 3 * k) for k in range(4)],
                    [5, 5, 10, 11, 11, 10])
        widths = (6, 7, 9, 10.5, 10, 8, 3.5)
        c.fill(ribbon(pts, widths), Linear(root[0], root[1], pts[-1][0], pts[-1][1],
                                                           ((0, hair), (1, shade(hair, 0.18)))))
        for face, light in tube_mesh(tuple(pts), widths):
            c.fill(face, shade(hair, light - 1))
        for off in (-1.6, 1.4):
            c.stroke(blob([(x + off * (i > 1), y) for i, (x, y) in enumerate(pts[1:])], closed=False),
                     fade(shade(hair, 0.35), 120), 0.7)
    elif kind in ("zebra", "giraffe", "elephant", "lion"):  # đuôi mảnh, chùm lông ở chót
        n, droop = {"zebra": (4, 80), "giraffe": (4, 84), "elephant": (3, 86), "lion": (6, 40)}[kind]
        if kind == "lion":  # thõng xuống rồi cong vểnh ở chót
            angles = [lerp(r, f, v) + sway * (2 + 2 * k) for k, (r, f) in enumerate(zip((35, 60, 80, 88, 70, 45),
                                                                                         (15, 20, 25, 25, 15, 0)))]
        else:
            angles = [lerp(droop, droop - 40, v) + sway * (3 + 2 * k) for k in range(n)]
        pts = chain(root, angles, [9] * n)
        widths = tuple([4.2] + [3.2 - 0.25 * k for k in range(n)])
        c.fill(ribbon(pts, widths), Linear(root[0], root[1], pts[-1][0], pts[-1][1],
                                                                         ((0, col["side"]), (1, col["back"]))))
        for face, light in tube_mesh(tuple(pts), widths):
            c.fill(face, shade(col["side"], light - 1))
        tip = pts[-1]
        tuft = chain(tip, [angles[-1] + 6, angles[-1] + 12], [5, 5])
        c.fill(ribbon(tuft, [3, 6, 2.5]), hair)
    elif kind in ("fox", "wolf", "cheetah"):  # đuôi dài: cáo, sói xù lông; báo có vòng và chót trắng
        n = 5 if kind != "cheetah" else 6
        rest = {"fox": 32, "wolf": 62, "cheetah": 58}[kind]
        run = [(20 - 8 * k) if kind == "cheetah" else (10 + 4 * k) for k in range(n)]  # báo: đuôi làm bánh lái
        angles = [lerp(rest + 7 * k, run[k], v) + sway * (2 + 2 * k) for k in range(n)]
        pts = chain(root, angles, [11 if kind != "cheetah" else 10] * n)
        widths = {"fox": [6, 12, 16, 16, 13, 6], "wolf": [6, 11, 13, 12, 9, 4], "cheetah": [5, 4.5, 4, 3.8, 3.6, 3.6, 3]}
        shape = ribbon(pts, widths[kind])
        c.fill(shape, Linear(0, root[1] - 8, 0, root[1] + 26, ((0, col["back"]), (1, col["side"]))))
        for face, light in tube_mesh(tuple(pts), tuple(widths[kind])):
            c.fill(face, shade(col["side"], light - 1))
        if kind == "cheetah":
            c.save()
            c.clip(shape)
            for k in range(3, n):
                p, q = pts[k], pts[k + 1]
                c.stroke(ellipse(*along(p, q, 0.5), 2.6, 2.6), (30, 22, 16), 1.6)
            c.restore()
        c.oval(*pts[-1], 5 if kind == "fox" else 3, 3.6 if kind == "fox" else 2.6,
               (250, 248, 240) if kind != "wolf" else (40, 36, 34))
    elif kind in ("deer", "boar", "sheep"):  # đuôi ngắn: hươu dựng cờ trắng khi chạy
        up = {"deer": (70, -30), "boar": (85, -70), "sheep": (80, 70)}[kind]
        pts = chain(root, [lerp(*up, v) + sway * 4] * 2, [5, 5] if kind != "boar" else [7, 7])
        c.fill(ribbon(pts, [5, 6, 3] if kind != "boar" else [2.6, 2, 1.6]), col["back"])
        if kind == "deer":
            c.fill(ribbon(pts, [3, 4, 1.6]), (248, 244, 236))
    else:  # gấu: đuôi cụt
        c.oval(root[0] - 2, root[1] + 2, 4, 3.4, col["back"])


def body_marks(kind: str) -> list:
    """Hoa văn bộ lông theo toạ độ thân lúc đứng yên: sọc ngựa vằn, mảng hươu cao cổ, đốm báo (cố định theo loài)."""
    rng = random.Random(kind)
    marks = []
    if kind == "zebra":
        for i in range(10):  # thân: sọc dọc hơi nghiêng, to dần xuống bụng, lượn nhẹ
            x = 40 - i * 6.6 + rng.uniform(-0.8, 0.8)
            w = rng.uniform(2.6, 3.6)
            marks.append(([(x + 4, -98), (x + 2.2, -84), (x - 0.5, -70), (x - 1.5, -58), (x + 0.5, -46)],
                          [w * 0.5, w * 0.8, w, w * 0.9, w * 0.4]))
        for r in range(12, 50, 6):  # mông: sọc cong quanh khớp gối sau
            marks.append(([(-28 + r * math.cos(math.radians(a)), -48 + r * math.sin(math.radians(a)))
                           for a in (-95, -130, -160, -188)], [2.0, 3.0, 3.0, 1.8]))
    elif kind == "giraffe":
        for gx in range(-52, 50, 11):
            for gy in range(-124, -66, 10):
                cx, cy = gx + rng.uniform(-2, 2) + (gy // 10 % 2) * 5, gy + rng.uniform(-2, 2)
                r = rng.uniform(3.6, 4.6)
                marks.append([(cx + r * math.cos(a) * rng.uniform(0.8, 1.15), cy + r * math.sin(a) * rng.uniform(0.8, 1.1))
                              for a in [k * TAU / 6 + 0.3 for k in range(6)]])
    elif kind == "cheetah":
        marks = [(rng.uniform(-50, 46), rng.uniform(-62, -32), rng.uniform(1.1, 1.7)) for _ in range(90)]
    return marks


MARKS: dict[str, list] = {}


def paint_coat(c: Canvas, sp: dict, col: dict, tf, top: float, bottom: float) -> None:
    """Trong vùng thân (đã cắt): khối cơ bắt sáng, hoa văn, tối dần xuống bụng."""
    # Vân lông ngắn, gộp vào một nét để vẫn giữ chi phí tạo sprite thấp.
    if sp.get("pattern") != "wool":
        strands = ()
        for row in range(4):
            y = lerp(top, bottom, (row + 0.5) / 4)
            for x in range(-36, 37, 9):
                strands += poly([(x + row * 2, y), (x + row * 2 + 3, y + 0.7)], False)
        c.stroke(strands, fade(shade(col["side"], -0.45), 55), 0.45)
    for x, y, rx, ry in sp.get("muscles", ()):
        px, py = tf((x, y))
        c.oval(px, py, rx, ry, Radial(px, py - ry * 0.3, rx, ry, ((0, (255, 255, 255, 44)), (1, (255, 255, 255, 0)))))
    pattern = sp.get("pattern")
    dark = col.get("marks", (24, 20, 18))
    if pattern in ("zebra", "giraffe", "cheetah"):
        marks = MARKS.setdefault(sp["kind"], body_marks(pattern))
        if pattern == "zebra":
            for pts, widths in marks:
                c.fill(ribbon([tf(p) for p in pts], widths), dark)
        elif pattern == "giraffe":
            c.fill(sum((blob([tf(p) for p in pts]) for pts in marks), ()), dark)
        else:
            c.fill(ellipses([(*tf((x, y)), r, r * 0.85) for x, y, r in marks]), dark)
    elif pattern == "rump":  # hươu: mảng mông sáng
        x, y = tf(sp["tail_root"])
        c.oval(x + 3, y + 8, 7, 11, fade(col.get("rump", (240, 230, 210)), 230))
    elif pattern == "band":  # linh dương: sọc sẫm dọc sườn
        c.fill(ribbon([tf(p) for p in ((34, -42), (0, -40), (-34, -43))], [3.4, 4.2, 3.4]), dark)
    elif pattern == "saddle":  # sói: lưng sẫm
        x, y = tf((-4, -56))
        c.oval(x, y, 34, 9, Radial(x, y, 34, 9, ((0, fade(dark, 150)), (1, fade(dark, 0)))))
    elif pattern == "pinto":
        light = col.get("patch", (246, 244, 240))
        c.fill(blob([tf(p) for p in ((-6, -94), (14, -80), (8, -58), (-18, -52), (-30, -70), (-22, -90))]), light)
        c.fill(blob([tf(p) for p in ((30, -64), (40, -56), (32, -48), (22, -52))]), light)
    elif pattern == "wool":
        for i in range(36):
            x, y = tf((-48 + (i * 37) % 92, -66 + (i * 13) % 34))
            c.stroke(blob([(x - 2.4, y + 0.6), (x, y - 1.6), (x + 2.4, y + 0.6)], closed=False),
                     fade(shade(col["side"], -0.25 if i % 2 else 0.4), 150), 1.0)
    elif pattern == "wrinkles":
        for i in range(10):
            x, y = tf((-40 + i * 9, -48 + (i % 3) * 3))
            c.stroke(blob([(x - 3, y), (x, y - 2), (x + 3, y)], closed=False), fade(shade(col["side"], -0.4), 90), 0.8)
    c.fill(rect(-160, top - 2, 320, bottom - top + 4),
           Linear(0, top, 0, bottom, ((0, (255, 255, 255, 34)), (0.22, (255, 255, 255, 0)), (0.7, (0, 0, 0, 0)),
                                      (1, (0, 0, 0, 66)))))


def draw_mane(c: Canvas, sp: dict, col: dict, at, crest, pose: dict) -> None:
    kind = sp.get("mane")
    hair = col.get("mane", shade(col["back"], -0.4))
    v = pose["speed"]
    if kind == "horse":  # bờm rủ một bên cổ, mép dưới lượn sóng; phi nhanh thì bay lên
        ts = (1.0, 0.86, 0.72, 0.58, 0.44, 0.3, 0.16, 0.02)
        wave = TAU * pose["phase"]
        outer = [at(t, crest(t) - 1.0 - 2.6 * v) for t in ts]
        inner = [at(t - 0.03 * v, crest(t) + 5.5 - 2.5 * v + 1.4 * math.sin(t * 21 + wave)) for t in reversed(ts)]
        c.fill(blob(outer + inner), Linear(*outer[3], *inner[4], ((0, shade(hair, 0.12)), (1, hair))))
        for k in (1.2, 3.2):
            c.stroke(blob([at(t, crest(t) + k - 2 * v) for t in ts[1:-1]], closed=False), fade(shade(hair, 0.35), 90), 0.6)
    elif kind == "zebra":  # bờm dựng như bàn chải, sọc đen trắng
        up = [at(t, crest(t) - 2.4) for t in (1.0, 0.8, 0.6, 0.4, 0.2, 0.02)]
        c.fill(ribbon(up, [4.5, 5.5, 5.5, 5.5, 5, 4]), col["side"])
        for t in (0.95, 0.82, 0.69, 0.56, 0.43, 0.3, 0.17, 0.05):
            c.stroke(poly([at(t, crest(t) + 1), at(t, crest(t) - 5)], False), hair, 1.8)
    elif kind == "brush":  # hươu cao cổ, lợn rừng: bờm ngắn
        c.fill(ribbon([at(t, crest(t) - 1) for t in (1.0, 0.7, 0.4, 0.1)], [2.4, 3, 3, 2.4]), hair)


def neck_and_head(c: Canvas, sp: dict, col: dict, tf, pose: dict) -> None:
    nk, hd = sp["neck"], sp["head"]
    top, bot = tf(nk["top"]), tf(nk["bot"])
    root = along(top, bot, nk.get("mid", 0.45))
    graze = smooth(pose["graze"])
    angle = lerp(nk["angle"] + pose["nod"] + pose["neck"], nk["graze"], graze) + pose["pitch"]
    a = math.radians(angle)
    ex, ey = math.cos(a), -math.sin(a)
    nx, ny = -ey, ex
    length, (wm, wp), arch = nk["length"], nk["w"], nk.get("arch", 0.0)
    base = math.dist(top, bot)

    def at(t, off):
        return (root[0] + ex * length * t + nx * off, root[1] + ey * length * t + ny * off)

    def crest(t):
        width = lerp(base, wm, t / 0.5) if t < 0.5 else lerp(wm, wp, (t - 0.5) / 0.5)
        return -width / 2 - arch * math.sin(math.pi * min(t, 1.0))

    shape = blob([bot, at(0.5, wm / 2 + nk.get("sag", 0.0)), at(0.94, wp / 2), at(1.04, 0), at(0.94, -wp / 2),
                  at(0.5, -wm / 2 - arch), top, at(-0.2, 0)])
    hi, lo = at(0.5, -wm / 2 - arch), at(0.5, wm / 2)
    c.fill(shape, Linear(hi[0], hi[1], lo[0], lo[1], ((0, col["back"]), (0.5, col["side"]),
                                                      (1, mix(col["side"], col["belly"], 0.55)))))
    pattern = sp.get("pattern")
    if pattern in ("zebra", "giraffe", "cheetah"):
        c.save()
        c.clip(shape)
        dark = col.get("marks", (24, 20, 18))
        if pattern == "zebra":
            for k in range(7):
                t = 0.08 + k * 0.14
                c.fill(ribbon([at(t + 0.04, crest(t) - 2), at(t, 0), at(t - 0.03, -crest(t) + 2)], [2.6, 3.2, 2.2]), dark)
        elif pattern == "giraffe":
            c.fill(sum((blob([at(t + dt, off + do) for dt, do in ((0, -3.2), (0.05, -1), (0.04, 2.6), (-0.01, 3.2),
                                                                  (-0.05, 1), (-0.04, -2.4))])
                        for t in (0.08, 0.2, 0.32, 0.44, 0.56, 0.68, 0.8) for off in (-3.6, 3.6)), ()), dark)
        else:
            c.fill(ellipses([(*at(0.1 + 0.11 * k, (k % 3 - 1) * 4.5), 1.3, 1.1) for k in range(8)]), dark)
        c.restore()
    draw_mane(c, sp, col, at, crest, pose)
    poll = at(1.0, -wp * 0.12)
    tilt = hd["rest"] + pose["head"] + pose["nod"] * 0.3 - pose["pitch"]
    c.save()
    c.translate(*poll)
    c.rotate(lerp(tilt, hd.get("graze", 95), graze))
    c.scale(hd["scale"], hd["scale"])
    HEADS[hd["kind"]](c, col, pose)
    c.restore()


def draw_beast(c: Canvas, sp: dict, pose: dict, coat: dict | None = None) -> None:
    """Thú bốn chân nhìn ngang, đầu bên phải, mặt đất ở y = 0; xương chân giải theo dáng đi của `pose`."""
    col = dict(sp["colors"], **(coat or {}))
    cx, cy = sp["center"]
    rise, tilt, flex, half = pose["rise"], pose["pitch"], pose["flex"], sp["half"]

    def tf(p):
        dx, dy = p[0] - cx, p[1] - cy
        x, y = rot((dx, dy), -tilt + flex * clamp(dx / half, -1, 1) * 0.5)
        return (cx + x, cy + y + rise)

    legs = [beast_leg(sp, i, foot, tf) for i, foot in enumerate(pose["feet"])]
    draw_tail(c, sp, col, tf, pose)
    for leg in (legs[0], legs[2], legs[1], legs[3]):  # chân xa sẫm hơn; đầu chân khuất sau thân
        draw_leg(c, sp, col, *leg)
    body = [tf(p) for p in sp["body"]]
    outline = blob(body)
    if sp.get("pattern") == "wool":  # lông cừu: viền gợn từng búi
        outline += ellipses([(*along(p, q, 0.5), 5.5, 4.8) for p, q in zip(body, body[1:] + body[:1])][:11])
    top, bottom = min(p[1] for p in body), max(p[1] for p in body)
    c.fill(outline, Linear(0, top, 0, bottom, ((0, col["back"]), (0.45, col["side"]), (1, col["belly"]))))
    left, right = min(p[0] for p in body), max(p[0] for p in body)
    width = (right - left) / 84
    paint_volume(c, outline, col["side"], (bottom - top) / 2, math.radians(tilt),
                 x=(left + right) / 2 - width * 3, y=(top + bottom) / 2, width=width)
    c.save()
    c.clip(outline)
    paint_coat(c, sp, col, tf, top, bottom)
    c.restore()
    neck_and_head(c, sp, col, tf, pose)


@lru_cache(maxsize=256)
def beast_sections(body: tuple, count: int = 20) -> tuple:
    """Lấy lát đứng của biên dạng thân, dùng làm tiết diện cho lưới 3D."""
    left, right = min(p[0] for p in body), max(p[0] for p in body)
    sections = []
    for i in range(count + 1):
        x = lerp(left + 0.01, right - 0.01, i / count)
        hits = []
        for a, b in zip(body, body[1:] + body[:1]):
            if min(a[0], b[0]) <= x < max(a[0], b[0]):
                hits.append(lerp(a[1], b[1], (x - a[0]) / (b[0] - a[0])))
        if hits:
            sections.append((x, min(hits), max(hits)))
    return tuple(sections)


def merge_quad_strips(shape: tuple) -> tuple:
    """Gộp các mặt tứ giác liên tiếp chung cạnh trong một nhóm vật liệu."""
    commands, top, bottom = [], [], []

    def flush():
        if top:
            commands.extend(poly(top[:1] + bottom + top[:0:-1]))

    for i in range(0, len(shape), 5):
        p0, p1, p2, p3 = (cmd[1:] for cmd in shape[i:i + 4])
        if top and top[-1] == p0 and bottom[-1] == p1:
            top.append(p3)
            bottom.append(p2)
        else:
            flush()
            top, bottom = [p0, p3], [p1, p2]
    flush()
    return tuple(commands)


@lru_cache(maxsize=16)
def giraffe_spots(rings: int, sides: int, columns: int, rows: int) -> tuple:
    """Các mảng lông liên tục trên mặt trụ, lặp kín quanh chu vi."""
    result = []
    for i in range(rings):
        line = []
        u = (i + 0.5) * columns / rings
        for j in range(sides):
            v = (j + 0.5) * rows / sides
            distances = []
            for x in range(math.floor(u) - 1, math.floor(u) + 2):
                for y in range(math.floor(v) - 1, math.floor(v) + 2):
                    seed = ((x * 73856093) ^ ((y % rows) * 19349663)) & 0xFFFFFFFF
                    dx = u - x - 0.5 - (((seed >> 3) & 255) / 255 - 0.5) * 0.7
                    dy = v - y - 0.5 - (((seed >> 11) & 255) / 255 - 0.5) * 0.7
                    distances.append(dx * dx + dy * dy)
            closest = sorted(distances)
            line.append(closest[1] - closest[0] > 0.22)
        result.append(tuple(line))
    return tuple(result)


@lru_cache(maxsize=256)
def turning_beast_mesh(body: tuple, yaw: float, pattern: str, count: int = 20, sides: int = 16,
                       sway_depth: float = 0.0) -> tuple:
    """Lưới thân theo dáng riêng của loài, hoa văn gắn theo toạ độ mặt thân."""
    sections, view = beast_sections(body, count), 7.0
    cy, sy = math.cos(yaw), math.sin(yaw)
    ce, se = math.cos(math.radians(view)), math.sin(math.radians(view))
    angles = tuple((math.sin(TAU * j / sides), math.cos(TAU * j / sides)) for j in range(sides))

    def camera(x, height, z):
        screen_x = x * cy - z * sy
        depth = x * sy + z * cy
        vertical = -height * ce + depth * se
        distance = depth * ce + height * se
        factor = 450 / (450 - distance)
        return screen_x * factor, vertical * factor, distance

    rows = []
    left, right = min(p[0] for p in body), max(p[0] for p in body)
    for x, top, bottom in sections:
        mid, radius = (top + bottom) / 2, max(0.1, (bottom - top) / 2)
        depth = sway_depth * (right - x) / (right - left or 1)
        rows.append([camera(x, -(mid - radius * sine), depth + radius * 0.65 * cosine) for sine, cosine in angles])
    groups = {}
    spots = giraffe_spots(count, sides, 6, 6) if pattern == "giraffe" else ()
    latitudes = tuple(math.sin(TAU * (j + 0.5) / sides) for j in range(sides))
    bands = tuple(round((1 - latitude) * 8) / 16 for latitude in latitudes)
    for i in range(len(rows) - 1):
        x = (sections[i][0] + sections[i + 1][0]) / 2
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            latitude, band = latitudes[j], bands[j]
            if pattern == "zebra":
                mark = int((x + 80 + 4 * latitude) / 5) % 2 == 0
            elif pattern == "giraffe":
                mark = spots[i][j]
            elif pattern == "cheetah":
                mark = (i * 37 + j * 101 + i * j * 13) % 11 < 3
                if mark:
                    projected = [(p[0], p[1]) for p in points]
                    # Điểm bầu dục nằm trong mặt lưới và có kích cỡ, vị trí biến thiên ổn định.
                    seed = (i * 73 + j * 131 + i * j * 17) % 97
                    cu = 0.5 + ((seed % 5) - 2) * 0.035
                    cv = 0.5 + ((seed // 5 % 5) - 2) * 0.035
                    ru, rv = 0.22 + (seed % 3) * 0.035, 0.22 + (seed // 3 % 3) * 0.035
                    dot = []
                    for k in range(8):
                        angle = TAU * k / 8
                        u, v = cu + ru * math.cos(angle), cv + rv * math.sin(angle)
                        a = tuple(lerp(projected[0][axis], projected[1][axis], u) for axis in range(2))
                        b = tuple(lerp(projected[3][axis], projected[2][axis], u) for axis in range(2))
                        dot.append(tuple(lerp(a[axis], b[axis], v) for axis in range(2)))
                    groups.setdefault((band, False), []).extend(poly(projected))
                    groups.setdefault((band, True), []).extend(blob(dot))
                    continue
            elif pattern == "band":
                mark = -35 < x < 35 and abs(latitude) < 0.22
            elif pattern == "rump":
                mark = x < -30 and abs(latitude) < 0.5
            elif pattern == "saddle":
                mark = latitude > 0.55 and -38 < x < 30
            elif pattern == "tail_tip":
                mark = x < lerp(sections[0][0], sections[-1][0], 0.23)
            else:
                mark = False
            groups.setdefault((band, mark), []).extend(poly([(p[0], p[1]) for p in points]))
    return tuple((merge_quad_strips(tuple(shape)) if pattern == "giraffe" else tuple(shape), band, mark)
                 for (band, mark), shape in groups.items())


def beast_coat_color(col: dict, band: float) -> tuple:
    """Chuyển mượt từ lưng tối qua màu sườn tới bụng sáng."""
    if band <= 0.5:
        return mix(col["back"], col["side"], band * 2)
    return mix(col["side"], col["belly"], (band - 0.5) * 2)


def turning_beast_neck(top: tuple, bottom: tuple, nk: dict, pose: dict) -> tuple:
    """Giữ đường cổ cong của tư thế nhìn ngang để tránh nhảy hình lúc bắt đầu quay."""
    root = along(top, bottom, nk.get("mid", 0.45))
    graze = smooth(pose["graze"])
    angle = math.radians(lerp(nk["angle"] + pose["nod"] + pose["neck"], nk["graze"], graze) + pose["pitch"])
    ex, ey = math.cos(angle), -math.sin(angle)
    nx, ny = -ey, ex
    wm, wp = nk["w"]
    arch = nk.get("arch", 0.0)

    def at(t, off):
        return (root[0] + ex * nk["length"] * t + nx * off,
                root[1] + ey * nk["length"] * t + ny * off)

    neck = (bottom, at(0.5, wm / 2 + nk.get("sag", 0.0)), at(0.94, wp / 2), at(1.04, 0),
            at(0.94, -wp / 2), at(0.5, -wm / 2 - arch), top, at(-0.2, 0))
    return neck, at(1.0, -wp * 0.12), graze


def turning_beast_bounds(sp: dict, turn: int | None = None) -> tuple:
    """Giới hạn ảnh quay đủ chỗ phối cảnh và bóng, tránh cấp vùng đệm dưới mặt đất quá lớn."""
    left, top, right, bottom = sp["bounds"]
    reach = max(abs(left), abs(right)) * 1.4 + 20
    if turn in (0, 12) and sp["kind"] in ("horse", "zebra", "deer", "gazelle"):
        reach = max(abs(left), abs(right)) * 1.25 + 10
        return (-reach, top * 1.05 - 10, reach, max(20, bottom + 10))
    if turn in (0, 12) and sp["kind"] in ("elephant", "giraffe", "sheep"):
        # Hươu cao cổ có cổ và đuôi vươn xa hơn khi cúi; giữ chiều ngang dự phòng như góc quay.
        if sp["kind"] != "giraffe":
            reach = max(abs(left), abs(right)) * 1.05 + 5
        return (-reach, top - 10, reach, max(20, bottom + 10))
    if turn in (0, 12) and sp["kind"] in ("fox", "wolf", "bear", "boar", "lion", "cheetah"):
        reach = max(abs(left), abs(right)) * 1.15 + 10
        return (-reach, top - 10, reach, max(20, bottom + 10))
    return (-reach, top * 1.3 - 20, reach, max(30, bottom + 20))


@lru_cache(maxsize=256)
def turning_giraffe_neck(root: tuple, poll: tuple, yaw: float) -> tuple:
    """Ống cổ thon theo trục cổ, tránh phình ngang khi nhìn chính diện."""
    dx, dy = poll[0] - root[0], poll[1] - root[1]
    length = math.hypot(dx, dy) or 1
    nx, ny = -dy / length, dx / length
    rings, sides = 24, 20
    rows = []
    for i in range(rings + 1):
        t = i / rings
        width = lerp(16, 9.5, t)
        x, y = lerp(root[0], poll[0], t), lerp(root[1], poll[1], t)
        rows.append([bird_camera(x + nx * width * 0.5 * math.sin(TAU * j / sides),
                                 -(y + ny * width * 0.5 * math.sin(TAU * j / sides)),
                                 width * 0.42 * math.cos(TAU * j / sides), yaw, 7)
                     for j in range(sides)])
    groups = {}
    spots = giraffe_spots(rings, sides, 7, 6)
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            band = round((1 - math.sin(TAU * (j + 0.5) / sides)) * 4) / 8
            mark = spots[i][j]
            groups.setdefault((band, mark), []).extend(poly([(p[0], p[1]) for p in points]))
    return tuple((merge_quad_strips(tuple(shape)), band, mark) for (band, mark), shape in groups.items())


@lru_cache(maxsize=256)
def turning_equine_mane(spine: tuple, yaw: float, phase: float, speed: float, zebra: bool) -> tuple:
    """Hai mặt bờm bám sống cổ, có độ dày và vạch theo từng đoạn."""
    points = []
    for i in range(len(spine) - 1):
        p0, p1 = spine[max(0, i - 1)], spine[i]
        p2, p3 = spine[i + 1], spine[min(len(spine) - 1, i + 2)]
        for step in range(4):
            t = step / 4
            points.append(tuple(0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t +
                                       (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t +
                                       (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t * t * t)
                                for k in range(2)))
    points.append(spine[-1])
    rows = []
    for i, (x, y) in enumerate(points):
        a, b = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1
        width = (4.5 if zebra else 5.5) * (0.6 + 0.4 * math.sin(math.pi * i / (len(points) - 1)))
        if not zebra:
            width += speed * (1.2 + 0.6 * math.sin(TAU * phase + i * 0.8))
        rows.append(((x, y), (x + dy / length * width, y - dx / length * width)))
    faces = []
    for side in (-1, 1):
        for i, (a, b) in enumerate(zip(rows, rows[1:])):
            vertices = [bird_camera(x, -y, z, yaw, 7) for x, y, z in
                        ((a[0][0], a[0][1], side * 1.5), (b[0][0], b[0][1], side * 1.5),
                         (b[1][0], b[1][1], side * 0.35), (a[1][0], a[1][1], side * 0.35))]
            depth = sum(p[2] for p in vertices) / 4
            faces.append((depth, poly([p[:2] for p in vertices]), side, zebra and (i // 2) % 2 == 0))
    return tuple(sorted(faces, key=lambda face: face[0]))


def draw_turning_ungulate(c: Canvas, sp: dict, pose: dict, coat: dict | None, yaw: float) -> None:
    """Ngựa, ngựa vằn, hươu và linh dương: thân, cổ, đầu và bốn chân cùng camera."""
    col = dict(sp["colors"], **(coat or {}))
    cx, cy = sp["center"]
    rise, tilt, flex, half = pose["rise"], pose["pitch"], pose["flex"], sp["half"]

    def tf(p):
        dx, dy = p[0] - cx, p[1] - cy
        x, y = rot((dx, dy), -tilt + flex * clamp(dx / half, -1, 1) * 0.5)
        return cx + x, cy + y + rise

    def project(point, z=0):
        return bird_camera(point[0], -point[1], z, yaw, 7)

    body = tuple(tf(p) for p in sp["body"])
    radius = (max(p[1] for p in body) - min(p[1] for p in body)) * 0.25
    legs = []
    for i, foot in enumerate(pose["feet"]):
        end, far, pivot, knee, fet, toe, _ = beast_leg(sp, i, foot, tf)
        z = -radius if far else radius
        pp, pk, pf, pt = (project(p, z) for p in (pivot, knee, fet, toe))
        phi = math.degrees(math.atan2(pt[0] - pf[0], pt[1] - pf[1]))
        perspective = tuple(450 / (450 - p[2]) for p in (pp, pk, pf, pt))
        rig = (tuple((p[0], p[1], z) for p in (pivot, knee, fet, toe)), yaw)
        legs.append((pp[2], (end, pp[:2], pk[:2], pf[:2], pt[:2], phi, perspective, rig)))
    legs.sort(key=lambda item: item[0])
    root = tf(sp["tail_root"])
    if sp["head"]["kind"] == "sheep":
        offsets, widths, color = ((0, 0), (-6, 2)), (7, 5), col["back"]
    elif sp["head"]["kind"] == "deer":
        offsets, widths, color = ((0, 0), (-7, -3), (-12, -6)), (4, 5, 1), col.get("rump", col["back"])
    else:
        offsets, widths, color = ((0, 0), (-12, 18), (-22, 32)), (5, 8 if sp["kind"] == "horse" else 3, 3), \
            col.get("mane", col["back"])
    sway = 2.5 * math.sin(TAU * pose["phase"]) * pose["speed"]
    tail = tuple((root[0] + dx, root[1] + dy, sway * i / (len(offsets) - 1))
                 for i, (dx, dy) in enumerate(offsets))
    tail_mesh = turning_trunk_mesh(tail, widths, yaw)
    c.fill(tuple(cmd for shape, _ in tail_mesh for cmd in shape), color)
    for shape, light in tail_mesh:
        c.fill(shape, shade(color, (0.45 - light) * 0.25))
    for _, leg in legs[:2]:
        draw_leg(c, sp, col, leg[0], True, *leg[1:-1], rig=leg[-1])
    pattern = sp.get("pattern", "")
    mark_color = col.get("rump", (236, 222, 196)) if pattern == "rump" else col.get("marks", (24, 20, 18))
    compact = sp["kind"] in ("horse", "zebra", "deer", "gazelle")
    rings, sides = ((32, 16) if pattern == "zebra" else (12, 16)) if compact else (20, 16)
    if pattern == "giraffe":
        rings, sides = 32, 20
    body_mesh = turning_beast_mesh(body, yaw, pattern, rings, sides)
    c.fill(tuple(cmd for shape, _, _ in body_mesh for cmd in shape), col["side"])
    for shape, band, mark in body_mesh:
        c.fill(shape, shade(mark_color, (0.45 - band) * 0.12) if mark and pattern == "giraffe" else
               mark_color if mark else beast_coat_color(col, band))
    if pattern == "wool":
        c.save()
        c.clip(tuple(cmd for shape, _, _ in body_mesh for cmd in shape))
        for i, (x, top, bottom) in enumerate(beast_sections(body)[1:-1:2]):
            mid, r = (top + bottom) / 2, (bottom - top) / 2
            for j, latitude in enumerate((-0.65, -0.25, 0.15, 0.55)):
                y = mid + r * latitude + ((i * 7 + j * 3) % 5 - 2) * 0.55
                z = (1 if math.cos(yaw) >= 0 else -1) * r * 0.65 * math.sqrt(1 - latitude * latitude)
                px, py, _ = project((x, y), z)
                size = 3.1 + (i * 3 + j * 5) % 3 * 0.35
                color = shade(col["side"], -0.025 * ((i + 2 * j) % 3))
                c.oval(px, py, size, size * 0.82, Radial(px - 0.8, py - 1, size * 1.5, size * 1.3,
                                                          ((0, shade(color, 0.04)), (1, shade(color, -0.07)))))
        c.restore()

    nk, hd = sp["neck"], sp["head"]
    top, bottom = tf(nk["top"]), tf(nk["bot"])
    neck, poll, graze = turning_beast_neck(top, bottom, nk, pose)
    neck_mesh = turning_giraffe_neck(along(top, bottom, nk.get("mid", 0.45)), poll, yaw) if hd["kind"] == "giraffe" \
        else turning_beast_mesh(neck, yaw, "" if pattern == "band" else pattern, rings, sides)
    c.fill(tuple(cmd for shape, _, _ in neck_mesh for cmd in shape), col["side"])
    for shape, band, mark in neck_mesh:
        c.fill(shape, shade(mark_color, (0.45 - band) * 0.12) if mark and pattern == "giraffe" else
               mark_color if mark else beast_coat_color(col, band))
    if hd["kind"] == "horse":
        zebra = sp["kind"] == "zebra"
        hair = col.get("mane", col["back"])
        for _, shape, side, stripe in turning_equine_mane((neck[6], neck[5], neck[4], neck[3]), yaw,
                                                          pose["phase"], pose["speed"], zebra):
            color = col["side"] if zebra and not stripe else hair
            c.fill(shape, shade(color, 0.08 if side * math.cos(yaw) > 0 else -0.12))
    head_angle = lerp(hd["rest"] + pose["head"] + pose["nod"] * 0.3 - pose["pitch"], hd.get("graze", 95), graze)
    head_shape = []
    head_points = ((0, -2), (6, -4), (12, -3), (19, -1), (22, 1), (21, 5), (15, 7), (6, 9), (0, 8), (-2, 2)) \
        if hd["kind"] == "deer" else ((0, -3), (8, -4), (16, -3), (23, -1), (26, 2), (25, 4), (22, 5), (14, 6), (6, 7), (0, 6), (-2, 2)) \
        if hd["kind"] == "giraffe" else ((0, -3), (6, -4), (12, -3), (17, -1), (20, 1), (19, 4), (16, 6), (10, 7), (4, 7), (0, 5), (-2, 1)) \
        if hd["kind"] == "sheep" else ((0, -3), (8, -4), (18, -3), (29, 0), (35, 4), (34, 9), (26, 11), (12, 15), (0, 13), (-2, 2))
    for p in head_points:
        x, y = rot((p[0] * hd["scale"], p[1] * hd["scale"]), head_angle)
        head_shape.append((poll[0] + x, poll[1] + y))
    head_mesh = turning_beast_mesh(tuple(head_shape), yaw, "", rings, sides)
    head_outline = tuple(cmd for shape, _, _ in head_mesh for cmd in shape)
    c.fill(head_outline, col["side"] if hd["kind"] != "sheep" else col["face"])
    for shape, band, _ in head_mesh:
        c.fill(shape, shade(col["face"], (0.3 - band) * 0.2) if hd["kind"] == "sheep" else beast_coat_color(col, band * 0.65))
    ex, ey = head_points[2][0], head_points[2][1] + 2.3

    def eye_center(x, y):
        dx, dy = rot((x * hd["scale"], y * hd["scale"]), head_angle)
        return poll[0] + dx, poll[1] + dy

    if hd["kind"] == "horse" and col.get("stripes"):
        stripes = []
        for side in (-1, 1):
            for k in range(5):
                x = 6 + 4 * k
                points = tuple(eye_center(x, lerp(-1.5, 5.5, i / 8)) for i in range(9))
                stripes.extend(beast_surface_line(tuple(head_shape), points, side, yaw))
        if stripes:
            c.save()
            c.clip(head_outline)
            c.stroke(tuple(stripes), col["marks"], 1.0 * hd["scale"])
            c.restore()

    for side in (-1, 1):
        for center, radius, ink in ((eye_center(ex, ey), 1.5, (25, 18, 12)),
                                    (eye_center(ex, ey), 0.825, (5, 5, 8)),
                                    (eye_center(ex + 0.525, ey - 0.525), 0.45, (255, 255, 255, 230))):
            mark = wader_eye_mark(tuple(head_shape), center, side, yaw, radius * hd["scale"])
            if mark:
                c.fill(mark, ink)
        if side * math.cos(yaw) >= -0.15:
            if hd["kind"] == "horse":
                muzzle = project(head_shape[4], side * hd["scale"] * 2)
                c.oval(muzzle[0], muzzle[1], 3.3 * hd["scale"], 2.6 * hd["scale"], col.get("muzzle", col["back"]))
                if col.get("blaze"):
                    stripe = []
                    for x, y in ((7, -3), (15, -3), (24, -1), (31, 3)):
                        dx, dy = rot((x * hd["scale"], y * hd["scale"]), head_angle)
                        stripe.append(project((poll[0] + dx, poll[1] + dy), side * 2 * hd["scale"])[:2])
                    c.stroke(blob(stripe, closed=False), col["blaze"], 2 * hd["scale"])
        ear_points = []
        ears = (((2, 0), 0), ((-3, 2), 5), ((-7, 4), 8), ((-2, 4), 3)) if hd["kind"] == "sheep" else \
            (((-2, -2), -2), ((-2, -14), 0), ((2, -3), 2))
        for p, across in ears:
            dx, dy = rot((p[0] * hd["scale"], p[1] * hd["scale"]), head_angle)
            z = side * (3 + across) if hd["kind"] == "sheep" else side * 3 + across
            ear_points.append(project((poll[0] + dx, poll[1] + dy), z * hd["scale"])[:2])
        c.fill(blob(ear_points), col["face"] if hd["kind"] == "sheep" else col["back"])
        if hd["kind"] == "giraffe":
            horn = []
            for dx, dy in ((3, -3), (2, -11)):
                hx, hy = rot((dx * hd["scale"], dy * hd["scale"]), head_angle)
                horn.append(project((poll[0] + hx, poll[1] + hy), side * 3 * hd["scale"])[:2])
            c.stroke(poly(horn, False), col["back"], 2.5 * hd["scale"])
            c.oval(*horn[-1], 1.6 * hd["scale"], 1.5 * hd["scale"], (40, 30, 24))
        if hd["kind"] == "deer" and (col.get("antlers") or col.get("horns")):
            length = 35 if col.get("antlers") else 22
            def horn_point(dx, dy, dz):
                hx, hy = rot((dx * hd["scale"], dy * hd["scale"]), head_angle)
                return poll[0] + hx, poll[1] + hy, side * (3 + dz) * hd["scale"]

            def horn_tube(points, widths):
                color = (150, 124, 90) if col.get("antlers") else (62, 50, 40)
                mesh = turning_trunk_mesh(tuple(horn_point(*p) for p in points),
                                          tuple(width * hd["scale"] for width in widths), yaw)
                for shape, light in mesh:
                    c.fill(shape, shade(color, (0.45 - light) * 0.35))

            horn_tube(((1, -3, 0), (-2, -length * 0.5, 4), (3, -length, 8)), (2.0, 1.4, 0.25))
            if col.get("antlers"):
                for start, end, t in (((1, -3, 0), (-2, -length * 0.5, 4), 0.7),
                                      ((-2, -length * 0.5, 4), (3, -length, 8), 0.4)):
                    dx, dy, dz = (lerp(a, b, t) for a, b in zip(start, end))
                    horn_tube(((dx, dy, dz), (dx + 4, dy - 5, dz + 5)), (1.2, 0.15))
    for _, leg in legs[2:]:
        draw_leg(c, sp, col, leg[0], False, *leg[1:-1], rig=leg[-1])


@lru_cache(maxsize=256)
def turning_trunk_mesh(points: tuple, widths: tuple, yaw: float, view: float = 7) -> tuple:
    """Ống vòi uốn theo các đốt, giữ thể tích khi đổi góc."""
    sides, rows = 12, []
    for i, (x, y, z) in enumerate(points):
        previous, following = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        dx, dy = following[0] - previous[0], following[1] - previous[1]
        length = math.hypot(dx, dy) or 1
        rows.append([bird_camera(x - dy / length * widths[i] * 0.5 * math.sin(TAU * j / sides),
                                 -(y + dx / length * widths[i] * 0.5 * math.sin(TAU * j / sides)),
                                 z + widths[i] * 0.5 * math.cos(TAU * j / sides), yaw, view)
                     for j in range(sides)])
    groups = {}
    for i in range(len(rows) - 1):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            light = round((1 - math.sin(TAU * (j + 0.5) / sides)) * 4) / 8
            groups.setdefault(light, []).extend(poly([(p[0], p[1]) for p in points]))
    return tuple((tuple(shape), light) for light, shape in groups.items())


@lru_cache(maxsize=256)
def trunk_wrinkles(points: tuple, widths: tuple, yaw: float) -> tuple:
    """Nếp gấp theo mặt cắt vòi; chỉ lấy nửa hướng về camera."""
    shape = []
    for i in range(1, len(points) - 1):
        x, y, z = points[i]
        previous, following = points[i - 1], points[i + 1]
        dx, dy = following[0] - previous[0], following[1] - previous[1]
        length = math.hypot(dx, dy) or 1
        radius = widths[i] * 0.5
        center_depth = bird_camera(x, -y, z, yaw, 7)[2]
        ring = []
        for j in range(17):
            angle = TAU * j / 16
            offset = radius * math.sin(angle)
            ring.append(bird_camera(x - dy / length * offset, -(y + dx / length * offset),
                                    z + radius * math.cos(angle), yaw, 7))
        for a, b in zip(ring, ring[1:]):
            if (a[2] + b[2]) * 0.5 > center_depth:
                shape.extend(poly((a[:2], b[:2]), False))
    return tuple(shape)


def draw_turning_elephant(c: Canvas, sp: dict, pose: dict, coat: dict | None, yaw: float) -> None:
    """Voi quay với hai tai, ngà và vòi nối vào đầu trong cùng phép chiếu."""
    col = dict(sp["colors"], **(coat or {}))
    cx, cy = sp["center"]

    def tf(p):
        dx, dy = p[0] - cx, p[1] - cy
        x, y = rot((dx, dy), -pose["pitch"] + pose["flex"] * clamp(dx / sp["half"], -1, 1) * 0.5)
        return cx + x, cy + y + pose["rise"]

    def project(p, z=0):
        return bird_camera(p[0], -p[1], z, yaw, 7)

    body = tuple(tf(p) for p in sp["body"])
    radius = (max(p[1] for p in body) - min(p[1] for p in body)) * 0.25
    legs = []
    for i, foot in enumerate(pose["feet"]):
        end, far, pivot, knee, fet, toe, _ = beast_leg(sp, i, foot, tf)
        z = -radius if far else radius
        pp, pk, pf, pt = (project(p, z) for p in (pivot, knee, fet, toe))
        phi = math.degrees(math.atan2(pt[0] - pf[0], pt[1] - pf[1]))
        perspective = tuple(450 / (450 - p[2]) for p in (pp, pk, pf, pt))
        rig = (tuple((p[0], p[1], z) for p in (pivot, knee, fet, toe)), yaw)
        legs.append((pp[2], (end, pp[:2], pk[:2], pf[:2], pt[:2], phi, perspective, rig)))
    legs.sort(key=lambda item: item[0])
    root = tf(sp["tail_root"])
    sway = 4 * math.sin(TAU * pose["phase"]) * pose["speed"]
    tail = tuple((root[0] + dx, root[1] + dy, sway * part) for dx, dy, part in
                 ((0, 0, 0), (-5, 9, 0.35), (-10, 20, 0.75), (-13, 28, 1)))
    for points, widths, color in ((tail, (3, 2.7, 2, 1), col["back"]),
                                  ((tail[-2], tail[-1], (tail[-1][0] - 2, tail[-1][1] + 5, sway * 1.1)),
                                   (1.5, 5, 0.3), shade(col["back"], -0.25))):
        mesh = turning_trunk_mesh(points, widths, yaw)
        c.fill(tuple(cmd for shape, _ in mesh for cmd in shape), color)
        for shape, light in mesh:
            c.fill(shape, shade(color, (0.45 - light) * 0.25))
    for _, leg in legs[:2]:
        draw_leg(c, sp, col, leg[0], True, *leg[1:-1], rig=leg[-1])
    mesh = turning_beast_mesh(body, yaw, "")
    c.fill(tuple(cmd for shape, _, _ in mesh for cmd in shape), col["side"])
    for shape, band, _ in mesh:
        c.fill(shape, beast_coat_color(col, band))
    for _, leg in legs[2:]:
        draw_leg(c, sp, col, leg[0], False, *leg[1:-1], rig=leg[-1])
    nk, hd = sp["neck"], sp["head"]
    top, bottom = tf(nk["top"]), tf(nk["bot"])
    neck, poll, graze = turning_beast_neck(top, bottom, nk, pose)
    mesh = turning_beast_mesh(neck, yaw, "")
    c.fill(tuple(cmd for shape, _, _ in mesh for cmd in shape), col["side"])
    for shape, band, _ in mesh:
        c.fill(shape, beast_coat_color(col, band))
    angle = lerp(hd["rest"] + pose["head"] + pose["nod"] * 0.3 - pose["pitch"], hd["graze"], graze)

    def head_point(p):
        dx, dy = rot((p[0] * hd["scale"], p[1] * hd["scale"]), angle)
        return poll[0] + dx, poll[1] + dy

    def ear(side):
        points = (((5, -12), 13), ((-5, -18), 22), ((-18, -14), 30), ((-23, 0), 35),
                  ((-18, 17), 32), ((-7, 25), 24), ((3, 16), 15))
        projected = [project(head_point(p), side * z)[:2] for p, z in points]
        outline = blob(projected)
        facing = side * math.cos(yaw)
        base = shade(col["side"], -0.10 + 0.05 * facing)
        c.fill(outline, Linear(*projected[0], *projected[3], ((0, shade(base, -0.12)),
                                                              (0.55, shade(base, 0.08)), (1, shade(base, -0.08)))))
        c.save()
        c.clip(outline)
        folds = []
        for tip in (projected[2], projected[4], projected[5]):
            folds.extend(blob((along(projected[0], projected[6], 0.5),
                               along(projected[0], tip, 0.55), along(projected[3], tip, 0.7)), closed=False))
        c.stroke(tuple(folds), fade(shade(base, -0.3), 90), 0.65)
        c.restore()

    far = -1 if math.cos(yaw) >= 0 else 1
    ear(far)
    head = tuple(head_point(p) for p in ((-4, -10), (6, -18), (18, -19), (27, -14), (32, -4),
                                        (33, 6), (28, 13), (18, 16), (8, 15), (-2, 10), (-6, 0)))
    mesh = turning_beast_mesh(head, yaw, "")
    c.fill(tuple(cmd for shape, _, _ in mesh for cmd in shape), col["side"])
    for shape, band, _ in mesh:
        c.fill(shape, beast_coat_color(col, band))
    ear(-far)
    def tusk(side):
        points = tuple((*head_point(p), side * z) for p, z in (((24, 12), 8), ((27.5, 15.5), 9), ((31, 19), 10),
                                                                ((34.5, 21), 11), ((38, 22), 12),
                                                                ((40, 21.8), 12.5), ((42, 21), 13)))
        faces = turning_trunk_mesh(points, (4.2, 4, 3.6, 3.1, 2.6, 1.5, 0.3), yaw)
        ivory = shade((240, 232, 210), -0.10 if side == far else 0)
        c.fill(tuple(cmd for shape, _ in faces for cmd in shape), ivory)
        for shape, light in faces:
            c.fill(shape, shade(ivory, (0.45 - light) * 0.18))

    if col.get("tusks", True):
        tusk(far)
    sway = math.sin(TAU * pose["phase"])
    trunk = tuple((*head_point((x + sway * d, y)), sway * z) for x, y, d, z in
                  ((29, 4, 0, 0), (34, 16, 0, 0), (35, 28, 2, 1), (34, 40, 4, 2),
                   (36, 50, 6, 3), (40, 54, 7, 4)))
    trunk_widths = (13, 11, 9, 7, 5.5, 4.5)
    trunk_mesh = turning_trunk_mesh(trunk, trunk_widths, yaw)
    trunk_outline = tuple(cmd for shape, _ in trunk_mesh for cmd in shape)
    c.fill(trunk_outline, col["side"])
    for shape, band in trunk_mesh:
        c.fill(shape, beast_coat_color(col, band))
    c.save()
    c.clip(trunk_outline)
    c.stroke(trunk_wrinkles(trunk, trunk_widths, yaw), fade(shade(col["side"], -0.3), 105), 0.45)
    c.restore()
    if col.get("tusks", True):
        tusk(-far)
    for side in (-1, 1):
        for center, radius, ink in ((head_point((24, -3)), 1.4, (25, 18, 12)),
                                    (head_point((24, -3)), 0.77, (5, 5, 8)),
                                    (head_point((24.49, -3.49)), 0.42, (255, 255, 255, 230))):
            mark = wader_eye_mark(head, center, side, yaw, radius * hd["scale"])
            if mark:
                c.fill(mark, ink)


def draw_turning_stocky(c: Canvas, sp: dict, pose: dict, coat: dict | None, yaw: float) -> None:
    """Thú săn và thú thân chắc quay với thân, đầu, đuôi và chân cùng camera."""
    col = dict(sp["colors"], **(coat or {}))
    cx, cy = sp["center"]

    def tf(p):
        dx, dy = p[0] - cx, p[1] - cy
        x, y = rot((dx, dy), -pose["pitch"] + pose["flex"] * clamp(dx / sp["half"], -1, 1) * 0.5)
        return cx + x, cy + y + pose["rise"]

    def project(point, z=0):
        return bird_camera(point[0], -point[1], z, yaw, 7)

    body = tuple(tf(p) for p in sp["body"])
    radius = (max(p[1] for p in body) - min(p[1] for p in body)) * 0.25
    legs = []
    for i, foot in enumerate(pose["feet"]):
        end, far, pivot, knee, fet, toe, _ = beast_leg(sp, i, foot, tf)
        z = -radius if far else radius
        pp, pk, pf, pt = (project(p, z) for p in (pivot, knee, fet, toe))
        phi = math.degrees(math.atan2(pt[0] - pf[0], pt[1] - pf[1]))
        perspective = tuple(450 / (450 - p[2]) for p in (pp, pk, pf, pt))
        rig = (tuple((p[0], p[1], z) for p in (pivot, knee, fet, toe)), yaw)
        legs.append((pp[2], (end, pp[:2], pk[:2], pf[:2], pt[:2], phi, perspective, rig)))
    legs.sort(key=lambda item: item[0])

    tail_root = tf(sp["tail_root"])
    root = (tail_root[0] + 4, tail_root[1])  # cuống ăn vào thân để không hở khi chiếu phối cảnh
    kind = sp["kind"]
    if kind in ("fox", "wolf"):
        sway, speed = math.sin(TAU * pose["phase"]), pose["speed"]
        rest = 32 if kind == "fox" else 62
        angles = [lerp(rest + 7 * k, 10 + 4 * k, speed) + sway * (2 + 2 * k) for k in range(5)]
        tail_points = chain(root, angles, [11] * 5)
        widths = (6, 12, 16, 16, 13, 6) if kind == "fox" else (6, 11, 13, 12, 9, 4)
        tail_body = ribbon_outline(tail_points, widths)
        for shape, band, mark in turning_beast_mesh(tail_body, yaw, "tail_tip", sway_depth=5 * sway * (0.3 + 0.7 * speed)):
            c.fill(shape, ((250, 248, 240) if kind == "fox" else (40, 36, 34))
                   if mark else mix(col["back"], col["side"], band))
    elif kind in ("lion", "cheetah"):
        sway = math.sin(TAU * pose["phase"])
        points = [(root[0], root[1], 0), (root[0] - 16, root[1] + 15, 2 * sway),
                  (root[0] - 30, root[1] + 25, 4 * sway), (root[0] - 45, root[1] + 18, 6 * sway),
                  (root[0] - 52, root[1] + 10, 7 * sway)]
        # Đuôi là ống thuôn; khoang báo và chùm lông sư tử cùng quay theo ống.
        width = 4 if kind == "cheetah" else 3
        groups = {}
        for i in range(len(points) - 1):
            color = col["marks"] if kind == "cheetah" and i >= 2 else col["side"]
            p0, p1 = points[max(i - 1, 0)], points[i]
            p2, p3 = points[i + 1], points[min(i + 2, len(points) - 1)]
            curve = tuple(tuple(0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t +
                                      (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t +
                                      (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t * t * t)
                                for k in range(3)) for t in (0, 0.25, 0.5, 0.75, 1))
            for shape, light in turning_trunk_mesh(curve, (width,) * len(curve), yaw):
                groups.setdefault((color, light), []).extend(shape)
        for (color, light), shape in groups.items():
            c.fill(tuple(shape), shade(color, (0.45 - light) * 0.25))
        x, y, z = points[-1]
        tip = (points[-2], points[-1], (x - 2, y - 5, z + sway))
        tip_color = col.get("mane", col["back"]) if kind == "lion" else (240, 230, 209)
        widths = (2, 7, 0.5) if kind == "lion" else (1.5, 3.5, 0.5)
        for shape, light in turning_trunk_mesh(tip, widths, yaw):
            c.fill(shape, shade(tip_color, (0.45 - light) * 0.25))
    elif kind == "boar":
        sway = 2 * math.sin(TAU * pose["phase"]) * pose["speed"]
        tail = tuple((root[0] + dx, root[1] + dy, sway * part) for dx, dy, part in
                     ((0, 0, 0), (-8, 4, 0.4), (-12, 11, 0.7), (-15, 8, 1)))
        for shape, light in turning_trunk_mesh(tail, (2.5, 2.2, 1.8, 0.8), yaw):
            c.fill(shape, shade(col["back"], (0.45 - light) * 0.25))
    else:
        tail = tuple((root[0] + dx, root[1] + dy) for dx, dy in ((2, -2), (-5, -3), (-9, 0), (-6, 5), (2, 4)))
        for shape, band, _ in turning_beast_mesh(tail, yaw, ""):
            c.fill(shape, beast_coat_color(col, band))
    for _, leg in legs[:2]:
        draw_leg(c, sp, col, leg[0], True, *leg[1:-1], rig=leg[-1])
    body_mesh = turning_beast_mesh(body, yaw, sp.get("pattern", ""))
    c.fill(tuple(cmd for shape, _, _ in body_mesh for cmd in shape), col["side"])
    for shape, band, mark in body_mesh:
        marking = col.get("marks", (40, 38, 36))
        if kind == "wolf":
            marking = mix(col["side"], marking, 0.45)
        c.fill(shape, marking if mark else beast_coat_color(col, band))

    nk, hd = sp["neck"], sp["head"]
    top, bottom = tf(nk["top"]), tf(nk["bot"])
    neck, poll, graze = turning_beast_neck(top, bottom, nk, pose)
    neck_mesh = turning_beast_mesh(neck, yaw, "")
    c.fill(tuple(cmd for shape, _, _ in neck_mesh for cmd in shape), col["side"])
    for shape, band, _ in neck_mesh:
        c.fill(shape, beast_coat_color(col, band))
    head_angle = lerp(hd["rest"] + pose["head"] + pose["nod"] * 0.3 - pose["pitch"], hd.get("graze", 70), graze)

    def head_point(p):
        dx, dy = rot((p[0] * hd["scale"], p[1] * hd["scale"]), head_angle)
        return poll[0] + dx, poll[1] + dy

    if kind == "lion":
        # Bờm ôm gáy và ngực, xoay cùng đầu; mép lượn gợi từng lọn lông.
        mane = tuple(head_point(p) for p in ((-12, -8), (-11, -16), (-6, -19), (0, -18), (5, -15),
                                             (9, -11), (10, -5), (8, 5), (6, 12), (2, 16),
                                             (-4, 18), (-7, 15), (-12, 14), (-14, 8), (-16, 4),
                                             (-15, -2)))
        mane_mesh = turning_beast_mesh(mane, yaw, "")
        mane_color = col.get("mane", shade(col["back"], -0.4))
        c.fill(tuple(cmd for shape, _, _ in mane_mesh for cmd in shape), mane_color)
        for shape, band, _ in mane_mesh:
            c.fill(shape, shade(mane_color, (band - 0.5) * 0.35))

    outlines = {
        "bear": ((0, -6), (8, -8), (15, -7), (20, -4), (27, -2), (28, 3), (23, 7), (16, 8), (8, 12), (0, 10), (-3, 3)),
        "boar": ((0, -8), (9, -9), (17, -7), (24, -5), (34, -4), (36, 2), (33, 7), (22, 8), (12, 11), (2, 10), (-3, 3)),
        "lion": ((0, -6), (7, -8), (13, -6), (17, -4), (22, -2), (23, 2), (21, 4), (15, 8), (6, 10), (0, 8), (-3, 2)),
        "cheetah": ((0, -6), (7, -8), (13, -6), (17, -4), (22, -2), (23, 2), (21, 4), (15, 8), (6, 10), (0, 8), (-3, 2)),
    }
    outline = outlines.get(kind, ((0, -3), (6, -5), (12, -4), (18, -2), (25, 0),
                                  (24, 3), (17, 4), (12, 7), (4, 9), (-2, 4)))

    # Tai phía xa nằm sau đầu; khi quay, hai tai đổi lớp cùng chiều sâu.
    far = -1 if math.cos(yaw) >= 0 else 1
    ear_outline = (((0, -5), -2), ((2, -12), 0), ((6, -10), 2), ((7, -4), 2)) if kind in ("bear", "lion", "cheetah") else \
        (((-2, -3), -2), ((1, -15), 0), ((4, -4), 2))

    def draw_ear(side):
        ear = [project(head_point(p), (side * 3 + across) * hd["scale"])[:2] for p, across in ear_outline]
        color = col.get("ear", col["back"])
        c.fill(blob(ear), color)
        if side * math.cos(yaw) >= -0.15:
            # Lòng tai cùng nằm trên mặt nghiêng của tai, thu vào để giữ viền lông.
            center = tuple(sum(point[axis] for point in ear) / len(ear) for axis in (0, 1))
            inner = [tuple(lerp(center[axis], point[axis], 0.55) for axis in (0, 1)) for point in ear]
            c.fill(blob(inner), mix(color, (213, 153, 143), 0.45))

    draw_ear(far)
    head = tuple(head_point(p) for p in outline)
    head_mesh = turning_beast_mesh(head, yaw, "")
    c.fill(tuple(cmd for shape, _, _ in head_mesh for cmd in shape), col["side"])
    for shape, band, _ in head_mesh:
        c.fill(shape, beast_coat_color(col, band * 0.8))
    nose_x = 34 if kind == "boar" else 25 if kind == "bear" else 22 if kind in ("lion", "cheetah") else 23
    nose_rx = 3.5 if kind == "boar" else 2.2
    nose = tuple(head_point((nose_x + nose_rx * math.cos(TAU * i / 12), 2 + 1.8 * math.sin(TAU * i / 12)))
                 for i in range(12))
    for shape, band, _ in turning_beast_mesh(nose, yaw, "", 4, 6):
        c.fill(shape, shade((24, 18, 16), (band - 0.5) * 0.25))
    for side in (-1, 1):
        for center, radius, ink in ((head_point((14, -1)), 1.3, col.get("iris", (196, 140, 40))),
                                    (head_point((14, -1)), 0.715, (5, 5, 8)),
                                    (head_point((14.455, -1.455)), 0.39, (255, 255, 255, 230))):
            mark = wader_eye_mark(head, center, side, yaw, radius * hd["scale"])
            if mark:
                c.fill(mark, ink)
        if kind == "boar" and side * math.cos(yaw) >= -0.15:
            tusk = [project(head_point(p), side * 3 * hd["scale"])[:2] for p in ((22, 7), (25, 9), (27, 3))]
            c.stroke(blob(tusk, closed=False), (224, 210, 175), 2.0 * hd["scale"])
        if kind == "cheetah" and side * math.cos(yaw) >= -0.15:
            tear = [project(head_point(p), side * 3 * hd["scale"])[:2] for p in ((14, 0), (16, 3), (19, 5))]
            c.stroke(blob(tear, closed=False), col["marks"], hd["scale"])
    draw_ear(-far)
    for _, leg in legs[2:]:
        draw_leg(c, sp, col, leg[0], False, *leg[1:-1], rig=leg[-1])


# Đầu từng loài, vẽ trong hệ toạ độ của đầu: gốc ở gáy, trục x dọc sống mũi tới mõm, trục y về phía hàm.

def head_horse(c: Canvas, col: dict, pose: dict) -> None:
    coat, ear = col["side"], shade(col["back"], -0.1)
    c.fill(blob([(1.5, -1.5), (0.4, -9), (-2.8, -14.5), (-2.6, -7.5), (-1.5, -1)]), shade(ear, -0.3))
    head = blob([(0, -2), (8, -3.6), (17, -3), (26, -1.2), (32, 1), (35, 4), (35.5, 7), (34, 9.5), (30.5, 10.5),
                 (27, 9.8), (20, 11.4), (12, 15.4), (5, 16.4), (0.5, 13.6), (-2.2, 7), (-2, 1)])
    c.fill(head, Linear(10, -4, 12, 16, ((0, col["back"]), (0.45, coat), (1, mix(coat, col["belly"], 0.5)))))
    paint_volume(c, head, coat, 10, 0, x=16, y=6, width=0.45)
    c.save()
    c.clip(head)
    c.oval(6, 9.5, 9, 7, Radial(6, 8, 9, 7, ((0, (255, 255, 255, 44)), (1, (255, 255, 255, 0)))))
    muzzle = col.get("muzzle", shade(coat, -0.45))
    c.oval(33, 6.5, 8, 7, Radial(34, 6.5, 8, 7, ((0, fade(muzzle, 230)), (1, fade(muzzle, 0)))))
    if col.get("blaze"):
        c.fill(blob([(9, -3.6), (20, -2.8), (30, -0.2), (34.5, 3.6), (31.5, 3.2), (24, 0.2), (14, -1.4)]), col["blaze"])
    if col.get("stripes"):  # ngựa vằn: sọc mảnh ngang mặt, mõm đen
        for k in range(8):
            x = 3 + k * 3.4
            c.stroke(blob([(x + 1.5, -5), (x, 4), (x - 1.2 - k * 0.3, 18)], closed=False), col["marks"], 1.3)
        c.oval(33, 6, 6, 6, col["marks"])
    c.restore()
    c.stroke(blob([(11, 5.6), (16, 6.4), (21, 6.6)], closed=False), fade(shade(coat, -0.5), 90), 0.9)
    c.oval(32.6, 4.2, 1.7, 1.0, (24, 18, 16))
    c.stroke(poly([(35.2, 8), (29.5, 8.6)], False), (30, 22, 20, 160), 0.7)
    eye(c, 10, 2.6, 1.9, (40, 26, 18))
    c.stroke(blob([(7.6, 1.4), (10, 0.2), (12.4, 1.5)], closed=False), fade(shade(coat, -0.5), 150), 0.6)
    c.fill(blob([(2.4, -1.6), (1.4, -9.5), (-1.8, -15.5), (-1.6, -8), (-0.6, -1)]), ear)
    c.fill(blob([(-0.5, -2.6), (3.5, -3.6), (8, -1.6), (5.4, -0.6), (2, -0.8)]), col.get("mane", shade(col["back"], -0.4)))


def head_deer(c: Canvas, col: dict, pose: dict) -> None:
    coat = col["side"]
    c.fill(blob([(1, -1.5), (-3, -6.5), (-8.5, -10.5), (-6, -4.5), (-0.5, 0)]), shade(coat, -0.3))
    if col.get("antlers"):
        antlers(c, 3.0, (110, 88, 62))
    elif col.get("horns"):
        horns(c, 2.6, (40, 32, 26))
    head = blob([(0, -2), (6, -3.4), (12, -2.6), (18, -0.8), (21.6, 1.2), (22.2, 3.4), (20.6, 5), (17, 5.4),
                 (12, 6.6), (6, 8.6), (1, 8.2), (-1.6, 4), (-1, 0)])
    c.fill(head, Linear(8, -3, 8, 8, ((0, col["back"]), (0.5, coat), (1, mix(coat, col["belly"], 0.6)))))
    paint_volume(c, head, coat, 6, 0, x=10, y=2, width=0.30)
    if col.get("face"):  # linh dương: vệt mặt sẫm, viền mắt trắng
        c.stroke(blob([(9, 1.2), (14, 2.6), (20, 3.2)], closed=False), col["face"], 1.4)
    c.oval(19.6, 4.6, 2.6, 1.3, (238, 232, 222))
    c.oval(8.6, 1.0, 2.6, 2.3, fade((240, 232, 220), 200))
    c.fill(blob([(20.4, 0.6), (22.4, 1.6), (22.4, 3.6), (20.6, 3.2)]), (24, 20, 18))
    eye(c, 8.6, 1.0, 1.8)
    c.stroke(poly([(10.4, 1.8), (13, 3)], False), (40, 30, 24, 160), 0.7)
    c.fill(blob([(1.6, -1.6), (-2, -7), (-8, -12), (-6.5, -5), (-0.6, -0.2)]), coat)
    c.fill(blob([(0.6, -1.8), (-2.4, -6.2), (-6.8, -10.2), (-5.2, -5)]), fade((238, 214, 196), 170))
    if col.get("antlers"):
        antlers(c, 0.0, (150, 124, 90))
    elif col.get("horns"):
        horns(c, 0.0, (62, 50, 40))


def antlers(c: Canvas, dx: float, color: tuple) -> None:
    """Gạc hươu đực: cành chính cong ra sau rồi vươn trước, các nhánh chĩa về trước."""
    beam = [(2 + dx, -3), (-1 + dx, -12), (-2.5 + dx, -22), (0 + dx, -31), (5 + dx, -37)]
    c.fill(ribbon(beam, [2.8, 2.6, 2.2, 1.8, 1.0]), color)
    for (x, y), (ex, ey) in (((0.5, -7), (8, -10)), ((-1.4, -15), (6.5, -19)), ((-2.2, -24), (4.5, -29.5)),
                             ((1.5, -33), (2.5, -40))):
        c.fill(ribbon([(x + dx, y), (lerp(x, ex, 0.6) + dx, lerp(y, ey, 0.4)), (ex + dx, ey)], [1.8, 1.4, 0.6]), color)


def horns(c: Canvas, dx: float, color: tuple) -> None:
    """Sừng linh dương: hình đàn lia có ngấn."""
    pts = [(2.5 + dx, -3), (-0.5 + dx, -10), (-1.5 + dx, -17), (0.5 + dx, -23)]
    c.fill(ribbon(pts, [2.4, 2.0, 1.6, 0.6]), color)
    for k in range(4):
        x, y = along(pts[0], pts[2], 0.15 + k * 0.22)
        c.stroke(poly([(x - 1.2, y), (x + 1.2, y + 0.4)], False), shade(color, 0.3), 0.5)


def head_canine(c: Canvas, col: dict, pose: dict) -> None:
    coat, ear = col["side"], col.get("ear", col["back"])
    c.fill(blob([(3, -4), (1.4, -13.5), (-3.6, -4)]), shade(ear, -0.3))
    head = blob([(0, -3), (6, -5.2), (11, -4.6), (14.5, -2.6), (20, -1.4), (24.2, -0.4), (25, 1.2), (23.6, 2.6),
                 (17, 3.6), (13, 5.6), (6, 8.6), (0, 8.2), (-2.2, 3)])
    c.fill(head, Linear(8, -5, 8, 8, ((0, col["back"]), (0.55, coat), (1, coat))))
    paint_volume(c, head, coat, 7, 0, x=11, y=2, width=0.33)
    c.save()
    c.clip(head)
    c.fill(blob([(13, 2.2), (24, 2), (23, 3.4), (16, 4.6), (10, 7.4), (3, 9), (2, 5), (8, 3)]), col.get("cheek", col["belly"]))
    c.restore()
    c.oval(24.3, 0.8, 1.5, 1.3, (20, 16, 14))
    c.stroke(blob([(24, 2.8), (20, 3.4), (16.5, 3.4)], closed=False), (30, 22, 20, 150), 0.6)
    c.fill(blob([(11.4, -1.6), (13.2, -2.7), (15.2, -1.8), (13.2, -0.9)]), col.get("iris", (196, 140, 40)))
    c.oval(13.3, -1.8, 0.6, 0.6, (10, 8, 8))
    c.fill(blob([(3.6, -4.2), (2.4, -14.5), (-0.8, -11), (-2.6, -4)]), ear)
    c.fill(blob([(2.4, -5), (1.8, -12), (-0.6, -9.4), (-1.2, -5)]), fade((240, 226, 214), 150))


def head_bear(c: Canvas, col: dict, pose: dict) -> None:
    coat = col["side"]
    c.oval(5, -8.5, 3.4, 3.4, shade(coat, -0.3))
    head = blob([(0, -6), (8, -8.2), (15, -6.4), (20, -3), (27, -1.8), (30, 0.8), (29.6, 3.4), (24, 5), (17, 7.6),
                 (8, 11), (0, 9), (-3, 2)])
    c.fill(head, Linear(10, -8, 10, 10, ((0, col["back"]), (0.6, coat), (1, shade(coat, -0.1)))))
    paint_volume(c, head, coat, 10, 0, x=13, y=2, width=0.4)
    c.save()
    c.clip(head)
    c.oval(25, 2.4, 7, 4.6, Radial(25, 2.4, 7, 4.6, ((0, col.get("muzzle", shade(coat, 0.3))), (1, fade(coat, 0)))))
    c.restore()
    c.oval(29.2, 1.2, 2.0, 1.6, (18, 14, 12))
    eye(c, 16, -2.6, 1.2)
    c.oval(2, -8, 3.6, 3.6, col["back"])
    c.oval(2.2, -7.6, 1.8, 1.8, shade(col["back"], -0.4))


def head_boar(c: Canvas, col: dict, pose: dict) -> None:
    coat = col["side"]
    head = blob([(0, -6), (10, -6.4), (20, -3.8), (30, -1), (34, 0), (34.6, 3.6), (30, 4.6), (22, 7.6), (12, 11),
                 (3, 11), (-2.4, 4)])
    c.fill(head, Linear(10, -6, 10, 11, ((0, col["back"]), (0.6, coat), (1, shade(coat, -0.15)))))
    paint_volume(c, head, coat, 9, 0, x=16, y=3, width=0.45)
    c.oval(34.2, 1.8, 1.4, 2.5, (96, 66, 60))
    c.fill(ribbon([(27, 4.6), (29.6, 2.6), (30.6, 0.0)], [1.8, 1.3, 0.4]), (238, 230, 210))
    eye(c, 17, -2.6, 1.1)
    c.fill(blob([(3, -6), (0.4, -13.5), (-4, -5)]), shade(coat, -0.2))
    for k in range(6):
        c.stroke(poly([(k * 2.4 - 2, -6.4 + k * 0.3), (k * 2.4 - 3.4, -9.2 + k * 0.4)], False), col["back"], 0.8)


def head_elephant(c: Canvas, col: dict, pose: dict) -> None:
    skin, sway = col["side"], math.sin(TAU * pose["phase"])
    trunk = [(30, 4), (34, 16), (35 + 2 * sway, 28), (34 + 4 * sway, 40), (36 + 6 * sway, 50), (40 + 7 * sway, 54)]
    c.fill(ribbon(trunk, [13, 11, 9, 7, 5.5, 4.5]), Linear(28, 0, 44, 0, ((0, shade(skin, -0.1)), (1, skin))))
    for face, light in tube_mesh(tuple(trunk), (13, 11, 9, 7, 5.5, 4.5)):
        c.fill(face, shade(skin, light - 1))
    for k in range(1, 5):
        x, y = along(trunk[k], trunk[k + 1], 0.5)
        c.stroke(poly([(x - 3, y), (x + 3, y + 0.6)], False), fade(shade(skin, -0.45), 110), 0.7)
    head = blob([(-4, -10), (6, -18), (18, -19), (27, -14), (32, -4), (33, 6), (28, 13), (18, 16), (8, 15), (-2, 10),
                 (-6, 0)])
    c.fill(head, Linear(10, -19, 10, 16, ((0, col["back"]), (0.5, skin), (1, shade(skin, -0.12)))))
    paint_volume(c, head, skin, 18, 0, x=13, y=-1, width=0.47)
    if col.get("tusks", True):
        c.fill(ribbon([(24, 12), (31, 19), (38, 22), (42, 21)], [4.2, 3.6, 2.6, 1]), (240, 232, 210))
    eye(c, 17, -3, 1.4)
    c.stroke(blob([(14, -6), (17, -7), (20, -5.6)], closed=False), fade(shade(skin, -0.45), 140), 0.6)
    ear = blob([(6, -14), (-4, -20), (-16, -16), (-24, -2), (-22, 14), (-14, 26), (-4, 28), (2, 18), (6, 6)])
    c.fill(ear, Radial(-6, 4, 26, 28, ((0, shade(skin, 0.06)), (0.8, skin), (1, shade(skin, -0.25)))))
    c.stroke(blob([(2, 14), (-8, 20), (-16, 16)], closed=False), fade(shade(skin, -0.4), 100), 0.8)


def head_giraffe(c: Canvas, col: dict, pose: dict) -> None:
    coat = col.get("head", col["side"])
    for dx, tone in ((2.4, -0.3), (0.0, 0.0)):
        c.fill(ribbon([(3 + dx, -3), (2 + dx, -9.5)], [2.6, 2.0]), shade(col["back"], tone))
        c.oval(2 + dx, -9.8, 1.6, 1.4, shade((40, 30, 24), tone))
    head = blob([(0, -3), (8, -4.2), (16, -3), (23, -1.2), (26, 1.4), (25.6, 4), (22, 5.2), (14, 6.2), (6, 7.2),
                 (0, 6.2), (-2.2, 2)])
    c.fill(head, Linear(8, -4, 8, 7, ((0, shade(coat, -0.15)), (0.6, coat), (1, mix(coat, col["belly"], 0.5)))))
    paint_volume(c, head, coat, 6, 0, x=12, y=2, width=0.34)
    c.oval(24.6, 1.6, 1.0, 0.7, (40, 30, 26))
    eye(c, 10, -0.6, 2.0)
    c.fill(blob([(1, -1), (-6, -4.4), (-9, -2.6), (-4, 0.6)]), shade(coat, -0.1))


def head_cat(c: Canvas, col: dict, pose: dict) -> None:
    coat = col["side"]
    c.oval(4.6, -6.4, 2.8, 3.2, shade(col["back"], -0.3))
    head = blob([(0, -6), (7, -7.6), (13, -6.2), (17, -3.4), (21, -1.6), (22.6, 1.4), (21.6, 4), (18, 5.2), (14, 8),
                 (6, 9.6), (0, 8), (-3, 2)])
    c.fill(head, Linear(8, -7, 8, 9, ((0, col["back"]), (0.55, coat), (1, coat))))
    paint_volume(c, head, coat, 9, 0, x=10, y=1, width=0.31)
    c.save()
    c.clip(head)
    c.fill(blob([(14, 2.6), (22, 2.4), (21, 4.4), (16, 6), (10, 8.4), (8, 5)]), col.get("cheek", col["belly"]))
    c.restore()
    c.fill(blob([(20.4, 0.2), (22.6, 0.6), (21.8, 2.2)]), (120, 80, 70))
    c.fill(blob([(12.8, -2.2), (14.4, -3.4), (16.4, -2.6), (14.6, -1.6)]), (210, 160, 60))
    c.oval(14.6, -2.5, 0.5, 0.7, (10, 8, 8))
    if col.get("tear"):  # báo săn: vệt nước mắt đen
        c.stroke(blob([(13.8, -1.4), (15.6, 1.8), (18.4, 4.6)], closed=False), (24, 18, 14), 1.0)
    c.oval(2, -6.2, 3, 3.4, col["back"])
    c.oval(2.2, -5.8, 1.5, 1.7, shade(col["back"], -0.5))


def head_sheep(c: Canvas, col: dict, pose: dict) -> None:
    face = col.get("face", (40, 36, 34))
    c.fill(blob([(2, 0), (-4, 1.6), (-7.4, 4.2), (-3, 4.2), (1, 2.6)]), shade(face, -0.2))
    head = blob([(0, -3), (6, -4), (12, -3), (17, -1), (20, 1.5), (19.6, 4), (16, 5.6), (10, 6.6), (4, 7), (0, 5),
                 (-1.6, 1)])
    c.fill(head, Linear(8, -4, 8, 7, ((0, shade(face, 0.15)), (1, face))))
    paint_volume(c, head, face, 6, 0, x=9, y=2, width=0.27)
    eye(c, 9, -0.6, 1.2, (60, 50, 30))
    c.oval(19, 1.6, 0.8, 0.6, (14, 12, 12))
    c.fill(ellipses([(-1, -2.4, 4.4, 4), (3, -4, 3.6, 2.6)]), col["side"])
    c.fill(blob([(3, 1), (-3, 3), (-6.6, 6), (-2, 5.4), (2, 3)]), face)


HEADS = {"horse": head_horse, "deer": head_deer, "canine": head_canine, "bear": head_bear, "boar": head_boar,
         "elephant": head_elephant, "giraffe": head_giraffe, "cat": head_cat, "sheep": head_sheep}


def leg(joint, pivot, a, b, p, bend, foot, foot_x, rock, w, hoof=0.0) -> dict:
    return dict(joint=joint, pivot=pivot, a=a, b=b, p=p, bend=bend, foot=foot, foot_x=foot_x, rock=rock, w=w, hoof=hoof)


def scaled(sp: dict, kind: str, sx: float, sy: float, **changes) -> dict:
    """Loài mới từ dáng một loài sẵn có, co giãn theo chiều dài/chiều cao rồi đổi vài thuộc tính."""
    def pt(p):
        return (p[0] * sx, p[1] * sy)

    def limb(lg):
        return dict(lg, joint=pt(lg["joint"]), pivot=pt(lg["pivot"]), a=lg["a"] * sy, b=lg["b"] * sy, p=lg["p"] * sy,
                    foot_x=lg["foot_x"] * sx, w=tuple(v * sx for v in lg["w"]), hoof=lg["hoof"] * sy)

    out = dict(sp, kind=kind, height=sp["height"] * sy, center=pt(sp["center"]), half=sp["half"] * sx,
               body=[pt(p) for p in sp["body"]], muscles=[(*pt((x, y)), rx * sx, ry * sy) for x, y, rx, ry in sp["muscles"]],
               fore=limb(sp["fore"]), hind=limb(sp["hind"]), tail_root=pt(sp["tail_root"]),
               neck=dict(sp["neck"], top=pt(sp["neck"]["top"]), bot=pt(sp["neck"]["bot"]),
                         length=sp["neck"]["length"] * sy, w=tuple(v * sx for v in sp["neck"]["w"])),
               head=dict(sp["head"], scale=sp["head"]["scale"] * sy),
               bounds=(sp["bounds"][0] * sx, sp["bounds"][1] * sy, sp["bounds"][2] * sx, sp["bounds"][3]))
    for key, value in changes.items():
        out[key] = dict(out[key], **value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


# Thân dài khoảng 100 (vai tới mông), mặt đất y = 0. `height` = chiều cao khuỷu chân trước, làm thước đo bước;
# `speeds` = tốc độ từng dáng (thân/giây); `plan` = (dáng, trọng số, giây ít nhất, giây nhiều nhất) để chọn việc.
HORSE = dict(
    kind="horse", height=52, center=(0, -72), half=50, stride=1.0, spine=0.0,
    body=[(46, -62), (45, -75), (36, -90), (27, -97), (15, -93), (2, -90), (-14, -91), (-27, -94), (-37, -96),
          (-47, -93), (-53, -86), (-56, -75), (-55, -64), (-50, -54), (-40, -50), (-26, -53), (-14, -54), (0, -51),
          (16, -49), (28, -50), (39, -54)],
    muscles=[(31, -74, 17, 16), (-37, -79, 19, 17)],
    fore=leg((38, -68), (25, -52), 27, 19.5, 9, 1, "hoof", 1, 26, (15, 7.2, 5.2, 6.4, 5.8), 6.5),
    hind=leg((-38, -78), (-36, -57), 32, 21, 9, -1, "hoof", -4, 30, (17, 7.6, 5.6, 6.4, 5.8), 6.5),
    neck=dict(top=(21, -96), bot=(47, -62), mid=0.42, length=54, angle=44, graze=-56, w=(28, 15.5), arch=5.0),
    head=dict(kind="horse", scale=1.12, rest=60, graze=96),
    tail="horse", tail_root=(-49, -91), mane="horse",
    colors=dict(back=(104, 52, 24), side=(146, 76, 36), belly=(172, 104, 62), legs=(42, 30, 26), hoof=(46, 40, 36),
                mane=(30, 22, 18), muzzle=(58, 42, 34)),
    bounds=(-112, -186, 124, 8),
    speeds=dict(stand=0.0, walk=0.65, trot=1.45, canter=2.4, gallop=4.2),
    plan=(("graze", 3, 6, 14), ("stand", 1, 3, 6), ("walk", 3, 6, 14), ("trot", 2, 4, 9), ("canter", 2, 4, 8),
          ("gallop", 2, 3, 6)),
)

DEER = dict(
    kind="deer", height=42, center=(0, -55), half=46, stride=1.05, spine=0.3, lift=1.15,
    body=[(40, -48), (40, -58), (31, -68), (22, -71), (10, -67), (-8, -66), (-26, -69), (-38, -67), (-45, -61),
          (-46, -51), (-41, -43), (-28, -43), (-12, -43), (8, -41), (22, -41), (33, -44)],
    muscles=[(26, -56, 12, 11), (-30, -58, 14, 12)],
    fore=leg((32, -52), (24, -42), 22, 17.5, 5.5, 1, "hoof", 1, 26, (10, 4.6, 3.2, 4.0, 3.6), 4.2),
    hind=leg((-30, -60), (-31, -45), 25, 19, 5.5, -1, "hoof", -3, 30, (12, 5.0, 3.4, 4.0, 3.6), 4.2),
    neck=dict(top=(20, -70), bot=(39, -51), mid=0.42, length=36, angle=58, graze=-52, w=(14, 9), arch=1.5),
    head=dict(kind="deer", scale=1.0, rest=62, graze=100),
    tail="deer", tail_root=(-44, -64), pattern="rump",
    colors=dict(back=(124, 80, 44), side=(162, 108, 62), belly=(228, 210, 182), legs=(150, 108, 70), hoof=(34, 28, 24),
                rump=(236, 222, 196)),
    bounds=(-70, -150, 84, 8),
    speeds=dict(stand=0.0, walk=0.6, trot=1.5, bound=3.6),
    plan=(("graze", 4, 6, 14), ("stand", 2, 2, 5), ("walk", 3, 5, 12), ("trot", 1, 3, 6), ("bound", 1, 2, 4)),
)

FOX = dict(
    kind="fox", height=31, center=(0, -42), half=46, stride=1.1, spine=0.5,
    body=[(38, -36), (41, -45), (32, -54), (22, -56), (6, -53), (-12, -52), (-30, -55), (-42, -52), (-49, -44),
          (-47, -34), (-38, -29), (-24, -30), (-8, -28), (12, -27), (28, -30)],
    muscles=[(26, -44, 10, 9), (-34, -44, 12, 10)],
    fore=leg((30, -42), (25, -30), 15, 11, 7, 1, "paw", 2, 24, (9, 4.6, 3.4, 3.8, 3.6)),
    hind=leg((-34, -45), (-35, -32), 17, 13, 8, -1, "paw", -2, 28, (11, 4.8, 3.6, 3.8, 3.6)),
    neck=dict(top=(24, -55), bot=(39, -38), mid=0.42, length=18, angle=30, graze=-40, w=(19, 15), arch=1.0),
    head=dict(kind="canine", scale=1.0, rest=14, graze=70),
    tail="fox", tail_root=(-46, -50),
    colors=dict(back=(176, 70, 22), side=(214, 104, 38), belly=(246, 236, 222), legs=(46, 32, 26), cheek=(250, 244, 236),
                ear=(60, 34, 24)),
    bounds=(-122, -86, 76, 8),
    speeds=dict(stand=0.0, walk=0.7, trot=1.8, rotary=4.5),
    plan=(("stand", 1, 2, 5), ("walk", 2, 4, 9), ("trot", 4, 5, 12), ("rotary", 1, 2, 4)),
)

ELEPHANT = dict(
    kind="elephant", height=46, center=(0, -66), half=48, stride=0.9,
    body=[(44, -50), (46, -70), (34, -90), (14, -95), (-8, -91), (-28, -87), (-42, -81), (-50, -67), (-48, -50),
          (-38, -44), (-20, -42), (0, -40), (20, -42), (36, -44)],
    muscles=[(28, -74, 18, 18), (-34, -70, 18, 18)],
    fore=leg((30, -60), (26, -46), 24, 17, 4, 1, "pad", 0, 18, (22, 17, 15, 16, 18)),
    hind=leg((-34, -64), (-34, -46), 24, 18, 4, 1, "pad", 0, 18, (24, 17, 15, 16, 18)),
    neck=dict(top=(32, -91), bot=(46, -58), mid=0.4, length=12, angle=10, graze=-20, w=(36, 34), arch=0.0),
    head=dict(kind="elephant", scale=1.0, rest=12, graze=40),
    tail="elephant", tail_root=(-49, -74), pattern="wrinkles",
    colors=dict(back=(118, 112, 108), side=(142, 134, 126), belly=(116, 108, 102), legs=(132, 124, 116)),
    bounds=(-78, -120, 112, 8),
    speeds=dict(stand=0.0, walk=0.45),
    plan=(("stand", 2, 4, 10), ("graze", 1, 4, 8), ("walk", 4, 8, 18)),
)

GIRAFFE = dict(
    kind="giraffe", height=72, center=(0, -96), half=46, stride=1.0,
    body=[(40, -76), (44, -92), (34, -112), (22, -121), (2, -112), (-18, -104), (-36, -100), (-46, -94), (-48, -84),
          (-42, -75), (-26, -73), (0, -71), (22, -72), (34, -74)],
    muscles=[(26, -96, 16, 16), (-34, -90, 14, 14)],
    fore=leg((30, -88), (24, -72), 38, 31, 5.5, 1, "hoof", 1, 22, (11, 5.2, 4.2, 5.0, 4.6), 5.0),
    hind=leg((-34, -92), (-34, -75), 41, 31, 5.5, -1, "hoof", -3, 24, (12, 5.4, 4.2, 5.0, 4.6), 5.0),
    neck=dict(top=(24, -120), bot=(44, -86), mid=0.45, length=88, angle=64, graze=8, w=(14, 9.5), arch=1.0),
    head=dict(kind="giraffe", scale=1.0, rest=40, graze=60),
    tail="giraffe", tail_root=(-46, -96), mane="brush", pattern="giraffe",
    colors=dict(back=(226, 196, 150), side=(238, 220, 186), belly=(244, 232, 210), legs=(232, 214, 182),
                hoof=(60, 48, 40), marks=(150, 80, 34), mane=(120, 70, 36), head=(214, 170, 110)),
    bounds=(-74, -244, 96, 8),
    speeds=dict(stand=0.0, pace=0.55, gallop=2.6),
    plan=(("stand", 2, 3, 8), ("pace", 4, 8, 18), ("gallop", 1, 3, 5)),
)

LION = dict(
    kind="lion", height=30, center=(0, -40), half=46, stride=1.0, spine=0.6,
    body=[(40, -32), (44, -43), (34, -54), (20, -52), (2, -50), (-18, -51), (-35, -54), (-47, -48), (-50, -38),
          (-42, -28), (-28, -27), (-6, -24), (16, -26), (30, -28)],
    muscles=[(28, -44, 12, 10), (-36, -42, 12, 11)],
    fore=leg((30, -40), (26, -28), 15, 9, 7, 1, "paw", 2, 22, (11, 5.2, 4.4, 5.0, 5.2)),
    hind=leg((-36, -42), (-36, -30), 17, 13, 8, -1, "paw", -2, 26, (12, 5.4, 4.4, 5.0, 5.2)),
    neck=dict(top=(28, -52), bot=(42, -34), mid=0.42, length=16, angle=14, graze=-30, w=(22, 17), arch=1.0),
    head=dict(kind="cat", scale=1.05, rest=24, graze=70),
    tail="lion", tail_root=(-47, -48),
    colors=dict(back=(182, 134, 76), side=(206, 162, 102), belly=(236, 218, 186), legs=(204, 160, 102),
                mane=(70, 46, 26), cheek=(244, 234, 214)),
    bounds=(-100, -80, 80, 8),
    speeds=dict(stand=0.0, walk=0.7, trot=1.6),
    plan=(("stand", 2, 3, 8), ("walk", 4, 6, 14), ("trot", 1, 3, 6)),
)

SHEEP = dict(
    kind="sheep", height=30, center=(0, -50), half=44, stride=0.9,
    body=[(36, -40), (42, -52), (36, -64), (24, -70), (8, -68), (-8, -70), (-24, -68), (-38, -66), (-46, -56),
          (-44, -42), (-34, -34), (-18, -32), (0, -31), (18, -32), (30, -34)],
    muscles=[(20, -58, 16, 10), (-28, -58, 16, 10)],
    fore=leg((28, -42), (24, -34), 17, 13, 4, 1, "hoof", 1, 22, (6, 3.2, 2.6, 3.0, 2.8), 3.4),
    hind=leg((-30, -44), (-31, -36), 19, 14, 4, -1, "hoof", -2, 24, (7, 3.4, 2.6, 3.0, 2.8), 3.4),
    neck=dict(top=(26, -66), bot=(40, -46), mid=0.42, length=16, angle=40, graze=-60, w=(18, 12), arch=1.5),
    head=dict(kind="sheep", scale=1.0, rest=50, graze=95),
    tail="sheep", tail_root=(-44, -60), pattern="wool",
    colors=dict(back=(226, 220, 204), side=(238, 232, 218), belly=(214, 206, 190), legs=(46, 42, 40), hoof=(30, 28, 26),
                face=(44, 40, 38)),
    bounds=(-60, -104, 74, 8),
    speeds=dict(stand=0.0, walk=0.5, trot=1.3),
    plan=(("graze", 6, 6, 16), ("stand", 1, 2, 5), ("walk", 3, 3, 8), ("trot", 1, 2, 4)),
)

HORSE_COATS = (
    None,  # hồng mã: thân nâu đỏ, bờm đuôi và cẳng đen
    dict(back=(30, 24, 22), side=(48, 38, 34), belly=(62, 50, 44), legs=(26, 22, 20), mane=(18, 16, 14),
         muzzle=(40, 32, 28)),  # ngựa ô
    dict(back=(196, 192, 186), side=(226, 222, 216), belly=(240, 238, 234), legs=(150, 146, 142), mane=(236, 234, 228),
         hoof=(70, 66, 62), muzzle=(110, 104, 100)),  # ngựa bạch
    dict(back=(150, 78, 30), side=(192, 108, 48), belly=(214, 140, 80), legs=(176, 100, 46), mane=(236, 210, 150),
         blaze=(246, 242, 234)),  # ngựa hồng, bờm vàng, sọc trắng trán
)

BEASTS = {
    "horse": HORSE,
    "zebra": scaled(HORSE, "zebra", 0.94, 0.9, tail="zebra", mane="zebra", pattern="zebra",
                    colors=dict(back=(240, 238, 232), side=(246, 244, 238), belly=(250, 248, 244), legs=(240, 238, 232),
                                hoof=(40, 36, 34), mane=(26, 24, 22), marks=(26, 24, 24), muzzle=(40, 36, 34),
                                stripes=True),
                    speeds=dict(stand=0.0, walk=0.7, trot=1.5, gallop=4.0),
                    plan=(("graze", 4, 6, 14), ("stand", 1, 2, 5), ("walk", 3, 6, 12), ("trot", 1, 3, 6),
                          ("gallop", 1, 3, 5))),
    "deer": DEER,
    "gazelle": scaled(DEER, "gazelle", 0.86, 0.86, pattern="band",
                      colors=dict(back=(176, 120, 66), side=(198, 142, 82), belly=(248, 244, 236), legs=(206, 160, 104),
                                  hoof=(34, 28, 24), marks=(40, 28, 20), horns=True, face=(60, 40, 28)),
                      speeds=dict(stand=0.0, walk=0.7, trot=1.6, bound=4.5, pronk=1.6),
                      plan=(("graze", 4, 5, 12), ("stand", 1, 2, 4), ("walk", 2, 4, 9), ("pronk", 1, 2, 4),
                            ("bound", 1, 2, 5))),
    "fox": FOX,
    "wolf": scaled(FOX, "wolf", 1.12, 1.3, tail="wolf", pattern="saddle", stride=1.0,
                   head=dict(kind="canine", scale=1.45, rest=16, graze=70),
                   colors=dict(back=(96, 92, 86), side=(150, 142, 128), belly=(222, 214, 198), legs=(196, 186, 168),
                               cheek=(232, 226, 214), ear=(110, 100, 90), marks=(40, 38, 36), iris=(220, 170, 60)),
                   speeds=dict(stand=0.0, walk=0.8, trot=1.9, rotary=4.0),
                   plan=(("stand", 1, 2, 5), ("walk", 2, 4, 9), ("trot", 4, 5, 12), ("rotary", 1, 2, 4))),
    "boar": dict(
        kind="boar", height=26, center=(0, -42), half=46, stride=0.85,
        body=[(40, -30), (44, -45), (36, -58), (20, -62), (0, -58), (-22, -54), (-38, -52), (-48, -44), (-48, -32),
              (-40, -26), (-24, -25), (0, -23), (22, -24), (34, -26)],
        muscles=[(28, -46, 14, 12), (-34, -42, 12, 11)],
        fore=leg((30, -36), (25, -25), 12, 10, 5, 1, "hoof", 1, 24, (11, 5.0, 3.8, 4.4, 4.0), 4.0),
        hind=leg((-34, -40), (-34, -28), 14, 11, 5, -1, "hoof", -2, 26, (12, 5.2, 3.8, 4.4, 4.0), 4.0),
        neck=dict(top=(30, -59), bot=(44, -32), mid=0.4, length=10, angle=-4, graze=-28, w=(28, 24), arch=0.0),
        head=dict(kind="boar", scale=1.0, rest=26, graze=55),
        tail="boar", tail_root=(-47, -46), mane="brush",
        colors=dict(back=(58, 48, 40), side=(90, 74, 60), belly=(106, 90, 74), legs=(52, 44, 38), hoof=(28, 24, 22),
                    mane=(30, 26, 22)),
        bounds=(-64, -84, 96, 8),
        speeds=dict(stand=0.0, walk=0.6, trot=1.6),
        plan=(("graze", 3, 4, 10), ("walk", 3, 4, 10), ("trot", 2, 3, 6))),
    "bear": dict(
        kind="bear", height=30, center=(0, -50), half=48, stride=0.9, spine=0.2,
        body=[(42, -34), (46, -50), (36, -68), (24, -74), (8, -68), (-12, -66), (-32, -68), (-46, -60), (-50, -46),
              (-44, -32), (-28, -28), (0, -26), (22, -28), (36, -30)],
        muscles=[(26, -58, 18, 16), (-32, -52, 16, 15)],
        fore=leg((30, -42), (26, -30), 15, 11, 9, 1, "paw", 3, 20, (18, 10, 8.4, 8.4, 7)),
        hind=leg((-34, -46), (-34, -32), 15, 11, 13, -1, "sole", 0, 22, (19, 10, 8.4, 8.4, 7)),
        neck=dict(top=(32, -68), bot=(46, -42), mid=0.42, length=16, angle=4, graze=-36, w=(32, 26), arch=2.0),
        head=dict(kind="bear", scale=1.0, rest=28, graze=70),
        tail="bear", tail_root=(-48, -56),
        colors=dict(back=(84, 56, 34), side=(118, 82, 50), belly=(98, 68, 42), legs=(70, 48, 30), muzzle=(150, 116, 80)),
        bounds=(-62, -98, 96, 8),
        speeds=dict(stand=0.0, walk=0.55, trot=1.3),
        plan=(("stand", 1, 3, 7), ("graze", 2, 4, 9), ("walk", 4, 6, 14), ("trot", 1, 2, 5))),
    "elephant": ELEPHANT,
    "giraffe": GIRAFFE,
    "lion": LION,
    "cheetah": scaled(LION, "cheetah", 1.0, 1.18, pattern="cheetah", tail="cheetah", spine=1.0, stride=1.15,
                      body=[(40, -38), (44, -50), (34, -62), (18, -60), (0, -58), (-20, -59), (-34, -62), (-46, -56),
                            (-48, -46), (-40, -38), (-26, -38), (-8, -40), (14, -33), (30, -35)],
                      colors=dict(back=(206, 160, 86), side=(224, 182, 110), belly=(244, 232, 206), legs=(222, 182, 112),
                                  marks=(34, 26, 20), cheek=(246, 238, 220), tear=True),
                      speeds=dict(stand=0.0, walk=0.8, trot=1.7, rotary=7.0),
                      plan=(("stand", 2, 3, 8), ("walk", 4, 5, 12), ("rotary", 1, 2, 4))),
    "sheep": SHEEP,
}


LOOKS: dict = {}  # (loài, bộ lông) -> vật đại diện: các con giống hệt nhau dùng chung ảnh đệm tư thế


def look(kind: str, coat: dict | None) -> object:
    """Vật đại diện cho một kiểu ngoại hình; cùng loài, cùng bộ lông thì cùng một vật."""
    return LOOKS.setdefault((kind, tuple(sorted(coat.items())) if coat else ()), object())


class Beast(Mover):
    """Thú bốn chân: gặm cỏ, đứng nhìn, đi, chạy. Dáng đi chọn theo tốc độ lúc đó (tăng tốc thì đi → kiệu →
    phi), đổi dáng bằng pha trộn hai tư thế; pha bước tỉ lệ với quãng đi nên móng không trượt trên đất.

    Độ xa `z` làm tròn tới 0,1 để các con cùng loài, cùng bộ lông, cùng tầng xa (cùng cỡ, cùng màu sương) dùng
    chung ảnh đệm: cả đàn ngựa vằn không tốn bộ nhớ gấp bảy lần."""

    def __init__(self, scene: Scene, kind: str, z: float, size: float, ground: float, coat: dict | None = None,
                 plan: tuple | None = None):
        super().__init__(scene, round(z, 1), size, 0.0, ground, turn=0.006)
        self.sp, self.coat, self.plan = BEASTS[kind], coat, plan or BEASTS[kind]["plan"]
        self.look = look(kind, coat)
        self.gait, self.prev, self.blend = "stand", "stand", 1.0
        self.phase, self.graze, self.v, self.task, self.timer = self.rng.random(), 0.0, 0.0, "stand", 0.0
        self.choose()
        self.v = self.want()

    def choose(self) -> None:
        pick = self.rng.uniform(0, sum(item[1] for item in self.plan))
        for task, weight, lo, hi in self.plan:
            pick -= weight
            if pick <= 0:
                break
        self.task, self.timer = task, self.rng.uniform(lo, hi)

    def want(self) -> float:
        return self.sp["speeds"]["stand" if self.task in ("stand", "graze") else self.task] * self.size

    def travel(self, gait: str) -> float:
        """Quãng đi được trong một chu kỳ bước (đơn vị cảnh)."""
        g = GAITS["walk" if gait == "stand" else gait]
        return g["reach"] * self.sp["height"] * self.sp.get("stride", 1.0) / g["duty"] * self.size / 100

    def update(self, dt, scene):
        self.timer -= dt
        if self.timer <= 0:
            self.choose()
        self.v += clamp(self.want() - self.v, -dt * self.size * 1.6, dt * self.size * 1.6)
        speeds = self.sp["speeds"]
        gait = min(speeds, key=lambda g: abs(speeds[g] * self.size - self.v))
        if gait != self.gait:
            self.prev, self.gait, self.blend = self.gait, gait, 0.0
        self.blend = min(1.0, self.blend + dt / 0.5)
        if self.blend >= 1.0:
            self.prev = self.gait
        self.advance(dt, scene, self.v)
        travel = lerp(self.travel(self.prev), self.travel(self.gait), self.blend)
        self.phase = (self.phase + dt * self.v / travel) % 1.0
        self.graze += clamp((1.0 if self.task == "graze" else 0.0) - self.graze, -dt * 0.8, dt * 0.8)

    def frame(self) -> tuple:
        """(dáng, bậc pha, dáng trước, tỉ lệ trộn, độ cúi gặm cỏ) đã làm tròn: khoá ảnh đệm của khung hình này.
        Lúc đổi dáng chỉ có một tư thế trung gian (nửa nọ nửa kia) để số ảnh đệm không phình."""
        gait, prev = self.gait, self.prev
        if prev == gait or self.blend > 0.75:
            prev, blend = gait, 1.0
        elif self.blend < 0.25:
            gait, blend = prev, 1.0
        else:
            blend = 0.5
        steps = GAITS[gait]["steps"]
        return gait, quant(self.phase, steps, 1.0), prev, blend, round(self.graze * 3) / 3

    def draw(self, c):
        gait, q, prev, blend, graze = key = self.frame()
        steps = GAITS[gait]["steps"]
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        c.sprite(self.look, (*key, turn), lambda k: self.paint(k, gait, prev, q / steps, blend, graze,
                                                               turn * math.pi / 12),
                 turning_beast_bounds(self.sp, turn), self.x, self.y, self.size)

    def paint(self, c: Canvas, gait: str, prev: str, phase: float, blend: float, graze: float,
              yaw: float) -> None:
        # Bóng nằm trong ảnh đệm; độ rộng đổi theo hướng thân khi quay.
        shadow(c, 0, 0, math.hypot(50 * math.cos(yaw), 25 * math.sin(yaw)))
        pose = beast_pose(self.sp, gait, phase, graze)
        if blend < 1:
            pose = mix_pose(beast_pose(self.sp, prev, phase, graze), pose, blend)
        if self.sp["kind"] == "elephant":
            draw_turning_elephant(c, self.sp, pose, self.coat, yaw)
        elif self.sp["kind"] in ("fox", "wolf", "bear", "boar", "lion", "cheetah"):
            draw_turning_stocky(c, self.sp, pose, self.coat, yaw)
        else:
            draw_turning_ungulate(c, self.sp, pose, self.coat, yaw)


def draw_turning_hopper(c: Canvas, crouch: float, stretch: float, ear: float, wave: float, colors: tuple,
                       squirrel: bool, yaw: float) -> None:
    """Thỏ và sóc quay cùng thân, đầu, tai, bốn chân và đuôi trong không gian."""
    fur, belly, dark = colors

    def transform(p):
        return rot(p, -12 * stretch)

    def project(p, z=0):
        x, y = transform(p)
        return bird_camera(x, -y, z, yaw, 7)

    def volume(points, color, count=10, sides=10):
        shape = tuple(transform(p) for p in points)
        mesh = turning_beast_mesh(shape, yaw, "", count, sides)
        c.fill(tuple(cmd for part, _, _ in mesh for cmd in part), color)
        for part, band, _ in mesh:
            c.fill(part, mix(shade(color, -0.1), mix(color, belly, 0.25), band))

    if squirrel:
        # Đuôi xù cong theo sống 3D, ngọn thuôn và lắc theo chiều sâu.
        tail = tuple((*transform((x, y - 5 * stretch * part)), 5 * wave * part) for x, y, part in
                     ((-28, -13, 0), (-43, -22, 0.2), (-51, -34, 0.4), (-51, -47, 0.6),
                      (-47, -57, 0.8), (-38, -63, 0.95), (-29, -60, 1)))
        tail_mesh = turning_trunk_mesh(tail, (8, 15, 21, 23, 21, 13, 1), yaw)
        c.fill(tuple(cmd for shape, _ in tail_mesh for cmd in shape), fur)
        for shape, light in tail_mesh:
            c.fill(shape, shade(fur, (0.45 - light) * 0.25))
    else:
        tail = [(-45, -24), (-40, -30), (-34, -28), (-32, -23), (-36, -19), (-42, -19)]
        volume(tail, (248, 246, 240))
    hind_x = -26 - 18 * stretch
    legs = []
    for side in (-1, 1):
        for points, widths in ((((-24, -18), (hind_x, -8 + 4 * stretch), (hind_x - 6 - 12 * stretch, -1)), (14, 8, 5)),
                               (((20, -14), (26 + 14 * stretch, -4 + 2 * stretch), (32 + 20 * stretch, -2)), (7, 5, 4))):
            spine = tuple((*transform(p), side * 7) for p in points)
            depth = sum(bird_camera(x, -y, z, yaw, 7)[2] for x, y, z in spine) / len(spine)
            legs.append((depth, spine, widths))
    legs.sort(key=lambda item: item[0])

    def limb(leg, color):
        _, points, widths = leg
        mesh = turning_trunk_mesh(points, widths, yaw)
        c.fill(tuple(cmd for shape, _ in mesh for cmd in shape), color)
        for shape, light in mesh:
            c.fill(shape, shade(color, (0.45 - light) * 0.25))
        # Mặt đầu gần camera làm kín ống khi chân hướng gần thẳng vào người xem.
        near_end = bird_camera(points[-1][0], -points[-1][1], points[-1][2], yaw, 7)[2] >= \
            bird_camera(points[0][0], -points[0][1], points[0][2], yaw, 7)[2]
        index, other = (-1, -2) if near_end else (0, 1)
        x, y, z = points[index]
        dx, dy = points[index][0] - points[other][0], points[index][1] - points[other][1]
        length = math.hypot(dx, dy) or 1
        cap = []
        for j in range(12):
            angle = TAU * j / 12
            offset = widths[index] * 0.5 * math.sin(angle)
            cap.append(bird_camera(x - dy / length * offset, -(y + dx / length * offset),
                                   z + widths[index] * 0.5 * math.cos(angle), yaw, 7)[:2])
        c.fill(poly(cap), color)

    for leg in legs[:2]:
        limb(leg, shade(fur, -0.18))
    body = ((28, -30 + 6 * stretch), (8, -40 + 8 * stretch), (-20, -38 + 10 * crouch), (-38, -24),
            (-36, -8), (-16, -2), (14, -6), (30, -16))
    volume(body, fur)
    hx, hy = 34 + 6 * stretch, -40 + 6 * stretch + 4 * crouch
    volume(((18, -31 + 6 * stretch), (hx - 7, hy - 3), (hx - 1, hy + 4),
            (25, -12 + 4 * stretch), (16, -16)), fur)
    head = ((hx - 12, hy), (hx - 6, hy - 10), (hx + 6, hy - 10), (hx + 14, hy - 2),
            (hx + 12, hy + 6), (hx, hy + 9), (hx - 10, hy + 6))
    for side in (-1, 1):
        length = 15 if squirrel else 36
        angle = math.radians(-18 + ear * 16 + 30 * stretch + side * 6)
        def ear_point(x, y, z):
            dx, dy = rot((x, y), math.degrees(angle))
            return project((hx - 4 + dx, hy - 8 + dy), side * z)[:2]
        outer = [ear_point(x, y, z) for x, y, z in ((-3, 2, 3), (-4, -length * 0.5, 3),
                                                     (-2, -length, 5), (3, -length, 10), (4, 2, 8))]
        c.fill(blob(outer), shade(fur, -0.15 if side * math.cos(yaw) < 0 else 0))
        if not squirrel and side * math.cos(yaw) >= -0.15:
            inner = [ear_point(x, y, z) for x, y, z in ((-1, -4, 4), (-2, -length * 0.6, 5),
                                                         (0, -length * 0.82, 6), (2, -length * 0.5, 8), (2, -4, 7))]
            c.fill(blob(inner), fade((220, 160, 160), 160))
    volume(head, fur)
    head_surface = tuple(transform(p) for p in head)
    for side in (-1, 1):
        for center, radius, ink in ((transform((hx + 5, hy - 3)), 2.2, (25, 18, 12)),
                                    (transform((hx + 5, hy - 3)), 1.21, (5, 5, 8)),
                                    (transform((hx + 5.77, hy - 3.77)), 0.66, (255, 255, 255, 230))):
            mark = wader_eye_mark(head_surface, center, side, yaw, radius)
            if mark:
                c.fill(mark, ink)
    nose = tuple(transform((hx + 13 + 1.6 * math.cos(TAU * i / 12),
                            hy + 1 + 1.3 * math.sin(TAU * i / 12))) for i in range(12))
    for shape, band, _ in turning_beast_mesh(nose, yaw, "", 4, 6):
        c.fill(shape, shade(dark, (band - 0.5) * 0.25))
    for leg in legs[2:]:
        limb(leg, fur)


HOPPER_LOOKS: dict = {}


class Hopper(Mover):
    """Thỏ, sóc: nhảy từng cú, nghỉ đánh hơi rồi nhảy tiếp."""

    def __init__(self, scene: Scene, z: float, size: float, ground: float, speed: float, colors: tuple, squirrel=False):
        super().__init__(scene, round(z, 1), size, speed, ground, turn=0.02)
        self.colors, self.squirrel = colors, squirrel
        self.look = HOPPER_LOOKS.setdefault((colors, squirrel), object())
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
        if not self.squirrel:
            wave = 0.0
        resting = self.rest > 0
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        crouch = 1.0 if resting else 1 - air
        c.sprite(self.look, (air, ear, wave, turn),
                 lambda k: draw_turning_hopper(k, crouch, air, ear, wave, self.colors, self.squirrel, turn * math.pi / 12),
                 (-120, -120, 120, 20), self.x, self.y - self.height, self.size)

# ---------------------------------------------------------------- chim đi trên cát

@lru_cache(maxsize=256)
def wader_wing_mesh(points: tuple, ridge: tuple, yaw: float) -> tuple:
    """Các mặt quanh sống cánh, cùng camera với thân chim trên bờ."""
    def camera(p):
        return bird_camera(p[0], -p[1], p[2], yaw, 7)

    center = camera(ridge)
    projected = tuple(camera(p) for p in points)
    faces = []
    for a, b in zip(projected, projected[1:] + projected[:1]):
        u = tuple(a[i] - center[i] for i in range(3))
        v = tuple(b[i] - center[i] for i in range(3))
        nx, ny, nz = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
        if nz < 0:
            nx, ny, nz = -nx, -ny, -nz
        length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
        light = round(clamp(0.87 + (-0.3 * nx - 0.55 * ny + 0.55 * nz) / length * 0.15, 0.6, 1.1) * 8) / 8
        faces.append(((center[2] + a[2] + b[2]) / 3, poly((center[:2], a[:2], b[:2])), light))
    return tuple(merge_mesh_faces(faces))


@lru_cache(maxsize=512)
def beast_surface_line(head: tuple, points: tuple, side: int, yaw: float) -> tuple:
    """Chiếu đường bám mặt cong và cắt các đoạn nằm sau đường chân trời."""
    sections = beast_sections(head, 20)
    pairs = tuple(zip(sections, sections[1:]))
    ends = tuple(b[0] for _, b in pairs)
    ordered = all(a[0] <= b[0] for a, b in pairs)

    def profile(x, y):
        if ordered and x == x:
            index = bisect_left(ends, x)
            if index >= len(pairs):
                return 0.01
            a, b = pairs[index]
            if a[0] > x:
                return 0.01
        else:  # Lát giảm hoặc NaN: giữ phép tìm tuần tự ban đầu.
            for a, b in pairs:
                if a[0] <= x <= b[0]:
                    break
            else:
                return 0.01
        t = (x - a[0]) / (b[0] - a[0])
        top, bottom = lerp(a[1], b[1], t), lerp(a[2], b[2], t)
        mid, radius = (top + bottom) / 2, max(0.1, (bottom - top) / 2)
        return 0.65 * radius * math.sqrt(max(0.0001, 1 - ((y - mid) / radius) ** 2))

    e = math.radians(7)
    camera = (450 * math.sin(yaw) * math.cos(e), -450 * math.sin(e), 450 * math.cos(yaw) * math.cos(e))
    vertices = []
    for x, y in points:
        depth = profile(x, y)
        normal = (-(profile(x + 0.01, y) - profile(x - 0.01, y)) / 0.02,
                  -(profile(x, y + 0.01) - profile(x, y - 0.01)) / 0.02, side)
        point = (x, y, side * depth)
        visibility = sum(normal[k] * (camera[k] - point[k]) for k in range(3))
        vertices.append((point, visibility))
    commands, drawing = [], False
    for (a, av), (b, bv) in zip(vertices, vertices[1:]):
        if av < 0 and bv < 0:
            drawing = False
            continue
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            edge = tuple(lerp(a[k], b[k], t) for k in range(3))
            if av < 0:
                a = edge
            else:
                b = edge
        if not drawing:
            commands.append(("M", *bird_camera(a[0], -a[1], a[2], yaw, 7)[:2]))
        commands.append(("L", *bird_camera(b[0], -b[1], b[2], yaw, 7)[:2]))
        drawing = bv >= 0
    return tuple(commands)


@lru_cache(maxsize=512)
def eye_surface_samples(head: tuple, center: tuple, radius: float) -> tuple:
    """Mẫu mặt đầu dùng chung cho mảng mắt hai bên và mọi góc quay."""
    sections = beast_sections(head, 10)
    pairs = tuple(zip(sections, sections[1:]))
    ends = tuple(b[0] for _, b in pairs)
    ordered = all(a[0] <= b[0] for a, b in pairs)

    def profile(x, y):
        if ordered and x == x:
            index = bisect_left(ends, x)
            if index >= len(pairs):
                return 0.01
            a, b = pairs[index]
        else:
            for a, b in pairs:
                if x <= b[0]:
                    break
            else:
                return 0.01
        t = clamp((x - a[0]) / (b[0] - a[0]))
        top, bottom = lerp(a[1], b[1], t), lerp(a[2], b[2], t)
        mid, r = (top + bottom) / 2, max(0.1, (bottom - top) / 2)
        return 0.65 * r * math.sqrt(max(0.0001, 1 - ((y - mid) / r) ** 2))

    samples = []
    for i in range(16):
        a = TAU * i / 16
        x, y = center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)
        depth = profile(x, y)
        nx = -(profile(x + 0.01, y) - profile(x - 0.01, y)) / 0.02
        ny = -(profile(x, y + 0.01) - profile(x, y - 0.01)) / 0.02
        samples.append((x, y, depth, nx, ny))
    return tuple(samples)


@lru_cache(maxsize=512)
def wader_eye_mark(head: tuple, center: tuple, side: int, yaw: float, radius: float) -> tuple:
    """Mảng mắt bám các tiết diện đầu và được cắt tại đường chân trời của mặt cong."""
    e = math.radians(7)
    camera = (450 * math.sin(yaw) * math.cos(e), -450 * math.sin(e), 450 * math.cos(yaw) * math.cos(e))
    vertices = []
    for x, y, depth, nx, ny in eye_surface_samples(head, center, radius):
        point = (x, y, side * depth)
        visibility = nx * (camera[0] - x) + ny * (camera[1] - y) + side * (camera[2] - point[2])
        vertices.append((point, visibility))
    clipped = []
    for previous, current in zip(vertices[-1:] + vertices[:-1], vertices):
        a, av = previous
        b, bv = current
        if (av >= 0) != (bv >= 0):
            t = av / (av - bv)
            clipped.append(tuple(lerp(a[k], b[k], t) for k in range(3)))
        if bv >= 0:
            clipped.append(b)
    return poly([bird_camera(x, -y, z, yaw, 7)[:2] for x, y, z in clipped]) if len(clipped) >= 3 else ()


def draw_turning_wader(c: Canvas, sp: dict, step: float, peck: float, moving: float, yaw: float) -> None:
    """Chim chạy trên cát: chân, thân, cánh và đầu chiếu trong cùng camera khi quay."""
    leg, hip = sp["leg"], (0.0, -sp["leg"])

    def transform(point):
        x, y = rot(point, peck * 28)
        return x + hip[0], y + hip[1]

    def project(point, z=0):
        return bird_camera(point[0], -point[1], z, yaw, 7)

    legs = []
    for i, side in ((0.5, -1), (0.0, 1)):
        swing = math.sin((step + i) * TAU) * moving
        foot = (swing * leg * 0.45, -max(0.0, math.cos((step + i) * TAU)) * leg * 0.25 * moving)
        knee, foot = ik(hip, foot, leg * 0.55, leg * 0.55, forward=False)
        spine = tuple((point[0], point[1], side * 4) for point in (hip, knee, foot))
        projected = [project(point, side * 4) for point in (hip, knee, foot)]
        toes = [project((foot[0] + dx, foot[1] + dy), side * 4 + dz)[:2]
                for dx, dy, dz in ((5, 0, -2), (7, 0, 0), (5, 0, 2))]
        legs.append((projected[0][2], side, spine, projected[-1], toes))
    for _, side, spine, foot, toes in sorted(legs, key=lambda item: item[0]):
        color = shade(sp["legs"], -0.25) if side * math.cos(yaw) < -0.1 else sp["legs"]
        mesh = turning_trunk_mesh(spine, (3.2, 2.7, 1.8), yaw)
        c.fill(tuple(cmd for face, _ in mesh for cmd in face), color)
        for face, light in mesh:
            c.fill(face, shade(color, (0.45 - light) * 0.25))
        width = 1.3 * 450 / (450 - foot[2])
        c.stroke(tuple(cmd for toe in toes for cmd in poly((foot[:2], toe), False)), color, width)

    def draw_folded_wing(side):
        wing3 = tuple((*transform(point), side * depth) for point, depth in
                      (((14, -18), 5), ((-12, -18), 8), ((-44, -8), 5), ((-20, -4), 8), ((8, -8), 8)))
        wing = [project(point[:2], point[2])[:2] for point in wing3]
        outline = blob(wing)
        tone = shade(sp["wing"], -0.08 * (1 - abs(math.cos(yaw))))
        c.fill(outline, Linear(*wing[0], *wing[3], ((0, shade(tone, 0.14)), (0.55, tone), (1, shade(tone, -0.2)))))
        c.save()
        c.clip(outline)
        ridge = (*transform((-10, -12)), side * 12)
        for face, light in wader_wing_mesh(wing3, ridge, yaw):
            c.fill(face, shade(tone, light - 1))
        feathers = []
        for t in (0.18, 0.36, 0.54, 0.72, 0.9):
            root = tuple(lerp(wing3[0][i], wing3[1][i], t) for i in range(3))
            end = tuple(lerp(wing3[4][i], wing3[2][i], t) for i in range(3))
            mid = tuple(lerp(root[i], end[i], 0.45) for i in range(3))
            feathers.extend(poly((project(mid[:2], mid[2])[:2], project(end[:2], end[2])[:2]), False))
        c.stroke(tuple(feathers), fade(shade(tone, -0.45), 115), 0.65)
        c.restore()
        if sp.get("tip"):
            tip = ((-30, -10), (-56, -6), (-40, -2))
            c.fill(blob([project(transform(point), side * 7)[:2] for point in tip]), sp["tip"])

    side = 1 if math.cos(yaw) >= 0 else -1
    draw_folded_wing(-side)
    body_points = ((30, -12), (14, -22), (-14, -20), (-40, -10), (-54, -4), (-36, 4), (-6, 8), (22, 4))
    body = tuple(transform(point) for point in body_points)
    body_mesh = turning_beast_mesh(body, yaw, "", 10, 10)
    c.fill(tuple(cmd for shape, _, _ in body_mesh for cmd in shape), sp["back"])
    for shape, band, _ in body_mesh:
        c.fill(shape, mix(sp["back"], sp["belly"], band))
    draw_folded_wing(side)

    hx, hy = 30 + peck * 6, -26 + peck * 10
    neck = tuple(transform(point) for point in ((16, -14), (hx - 5, hy - 3), (hx + 2, hy + 4), (20, -5)))
    neck_mesh = turning_beast_mesh(neck, yaw, "", 10, 10)
    c.fill(tuple(cmd for shape, _, _ in neck_mesh for cmd in shape), sp["back"])
    for shape, band, _ in neck_mesh:
        c.fill(shape, mix(sp["back"], sp["belly"], band))
    head = tuple(transform((hx + dx, hy + dy)) for dx, dy in
                 ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6)))
    head_mesh = turning_beast_mesh(head, yaw, "", 10, 10)
    c.fill(tuple(cmd for shape, _, _ in head_mesh for cmd in shape), sp.get("head", sp["back"]))
    for shape, band, _ in head_mesh:
        c.fill(shape, mix(sp.get("head", sp["back"]), sp["belly"], band))
    # Mỏ có bốn mặt quanh trục, cùng cúi theo đầu; sắp theo độ sâu để hai phía không đè sai khi quay.
    upper = project(transform((hx + 6, hy - 2)))
    lower = project(transform((hx + 6, hy + 2)))
    left = project(transform((hx + 6, hy)), -2)
    right = project(transform((hx + 6, hy)), 2)
    tip = project(transform((hx + 6 + sp["bill"], hy + 1)))
    bill_faces = (((upper, left, tip), 0.12), ((upper, tip, right), 0.04),
                  ((lower, tip, left), -0.18), ((lower, right, tip), -0.1))
    for face, light in sorted(bill_faces, key=lambda item: sum(point[2] for point in item[0]) / 3):
        c.fill(poly([point[:2] for point in face]), shade(sp["beak"], light))
    eye_center = transform((hx + 2, hy - 2))
    for side in (-1, 1):
        for radius, color in ((1.8, (250, 248, 240)), (1.05, (25, 18, 12)), (0.35, (255, 255, 255))):
            mark = wader_eye_mark(head, eye_center, side, yaw, radius)
            if mark:
                c.fill(mark, color)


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
        turn = round((1 - clamp(self.face, -1, 1)) * 6)
        c.sprite(self, (q, peck, move, turn), lambda k: draw_turning_wader(k, self.sp, q / 12, peck, move,
                                                                           turn * math.pi / 12),
                 (-72, -self.sp["leg"] - 48, 72, 14), self.x, self.y, self.size)


@lru_cache(maxsize=16)
def crab_shell(yaw: float) -> tuple:
    return turning_ellipsoid((0, -19, 0), (28, 12, 19), yaw)


@lru_cache(maxsize=128)
def crab_palm(center: tuple, yaw: float) -> tuple:
    """Gộp các tứ giác kề nhau cùng ánh sáng để giảm số đoạn đường GDI+."""
    return tuple((merge_quad_strips(shape), light, seam)
                 for shape, light, seam in turning_ellipsoid(center, (8, 9, 6), yaw))


@lru_cache(maxsize=32)
def crab_eye(center: tuple, yaw: float) -> tuple:
    """Gộp các mặt kề cùng màu của nhãn cầu trước khi vẽ."""
    return tuple((merge_quad_strips(shape), light, seam)
                 for shape, light, seam in turning_ellipsoid(center, (2.6, 2.6, 2.6), yaw))


@lru_cache(maxsize=128)
def crab_pincer_mesh(points: tuple, widths: tuple, yaw: float) -> tuple:
    """Các đốt ngón càng là ống thuôn, quay cùng mai trước khi chiếu."""
    rows, sides = [], 8
    for i, (x, y, z) in enumerate(points):
        a, b = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1
        rows.append([fish_turn_point((x - dy / length * widths[i] * 0.5 * math.sin(TAU * j / sides),
                                      y + dx / length * widths[i] * 0.5 * math.sin(TAU * j / sides),
                                      z + widths[i] * 0.5 * math.cos(TAU * j / sides)), yaw)
                     for j in range(sides)])
    groups = {}
    for i in range(len(rows) - 1):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            a = tuple(points[1][k] - points[0][k] for k in range(3))
            b = tuple(points[3][k] - points[0][k] for k in range(3))
            normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
            cx, cy, cz = (sum(p[k] for p in points) / 4 for k in range(3))
            if normal[0] * -cx + normal[1] * -cy + normal[2] * (220 - cz) <= 0:
                continue
            norm = math.sqrt(sum(value * value for value in normal)) or 1
            light = round(clamp(0.72 + (-0.3 * normal[0] - 0.6 * normal[1] + 0.8 * normal[2]) / norm * 0.25,
                                0.35, 1.1) * 8) / 8
            groups.setdefault(light, []).extend(poly([fish_project(p) for p in points]))
    return tuple((tuple(shape), light) for light, shape in groups.items())


def draw_crab(c: Canvas, step: float, wave: float, yaw: float = 0.0) -> None:
    """Cua đi ngang: mai, chân và càng cùng quay trong không gian."""
    shell, dark = (214, 78, 38), (150, 44, 20)
    def project(point):
        p = fish_turn_point(point, yaw)
        return fish_project(p), p[2]

    limbs = []
    for s in (-1, 1):
        for i in range(4):
            lift = max(0.0, math.sin((step + i * 0.25 + (s > 0) * 0.5) * TAU)) * 6
            z = (i - 1.5) * 8
            spine = ((s * 19, -17, z), (s * (31 + i * 2), -23 - lift, z * 1.35),
                     (s * (40 + i * 3), -lift * 0.3, z * 1.6))
            points = [project(p) for p in spine]
            limbs.append((sum(p[1] for p in points) / 3, [p[0] for p in points], i, spine))

    def leg(item):
        _, points, i, spine = item
        color = shade(dark, -0.06 * i)
        c.stroke(poly(points, False), color, 3.2)
        for face, light in crab_pincer_mesh(spine, (3.2, 3.0, 1.5), yaw):
            c.fill(face, shade(color, light - 1))

    def claw(s, amount):
        base_y = -42 - 10 * amount
        arm = ((s * 16, -20, 13), (s * 30, -30 - 8 * amount, 22), (s * 30, base_y, 24))
        c.stroke(poly([project(p)[0] for p in arm], False), dark, 5)
        for face, light in crab_pincer_mesh(arm, (5, 5, 4), yaw):
            c.fill(face, shade(shell, light - 1))
        palm = crab_palm((s * 30, base_y - 6, 24), yaw)
        c.fill(tuple(cmd for face, _, _ in palm for cmd in face), dark)
        for face, light, _ in palm:
            c.fill(face, shade(shell, light - 1))
        fingers = (((s * 25, base_y - 10, 24), (s * 23, base_y - 17, 24), (s * 25, base_y - 24, 24)),
                   ((s * 31, base_y - 12, 24), (s * 36, base_y - 17 - 2 * amount, 24),
                    (s * 37, base_y - 22 - 4 * amount, 24)))
        for finger in fingers:
            parts = crab_pincer_mesh(finger, (6, 4, 0.7), yaw)
            c.fill(tuple(cmd for face, _ in parts for cmd in face), dark)
            for face, light in parts:
                c.fill(face, shade(shell, light - 1))

    def eye_stalk(side):
        base, tip = (side * 6, -29, 12), (side * 8, -40, 14)
        c.stroke(poly([project(base)[0], project(tip)[0]], False), dark, 2.2)
        for face, light in crab_pincer_mesh((base, tip), (2.2, 2.4), yaw):
            c.fill(face, shade(shell, light - 1.15))
        eye = crab_eye(tip, yaw)
        c.fill(tuple(cmd for face, _, _ in eye for cmd in face), (20, 14, 12))
        for face, light, _ in eye:
            c.fill(face, shade((31, 23, 20), (light - 1) * 0.55))
        cx, cy, cz = fish_turn_point(tip, yaw)
        highlight = fish_project((cx - 0.7, cy - 0.8, cz + 2.35))
        scale = 220 / (220 - cz - 2.35)
        c.oval(*highlight, 0.55 * scale, 0.55 * scale, (255, 237, 214))

    eyes = [(fish_turn_point((s * 8, -40, 14), yaw)[2], s) for s in (-1, 1)]
    claws = [(s, wave if s > 0 else 0.3 * wave) for s in (-1, 1)]
    for s, amount in claws:
        if fish_turn_point((s * 30, -48 - 10 * amount, 24), yaw)[2] < 0:
            claw(s, amount)
    limbs.sort(key=lambda item: item[0])
    for item in limbs:
        if item[0] < 0:
            leg(item)
    for depth, side in sorted(eyes):
        if depth < 0:
            eye_stalk(side)
    mesh = crab_shell(yaw)
    c.fill(tuple(cmd for face, _, _ in mesh for cmd in face), dark)
    for face, light, _ in mesh:
        c.fill(face, shade(shell, light - 1))
    # Những chấm sáng nằm trên mặt cong mai, dịch chuyển theo góc nhìn.
    marks = []
    for x, y in ((-17, -21), (-10, -25), (-4, -22), (3, -26), (10, -22), (17, -20)):
        z = 19 * math.sqrt(max(0, 1 - (x / 28) ** 2 - ((y + 19) / 12) ** 2))
        point, _ = project((x, y, z))
        marks.append((point[0], point[1], 0.9, 0.65))
    c.fill(ellipses(marks), fade(shade(shell, 0.55), 150))
    for item in limbs:
        if item[0] >= 0:
            leg(item)
    for s, amount in claws:
        if fish_turn_point((s * 30, -48 - 10 * amount, 24), yaw)[2] >= 0:
            claw(s, amount)
    for depth, side in sorted(eyes):
        if depth >= 0:
            eye_stalk(side)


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
        turn = round(math.sin(self.t * 0.7 + self.seed) * 2)
        c.sprite(self, (q, wave, turn), lambda k: draw_crab(k, q / 12, wave, turn * math.pi / 18),
                 (-70, -100, 70, 12), self.x, self.y, self.size)


# ---------------------------------------------------------------- cảnh

def cloud_shape(x: float, y: float, w: float, h: float, rng: random.Random) -> tuple:
    items, n = [], max(4, int(w / (h * 0.7)))
    for i in range(n):
        t = i / (n - 1)
        r = h * (0.45 + 0.55 * math.sin(math.pi * t)) * rng.uniform(0.8, 1.1)
        items.append((x + t * w, y - r * 0.55, r, r * 0.8))
    items.append((x + w * 0.5, y - h * 0.1, w * 0.55, h * 0.35))
    return ellipses(items)


def cloud_puffs(shape: tuple, width: float, height: float) -> tuple:
    """Xếp các khối mây theo chiều sâu rồi chiếu về mặt phẳng ảnh."""
    puffs = []
    for i, (_, x, y, rx, ry) in enumerate(shape[:-1]):
        z = height * (((i * 7) % 11) / 10 - 0.5)
        scale = 200 / (200 - z)
        puffs.append((z, width / 2 + (x - width / 2) * scale, y * scale, rx * scale, ry * scale))
    return tuple(sorted(puffs))


class Cloud:
    def __init__(self, scene: Scene, rng: random.Random, y: float, h: float, speed: float, alpha: int):
        self.x, self.y, self.h, self.speed, self.alpha = rng.uniform(-40, scene.w), y, h, speed, alpha
        self.w = h * rng.uniform(2.5, 5)
        outline = cloud_shape(0, 0, self.w, h, rng)
        self.puffs = cloud_puffs(outline, self.w, self.h)
        self.shape = ellipses((x, y, rx, ry) for _, x, y, rx, ry in self.puffs) + outline[-1:]

    def update(self, dt, scene):
        self.x += self.speed * dt
        if self.x > scene.w + 10:
            self.x = -self.w - 10

    def draw(self, c, lit=(255, 255, 255), dark=(196, 206, 222)):
        paint = Linear(0, -self.h * 1.2, 0, self.h * 0.4, ((0, fade(lit, self.alpha)), (0.55, fade(lit, self.alpha)),
                                                          (1, fade(dark, self.alpha))))
        def render(k):
            k.fill(self.shape, paint)
            k.save()
            k.clip(self.shape)
            for _, x, y, rx, ry in self.puffs:
                shadow_color = shade(dark, -0.28)
                k.oval(x, y + ry * 0.35, rx, ry * 0.75,
                       Radial(x, y + ry * 0.35, rx, ry * 0.75,
                              ((0, fade(shadow_color, round(self.alpha * 0.32))), (1, fade(shadow_color, 0)))))
                k.oval(x - rx * 0.12, y - ry * 0.18, rx * 0.9, ry * 0.9,
                       Radial(x - rx * 0.25, y - ry * 0.35, rx * 0.9, ry * 0.9,
                              ((0, fade(lit, round(self.alpha * 0.24))), (1, fade(lit, 0)))))
            k.restore()
        c.sprite(self, (lit, dark), render,
                 (-self.h * 1.2, -self.h * 1.6, self.w + self.h * 1.2, self.h * 0.7), self.x, self.y)


class Scene:
    """Một cảnh: nền tĩnh (vẽ một lần vào ảnh đệm), lớp động phía sau, các con vật, lớp động phía trước."""

    name = ""
    haze = (200, 210, 220)
    fog = 0.5
    view = 28.0  # góc nhìn chim bay: dương = nhìn từ trên xuống, âm = ngước lên trời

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


@lru_cache(maxsize=24)
def anemone_tentacles(phase: float) -> tuple:
    """Các xúc tu phân bố quanh gốc, chiếu phối cảnh và xếp từ xa đến gần."""
    tentacles = []
    for i in range(14):
        angle = TAU * i / 14
        dx, dz = math.cos(angle), math.sin(angle)
        sway = 3 * math.sin(phase + i * 0.6)
        points, widths = [], []
        for j in range(4):
            t = j / 3
            z = (5 + 4 * t) * dz + 1.2 * math.sin(phase + i + t) * t
            x = (8 + 7 * t) * dx + sway * t * t
            y = -7 - 15 * t + 4 * abs(dx) * t + 0.25 * z
            points.append(fish_project((x, y, z)))
            widths.append((2.8 - 0.4 * t) * 220 / (220 - z))
        tentacles.append((dz, tuple(points), tuple(widths)))
    return tuple(sorted(tentacles, key=lambda item: item[0]))


@lru_cache(maxsize=9)
def scallop_shell_mesh(yaw: float) -> tuple:
    """Mặt vỏ sò lồi, gờ tỏa từ bản lề; camera nhìn hơi từ trên xuống."""
    sectors, rings = 16, 4
    cy, sy = math.cos(yaw), math.sin(yaw)
    rows = []
    for i in range(rings + 1):
        radius = i / rings
        row = []
        for j in range(sectors + 1):
            angle = -math.pi / 2 + math.pi * j / sectors
            x, y = 1.2 * radius * math.sin(angle), -1.12 * radius * math.cos(angle)
            z = 0.38 * math.sin(math.pi * radius * 0.85) * (0.75 + 0.25 * math.cos(12 * angle))
            row.append((x * cy - z * sy, y + 0.25 * z, x * sy + z * cy))
        rows.append(row)

    def project(point):
        x, y, z = point
        scale = 6 / (6 - z)
        return x * scale, y * scale

    groups = {}
    for i in range(rings):
        for j in range(sectors):
            a, b, d, e = rows[i][j], rows[i + 1][j], rows[i + 1][j + 1], rows[i][j + 1]
            ux, uy, uz = (b[k] - a[k] for k in range(3))
            vx, vy, vz = (d[k] - a[k] for k in range(3))
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
            light = round(clamp(0.8 + (-0.35 * nx - 0.4 * ny + 0.8 * nz) / length * 0.25, 0.45, 1.1) * 8) / 8
            groups.setdefault(light, []).extend(poly([project(p) for p in (a, b, d, e)]))
    rim = tuple(project(p) for p in rows[-1])
    outline = poly((project(rows[0][0]), *rim))
    ribs = tuple(poly([project(rows[i][j]) for i in range(rings + 1)], False) for j in range(1, sectors, 2))
    return outline, tuple((tuple(shape), light) for light, shape in groups.items()), ribs


class Ocean(Scene):
    name = "ocean"
    haze = (24, 104, 150)
    fog = 0.75

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        light_rng = random.Random(self.seed + 3)
        self.caustics = [(light_rng.uniform(0, w), light_rng.uniform(8, 76), light_rng.uniform(0, TAU),
                          light_rng.uniform(3, 9)) for _ in range(int(w / 180) + 2)]
        self.kelp = [[rng.uniform(0, w), rng.uniform(40, 75), rng.uniform(0, TAU), rng.uniform(3, 5.5),
                      rng.choice(((70, 120, 40), (96, 128, 44), (52, 104, 52))), rng.random() < 0.35]
                     for _ in range(int(w / 110))]
        self.anemones = [[rng.uniform(60, w - 60), rng.choice(((236, 120, 170), (190, 120, 230), (250, 160, 110)))]
                         for _ in range(max(1, n))]
        self.anemone_owners = {}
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
        self.creatures.append(Swimmer(self, "dolphin", rng.uniform(0.3, 0.45), 58, rng.uniform(30, 44), 34, 2 + n))
        self.creatures.append(Swimmer(self, "shark", rng.uniform(0.6, 0.8), 64, rng.uniform(38, 56), 15))
        self.creatures.append(Swimmer(self, "manta", rng.uniform(0.4, 0.6), 52, rng.uniform(26, 44), 11))
        for kelp in rng.sample(self.kelp, min(len(self.kelp), n)):
            self.creatures.append(Seahorse(self, 0.15, 30, kelp[0] + rng.uniform(-8, 8), rng.uniform(70, 80)))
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
        for _ in range(int(w / 250) + 1):
            center = rng.uniform(0, w)
            for _ in range(rng.randint(2, 3)):
                x, h = center + rng.uniform(-20, 20), rng.uniform(10, 27)
                color = rng.choice(((214, 92, 120), (236, 140, 70), (170, 90, 200), (224, 165, 116), (154, 110, 186)))
                self.coral(c, x, 90, h, color, rng, 4)
        # Cụm bọt biển nhỏ và miệng ống làm đáy rạn phong phú hơn; nằm trong nền đệm tĩnh.
        for _ in range(int(w / 190) + 1):
            x, y = rng.uniform(0, w), rng.uniform(88, 96)
            color = rng.choice(((187, 124, 98), (184, 161, 104), (150, 126, 166)))
            c.oval(x + 1, y + 0.5, 7, 1.5, (30, 40, 35, 70))
            for dx, h in ((-3, 6), (0, 9), (3, 5)):
                c.save()
                c.translate(x + dx, y)
                for face, light in sponge_tube_mesh(h):
                    c.fill(face, shade(color, light - 1))
                c.restore()
                c.oval(x + dx, y - h, 2.5, 1.3, shade(color, 0.18))
                c.oval(x + dx, y - h, 1.6, 0.7, shade(color, -0.55))
                c.oval(x + dx - 0.8, y - h * 0.48, 0.32, 0.45, fade(shade(color, 0.35), 145))
        for x, width, slant, ph in self.rays:  # tia nắng xuyên nước
            a = 30 + 14 * math.sin(ph)
            c.fill(poly([(x - width / 2, -2), (x + width / 2, -2), (x + width * 1.4 + slant, 100), (x - width * 0.6 + slant, 100)]),
                   Linear(0, 0, 0, 100, ((0, (230, 250, 255, round(a))), (1, (230, 250, 255, 0)))))
        for _ in range(int(w / 260) + 1):
            x, r = rng.uniform(0, w), rng.uniform(5, 8)
            # Vỏ sò lồi, có các gờ nổi hướng tâm; nằm trong nền đệm tĩnh.
            y = 92
            c.oval(x + r * 0.1, y + 0.8, r * 1.35, r * 0.28, (24, 36, 34, 85))
            yaw = round(math.sin(x) * 4) * 0.12
            outline, faces, ribs = scallop_shell_mesh(yaw)
            c.save()
            c.translate(x, y)
            c.scale(r, r)
            c.fill(outline, (190, 158, 91))
            for shape, light in faces:
                c.fill(shape, shade((190, 158, 91), light - 1))
            for rib in ribs:
                c.stroke(rib, (105, 80, 45, 110), 0.06)
            c.stroke(outline, (245, 220, 166, 150), 0.06)
            c.restore()
        for _ in range(int(w / 300) + 1):
            x, y, r = rng.uniform(0, w), rng.uniform(91, 96), rng.uniform(4, 7)
            angle = rng.uniform(0, TAU)
            color = rng.choice(((214, 112, 74), (224, 155, 95), (188, 113, 140)))
            c.oval(x + 0.8, y + 1, r * 0.95, r * 0.35, (30, 40, 35, 70))
            outline, side, faces = starfish_mesh(angle)
            c.save()
            c.translate(x, y)
            c.scale(r, r)
            c.fill(side, shade(color, -0.32))
            c.fill(outline, color)
            for shape, light in faces:
                c.fill(shape, shade(color, light - 1))
            c.oval(-0.08, -0.25, 0.10, 0.07, fade(shade(color, 0.65), 180))
            c.restore()

    def coral(self, c, x, y, h, color, rng, depth):
        c.save()
        c.translate(x, y)
        for face, light in coral_mesh(h, rng, depth):
            c.fill(face, shade(color, light - 1))
        c.restore()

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
        bands = [[] for _ in range(5)]
        for x, y, phase, width in self.caustics:
            intensity = (0.5 + 0.5 * math.sin(t * 0.8 + phase)) ** 2
            bands[round(intensity * 4)].append((x + 3 * math.sin(t * 0.3 + phase), y, width, 0.35))
        for level, spots in enumerate(bands[1:], 1):
            if spots:
                c.fill(ellipses(spots), (194, 241, 245, level * 12))
        for i in range(int(self.w / 150)):
            x = (i * 150 + 40 * math.sin(t * 0.3 + i)) % self.w
            c.oval(x, 92 + 3 * math.sin(i * 1.7), 9 + 3 * math.sin(t + i), 1.6, (230, 250, 230, 40))
        for kelp in self.kelp:
            if not kelp[5]:
                self.draw_kelp(c, kelp)
        for anemone in self.anemones:
            q = quant(self.t * 1.1, 24)
            owner = self.anemone_owners.setdefault(anemone[1], anemone[1])
            c.sprite(owner, q, lambda k, a=anemone, q=q: self.paint_anemone(k, a[1], q * TAU / 24), (-24, -32, 24, 2),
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
        widths = tuple(width * (1.1 - 0.7 * i / (n - 1)) for i in range(n))
        c.fill(ribbon(pts, widths),
               Linear(-width, 0, width, 0, ((0, shade(color, -0.25)), (0.5, color), (1, shade(color, 0.15)))))
        for face, light in tube_mesh(tuple(pts), widths):
            c.fill(face, shade(color, light - 1))
        for i in range(1, n):
            px_, py_ = pts[i]
            s = 1 if i % 2 else -1
            reach = width * (3.2 - 0.7 * i / (n - 1))
            leaves = kelp_leaf_faces(reach, 0.35 + 0.25 * math.sin(sway + i), s)
            c.save()
            c.translate(px_, py_)
            for leaf, light in zip(leaves, (0.24, -0.12)):
                c.fill(leaf, fade(shade(color, light), 225))
            c.restore()

    def paint_anemone(self, c, color, phase):
        def draw_tentacle(points, widths):
            c.fill(ribbon(points, widths), shade(color, -0.2))
            for face, light in tube_mesh(points, widths):
                c.fill(face, shade(color, light - 0.85))
            x, y = points[-1]
            c.oval(x, y, widths[-1] * 0.55, widths[-1] * 0.55, shade(color, 0.45))

        tentacles = anemone_tentacles(phase)
        for depth, points, widths in tentacles:
            if depth < 0:
                draw_tentacle(points, widths)
        c.fill(blob([(-10, 0), (-9, -8), (9, -8), (10, 0)]),
               Linear(-10, 0, 10, 0, ((0, shade(color, -0.55)), (0.5, shade(color, -0.2)),
                                      (1, shade(color, -0.45)))))
        c.oval(-3, -5, 4.5, 2.5, Radial(-3, -5, 4.5, 2.5,
                                        ((0, fade(shade(color, 0.35), 80)), (1, fade(color, 0)))))
        for depth, points, widths in tentacles:
            if depth >= 0:
                draw_tentacle(points, widths)

    def front(self, c):
        for kelp in self.kelp:
            if kelp[5]:
                self.draw_kelp(c, kelp)

        def bubbles(items):
            for x, y, r in items:
                c.oval(x, y, r, r, Radial(x - r * 0.35, y - r * 0.4, r * 1.4, r * 1.4,
                                          ((0, (245, 255, 255, 70)), (0.6, (115, 205, 240, 18)),
                                           (1, (205, 238, 255, 85)))))
            c.stroke(ellipses((x, y, r, r) for x, y, r in items), (220, 244, 255, 150), 0.5)
            c.fill(ellipses((x - r * 0.35, y - r * 0.35, r * 0.3, r * 0.3) for x, y, r in items),
                   (255, 255, 255, 200))

        group = []
        padding = 2 / getattr(c, "unit", 1.0)  # chừa hai điểm ảnh cho nét và khử răng cưa ở mọi DPI
        for x, y, r, ph in self.bubbles:
            x += math.sin(ph) * 1.5
            if any(abs(x - bx) <= r + br + padding and abs(y - by) <= r + br + padding for bx, by, br in group):
                bubbles(group)
                group = []
            group.append((x, y, r))
        if group:
            bubbles(group)


def palm_frond_mesh(angle: float) -> tuple:
    """Chiếu sống lá cong và hai hàng lá chét từ mặt phẳng 3D quanh ngọn dừa."""
    dx, dz = math.cos(angle), math.sin(angle)

    def point(t, side=0.0):
        width = 7 * math.sin(math.pi * t) * side
        return bird_camera(34 * t * dx - width * dz,
                           9 * math.sin(math.pi * t) - 8 * t * t - abs(width) * 0.3,
                           34 * t * dz + width * dx, 0, 24)[:2]

    spine = tuple(point(i / 12) for i in range(13))
    sides = []
    for side in (-1, 1):
        leaves = []
        for i in range(2, 11):
            t = i / 12
            leaves.extend(poly((point(t - 0.08), point(t + 0.08, side), point(t + 0.06))))
        sides.append(tuple(leaves))
    return tuple(sides), spine


class Shore(Scene):
    name = "shore"
    haze = (236, 222, 200)
    fog = 0.45

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.sun_x = random.Random(self.seed + 1).uniform(w * 0.2, w * 0.8)
        light_rng = random.Random(self.seed + 2)
        self.reflections = [(light_rng.uniform(-1, 1), light_rng.uniform(44, 61), light_rng.uniform(0, TAU))
                            for _ in range(int(w / 180) + 3)]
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
        self.creatures.append(Flyer(self, "pelican", rng.uniform(0.2, 0.5), 46, rng.uniform(16, 30), 28, soar=2.5))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 46), Linear(0, 0, 0, 44, ((0, (86, 150, 214)), (0.6, (162, 204, 234)), (1, (250, 226, 196)))))
        sx = rng.uniform(w * 0.2, w * 0.8)
        c.oval(sx, 30, 60, 30, Radial(sx, 30, 60, 30, ((0, (255, 250, 230, 200)), (0.25, (255, 236, 190, 90)), (1, (255, 230, 180, 0)))))
        c.oval(sx, 30, 6, 6, (255, 252, 236))
        hx = rng.uniform(0, w)
        island = blob([(hx - 120, 44), (hx - 60, 38), (hx, 33), (hx + 50, 37), (hx + 110, 44)])
        c.fill(island, Linear(hx - 100, 30, hx + 90, 46, ((0, (160, 180, 187)), (0.5, (120, 150, 170)),
                                                         (1, (94, 130, 154)))))
        c.save()
        c.clip(island)
        c.fill(blob([(hx - 72, 44), (hx - 15, 33), (hx + 14, 34), (hx + 2, 37), (hx + 35, 44)]),
               (214, 220, 213, 45))
        c.restore()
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
        for i in range(max(2, int(w / 600))):
            edge = rng.uniform(10, 60) + (i // 2) * 45
            self.palm(c, edge if i % 2 == 0 else w - edge, 90, rng)

    def palm(self, c, x, y, rng):
        pts = [(x, y), (x + 4, y - 25), (x + 12, y - 50), (x + 22, y - 72)]
        top = pts[-1]
        angles = [math.radians(angle) for angle in (20, 65, 110, 155, 200, 245, 290, 335)]

        def frond(angle):
            leaves, spine = palm_frond_mesh(angle)
            c.save()
            c.translate(*top)
            c.fill(leaves[0], (42, 100, 38))
            c.fill(leaves[1], (82, 145, 53))
            c.stroke(poly(spine, False), (124, 155, 68), 0.8)
            c.restore()

        for angle in sorted(angles, key=math.sin):
            if math.sin(angle) < 0:
                frond(angle)
        c.fill(ribbon(pts, [7, 5.5, 4.5, 3.5]), Linear(x - 4, 0, x + 6, 0, ((0, (90, 66, 40)), (1, (150, 116, 72)))))
        c.save()
        c.translate(x, y)
        for face, light in tube_mesh(((0, 0), (4, -25), (12, -50), (22, -72)), (7, 5.5, 4.5, 3.5)):
            c.fill(face, shade((132, 99, 62), light - 1))
        c.restore()
        for i in range(1, 12):
            k = i / 12
            px_, py_ = lerp(x, x + 22, k ** 1.4), lerp(y, y - 72, k)
            c.stroke(poly([(px_ - 3, py_), (px_ + 3, py_ - 1)], False), (70, 50, 30, 150), 0.8)
        for dx, dy in ((-2, 3), (2, 4), (0, 7)):
            c.oval(top[0] + dx, top[1] + dy, 2.1, 2.5,
                   Radial(top[0] + dx - 0.5, top[1] + dy - 0.7, 2.4, 2.7,
                          ((0, (130, 100, 54)), (1, (65, 55, 32)))))
        for angle in sorted(angles, key=math.sin):
            if math.sin(angle) >= 0:
                frond(angle)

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
        glints = [[] for _ in range(9)]
        for offset, y, phase in self.reflections:
            shimmer = max(0.0, math.sin(t * 1.5 + phase)) ** 2
            x = self.sun_x + offset * (5 + (y - 42) * 2.8)
            glints[round(shimmer * 8)].append((x, y, 1.4 + (y - 42) * 0.12, 0.25 + (y - 42) * 0.015))
        for level, spots in enumerate(glints[1:], 1):
            if spots:
                c.fill(ellipses(spots), (255, 237, 184, level * 20))
        run = 0.5 - 0.5 * math.cos(t * TAU / 9)
        front = [(x, 62 + run * (8 + 3 * math.sin(x * 0.01 + t * 0.2)) + math.sin(x * 0.06 + t) * 0.8)
                 for x in range(-60, int(self.w) + 120, 60)]
        c.fill(blob(front, closed=False) + (("L", front[-1][0], 60), ("L", front[0][0], 60), ("Z",)),
               Linear(0, 60, 0, 74, ((0, (120, 196, 204, 200)), (1, (200, 236, 236, 90)))))
        # Bọt thưa dần về phía biển, gom hình để chỉ tô một lần mỗi khung.
        foam = []
        for i in range(int(self.w / 15) + 1):
            x = i * 15 + 3 * math.sin(i * 2.4)
            segment = min(int((x + 60) / 60), len(front) - 2)
            a, b = front[segment], front[segment + 1]
            y = lerp(a[1], b[1], (x - a[0]) / (b[0] - a[0]))
            drift = 0.5 + 0.5 * math.sin(i * 4.2 + t * 0.8)
            foam.append((x, y - 0.4 - drift * 1.8, 2.2 + drift * 2.2, 0.3 + drift * 0.2))
        c.stroke(blob(front, closed=False), (244, 254, 250, 145), 0.9)
        c.fill(ellipses(foam), (246, 255, 252, 105))


def draw_falling_leaf(c: Canvas, color: tuple, tilt: float) -> None:
    """Chiếu hai nửa lá quanh gân giữa khi lá lật trong không gian."""
    co, si = math.cos(tilt), math.sin(tilt)
    tip, base = fish_project((-2.5, 0, 0)), fish_project((2.5, 0, 0))
    upper = fish_project((0, -1.4 * co, -1.4 * si))
    lower = fish_project((0, 1.4 * co, 1.4 * si))
    ridge = fish_project((0, 0, 0.35))
    c.fill(blob((tip, upper, base, ridge)), shade(color, -0.18 + 0.12 * co))
    c.fill(blob((tip, ridge, base, lower)), shade(color, 0.08 + 0.12 * co))
    c.stroke(poly((tip, base), False), fade(shade(color, 0.45), 150), 0.28)


@lru_cache(maxsize=8)
def fern_fronds(yaw: float) -> tuple:
    """Bảy tàu dương xỉ với sống cong và hai hàng lá chét trong không gian."""
    fronds = []
    for index in range(7):
        angle = TAU * index / 7
        dx, dz = math.cos(angle), math.sin(angle)

        def point(t):
            return (11 * dx * t, 5.5 * t + 3.2 * math.sin(math.pi * t), 11 * dz * t)

        def project(p):
            return bird_camera(*p, yaw, 25)[:2]

        stem = blob([project(point(i / 8)) for i in range(9)], closed=False)
        halves = [[], []]
        for i in range(7):
            t = 0.18 + i * 0.105
            x, h, z = point(t)
            length = 3.4 * math.sin(math.pi * t) ** 0.8
            for side in (-1, 1):
                tip = (x - dz * side * length + dx * length * 0.35,
                       h - length * 0.24, z + dx * side * length + dz * length * 0.35)
                middle = tuple((a + b) / 2 for a, b in zip((x, h, z), tip))
                ridge = (middle[0], middle[1] + 0.3, middle[2])
                edges = [(middle[0] + dx * length * sign * 0.24, middle[1],
                          middle[2] + dz * length * sign * 0.24) for sign in (-1, 1)]
                for half, edge in zip(halves, edges):
                    half.extend(poly([project(p) for p in ((x, h, z), edge, tip, ridge)]))
        depth = bird_camera(*point(0.65), yaw, 25)[2]
        fronds.append((depth, stem, tuple(halves[0]), tuple(halves[1])))
    return tuple(sorted(fronds, key=lambda frond: frond[0]))


class Forest(Scene):
    name = "forest"
    haze = (170, 196, 176)
    fog = 0.6

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.leaves = [[rng.uniform(0, w), rng.uniform(-10, 100), rng.uniform(0, TAU), rng.choice(((200, 140, 40), (170, 90, 30), (130, 150, 50)))]
                       for _ in range(int(w / 150))]
        self.shafts = [(rng.uniform(0, w), rng.uniform(12, 30), rng.uniform(0, TAU)) for _ in range(int(w / 220) + 1)]
        for i in range(n):
            z = rng.uniform(0.05, 0.5)
            self.creatures.append(Beast(self, "deer", z, 42, lerp(97, 84, z), coat={"antlers": True} if i == 0 else None))
        z = rng.uniform(0, 0.5)
        self.creatures.append(Beast(self, "fox", z, 30, lerp(97, 84, z)))
        for _ in range(n + 1):
            z = rng.uniform(0, 0.6)
            self.creatures.append(Hopper(self, z, 18, lerp(97, 83, z), 22, ((150, 120, 92), (230, 220, 206), (40, 30, 30))))
        z = rng.uniform(0, 0.4)
        self.creatures.append(Hopper(self, z, 16, lerp(97, 84, z), 32, ((170, 84, 36), (236, 214, 190), (30, 20, 16)), squirrel=True))
        for _ in range(n + 1):
            self.creatures.append(Butterfly(self, rng.uniform(0, 0.5), 11, 40, 80))
        self.creatures.append(Flyer(self, "sparrow", 0.3, 16, rng.uniform(20, 40), 50, soar=0.2))
        for kind, size, near, far in (("wolf", 34, 0.3, 0.6), ("boar", 38, 0.1, 0.5), ("bear", 46, 0.35, 0.6)):
            z = rng.uniform(near, far)
            self.creatures.append(Beast(self, kind, z, size, lerp(97, 84, z)))
        self.creatures.append(Flyer(self, "owl", rng.uniform(0.2, 0.5), 24, rng.uniform(22, 40), 30, soar=1.5))
        self.fireflies = [(rng.uniform(0, w), rng.uniform(35, 82), rng.uniform(0, TAU), rng.uniform(0.6, 1.2))
                          for _ in range(int(w / 220) + 1)]

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 100, ((0, (196, 222, 196)), (0.5, (146, 182, 148)), (1, (90, 120, 80)))))
        # Nhìn từ mặt đất: tán lá khép kín ở mép trên, thân cây lộ ra, càng xa càng mờ trong sương.
        roots = []
        layers = (((168, 196, 170), (150, 182, 150), 2.5, 22, 30), ((128, 160, 124), (96, 136, 90), 4.5, 34, 22),
                  ((84, 70, 52), (52, 92, 50), 8, 58, 14))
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
                    roots.append((x + lean * 0.9, tw, trunk_tone))
                    c.save()
                    c.translate(x, 0)
                    for side, base_y in ((-1, 30 + 4 * math.sin(x * 0.09)), (1, 38 + 4 * math.cos(x * 0.07))):
                        branch = ((lean * base_y / 92, base_y),
                                  (side * tw * 0.9, base_y - 8), (side * tw * 2.1, base_y - 17))
                        branch_widths = (tw * 0.52, tw * 0.3, tw * 0.1)
                        c.fill(ribbon(branch, branch_widths), shade(trunk_tone, -0.22))
                        for face, light in tube_mesh(branch, branch_widths):
                            c.fill(face, shade(trunk_tone, light - 1))
                    for face, light in tube_mesh(((0, 0), (lean, 92)), (tw * 0.8, tw * 1.2)):
                        c.fill(face, shade(trunk_tone, light - 1))
                    c.restore()
                    for _ in range(9):
                        y = rng.uniform(canopy, 88)
                        c.stroke(poly([(x - tw * 0.3, y), (x + tw * 0.2, y + rng.uniform(1, 4))], False),
                                 fade(shade(trunk_tone, -0.4), 120), 0.7)
                    crowns.append((x + rng.uniform(-6, 6), canopy * 0.8, tw * 2.2, canopy * 0.5))
                x += gap * rng.uniform(0.4, 1.9)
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
        for x, tw, tone in roots:
            # Đặt rễ theo đường đất thay vì một cao độ cố định.
            index = max(0, min(len(ground) - 2, int((x + 30) / 30)))
            left, right = ground[index], ground[index + 1]
            y = lerp(left[1], right[1], clamp((x - left[0]) / (right[0] - left[0]), 0, 1))
            c.oval(x, y + 2, tw * 1.45, 1.6, (42, 47, 29, 90))
            c.fill(blob([(x - tw * 0.48, y - 2), (x + tw * 0.48, y - 2),
                         (x + tw * 0.75, y + 1), (x + tw * 1.3, y + 3),
                         (x + tw * 0.2, y + 2), (x - tw * 0.25, y + 2),
                         (x - tw * 1.35, y + 3), (x - tw * 0.75, y + 1)]),
                   Linear(x - tw, y, x + tw, y, ((0, shade(tone, -0.3)), (0.55, shade(tone, 0.1)),
                                                  (1, shade(tone, -0.2)))))
            # Hai rễ thuôn nổi trên đất, nối gốc với đầu rễ thay vì chỉ tô bóng phẳng.
            c.save()
            c.translate(x, y)
            for side in (-1, 1):
                spine = ((0, -1.5), (side * tw * 0.52, 0.2), (side * tw * 1.3, 3))
                for face, light in tube_mesh(spine, (tw * 0.42, tw * 0.31, 0.15)):
                    c.fill(face, shade(tone, light - 1))
            c.restore()
        for _ in range(int(w / 5)):
            x, y = rng.uniform(0, w), rng.uniform(84, 101)
            c.stroke(poly([(x, y), (x + rng.uniform(-2, 2), y - rng.uniform(2, 6))], False),
                     rng.choice(((80, 120, 50), (110, 140, 60), (60, 96, 44))), 0.8)
        for _ in range(int(w / 200) + 1):
            x, y = rng.uniform(0, w), rng.uniform(88, 98)
            c.stroke(poly([(x, y), (x, y - 4)], False), (236, 226, 210), 1.6)
            c.fill(blob([(x - 4, y - 3.5), (x, y - 7), (x + 4, y - 3.5)]), Linear(x, y - 7, x, y - 3, ((0, (210, 50, 40)), (1, (150, 30, 24)))))
            c.save()
            c.translate(x, y - 3.5)
            for face, light in jelly_mesh(4, 3.5):
                c.fill(face, shade((190, 42, 32), light - 1))
            c.restore()
            c.oval(x - 1, y - 5.5, 0.6, 0.5, (255, 255, 255))
        for _ in range(int(w / 160) + 1):
            x, y = rng.uniform(0, w), rng.uniform(90, 100)
            yaw = round(math.sin(x) * 2) * math.pi / 8
            c.save()
            c.translate(x, y)
            for _, stem, dark, light in fern_fronds(yaw):
                c.stroke(stem, (62, 105, 42), 0.6)
                c.fill(dark, (49, 96, 37))
                c.fill(light, (77, 127, 50))
            c.restore()
        for _ in range(int(w / 90) + 1):
            x, y = rng.uniform(0, w), rng.uniform(88, 99)
            h = rng.uniform(3, 6)
            c.stroke(poly([(x, y), (x + 0.5, y - h)], False), (66, 112, 48), 0.6)
            tone = rng.choice(((245, 222, 184), (235, 190, 155), (222, 205, 232)))
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                c.oval(x + dx + 0.5, y - h + dy, 0.8, 0.8, tone)
            c.oval(x + 0.5, y - h, 0.5, 0.5, (232, 183, 72))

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
        for x, y, ph, speed in self.fireflies:
            glow = max(0.0, math.sin(self.t * speed + ph)) ** 2
            if glow > 0.08:
                x += 2.5 * math.sin(self.t * 0.35 + ph)
                y += 1.8 * math.cos(self.t * 0.45 + ph)
                c.oval(x, y, 3.5, 3.5, Radial(x, y, 3.5, 3.5,
                                             ((0, (255, 245, 160, round(95 * glow))), (1, (255, 235, 120, 0)))))
                c.oval(x, y, 0.8, 0.8, (255, 251, 192, round(220 * glow)))

    def front(self, c):
        for x, y, ph, color in self.leaves:
            q = quant(ph * 0.7, 24)
            c.sprite(color, q, lambda k, color=color, q=q: draw_falling_leaf(k, color, q * TAU / 24),
                     (-4, -3, 4, 3), x, y, angle=math.degrees(ph))


class Sky(Scene):
    name = "sky"
    haze = (190, 214, 238)
    fog = 0.65
    view = -30.0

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
        for kind, size, speed, soar in (("stork", 40, 30, 2.5), ("vulture", 44, 24, 5.0), ("pigeon", 22, 60, 0.4),
                                        ("macaw", 30, 55, 0.6)):
            self.creatures.append(Flyer(self, kind, rng.uniform(0.1, 0.7), size, rng.uniform(20, 70), speed, soar=soar))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 100, ((0, (38, 98, 186)), (0.55, (104, 162, 226)), (1, (206, 228, 246)))))
        sx = rng.uniform(w * 0.15, w * 0.85)
        rays = tuple(cmd for i in (-2, -1, 0, 1, 2) for cmd in
                     poly([(sx - 1, 22), (sx + 1, 22), (sx + i * 48 + 8, 100), (sx + i * 48 - 8, 100)]))
        c.fill(rays, Linear(0, 22, 0, 100, ((0, (255, 249, 222, 32)), (1, (255, 249, 222, 0)))))
        c.oval(sx, 22, 90, 50, Radial(sx, 22, 90, 50, ((0, (255, 255, 240, 220)), (0.15, (255, 250, 220, 120)), (1, (255, 250, 220, 0)))))
        c.oval(sx, 22, 8, 8, (255, 255, 246))
        for i in range(int(w / 50) + 2):
            x = i * 50 + rng.uniform(-20, 20)
            cloud = cloud_shape(x - 30, 102, rng.uniform(60, 110), rng.uniform(10, 16), rng)
            c.fill(cloud, Linear(0, 84, 0, 102, ((0, (255, 255, 255, 230)), (1, (214, 224, 240, 240)))))
            # Những múi mây có bóng phía dưới và đỉnh sáng; cắt theo đường viền chung.
            c.save()
            c.clip(cloud)
            c.fill(ellipses((px, py + ry * 0.45, rx * 0.9, ry * 0.7) for _, px, py, rx, ry in cloud[:-1]),
                   (142, 167, 200, 35))
            c.fill(ellipses((px - rx * 0.15, py - ry * 0.28, rx * 0.65, ry * 0.48)
                            for _, px, py, rx, ry in cloud[:-1]), (255, 255, 255, 45))
            c.restore()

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
        for i in range(n + 1):
            z = rng.uniform(0.05, 0.55)
            self.creatures.append(Beast(self, "horse", z, 46, lerp(97, 82, z), coat=HORSE_COATS[i % len(HORSE_COATS)]))
        for _ in range(n):
            z = rng.uniform(0, 0.6)
            self.creatures.append(Hopper(self, z, 17, lerp(97, 82, z), 22, ((176, 150, 120), (240, 232, 220), (40, 30, 30))))
        for _ in range(n + 2):
            self.creatures.append(Butterfly(self, rng.uniform(0, 0.5), 11, 50, 88))
        self.creatures.append(Flock(self, "sparrow", 0.6, 5, 14, rng.uniform(15, 30), 60))
        for _ in range(n + 2):
            z = rng.uniform(0.2, 0.65)
            self.creatures.append(Beast(self, "sheep", z, 30, lerp(97, 82, z)))
        self.creatures.append(Flyer(self, "stork", rng.uniform(0.3, 0.6), 40, rng.uniform(16, 32), 30, soar=2.0))
        self.creatures.append(Flyer(self, "swallow", rng.uniform(0, 0.4), 18, rng.uniform(20, 50), 90, soar=0.3))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 70, ((0, (70, 140, 214)), (0.7, (160, 204, 238)), (1, (226, 238, 244)))))
        peaks = [(x, 52 - rng.uniform(0, 26) ** 1.0) for x in range(-60, int(w) + 120, 60)]
        c.fill(area(peaks, 102), Linear(0, 26, 0, 60, ((0, (150, 170, 196)), (1, (120, 146, 170)))))
        # Mỗi đoạn sống núi có hai mặt nghiêng gặp nhau ở chân núi.
        # Màu mờ giữ cảm giác xa và để tuyết phủ liên tục lên cả hai mặt.
        for (x0, y0), (x1, y1) in zip(peaks, peaks[1:]):
            ridge = (lerp(x0, x1, 0.56), 69)
            c.fill(poly([(x0, y0), (x1, y1), ridge]), (87, 111, 145, 42))
            c.fill(poly([(x0, y0), ridge, (x0, 69)]), (220, 231, 239, 38))
            c.fill(poly([(x1, y1), (x1, 69), ridge]), (77, 105, 137, 30))
        c.save()
        c.clip(area(peaks, 102))
        c.fill(rect(-1, -1, w + 2, 41), Linear(0, 26, 0, 40, ((0, (250, 252, 255, 230)), (1, (240, 246, 252, 0)))))
        c.restore()
        for tone, base, amp, step in (((126, 168, 92), 66, 8, 120), ((100, 152, 66), 74, 6, 90), ((88, 142, 56), 82, 4, 70)):
            pts = [(x, base - amp * math.sin(x * 0.004 + rng.random()) - rng.uniform(0, amp)) for x in range(-step, int(w) + 2 * step, step)]
            c.fill(area(pts, 102), Linear(0, base - amp * 2, 0, 100, ((0, shade(tone, 0.12)), (1, shade(tone, -0.12)))))
        for _ in range(int(w / 70)):
            x, y = rng.uniform(0, w), rng.uniform(60, 72)
            crowns = [(x + rng.uniform(-3, 3), y - rng.uniform(2, 6), rng.uniform(3, 5), rng.uniform(3, 5))
                      for _ in range(3)]
            c.stroke(poly([(x, y), (x, y - 5)], False), (70, 56, 40), 1.2)
            c.fill(ellipses(crowns), Radial(x - 2, y - 7, 10, 9,
                                           ((0, (113, 157, 79)), (0.55, (70, 120, 53)), (1, (39, 83, 41)))))
            c.oval(x - 2, y - 7, 1.4, 0.8, (165, 193, 116, 100))
        for _ in range(int(w / 3)):
            x, y = rng.uniform(0, w), rng.uniform(80, 101)
            c.oval(x, y, 0.7, 0.7, rng.choice(((250, 250, 250), (250, 220, 60), (230, 90, 120), (170, 120, 230))))
        for _ in range(int(w / 100) + 1):
            x, y = rng.uniform(0, w), rng.uniform(88, 98)
            height, radius = rng.uniform(4, 7), rng.uniform(1.6, 2.4)
            color = rng.choice(((255, 244, 235), (246, 186, 202), (214, 190, 240), (255, 225, 131)))
            c.oval(x + 0.5, y, radius * 1.3, radius * 0.3, (32, 70, 30, 70))
            c.stroke(blob([(x, y), (x + 0.7, y - height * 0.6), (x + 0.3, y - height)], closed=False),
                     (58, 112, 45), 0.8)
            center = (x + 0.3, y - height)
            for i in range(5):
                a = TAU * i / 5
                px, py = center[0] + math.cos(a) * radius * 0.7, center[1] + math.sin(a) * radius * 0.45
                c.oval(px, py, radius * 0.55, radius * 0.35,
                       Radial(px - radius * 0.15, py - radius * 0.1, radius, radius * 0.6,
                              ((0, shade(color, 0.35)), (1, shade(color, -0.15)))))
            c.oval(*center, radius * 0.3, radius * 0.25, (230, 164, 48))

    def tick(self, dt):
        for cloud in self.clouds:
            cloud.update(dt, self)

    def behind(self, c):
        for cloud in self.clouds:
            cloud.draw(c)

    def front(self, c):
        q = quant(self.t * 1.4, 32)
        c.sprite(self, ("grass", q), lambda k: self.paint_grass(k, q * TAU / 32), (-2, 80, self.w + 2, 101), 0, 0)

    def paint_grass(self, c, sway_phase):
        shape = []
        for x, y, h, ph, _ in self.grass[::2]:
            sway = math.sin(sway_phase + ph + x * 0.01) * h * 0.25
            shape.extend(blob([(x - 0.8, y), (x + sway * 0.5, y - h * 0.6), (x + sway, y - h), (x + 0.8, y)]))
        c.fill(tuple(shape), Linear(0, 90, 0, 102, ((0, (130, 180, 70)), (1, (60, 110, 36)))))
        shape = []
        for x, y, h, ph, _ in self.grass[1::2]:
            sway = math.sin(sway_phase + ph + x * 0.01) * h * 0.25
            shape.extend(blob([(x - 0.8, y), (x + sway * 0.5, y - h * 0.6), (x + sway, y - h), (x + 0.8, y)]))
        c.fill(tuple(shape), Linear(0, 90, 0, 102, ((0, (160, 196, 80)), (1, (80, 130, 44)))))


@lru_cache(maxsize=1)
def acacia_crown_mesh() -> tuple:
    """Bề mặt tán dù dẹt, nhìn hơi từ trên; toạ độ chuẩn để dùng lại cho từng cây."""
    rings, sides = 12, 12
    rows = []
    for i in range(rings + 1):
        angle = math.pi * i / rings
        x, profile = -29 * math.cos(angle), max(0.01, math.sin(angle))
        rows.append(tuple(bird_camera(x, -(-2.5 - 3.4 * profile * math.sin(TAU * j / sides)),
                                      9 * profile * math.cos(TAU * j / sides), 0, 20)
                          for j in range(sides)))
    groups = {}
    for i in range(rings):
        for j in range(sides):
            points = (rows[i][j], rows[i + 1][j], rows[i + 1][(j + 1) % sides], rows[i][(j + 1) % sides])
            area = ((points[1][0] - points[0][0]) * (points[3][1] - points[0][1]) -
                    (points[1][1] - points[0][1]) * (points[3][0] - points[0][0]))
            if area >= 0:
                continue
            light = round(math.sin(TAU * (j + 0.5) / sides) * 4) / 4
            groups.setdefault(light, []).extend(poly([point[:2] for point in points]))
    return tuple((tuple(shape), light) for light, shape in groups.items())


class Savanna(Scene):
    """Thảo nguyên châu Phi lúc chiều: cỏ vàng, cây keo tán dù, núi tuyết xa; voi, hươu cao cổ, ngựa vằn, linh dương,
    sư tử, báo săn; kền kền lượn vòng trên cao."""

    name = "savanna"
    haze = (238, 214, 172)
    fog = 0.5

    def build(self):
        rng, n, w = self.rng, self.count, self.w
        self.clouds = [Cloud(self, rng, rng.uniform(8, 22), rng.uniform(4, 7), rng.uniform(1, 2), 200) for _ in range(n + 1)]
        self.grass = [(rng.uniform(0, w), rng.uniform(93, 103), rng.uniform(6, 13), rng.uniform(0, TAU))
                      for _ in range(int(w / 5))]
        herd = (("zebra", n + 2, 40, 0.15, 0.6), ("gazelle", n + 2, 32, 0.05, 0.5), ("elephant", 1, 60, 0.5, 0.7),
                ("giraffe", n, 36, 0.35, 0.7), ("lion", 1, 52, 0.1, 0.4), ("cheetah", 1, 46, 0.0, 0.3))
        for kind, count, size, near, far in herd:
            for _ in range(count):
                z = rng.uniform(near, far)
                self.creatures.append(Beast(self, kind, z, size, lerp(97, 83, z)))
        z = rng.uniform(0.55, 0.7)  # voi con
        self.creatures.append(Beast(self, "elephant", z, 36, lerp(97, 83, z)))
        for _ in range(n + 1):
            self.creatures.append(Flyer(self, "vulture", rng.uniform(0.4, 0.8), 30, rng.uniform(12, 30), 22, soar=5.0))

    def backdrop(self, c):
        rng, w = random.Random(self.seed + 1), self.w
        c.fill(rect(-1, -1, w + 2, 102), Linear(0, 0, 0, 70, ((0, (96, 150, 200)), (0.55, (196, 196, 180)),
                                                               (1, (248, 214, 158)))))
        sx = rng.uniform(w * 0.2, w * 0.8)
        c.oval(sx, 40, 120, 46, Radial(sx, 40, 120, 46, ((0, (255, 236, 190, 200)), (0.2, (255, 226, 170, 90)),
                                                         (1, (255, 220, 160, 0)))))
        c.oval(sx, 40, 7, 7, (255, 246, 214))
        mx = rng.uniform(w * 0.1, w * 0.9)  # núi lửa đỉnh bằng phủ tuyết
        mountain = [(mx - 260, 64), (mx - 120, 50), (mx - 50, 40), (mx - 20, 37.5), (mx + 30, 37), (mx + 70, 41),
                    (mx + 150, 52), (mx + 300, 64)]
        c.fill(area(mountain, 70), Linear(0, 36, 0, 66, ((0, (150, 150, 168)), (1, (186, 176, 170)))))
        c.save()
        c.clip(area(mountain, 70))
        left_light = clamp(0.5 + (mx - sx) / 400)
        lit, shaded = (232, 207, 179, 105), (79, 92, 132, 105)
        left_tone, right_tone = mix(shaded, lit, left_light), mix(lit, shaded, left_light)
        c.fill(poly([(mx - 260, 65), (mx - 20, 37), (mx + 4, 37), (mx - 30, 48),
                     (mx - 82, 56), (mx - 120, 67)]),
               Linear(0, 38, 0, 67, ((0, left_tone), (1, fade(left_tone, 15)))))
        c.fill(poly([(mx + 4, 37), (mx + 30, 37), (mx + 300, 65), (mx + 115, 67),
                     (mx + 60, 54), (mx + 27, 48)]),
               Linear(0, 38, 0, 67, ((0, right_tone), (1, fade(right_tone, 15)))))
        for ridge in (((mx - 20, 40), (mx - 45, 49), (mx - 100, 58)),
                      ((mx + 25, 40), (mx + 55, 50), (mx + 110, 59))):
            c.stroke(blob(ridge, closed=False), (85, 91, 119, 65), 1.0)
        c.fill(blob([(mx - 70, 46), (mx - 40, 38), (mx + 40, 37), (mx + 84, 45), (mx + 50, 43), (mx + 20, 46),
                     (mx - 10, 42), (mx - 40, 47)]), (246, 248, 252, 235))
        c.stroke(blob([(mx - 30, 40), (mx - 8, 42), (mx + 8, 39), (mx + 28, 43)], closed=False),
                 (140, 161, 181, 85), 0.7)
        c.restore()
        for tone, base, amp, step in (((206, 178, 112), 66, 3, 90), ((196, 160, 92), 72, 3, 70)):
            pts = [(x, base - amp * rng.random()) for x in range(-step, int(w) + 2 * step, step)]
            c.fill(area(pts, 102), Linear(0, base - 4, 0, 100, ((0, tone), (1, shade(tone, -0.18)))))
        for _ in range(int(w / 100) + 2):  # cây keo xa: tán dù dẹt, thân mảnh chẻ nhánh
            self.acacia(c, rng.uniform(0, w), rng.uniform(66, 76), rng.uniform(0.35, 0.7), rng)
        for _ in range(int(w / 260) + 1):  # gò mối
            x, h = rng.uniform(0, w), rng.uniform(6, 11)
            c.fill(blob([(x - 5, 84), (x - 2.5, 84 - h * 0.7), (x - 0.5, 84 - h), (x + 1.5, 84 - h * 0.8), (x + 5, 84)]),
                   Linear(x - 4, 0, x + 4, 0, ((0, (170, 120, 76)), (1, (120, 82, 50)))))
        c.fill(rect(-1, 78, w + 2, 24), Linear(0, 78, 0, 102, ((0, (214, 176, 100, 0)), (0.3, (206, 168, 92)),
                                                               (1, (150, 116, 60)))))
        for _ in range(int(w / 3)):
            x, y = rng.uniform(0, w), rng.uniform(80, 101)
            c.stroke(poly([(x, y), (x + rng.uniform(-1.5, 1.5), y - rng.uniform(2, 5))], False),
                     rng.choice(((236, 206, 130), (176, 140, 74), (214, 186, 110))), 0.6)

    def acacia(self, c, x, ground, k, rng):
        trunk, top = (70, 52, 38), ground - 34 * k
        c.fill(ribbon([(x, ground), (x + 1.5 * k, ground - 16 * k), (x - 6 * k, top + 3 * k)], [2.6 * k, 1.8 * k, 1.0 * k]),
               trunk)
        c.fill(ribbon([(x + 1.5 * k, ground - 16 * k), (x + 8 * k, top + 2 * k)], [1.6 * k, 0.9 * k]), trunk)
        c.save()
        c.translate(x, ground)
        # Nhánh xa được tô trước thân để chỗ phân nhánh vẫn liền khối.
        for face, light in tube_mesh(((1.5 * k, -16 * k), (8 * k, -32 * k)), (1.6 * k, 0.9 * k)):
            c.fill(face, shade(trunk, light - 1))
        for face, light in tube_mesh(((0, 0), (1.5 * k, -16 * k), (-6 * k, -31 * k)), (2.6 * k, 1.8 * k, k)):
            c.fill(face, shade(trunk, light - 1))
        c.restore()
        crown = [(x + lerp(-30, 30, i / 8) * k, top - (3 + 4 * math.sin(math.pi * i / 8)) * k * rng.uniform(0.8, 1.2))
                 for i in range(9)]
        crown += [(x + 26 * k, top + 2 * k), (x - 26 * k, top + 2 * k)]
        outline = blob(crown, tension=0.8)
        c.fill(outline, Linear(0, top - 8 * k, 0, top + 3 * k, ((0, (98, 112, 58)), (1, (60, 70, 36)))))
        c.save()
        c.clip(outline)
        c.translate(x, top)
        c.scale(k, k)
        for face, light in acacia_crown_mesh():
            c.fill(face, fade(shade((78, 98, 45), light * 0.35), 45))
        c.restore()
        for _ in range(9):
            lx = x + rng.uniform(-24, 24) * k
            ly = top - rng.uniform(1, 6) * k
            r = rng.uniform(3, 6) * k
            c.oval(lx, ly, r * 1.4, r * 0.55,
                   Radial(lx - r * 0.3, ly - r * 0.15, r * 1.6, r * 0.7,
                          ((0, (122, 132, 70, 180)), (1, (67, 80, 40, 80)))))

    def tick(self, dt):
        for cloud in self.clouds:
            cloud.update(dt, self)

    def behind(self, c):
        for cloud in self.clouds:
            cloud.draw(c, lit=(255, 248, 236), dark=(226, 206, 186))

    def front(self, c):
        q = quant(self.t * 1.2, 32)
        c.sprite(self, ("grass", q), lambda k: self.paint_grass(k, q * TAU / 32), (-2, 80, self.w + 2, 101), 0, 0)

    def paint_grass(self, c, sway_phase):
        for part, top, bottom in ((self.grass[::2], (236, 206, 128), (170, 130, 62)),
                                  (self.grass[1::2], (214, 180, 100), (140, 104, 48))):
            shape = []
            for x, y, h, ph in part:
                sway = math.sin(sway_phase + ph + x * 0.01) * h * 0.22
                shape.extend(blob([(x - 0.7, y), (x + sway * 0.5, y - h * 0.6), (x + sway, y - h), (x + 0.7, y)]))
            c.fill(tuple(shape), Linear(0, 88, 0, 103, ((0, top), (1, bottom))))


SCENE_TYPES = {cls.name: cls for cls in (Ocean, Shore, Forest, Sky, Meadow, Savanna)}


def make_scene(name: str, width: float, seed: int) -> Scene:
    return SCENE_TYPES[name](width, seed)


# ---------------------------------------------------------------- GDI+ (chỉ Windows)

def gdiplus():  # pragma: no cover - chỉ có trên Windows
    """Thư viện GDI+ với kiểu tham số cho mọi hàm cảnh thiên nhiên dùng."""
    import ctypes

    gp = ctypes.windll.gdiplus
    P, I, F, UI, W = ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_uint, ctypes.c_wchar_p
    signatures = {
        "GdiplusStartup": [P, P, P], "GdiplusShutdown": [P], "GdipCreatePath": [I, P],
        "GdipCreatePath2": [P, P, I, I, P], "GdipDeletePath": [P],
        "GdipStartPathFigure": [P], "GdipClosePathFigure": [P], "GdipAddPathLine": [P, F, F, F, F],
        "GdipAddPathLine2": [P, P, I], "GdipAddPathPolygon": [P, P, I],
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
        "GdipAddPathRectanglesI": [P, P, I],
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
    """Ảnh đệm tư thế theo cảnh (LRU), giới hạn theo dung lượng điểm ảnh."""

    def __init__(self, budget: int = 48 << 20):
        from collections import OrderedDict
        self.items, self.budget, self.bytes = OrderedDict(), budget, 0

    def get(self, key):
        image = self.items.get(key)
        if image is not None:
            self.items.move_to_end(key)
        return image

    def put(self, key, image):
        self.items[key] = image
        self.bytes += image.width * image.height * 4
        while self.bytes > self.budget and len(self.items) > 1:
            old = self.items.popitem(last=False)[1]
            self.bytes -= old.width * old.height * 4
            old.close()

    def clear(self):
        for image in self.items.values():
            image.close()
        self.items.clear()
        self.bytes = 0

    def drop_scene(self, namespace):
        for key in [key for key in self.items if key[0] == namespace]:
            image = self.items.pop(key)
            self.bytes -= image.width * image.height * 4
            image.close()


class GdipCanvas(Canvas):  # pragma: no cover - chỉ có trên Windows
    def __init__(self, gp, gfx):
        import ctypes
        self.ctypes, self.gp, self.g, self.states = ctypes, gp, gfx, []
        self.sprites: SpriteCache | None = None  # có thì con vật vẽ qua ảnh đệm
        self.sprite_scene = None  # phân biệt ảnh đệm của hai cảnh khi hoà tan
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
        full = (self.sprite_scene, id(owner), key, self.fog, round(k, 3), mirror)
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
        # Gửi các đường kín gồm đoạn thẳng và Bézier trong một lần.
        values, types, count = [], bytearray(), 0
        try:
            for cmd in shape:
                op = cmd[0]
                if op == "M" and count == 0 and len(cmd) == 3:
                    values.extend(cmd[1:3])
                    types.append(0)  # PathPointTypeStart
                    count = 1
                elif op == "L" and count and len(cmd) == 3:
                    values.extend(cmd[1:3])
                    types.append(1)  # PathPointTypeLine
                    count += 1
                elif op == "C" and count and len(cmd) == 7:
                    values.extend(cmd[1:7])
                    types.extend((3, 3, 3))  # PathPointTypeBezier
                    count += 3
                elif op == "Z" and count >= 3:
                    types[-1] |= 0x80  # PathPointTypeCloseSubpath
                    count = 0
                else:
                    break
            else:
                if types and not count:
                    points = array("f", values)
                    if points.itemsize == ct.sizeof(ct.c_float):
                        path = ct.c_void_p()
                        coordinates = (ct.c_float * len(points)).from_buffer(points)
                        point_types = (ct.c_ubyte * len(types)).from_buffer(types)
                        status = gp.GdipCreatePath2(coordinates, point_types, len(types), 1, ct.byref(path))
                        if status == 0:
                            return path
        except (OverflowError, TypeError, ValueError):
            pass  # Giá trị không biểu diễn được: dùng đường dựng từng đoạn bên dưới.
        path = ct.c_void_p()
        gp.GdipCreatePath(1, ct.byref(path))  # FillModeWinding: các hình chồng nhau hợp lại
        x = y = 0.0
        run = None  # các đoạn Bézier liên tiếp
        lines = None  # các đoạn thẳng liên tiếp, gửi một lần qua GdipAddPathLine2
        skip = 0
        for index, cmd in enumerate(shape):
            if index < skip:
                continue
            op = cmd[0]
            if op == "M" and not run and not lines:
                end = index + 1
                while end < len(shape) and shape[end][0] == "L":
                    end += 1
                if end < len(shape) and shape[end][0] == "Z" and end - index >= 3:
                    points = [coordinate for part in shape[index:end] for coordinate in part[1:3]]
                    gp.GdipAddPathPolygon(path, (ct.c_float * len(points))(*points), len(points) // 2)
                    x, y = points[-2:]
                    skip = end + 1
                    continue
            if op == "C":
                if lines:
                    gp.GdipAddPathLine2(path, (ct.c_float * len(lines))(*lines), len(lines) // 2)
                    lines = None
                if run is None:
                    run = [x, y]
                run.extend(cmd[1:7])
                x, y = cmd[5], cmd[6]
                continue
            if run:
                gp.GdipAddPathBeziers(path, (ct.c_float * len(run))(*run), len(run) // 2)
                run = None
            if op == "L":
                if lines is None:
                    lines = [x, y]
                lines.extend(cmd[1:3])
                x, y = cmd[1], cmd[2]
                continue
            if lines:
                gp.GdipAddPathLine2(path, (ct.c_float * len(lines))(*lines), len(lines) // 2)
                lines = None
            if op == "M":
                gp.GdipStartPathFigure(path)
                x, y = cmd[1], cmd[2]
            elif op == "Z":
                gp.GdipClosePathFigure(path)
            else:  # "E"
                _, cx, cy, rx, ry = cmd
                gp.GdipStartPathFigure(path)
                gp.GdipAddPathEllipse(path, cx - rx, cy - ry, rx * 2, ry * 2)
        if run:
            gp.GdipAddPathBeziers(path, (ct.c_float * len(run))(*run), len(run) // 2)
        if lines:
            gp.GdipAddPathLine2(path, (ct.c_float * len(lines))(*lines), len(lines) // 2)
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

    def erase(self, path) -> None:
        """Xoá về trong suốt (ghi đè cả alpha) phần nằm trong đường GDI+ `path` dựng sẵn, sắc theo biên điểm ảnh."""
        gp, brush = self.gp, self.brush((0, 0, 0, 0))
        gp.GdipSetCompositingMode(self.g, 1)  # SourceCopy
        gp.GdipSetSmoothingMode(self.g, 3)  # None
        gp.GdipFillPath(self.g, brush, path)
        gp.GdipSetSmoothingMode(self.g, 4)
        gp.GdipSetCompositingMode(self.g, 0)  # SourceOver
        gp.GdipDeleteBrush(brush)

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


class Cutout:  # pragma: no cover - chỉ có trên Windows
    """Một lớp dựng sẵn từ ảnh chụp taskbar: lỗ khoét đúng hình biểu tượng ứng dụng (một đường GDI+ gồm nhiều hình
    chữ nhật) và ảnh vẽ đè (chữ, biểu tượng khay tô xanh; mép biểu tượng) đặt ở (`x`, `y`) điểm ảnh."""

    def __init__(self, gp, rects: list, x: int, y: int, width: int, height: int, pixels: bytes):
        import ctypes
        self.gp, self.x, self.y, self.width, self.height = gp, x, y, width, height
        self.path = self.image = self.buffer = None
        if rects:
            self.path = ctypes.c_void_p()
            gp.GdipCreatePath(1, ctypes.byref(self.path))  # FillModeWinding
            gp.GdipAddPathRectanglesI(self.path, (ctypes.c_int * (4 * len(rects)))(*(v for r in rects for v in r)), len(rects))
        if width > 0 and height > 0 and any(pixels[3::4]):
            self.buffer = (ctypes.c_ubyte * len(pixels)).from_buffer_copy(pixels)  # GDI+ đọc thẳng vùng nhớ này
            self.image = ctypes.c_void_p()
            gp.GdipCreateBitmapFromScan0(width, height, width * 4, 0x000E200B, self.buffer, ctypes.byref(self.image))

    def apply(self, canvas) -> None:
        """Gọi khi biến đổi của `canvas` là điểm ảnh."""
        if self.path:
            canvas.erase(self.path)
        if self.image:
            self.gp.GdipDrawImageRectI(canvas.g, self.image, self.x, self.y, self.width, self.height)

    def close(self) -> None:
        if self.path:
            self.gp.GdipDeletePath(self.path)
        if self.image:
            self.gp.GdipDisposeImage(self.image)
        self.path = self.image = self.buffer = None


def animation_delta(elapsed: float, render_time: float) -> float:
    """Theo thời gian thực khi vẽ chậm; hạn chế bước nhảy sau khi luồng bị treo hoặc máy ngủ."""
    elapsed = max(0.0, elapsed)
    if elapsed > max(0.35, render_time + 0.25):
        return min(elapsed, 0.1)
    return min(elapsed, 1.0)


def advance_scene(scene: Scene, dt: float) -> None:
    """Chia khoảng thời gian dài thành các bước mô phỏng nhỏ, chỉ vẽ sau bước cuối."""
    steps = max(1, math.ceil(dt / 0.1))
    for _ in range(steps):
        scene.update(dt / steps)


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
        self.sprites.drop_scene(id(scene))

    def layer(self, scene: Scene) -> Surface:
        if id(scene) not in self.layers:
            layer = Surface(self.gp, self.surface.width, self.surface.height)
            k = self.surface.height / 100
            layer.canvas.scale(k, k)
            scene.backdrop(layer.canvas)
            self.layers[id(scene)] = layer
        return self.layers[id(scene)]

    def paint_scene(self, target: Surface, scene: Scene, middle: Cutout | None, top: Cutout | None) -> None:
        canvas, k = target.canvas, target.height / 100
        canvas.sprite_scene = id(scene)
        canvas.image(self.layer(scene))
        canvas.save()
        canvas.scale(k, k)

        def between():  # biểu tượng ứng dụng nằm sau lớp xa, trước con vật gần
            canvas.save()
            canvas.scale(1 / k, 1 / k)
            middle.apply(canvas)
            canvas.restore()

        scene.draw(canvas, between if middle else None)
        canvas.restore()
        if top:  # khay hệ thống, đồng hồ: không con nào được che
            top.apply(canvas)

    def frame(self, dt: float, border: tuple | None = None, middle: Cutout | None = None, top: Cutout | None = None) -> None:
        """Một khung hình. `middle` khoét biểu tượng ứng dụng (con vật gần vẫn lướt qua trước), `top` cho khay và
        đồng hồ (luôn nằm trên mọi con vật)."""
        s, gp = self.surface, self.gp
        advance_scene(self.current, dt)
        gp.GdipGraphicsClear(s.gfx, 0)
        if self.radius:
            frame = rounded_rect(0.5, 0.5, s.width - 1, s.height - 1, self.radius)
        else:
            frame = rect(0, 0, s.width, s.height)
        s.canvas.save()
        s.canvas.clip(frame)
        self.paint_scene(s, self.current, middle, top)
        if self.previous:
            advance_scene(self.previous, dt)
            self.fade = min(1.0, self.fade + dt / FADE_SECONDS)
            if self.fade >= 1.0:
                self.drop(self.previous)
                self.previous = None
            else:
                if self.fader is None:
                    self.fader = Surface(gp, s.width, s.height)
                    self.wire(self.fader)
                gp.GdipGraphicsClear(self.fader.gfx, 0)
                self.paint_scene(self.fader, self.previous, middle, top)
                s.canvas.image(self.fader, opacity=1 - smooth(self.fade))
        if self.radius:  # kính lõm nhẹ cho khung xem trước
            s.canvas.fill(frame, Linear(0, 0, 0, s.height, ((0, (0, 0, 0, 70)), (0.18, (0, 0, 0, 0)), (0.8, (0, 0, 0, 0)),
                                                             (1, (0, 0, 0, 40)))))
        s.canvas.restore()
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

    Mỗi 2 giây chụp riêng cửa sổ taskbar (`PrintWindow`, không dính lớp phủ hay widget), tìm các cụm biểu tượng
    rồi tách từng cụm (`cut_cluster`): biểu tượng ứng dụng được khoét đúng hình để biểu tượng thật hiện qua, chữ và
    biểu tượng trắng (khay, đồng hồ) được vẽ lại bằng màu xanh. Không có ô hay viền nào quanh biểu tượng.
    Không chụp được thì ẩn để không bao giờ che mất biểu tượng. Tạm ẩn khi có ứng dụng toàn màn hình.
    Hoạt ảnh chạy bằng `WM_TIMER` trên luồng giao diện của widget.
    """

    config = None
    lake = frozen = None
    failed = False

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
        self.config = config
        self.enabled, self.offset, self.shown, self.paused = config.get("nature", True), 0, False, False
        self.rect = self.surface = self.stage = self.dc = self.dib = self.tiles = self.taskbar_color = None
        self.ink, self.glow = INK, GLOW  # màu vẽ lại chữ trắng (widget cũng dùng cho nhãn của nó)
        self.middle: Cutout | None = None
        self.top: Cutout | None = None
        self.layout = None
        from collections import OrderedDict
        self.cuts: OrderedDict = OrderedDict()  # ảnh của một cụm (bytes) -> kết quả cut_cluster, để khỏi tách lại
        self.scanned, self.checked, self.raised, self.last = -1e9, 0.0, 0.0, time.monotonic()
        self.still_time = self.last
        self.render_time = 0.0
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
        """([(x0, x1)] cụm biểu tượng tính từ mép trái taskbar, màu nền RGB, ảnh BGRA); None nếu không chụp được."""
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
        return busy_runs(busy_columns(data, width, rows, color), self.px(9), self.px(5)), color, data

    def cut(self, data: bytes, width: int, height: int, split: int) -> None:
        """Dựng lại hai lớp khoét từ ảnh chụp: `middle` cho biểu tượng ứng dụng, `top` cho cụm từ cột `split`
        trở đi (khay, đồng hồ). Cụm nào không đổi điểm ảnh thì dùng lại kết quả tách cũ."""
        y0, spread = max(1, round(height * 0.06)), max(1, round(height / 50))
        parts = []
        for x0, x1 in self.tiles:
            key = (b"".join(data[(y * width + x0) * 4:(y * width + x1) * 4] for y in range(y0, height)), self.ink)
            result = self.cuts.get(key)
            if result is None:
                result = cut_cluster(data, width, x0, x1, y0, height, self.taskbar_color, self.ink, spread=spread)
                self.cuts[key] = result
                while len(self.cuts) > 64:
                    self.cuts.popitem(last=False)
            else:
                self.cuts.move_to_end(key)
            parts.append((x0, x1, result))
        layout = tuple((x0, id(result)) for x0, _, result in parts) + (split, height)
        if layout == self.layout:
            return
        self.layout = layout
        for layer in (self.middle, self.top):
            if layer:
                layer.close()
        self.middle, self.top = (self.layer([p for p in parts if (p[0] >= split) == upper], y0, height)
                                 for upper in (False, True))

    def layer(self, parts: list, y0: int, height: int) -> Cutout | None:
        if not parts:
            return None
        left, right, rows = parts[0][0], parts[-1][1], height - y0
        span, rects = right - left, []
        image = bytearray(span * rows * 4)
        for x0, x1, (holes, pixels) in parts:
            rects.extend((x0 + x, y0 + y, w, h) for x, y, w, h in holes)
            size, at = (x1 - x0) * 4, (x0 - left) * 4
            for y in range(rows):
                image[y * span * 4 + at:y * span * 4 + at + size] = pixels[y * size:(y + 1) * size]
        return Cutout(self.gp, rects, left, y0, span, rows, bytes(image))

    def place(self, bar: tuple, light: bool) -> None:
        """Gọi mỗi lần widget làm mới (khoảng 1 giây): phủ lại taskbar, đo lại biểu tượng mỗi 2 giây."""
        if not self.enabled:
            self.hide()
            return
        left, top, right, bottom = bar
        width, height = right - left, bottom - top
        now, rect = self.clock.monotonic(), (left, top, width, height)
        resized, found = self.rect is None or rect[2:] != self.rect[2:], None
        if now - self.scanned > 2 or resized:
            self.scanned, found = now, self.scan(bar)
            if found:
                self.tiles, self.taskbar_color, _ = found
                current = scene_choice(self.config, self.clock.time())[0]
                self.ink = ICE if current in LAKES or current in VISTAS else ink_color(self.taskbar_color)
            else:
                self.tiles = None
        if self.tiles is None or width < 100 or height < 8:
            self.hide()  # không biết biểu tượng nằm đâu thì không phủ, tránh che mất taskbar
            return
        if resized:
            self.resize(width, height)
        self.rect = rect
        if found:
            tray = self.w.RECT()
            split = width
            if self.above and self.u.GetWindowRect(self.above, self.ct.byref(tray)):
                split = tray.left - left - self.px(4)
            self.cut(found[2], width, height, 0 if self.config.get("iconsFront") else split)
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
        self.old_bitmap = g.SelectObject(self.dc, self.dib)
        self.pixels = pixels
        self.surface = Surface(self.gp, width, height, pixels)
        self.stage = Stage(self.gp, self.surface, 0.0, max(1.0, self.scale))

    def release(self) -> None:
        if self.lake:
            self.lake.close()
            self.lake = None
        self.frozen = None
        for layer in (self.middle, self.top):
            if layer:
                layer.close()
        self.middle = self.top = self.layout = None
        if self.stage:
            self.stage.close()
            self.surface.close()
            self.g.SelectObject(self.dc, self.old_bitmap)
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
        dt, self.last = animation_delta(now - self.last, self.render_time), now
        if not self.shown or self.stage is None:
            self.render_time = 0.0
            return
        if now - self.checked > 1:
            self.checked = now
            paused = self.fullscreen()
            if paused != self.paused:
                self.paused = paused
                self.u.ShowWindow(self.hwnd, 0 if paused else 4)
        if self.paused:
            self.render_time = 0.0
            return
        if now - self.raised > 0.25:
            self.raised = now
            self.raise_()
        config = self.config or {"natureMinutes": self.minutes, "natureOffset": self.offset}
        name, seed = scene_choice(config, self.clock.time())
        fixed = config.get("natureStill")
        token = (name, seed, self.layout) if fixed else None
        if fixed and self.frozen == token:
            return
        photo = name in VISTAS
        gpu = photo or name in LAKES
        if gpu and not self.failed:
            try:
                if self.lake and self.is_photo != photo:
                    self.lake.close()
                    self.lake = None
                if not self.lake:
                    self.is_photo = photo
                    try:
                        from widget_lake import Lake
                        from widget_vistas import Vista
                    except ModuleNotFoundError:
                        from devqueue.widget_lake import Lake
                        from devqueue.widget_vistas import Vista
                    self.lake = Vista(self.gp, *self.rect[2:]) if photo else Lake(*self.rect[2:])
                    self.stage.close()
                    self.stage = Stage(self.gp, self.surface)
                if photo:
                    self.lake.render(now, self.pixels, name, not fixed)
                else:
                    self.lake.render(self.still_time if fixed else now, self.pixels, LAKES.index(name))
                for layer in (self.middle, self.top):
                    if layer:
                        layer.apply(self.surface.canvas)
            except (OSError, ImportError):
                self.failed = True
        if not gpu or self.failed:
            if self.lake:
                self.lake.close()
                self.lake = None
            self.stage.show("sky" if gpu else name, seed, animate=not fixed)
            if fixed and self.stage.previous:
                self.stage.drop(self.stage.previous)
                self.stage.previous = None
            self.stage.frame(0 if fixed else dt, None, self.middle, self.top)
        self.frozen = token
        ct = self.ct
        x, y, width, height = self.rect
        blend = (ct.c_ubyte * 4)(0, 0, round(255 * config.get("natureOpacity", 100) / 100), 1)
        self.u.UpdateLayeredWindow(self.hwnd, None, ct.byref((ct.c_long * 2)(x, y)), ct.byref((ct.c_long * 2)(width, height)),
                                   self.dc, ct.byref((ct.c_long * 2)(0, 0)), 0, blend, 2)
        self.render_time = max(0.0, self.clock.monotonic() - now)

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

    def configure(self):
        if self.enabled != self.config["nature"]:
            self.toggle()
        self.frozen, self.failed = None, False
        self.still_time = self.clock.monotonic()
        self.scanned = -1e9
        self.u.SetTimer(self.hwnd, 1, max(16, round(1000 / self.config["natureFps"])), None)

    def scene_title(self) -> str:
        return GALLERY[scene_choice(self.config, self.clock.time())[0]]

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
