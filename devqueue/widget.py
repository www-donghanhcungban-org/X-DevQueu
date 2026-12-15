"""Widget taskbar Windows 11 của DevQueue: CPU, công suất, nhiệt độ và RAM.

Module này chỉ dùng thư viện chuẩn và độc lập với phần còn lại của gói `devqueue`, nên chạy được bằng
Python của Windows (bản cài được chép ra `%LOCALAPPDATA%\\DevqWidget`) lẫn từ WSL qua `python3 -m devqueue`.

    python -m devqueue install [--start] [--reset-config]   # chép widget, bật tự khởi động khi đăng nhập Windows
    python -m devqueue status | uninstall [--purge]        # xem trạng thái / thoát widget, tắt tự khởi động
    python devqueue/widget.py [run [config.json]]    # (Windows) chạy widget trực tiếp

CPU: % toàn máy Windows kèm xung nhịp (GHz), công suất gói (W) và nhiệt độ (°C) nếu có cảm biến.
RAM: đã dùng/tổng RAM Windows. Hai ô này không phụ thuộc WSL.
Nhấp trái mở/đóng lịch sử 60 mẫu. Nhấp phải chọn giao diện và chế độ thu gọn.
Taskbar và desktop có thể dùng chung cảnh hồ núi 3D hoặc sáu cảnh thiên nhiên GDI+.
Mở Cảnh nền để chọn cảnh, mức chuyển động và bật hoặc tắt từng lớp.
Chuột phải: Làm mới, Đổi cảnh, Bật/tắt cảnh thiên nhiên, Thoát. Cấu hình tuỳ chọn: `config.json` cạnh file
widget (xem DEFAULTS).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path

LANDSCAPE = {"nature": True, "natureScene": "auto", "natureOffset": 0, "natureMinutes": 5, "natureFps": 20,
             "natureDesktop": False, "desktopStill": False, "natureStill": False, "natureOpacity": 100,
             "natureShuffle": False, "natureOrder": "",
             "iconsFront": True, "natureEpoch": 0, "naturePlaylist": ""}
DEFAULTS = {"intervalSeconds": 1, "size": 32, "offsetX": 0, "offsetY": 0, "theme": "auto", "compact": False,
            "autoPower": False, "systemTray": True, **LANDSCAPE}
PANEL_HEIGHT = 518
GIB = 1024 ** 3
STYLES = {"auto": "Theo Windows", "dark": "Đêm", "light": "Ban ngày"}
HISTORY = 60
POWER_WIDTH = 66
CONTROLS_WIDTH = 68
BELL_WIDTH = 28
DESKTOP_EDGE = 16
TRAY_TARGETS = ((1, 28, "overflow"), (28, CONTROLS_WIDTH, "language"))
FULL_WIDTH, COMPACT_WIDTH = 232 + POWER_WIDTH, 164 + POWER_WIDTH
DETAIL_WIDTH = 376
POWER_MODES = {"eco": "Tiết kiệm pin", "balanced": "Cân bằng", "fast": "Hiệu năng cao"}
POWER_GUIDS = {"eco": "961cc777-2547-4f9d-8174-7d86181b8a7a", "balanced": "00000000-0000-0000-0000-000000000000",
               "fast": "ded574b5-45a0-4f42-8737-46345c09c238"}

# Màu mực và nền riêng để số liệu vẫn rõ trên cả sáu cảnh.
THEMES = {
    False: {"top": (25, 39, 58), "bg": (13, 23, 39), "rule": (201, 222, 251),
            "title": (179, 196, 219), "text": (245, 249, 255), "grey": (148, 166, 195),
            "cpu": (67, 230, 195), "ram": (186, 165, 255), "power": (255, 202, 98),
            "green": (97, 230, 188), "yellow": (255, 211, 98), "blue": (116, 197, 255),
            "orange": (255, 140, 0), "red": (255, 113, 117)},
    True: {"top": (253, 254, 255), "bg": (228, 237, 249), "rule": (32, 60, 97),
           "title": (66, 86, 112), "text": (16, 33, 58), "grey": (90, 110, 132),
           "cpu": (0, 115, 104), "ram": (100, 68, 188), "power": (165, 90, 0),
           "green": (0, 119, 90), "yellow": (149, 99, 0), "blue": (20, 97, 178),
           "orange": (255, 140, 0), "red": (186, 35, 61)},
}


def power_guid_mode(guid):
    return next((key for key, value in POWER_GUIDS.items() if value == guid), None)


def select_power(device, button, displayed, toggle=True):
    """Đọc lại nguồn ngay trước khi ghi. Chỉ đổi lựa chọn cho nguồn đang dùng."""
    current = device.read()
    if not current["source"] or not current["selected"] or button not in POWER_MODES:
        return current, "Chưa đọc được chế độ nguồn Windows"
    if (current["source"], current["selected"]) != (displayed["source"], displayed["selected"]):
        return current, "Nguồn vừa thay đổi. Chọn lại để áp dụng"
    mode = "balanced" if toggle and current["selected"] == button else button
    try:
        device.set_mode(current["source"], mode)
    except (OSError, AttributeError):
        return device.read(), "Windows từ chối thay đổi chế độ nguồn"
    updated = device.read()
    if updated["source"] != current["source"]:
        return updated, "Đã chuyển nguồn. Kiểm tra lại lựa chọn"
    if updated["selected"] != mode:
        return updated, "Windows chưa xác nhận thay đổi"
    return updated, None


def automatic_power(enabled, previous, current):
    """Chỉ áp dụng khi vừa bật, vừa khởi động hoặc nguồn thực sự đổi."""
    if not enabled or previous == current["source"] or not current["selected"]:
        return None
    wanted = {"AC": "fast", "DC": "balanced"}.get(current["source"])
    return wanted if current["selected"] != wanted else None


def power_note(power):
    if not power["selected"]:
        return "Chưa đọc được chế độ nguồn Windows"
    if power["saver"]:
        return "Windows đang bật Trình tiết kiệm năng lượng"
    applied = power["effective"]
    if not applied:
        return "Đã chọn " + POWER_MODES[power["selected"]]
    if applied != power["selected"]:
        return "Windows đang ưu tiên " + POWER_MODES[applied] + " dù đã chọn " + POWER_MODES[power["selected"]]
    return "Windows đang áp dụng " + POWER_MODES[applied]


def scene_runtime(config, power):
    """Giảm tốc độ hoạt cảnh khi tiết kiệm, giữ nguyên cấu hình để phục hồi sau đó."""
    if power["saver"] or power["selected"] == "eco":
        return {**config, "natureFps": min(config["natureFps"], 6)}
    return dict(config)


def hit_action(hits, x, y):
    for left, top, wd, ht, action in reversed(hits):
        if left <= x < left + wd and top <= y < top + ht:
            return action
    return None


class ClickTracker:
    """Chỉ nhận một lần nhả trên đúng đích đã nhấn, kể cả khi Explorer đổi bố cục."""

    def __init__(self):
        self.pressed = None
        self.busy = False
        self.next_tray_click = 0

    def release(self, target, now):
        pressed, self.pressed = self.pressed, None
        if pressed is None or pressed != target:
            return False
        if target in ("overflow", "language"):
            if self.busy or now < self.next_tray_click:
                return False
            self.busy = True
            self.next_tray_click = now + .35
        return True


class WindowsPower:  # pragma: no cover - cần hệ thống nguồn Windows
    """Power Mode riêng của Windows theo AC/DC, không sửa gói nguồn hoặc ngưỡng pin."""

    def __init__(self):
        import ctypes
        import uuid
        self.ct, self.uuid = ctypes, uuid
        self.api = ctypes.windll.powrprof
        self.status = ctypes.windll.kernel32.GetSystemPowerStatus
        self.status.argtypes = [ctypes.c_void_p]

    def guid_call(self, method, value=None):
        c = self.ct
        fn = getattr(self.api, method)
        fn.argtypes, fn.restype = [c.c_void_p], c.c_ulong
        data = c.create_string_buffer(self.uuid.UUID(value).bytes_le, 16) if value else c.create_string_buffer(16)
        error = fn(c.byref(data))
        if error:
            raise c.WinError(error)
        return power_guid_mode(str(self.uuid.UUID(bytes_le=data.raw)))

    def read(self):
        flags = (self.ct.c_ubyte * 12)()
        ok = self.status(flags)
        source = {0: "DC", 1: "AC"}.get(flags[0]) if ok else None
        power = {"source": source, "percent": flags[2] if ok and flags[2] <= 100 else None,
                 "charging": bool(ok and flags[1] != 255 and flags[1] & 8),
                 "saver": bool(ok and flags[3] == 1), "selected": None, "effective": None}
        if source:
            try:
                power["selected"] = self.guid_call("PowerGetUserConfigured" + source + "PowerMode")
                power["effective"] = self.guid_call("PowerGetEffectiveOverlayScheme")
            except (AttributeError, OSError):
                pass
        return power

    def set_mode(self, source, mode):
        self.guid_call("PowerSetUserConfigured" + source + "PowerMode", POWER_GUIDS[mode])


def load_config(path: Path | None) -> dict:
    config = dict(DEFAULTS)
    if path and path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return config
        if isinstance(data, dict):
            config.update({k: data[k] for k in DEFAULTS if type(data.get(k)) is type(DEFAULTS[k])})
    config["intervalSeconds"] = max(1, config["intervalSeconds"])
    config["size"] = min(max(24, config["size"]), 44)
    config["natureMinutes"] = min(max(1, config["natureMinutes"]), 120)
    config["natureFps"] = min(max(5, config["natureFps"]), 60)
    config["natureOpacity"] = min(max(35, config["natureOpacity"]), 100)
    if config["theme"] not in STYLES:
        config["theme"] = "auto"
    return config


def save_style(path: Path, config: dict, keys=("theme", "compact")) -> bool:
    """Chỉ ghi lựa chọn đã chỉnh. Giữ cả khóa cũ chưa được load_config nhận diện."""
    import tempfile
    tmp = None
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            return False
        data.update({k: config[k] for k in keys})
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        tmp.replace(path)
        return True
    except (ValueError, OSError):
        if tmp:
            tmp.unlink(missing_ok=True)
        return False


def taskbar_slot(tiles, right, full, small, compact):
    """Chọn khoảng trống gần khay nhất. Tọa độ tính từ mép trái taskbar, đơn vị px."""
    # Khi khay hoặc biểu tượng đã lấn vào vùng widget, lùi tới mép cụm đó.
    original = right
    for lo, hi in reversed(tiles or ()):
        if lo >= right:
            continue
        if right - hi >= small:
            return right, compact or right - hi < full
        right = lo
    if right < small:
        return original, True
    return right, compact or right < full


def available_space(tiles, tray_left, wifi_left):
    """Số pixel cho dải ghép, dừng trước ứng dụng cuối cùng bên trái khay."""
    last = max((hi for lo, hi in tiles or () if lo < tray_left and hi <= tray_left), default=0)
    return wifi_left - last


def compatible_tray(old, new, scale):
    """Chấp nhận dịch chuyển trong bề rộng chuông khi đợi mẫu mới từ cùng taskbar."""
    return bool(new and old[1:] == new[1:] and abs(old[0]-new[0]) <= round(BELL_WIDTH*scale)+1)


def joined_slot(tiles, tray_left, tray_right, wifi_left, clock_right, scale, compact, scanned_left=None):
    """Neo mũi tên và mã bàn phím, cho cột số liệu co giãn khi chuông xuất hiện."""
    # Windows dành 16 DIP sát mép phải cho Show Desktop và thêm 28 DIP khi hiện chuông.
    tail = tray_right - clock_right
    extra = max(0, min(round(BELL_WIDTH*scale), round((DESKTOP_EDGE+BELL_WIDTH)*scale)-tail))
    # Lớp cảnh cập nhật chậm hơn khay. Mũi tên cũ không phải biểu tượng ứng dụng.
    if scanned_left is not None:
        tray_left = min(tray_left, scanned_left)
    room = available_space(tiles, tray_left, wifi_left)
    wide = round((FULL_WIDTH+CONTROLS_WIDTH)*scale)
    small = round((COMPACT_WIDTH+CONTROLS_WIDTH)*scale)
    if room < small:
        return None
    compact = compact or room < wide + extra
    width = min(room, (small if compact else wide)+extra)
    return wifi_left-width, width, compact


def strip_offset(left, screen_left, strip_width, detail_width):
    """Mở bảng sát mép phải widget, dịch bảng sang phải nếu sắp vượt mép trái màn hình."""
    return max(0, min(left - screen_left, detail_width - strip_width))


def sample_row(cpu, mhz, watts, celsius, mem):
    total, available = mem or (None, None)
    ram = None if not total or available is None else min(100, max(0, 100 * (total - available) / total))
    return cpu, mhz / 1000 if mhz else None, watts, celsius, ram


def series_stats(values):
    valid = [value for value in values if value is not None]
    return (sum(valid) / len(valid), max(valid)) if valid else (None, None)


def plot_runs(values, capacity, limit):
    """Tọa độ tương đối trên thang 0..limit, giữ đúng khoảng trống khi mất cảm biến."""
    runs = []
    current = []
    for index, value in enumerate(values[-capacity:]):
        if value is None:
            current = []
            continue
        if not current:
            runs.append(current)
        x = (index + max(0, capacity - len(values))) / (capacity - 1)
        current.append((x, 1 - min(1, max(0, value / limit))))
    return runs


NATURE_FILE = "widget_nature.py"
TRAY_FILE = "widget_tray.py"
SCENE_FILES = (NATURE_FILE, TRAY_FILE, "widget_desktop.py", "widget_lake.py", "lake.glsl", "scenes.png",
               "widget_vistas.py", "widget_film.py", "widget_fauna.py", "widget_pose.py", "relief.glsl",
               "vistas.glsl", "wildlife.glsl", "Vistas.cs", "Vistas.ico")


def scene_options(config):
    """Mỗi hàng gồm tên, nhãn các nút, lựa chọn hiện tại và thay đổi khi nhấn."""
    for title, key, still in (("Taskbar", "nature", "natureStill"), ("Desktop", "natureDesktop", "desktopStill")):
        active = 0 if not config[key] else 1 if config[still] else 2
        yield title, ("Tắt", "Tĩnh", "Động"), active, [
            {key: False}, {key: True, still: True}, {key: True, still: False}]
    for title, key, values, labels in (
            ("Độ phủ taskbar", "natureOpacity", (60, 85, 100), ("60%", "85%", "100%")),
            ("Chuyển động", "natureFps", (8, 16, 24), ("Tiết kiệm", "Cân bằng", "Mượt")),
            ("Đổi cảnh", "natureMinutes", (1, 5, 15), ("1 phút", "5 phút", "15 phút"))):
        if key == "natureMinutes" and (config.get("natureShuffle") or config[key] == 3):
            values, labels = (1, 3, 5), ("1 phút", "3 phút", "5 phút")
        current = config[key]
        active = values.index(current) if current in values else None
        changes = [{key: value} for value in values]
        if key == "natureMinutes":
            if config["natureScene"] not in ("auto", "cinema"):
                active = None
            for change in changes:
                change.update(natureScene="cinema" if config["natureScene"] == "cinema" else "auto",
                              natureOffset=0, natureEpoch=0)
        yield title, labels, active, changes


class DesktopProcess:  # pragma: no cover - tiến trình chạy nền trên Windows
    """Chỉ gửi lựa chọn cảnh. Pipe tự đóng khi widget thoát hoặc bị dừng."""

    def __init__(self):
        self.child = None
        self.status = "off"

    def configure(self, config):
        import threading
        if not config["natureDesktop"]:
            self.close()
            return
        try:
            if not self.child or self.child.poll() is not None:
                python = Path(sys.executable).with_name("python.exe")
                script = Path(__file__).with_name("widget_desktop.py")
                self.status = "starting"
                self.child = subprocess.Popen([str(python), str(script)], stdin=subprocess.PIPE,
                                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                              creationflags=subprocess.CREATE_NO_WINDOW, text=True, bufsize=1)
                threading.Thread(target=self.listen, args=(self.child,), daemon=True).start()
            self.child.stdin.write(json.dumps({k: config[k] for k in LANDSCAPE}) + "\n")
            self.child.stdin.flush()
        except OSError:
            self.close()
            self.status = "error"

    def listen(self, child):
        with child.stdout:
            for line in child.stdout:
                if self.child is child:
                    self.status = line.strip()
        if self.child is child:
            self.status = "error"

    def close(self):
        child, self.child = self.child, None
        self.status = "off"
        if child:
            try:
                child.stdin.close()
            except OSError:
                pass
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=1)


def load_nature(folder: Path | None = None):
    return load_sidecar(NATURE_FILE, folder)


def load_sidecar(filename, folder=None):
    """Nạp module nằm cạnh widget, cả trong gói lẫn bản cài riêng."""
    import importlib.util

    path = (folder or Path(__file__).resolve().parent) / filename
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("devq_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cpu_busy(previous: tuple[int, int, int] | None, current: tuple[int, int, int] | None) -> float | None:
    """CPU % toàn máy Windows giữa hai lần đọc `GetSystemTimes` (idle, kernel gồm cả idle, user)."""
    if previous is None or current is None:
        return None
    idle, kernel, user = (after - before for before, after in zip(previous, current))
    total = kernel + user
    if total <= 0:
        return None
    return min(100.0, max(0.0, (total - idle) / total * 100))


def is_light(rgb: tuple[int, int, int]) -> bool:
    """Nền có sáng không (độ sáng cảm nhận trên 140/255)."""
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 140


def ghz_text(mhz: float | None) -> str:
    return "" if not mhz or mhz <= 0 else f"{mhz / 1000:.2f}GHz"


def load_color(fraction: float | None, theme: dict) -> tuple[int, int, int]:
    """Xanh lá đến 70%, vàng >70%, cam >80%, đỏ >90%."""
    if fraction is None:
        return theme["grey"]
    return (theme["green"] if fraction <= 0.7 else theme["yellow"] if fraction <= 0.8 else
            theme["orange"] if fraction <= 0.9 else theme["red"])


def sensor_values(watts: float | None, celsius: float | None, theme: dict):
    """Công suất và nhiệt độ luôn ở hai vị trí cố định, kể cả khi mất một cảm biến."""
    missing = "—", theme["grey"]
    power = missing if watts is None else (f"{watts:.0f}W", theme["text"])
    if celsius is None:
        return power, missing
    degrees = round(celsius)
    key = "red" if degrees >= 90 else "orange" if degrees >= 80 else "text"
    return power, (f"{degrees}°C", theme[key])


def boxes(cpu: float | None, light: bool = False, mhz: float | None = None,
          mem: tuple[float, float] | None = None) -> list[list[tuple[str, str, tuple[int, int, int], float | None]]]:
    """Hai ô, mỗi ô là danh sách cột (tiêu đề, giá trị, màu, tỉ lệ thanh tải 0..1 hoặc None).

    Ô 1 CPU và ô 2 RAM có một cột, của Windows (`mem` = (tổng, còn trống) tính bằng byte).
    """
    theme = THEMES[light]
    cpu_fraction = None if cpu is None else min(max(cpu / 100, 0.0), 1.0)
    cpu_title = " ".join(part for part in ("CPU", ghz_text(mhz)) if part)
    cpu_box = (cpu_title, "--" if cpu is None else f"{cpu:.0f}%", load_color(cpu_fraction, theme), cpu_fraction)
    total, available = mem if mem else (None, None)
    if total is None or available is None or total <= 0:
        ram_box = ("RAM", "--", theme["grey"], None)
    else:
        used = min(max((total - available) / total, 0.0), 1.0)
        ram_box = ("RAM", f"{(total - available) / GIB:.0f}/{total / GIB:.0f}G", load_color(used, theme), used)
    return [[cpu_box], [ram_box]]


def system_is_light() -> bool:  # pragma: no cover - chỉ có trên Windows
    """True nếu taskbar đang dùng giao diện sáng."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return bool(winreg.QueryValueEx(key, "SystemUsesLightTheme")[0])
    except (ImportError, OSError):
        return False


def system_cpu_times() -> tuple[int, int, int] | None:  # pragma: no cover - chỉ có trên Windows
    """(idle, kernel, user) của toàn máy Windows, đơn vị 100 ns."""
    import ctypes
    from ctypes import wintypes as w

    idle, kernel, user = w.FILETIME(), w.FILETIME(), w.FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    return tuple(t.dwHighDateTime << 32 | t.dwLowDateTime for t in (idle, kernel, user))


def system_memory() -> tuple[float, float] | None:  # pragma: no cover - chỉ có trên Windows
    """(tổng, còn trống) RAM vật lý của Windows, đơn vị byte."""
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                    ("available", ctypes.c_uint64), ("page_total", ctypes.c_uint64),
                    ("page_available", ctypes.c_uint64), ("virtual_total", ctypes.c_uint64),
                    ("virtual_available", ctypes.c_uint64), ("extended", ctypes.c_uint64)]

    status = MemoryStatus(ctypes.sizeof(MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return float(status.total), float(status.available)


def aggregate_actual_frequency(samples) -> float | None:
    """Ưu tiên giá trị tổng Windows; nếu thiếu thì tính trung bình các bộ xử lý hợp lệ."""
    total, values = None, []
    for name, status, value in samples:
        if not name or status not in (0, 1) or not math.isfinite(value) or value <= 0:
            continue
        if name.lower() == "_total":
            total = value
        elif name.rsplit(",", 1)[-1].isdigit():
            values.append(value)
    return total if total is not None else math.fsum(values) / len(values) if values else None


def package_watts(samples) -> float | None:
    """Energy Meter trả mW. Chỉ lấy gói CPU, không cộng lại các miền con PP0, PP1."""
    for name, status, value in samples:
        if (name and name.lower() == "rapl_package0_pkg" and status in (0, 1)
                and math.isfinite(value) and value >= 0):
            return value / 1000
    return None


def package_celsius(samples) -> float | None:
    """Dùng cảm biến gói Intel ESIF (_0), tránh lấy nhầm GPU, vỏ máy hoặc giá trị ngoài thang °C."""
    for name, status, value in samples:
        if (name and name.upper().startswith(r"PCI\VEN_8086&DEV_") and name.endswith("_0")
                and status in (0, 1) and 0 < value <= 125):
            return value
    return None


class PdhCounter:  # pragma: no cover - PDH chỉ có trên Windows
    """Tách truy vấn để lỗi một nguồn dữ liệu không ảnh hưởng các nguồn còn lại."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        self.ct, self.w = ctypes, w
        self.query, self.counter, self.primed = ctypes.c_void_p(), ctypes.c_void_p(), False
        self.pdh = ctypes.WinDLL("pdh")

        class Value(ctypes.Structure):
            _fields_ = [("status", w.DWORD), ("value", ctypes.c_double)]

        class Item(ctypes.Structure):
            _fields_ = [("name", w.LPWSTR), ("value", Value)]

        self.Item = Item
        P = ctypes.c_void_p
        signatures = {
            "PdhOpenQueryW": [w.LPCWSTR, ctypes.c_size_t, P],
            "PdhAddEnglishCounterW": [P, w.LPCWSTR, ctypes.c_size_t, P],
            "PdhCollectQueryData": [P],
            "PdhGetFormattedCounterArrayW": [P, w.DWORD, P, P, P],
            "PdhCloseQuery": [P],
        }
        for name, args in signatures.items():
            fn = getattr(self.pdh, name)
            fn.argtypes, fn.restype = args, ctypes.c_uint32
        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            return
        if self.pdh.PdhAddEnglishCounterW(self.query, self.path, 0, ctypes.byref(self.counter)) != 0:
            self.close()

    def sample(self) -> float | None:
        ct, w = self.ct, self.w
        if not self.query.value or self.pdh.PdhCollectQueryData(self.query) != 0:
            return None
        if not self.primed:
            self.primed = True
            return None

        size, count = w.DWORD(), w.DWORD()
        more_data, fmt = 0x800007D2, 0x00000200 | 0x00008000  # PDH_MORE_DATA, DOUBLE | NOCAP100
        get = self.pdh.PdhGetFormattedCounterArrayW
        if get(self.counter, fmt, ct.byref(size), ct.byref(count), None) != more_data or not size.value:
            return None
        for _ in range(2):  # topology có thể đổi giữa lần hỏi kích thước và lần đọc
            buffer = ct.create_string_buffer(size.value)
            status = get(self.counter, fmt, ct.byref(size), ct.byref(count), buffer)
            if status == more_data:
                continue
            if status != 0:
                return None
            items = ct.cast(buffer, ct.POINTER(self.Item))
            return self.aggregate((items[i].name, items[i].value.status, items[i].value.value)
                                  for i in range(count.value))
        return None

    def close(self) -> None:
        if self.query.value:
            self.pdh.PdhCloseQuery(self.query)
            self.query = self.ct.c_void_p()


class ActualFrequency(PdhCounter):
    path = r"\Processor Information(*)\Actual Frequency"
    aggregate = staticmethod(aggregate_actual_frequency)


class PackagePower(PdhCounter):
    path = r"\Energy Meter(*)\Power"
    aggregate = staticmethod(package_watts)


class PackageTemperature(PdhCounter):
    path = r"\EsifDeviceInformation(*)\Temperature"
    aggregate = staticmethod(package_celsius)


def run(config: dict, config_path: Path) -> int:  # pragma: no cover - cần Windows và GUI thật
    import ctypes
    import threading
    import time
    from ctypes import wintypes as w

    u, g, k, gp = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32, ctypes.windll.gdiplus
    P, I, F, UI, W = ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_uint, ctypes.c_wchar_p
    signatures = {
        "GdiplusStartup": [P, P, P], "GdiplusShutdown": [P], "GdipCreateBitmapFromScan0": [I, I, I, I, P, P],
        "GdipGetImageGraphicsContext": [P, P], "GdipSetSmoothingMode": [P, I], "GdipSetTextRenderingHint": [P, I],
        "GdipSetPixelOffsetMode": [P, I], "GdipGraphicsClear": [P, UI], "GdipCreateSolidFill": [UI, P],
        "GdipDeleteBrush": [P], "GdipCreateLineBrush": [P, P, UI, UI, I, P], "GdipCreatePen1": [UI, F, I, P],
        "GdipDeletePen": [P], "GdipCreatePath": [I, P], "GdipAddPathArc": [P, F, F, F, F, F, F],
        "GdipClosePathFigure": [P], "GdipDeletePath": [P], "GdipFillPath": [P, P, P], "GdipDrawPath": [P, P, P], "GdipDrawLine": [P, P, F, F, F, F],
        "GdipCreateFontFamilyFromName": [W, P, P], "GdipCreateFont": [P, F, I, I, P], "GdipDeleteFont": [P],
        "GdipDeleteFontFamily": [P], "GdipCreateStringFormat": [I, I, P], "GdipSetStringFormatAlign": [P, I],
        "GdipSetStringFormatLineAlign": [P, I], "GdipDeleteStringFormat": [P], "GdipDrawString": [P, W, I, P, P, P, P],
        "GdipMeasureString": [P, W, I, P, P, P, P, P, P],
        "GdipSetStringFormatTrimming": [P, I],
        "GdipDrawLines": [P, P, P, I], "GdipSetPenLineJoin": [P, I],
        "GdipFillPolygon": [P, P, P, I, I], "GdipFillEllipse": [P, P, F, F, F, F],
        "GdipTranslateWorldTransform": [P, F, F, I],
        "GdipLoadImageFromFile": [W, P], "GdipSaveGraphics": [P, P], "GdipRestoreGraphics": [P, UI],
        "GdipSetClipPath": [P, P, I], "GdipSetInterpolationMode": [P, I],
        "GdipDrawImageRectRectI": [P, P, I, I, I, I, I, I, I, I, I, P, P, P],
        "GdipDeleteGraphics": [P], "GdipDisposeImage": [P],
    }
    for name, argtypes in signatures.items():
        getattr(gp, name).argtypes = argtypes
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.CreateWindowExW.restype = w.HWND
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, I, I, I, I, w.HWND, w.HMENU,
                                  w.HINSTANCE, w.LPVOID]
    u.FindWindowW.restype = w.HWND
    u.GetWindowRect.argtypes = [w.HWND, P]
    u.ShowWindow.argtypes = [w.HWND, I]
    u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    u.FindWindowExW.restype = w.HWND
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, I, I, I, I, w.UINT]
    u.UpdateLayeredWindow.argtypes = [w.HWND, P, P, P, P, P, w.COLORREF, P, w.DWORD]
    u.GetCursorPos.argtypes = [P]
    u.ScreenToClient.argtypes = [w.HWND, P]
    u.GetAsyncKeyState.argtypes = [I]
    u.GetAsyncKeyState.restype = ctypes.c_short
    u.TrackMouseEvent.argtypes = [P]
    u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.SetProcessDpiAwarenessContext.argtypes = [P]
    u.GetDC.restype = P
    u.ReleaseDC.argtypes = [w.HWND, P]
    k.GetModuleHandleW.restype = w.HINSTANCE
    g.CreateCompatibleDC.restype = P
    g.CreateCompatibleDC.argtypes = [P]
    g.CreateDIBSection.restype = P
    g.CreateDIBSection.argtypes = [P, P, w.UINT, P, P, w.DWORD]
    g.SelectObject.restype = P
    g.SelectObject.argtypes = [P, P]
    g.DeleteObject.argtypes = [P]
    g.DeleteDC.argtypes = [P]
    u.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, P]
    u.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
    u.MessageBoxW.argtypes = [w.HWND, W, W, UI]

    # Chỉ một bản widget mỗi phiên đăng nhập: bản thứ hai thoát ngay thay vì vẽ chồng và gọi WSL gấp đôi.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = P
    kernel.CreateMutexW.argtypes = [P, w.BOOL, w.LPCWSTR]
    single_instance = kernel.CreateMutexW(None, False, "Local\\DevqWidget")
    if not single_instance or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return 0

    try:  # sắc nét trên màn hình có tỉ lệ phóng: tự xử lý DPI thay vì để Windows phóng bitmap
        u.SetProcessDpiAwarenessContext(P(-4))  # PER_MONITOR_AWARE_V2
        scale = u.GetDpiForSystem() / 96
    except (AttributeError, OSError):
        scale = 1.0

    def px(value: float) -> int:
        return max(1, round(value * scale))

    height = px(config["size"])
    canvas_w = max(px(DETAIL_WIDTH), px(FULL_WIDTH+CONTROLS_WIDTH)+px(BELL_WIDTH)) + px(300)
    canvas_h = px(PANEL_HEIGHT + 100)
    desktop = DesktopProcess()
    device = WindowsPower()
    hits = []
    clicks = ClickTracker()
    gallery = P()
    posters = {}
    last_config = None
    history = deque(maxlen=HISTORY)
    state = {"cpu": None, "mem": None, "pos": (0, 0), "view": "close", "hover": None, "metric": 0,
             "power": device.read(), "notice": "", "error": "", "tracking": False, "previous": None,
             "scene_config": None,
             "compact": config["compact"], "width": px(COMPACT_WIDTH if config["compact"] else FULL_WIDTH),
             "mhz": None, "watts": None, "celsius": None,
             "light": system_is_light(), "bg": None}

    class GpInput(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("callback", P), ("no_thread", I), ("no_codecs", I)]

    token = ctypes.c_size_t()
    gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None)

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                    ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                    ("image", ctypes.c_uint32), ("xppm", ctypes.c_int32), ("yppm", ctypes.c_int32),
                    ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]

    screen = u.GetDC(None)
    memdc = g.CreateCompatibleDC(screen)
    pixels = P()
    info = BitmapInfo(40, canvas_w, -canvas_h, 1, 32, 0, canvas_w * canvas_h * 4, 0, 0, 0, 0)
    dib = g.CreateDIBSection(memdc, ctypes.byref(info), 0, ctypes.byref(pixels), None, 0)
    u.ReleaseDC(None, screen)
    old_dib = g.SelectObject(memdc, dib)
    bitmap, gfx = P(), P()
    gp.GdipCreateBitmapFromScan0(canvas_w, canvas_h, canvas_w * 4, 0x000E200B, pixels, ctypes.byref(bitmap))
    gp.GdipGetImageGraphicsContext(bitmap, ctypes.byref(gfx))
    gp.GdipSetSmoothingMode(gfx, 4)  # chống răng cưa
    gp.GdipSetPixelOffsetMode(gfx, 2)
    gp.GdipSetTextRenderingHint(gfx, 4)  # ANTIALIAS

    def argb(rgb, alpha=255):
        return alpha << 24 | rgb[0] << 16 | rgb[1] << 8 | rgb[2]

    def solid(rgb, alpha=255):
        brush = P()
        gp.GdipCreateSolidFill(argb(rgb, alpha), ctypes.byref(brush))
        return brush

    def gradient(x1, y1, x2, y2, top, bottom):
        brush = P()
        gp.GdipCreateLineBrush((F * 2)(x1, y1), (F * 2)(x2, y2), argb(top[:3], top[3]), argb(bottom[:3], bottom[3]), 0, ctypes.byref(brush))
        return brush

    def rounded(x, y, wd, ht, radius):
        path, d = P(), radius * 2
        gp.GdipCreatePath(0, ctypes.byref(path))
        for ax, ay, start in ((x, y, 180), (x + wd - d, y, 270), (x + wd - d, y + ht - d, 0), (x, y + ht - d, 90)):
            gp.GdipAddPathArc(path, ax, ay, d, d, start, 90)
        gp.GdipClosePathFigure(path)
        return path

    def fill(path, brush):
        gp.GdipFillPath(gfx, brush, path)
        gp.GdipDeleteBrush(brush)

    family, fmt = P(), P()
    gp.GdipCreateFontFamilyFromName("Segoe UI", None, ctypes.byref(family))
    gp.GdipCreateStringFormat(0x1000 | 0x4000, 0, ctypes.byref(fmt))  # NoWrap | NoClip
    gp.GdipSetStringFormatTrimming(fmt, 0)
    gp.GdipSetStringFormatLineAlign(fmt, 1)
    fonts = {}

    def text(value, x, y, wd, size, rgb, align=0, bold=True):
        if not value:
            return
        # Font gốc dùng lại giữa các khung, font thu nhỏ chỉ sống trong lần vẽ này.
        key = size, bold
        if key not in fonts:
            fonts[key] = P()
            gp.GdipCreateFont(family, F(size * scale), int(bold), 2, ctypes.byref(fonts[key]))
        font = fonts[key]
        gp.GdipSetStringFormatAlign(fmt, align)
        bounds = (F * 4)()
        gp.GdipMeasureString(gfx, value, -1, font, (F * 4)(0, 0, 10000, 1000), fmt, bounds, None, None)
        fit = P()
        if bounds[2] > wd * scale:
            gp.GdipCreateFont(family, F(size * scale * wd * scale / bounds[2]), int(bold), 2, ctypes.byref(fit))
        brush = solid(rgb)
        rect = (F * 4)(x * scale, (y - size) * scale, wd * scale, size * scale * 2)
        gp.GdipDrawString(gfx, value, -1, fit if fit.value else font, rect, fmt, brush)
        gp.GdipDeleteBrush(brush)
        if fit.value:
            gp.GdipDeleteFont(fit)

    def pen_for(color, weight, alpha):
        pen = P()
        gp.GdipCreatePen1(argb(color, alpha), F(max(1, weight * scale)), 2, ctypes.byref(pen))
        gp.GdipSetPenLineJoin(pen, 2)
        return pen

    def path(points, color, weight=1.1, alpha=255, filled=False):
        coords = (F * (len(points) * 2))(*(n * scale for pt in points for n in pt))
        if filled:
            brush = solid(color, alpha)
            gp.GdipFillPolygon(gfx, brush, coords, len(points), 0)
            gp.GdipDeleteBrush(brush)
        else:
            pen = pen_for(color, weight, alpha)
            gp.GdipDrawLines(gfx, pen, coords, len(points))
            gp.GdipDeletePen(pen)

    def dot(x, y, r, color, alpha=255):
        brush = solid(color, alpha)
        gp.GdipFillEllipse(gfx, brush, (x - r) * scale, (y - r) * scale, r * 2 * scale, r * 2 * scale)
        gp.GdipDeleteBrush(brush)

    def capsule(x, y, wd, ht, radius, color, alpha=255):
        shape = rounded(x * scale, y * scale, wd * scale, ht * scale, radius * scale)
        fill(shape, solid(color, alpha))
        gp.GdipDeletePath(shape)

    def surface(x, y, wd, ht, radius, theme):
        x, y, wd, ht = x * scale, y * scale, wd * scale, ht * scale
        shape = rounded(x + 0.6, y + 0.6, wd - 1.2, ht - 1.2, radius * scale)
        fill(shape, gradient(x, y, x, y + ht, (*theme["top"], 248), (*theme["bg"], 246)))
        pen = pen_for(theme["rule"], 0.65, 52)
        gp.GdipDrawPath(gfx, pen, shape)
        gp.GdipDeletePen(pen)
        gp.GdipDeletePath(shape)

    def glyph(kind, x, y, sz, color):
        # Biểu tượng nét, không phụ thuộc bộ phông emoji hoặc phông biểu tượng hệ thống.
        k = sz / 16

        def stroke(pts, fill_it=False):
            path([(x + a * k, y + b * k) for a, b in pts], color, 1.65 * k, filled=fill_it)

        if kind == "eco":
            stroke([(2.8, 12.5), (2.1, 10.1), (2.5, 7.7), (3.7, 5.8), (5.8, 4.4),
                    (10.1, 3.5), (14.7, 1.4), (14.2, 6.3), (13.1, 10.0), (11.4, 12.1),
                    (8.9, 13.5), (6.5, 13.9), (4.7, 13.3)])
            stroke([(1, 15.2), (4.4, 11.4), (7.9, 8.8), (10.1, 7.5)])
        elif kind == "balanced":
            stroke([(1, 5), (15, 5)])
            stroke([(1, 11), (15, 11)])
            for i, j in ((5, 5), (11, 11)):
                dot(x+i*k, y+j*k, 2.3*k, color)
        elif kind == "fast":
            stroke([(5.8, 15.3), (7.1, 9.6), (1.8, 9.6), (9.6, .9),
                    (8.7, 6.6), (14.2, 6.6), (5.8, 15.3)], True)
        elif kind == "land":
            stroke([(1, 14), (6.5, 5), (9.3, 9.5), (11.6, 6.4), (15, 14), (1, 14)])
            dot(x+10.5*k, y+2.6*k, 1.7*k, color)
        elif kind == "display":
            stroke([(1, 2), (15, 2), (15, 11), (1, 11), (1, 1.3)])
            stroke([(8, 11), (8, 14.5)])
            stroke([(4.5, 14.5), (11.5, 14.5)])
        elif kind == "bar":
            stroke([(1, 4), (15, 4), (15, 12), (1, 12), (1, 3.3)])
            for i in (4, 8, 12):
                dot(x+i*k, y+8*k, 1.15*k, color)
        elif kind == "tray":
            dot(x+8*k, y+8*k, 6.8*k, color)
            face = (255, 255, 255) if color == THEMES[True]["power"] else (19, 31, 51)
            path([(x+8*k, y+3.6*k), (x+8*k, y+8*k), (x+11.5*k, y+10*k)], face, 1.45)
        elif kind == "compact":
            for i in (-1, 1):
                stroke([(8+i*7, 3), (8+i*2, 8), (8+i*7, 13)])
        elif kind in ("reload", "quit"):
            start = -40 if kind == "reload" else -56
            stroke([(8+6*math.cos(math.radians(a)), 8.5+6*math.sin(math.radians(a)))
                    for a in range(start, 229 if kind == "reload" else 237, 8)])
            if kind == "reload":
                stroke([(13, .8), (13, 5.3), (8.9, 5.3)])
            else:
                stroke([(8, .3), (8, 8)])
        elif kind == "cpu":
            stroke([(3, 3), (13, 3), (13, 13), (3, 13), (3, 2.3)])
            capsule(x + 5.5*k, y + 5.5*k, 5*k, 5*k, k, color)
            for i in (6, 10):
                for p, q in ((0, 3), (13, 16)):
                    stroke([(i, p), (i, q)])
                    stroke([(p, i), (q, i)])
        elif kind == "ram":
            stroke([(1, 3.5), (15, 3.5), (15, 12), (1, 12), (1, 2.8)])
            for i in (4, 8, 12):
                stroke([(i, 6), (i, 9.5)])
                stroke([(i, 12), (i, 14.5)])
        elif kind == "power":
            stroke([(9.2, 0), (1.8, 9.3), (7.0, 9.3), (5.7, 16),
                    (14.2, 6.4), (9, 6.4), (10.6, 0)], True)
        elif kind == "heat":
            stroke([(5.7, 10), (5.7, 3.1), (6.5, 1.5), (8, 1), (9.5, 1.5),
                    (10.3, 3.1), (10.3, 10)])
            dot(x + 8*k, y + 11.8*k, 3.8*k, color)
            stroke([(8, 6), (8, 12)])
            stroke([(12, 4), (15, 4)])
            stroke([(12, 7), (14, 7)])
        else:
            stroke([(0, 9), (4, 9), (6.5, 2), (9.5, 14), (12, 7), (16, 7)])

    def trace(values, x, y, wd, ht, limit, color, capacity):
        for run_points in plot_runs(values, capacity, limit):
            pts = [(x + u * wd, y + v * ht) for u, v in run_points]
            if len(pts) > 1:
                path([(pts[0][0], y + ht), *pts, (pts[-1][0], y + ht)], color, alpha=33, filled=True)
                path(pts, color, 1.3)
            if len(pts) == 1 or run_points[-1][0] == 1:
                dot(*pts[-1], 1.65, color)

    def draw_strip(x, y, wd, ht, theme, compact):
        if not state.get("joined"):
            surface(x, y, wd, ht, min(ht * 0.285, 11), theme)
        extra = max(0, wd - (COMPACT_WIDTH if compact else FULL_WIDTH))
        wd -= POWER_WIDTH
        a, b = (60, 110) if compact else (92, 151)
        a, b = a + extra/3, b + 2*extra/3
        for col in (a, b, wd):
            path([(x + col, y + ht * 0.17), (x + col, y + ht * 0.83)], theme["rule"], 0.65, 53)
        light = theme is THEMES[True]
        (cpu,), (ram,) = boxes(state["cpu"], light, state["mhz"], state["mem"])
        main, sub = theme["text"], theme["title"]
        mint, violet = theme["cpu"], theme["ram"]
        cpu_ink = cpu[2] if (cpu[3] or 0) > 0.7 else mint
        ram_ink = ram[2] if (ram[3] or 0) > 0.8 else violet
        head, mid = y + ht * 0.26, y + ht * 0.67
        fs, big = min(10.5, ht * 0.3), min(18.0, ht * 0.49)
        if compact:
            text(cpu[0], x + 2, head, a - 4, fs, sub, 1)
            text(cpu[1], x + 2, mid, a - 4, big, main if cpu_ink == mint else cpu_ink, 1)
        else:
            glyph("cpu", x + 9, head - fs * 0.54, fs * 1.08, mint)
            text("CPU", x + 21, head, 26, fs, mint)
            text(ghz_text(state["mhz"]), x + 44, head, a - 49, fs, sub, 2)
            text(cpu[1], x + 6, mid, 44, big, main)
            trace([row[0] for row in history], x + 51, mid - ht * 0.16, a - 60, ht * 0.33, 100, cpu_ink, 30)
        power, heat = sensor_values(state["watts"], state["celsius"], theme)
        for key, (value, color), at, icon_color in (
                ("power", power, head, theme["power"]),
                ("heat", heat, y + ht * 0.72, theme["blue"] if heat[1] == main else heat[1])):
            sz = min(ht * 0.32, 11 if compact else 13)
            offset = 4 if compact else 7
            glyph(key, x + a + offset, at - sz / 2, sz, icon_color)
            text(value, x + a + offset + sz, at, b - a - offset - sz - 4, min(ht * 0.357, 13), color, 1)
        if compact:
            text("RAM", x + b, head, wd - b, fs, ram_ink, 1)
            text(ram[1], x + b + 1, mid, wd - b - 2, min(14, big), main, 1)
        else:
            glyph("ram", x + b + 8, head - fs * 0.6, fs * 1.2, violet)
            text("RAM", x + b + 22, head, 29, fs, violet)
            if ram[3] is not None:
                text(f"{ram[3]:.0%}", x + b + 48, head, wd - b - 54, fs, sub, 2)
            text(ram[1].replace("G", " GB"), x + b + 6, y + ht * 0.588, wd - b - 12, min(14, ht * 0.38), main)
            thickness = max(1.5, ht * 0.067)
            length = wd - b - 18
            capsule(x + b + 9, y + ht * 0.827, length, thickness, thickness / 2, violet, 55)
            if ram[3]:
                capsule(x + b + 9, y + ht * 0.827, max(thickness, length * ram[3]),
                        thickness, thickness / 2, ram_ink)

        for i, mode in enumerate(("eco", "fast")):
            sx, sy = x + wd + 5 + 30*i, y + ht/2
            ink = theme["cpu" if i == 0 else "power"]
            on = state["power"]["selected"] == mode
            action = "switch:" + mode
            pad = min(27, ht-5)
            capsule(sx, sy-pad/2, 26, pad, min(pad/2, 8), ink, 255 if on else 55 if hot(action) else 20)
            sz = min(16, pad-4)
            glyph(mode, sx+13-sz/2, sy-sz/2, sz, theme["bg"] if on else ink)
            if on and state["power"]["effective"] and state["power"]["effective"] != mode:
                dot(sx+23, sy-pad/2+3, 3.8, theme["bg"])
                dot(sx+23, sy-pad/2+3, 2.55, theme["red"])
            hits.append((sx-1.5, y+1, 29, ht-2, action))

    def hot(action):
        return state["hover"] == action

    def outline(x, y, wd, ht, radius, color, alpha=115, weight=1):
        shape = rounded(x*scale, y*scale, wd*scale, ht*scale, radius*scale)
        pen = pen_for(color, weight, alpha)
        gp.GdipDrawPath(gfx, pen, shape)
        gp.GdipDeletePen(pen)
        gp.GdipDeletePath(shape)

    def wash(x, y, wd, ht, radius, start, end, sideways=False):
        shape = rounded(x*scale, y*scale, wd*scale, ht*scale, radius*scale)
        fill(shape, gradient(x*scale, y*scale, (x+wd if sideways else x)*scale,
                             (y if sideways else y+ht)*scale, start, end))
        gp.GdipDeletePath(shape)

    def picture(i, x, y, wd, ht, radius):
        if not gallery:
            gp.GdipLoadImageFromFile(str(Path(__file__).with_name("scenes.png")), ctypes.byref(gallery))
        capsule(x, y, wd, ht, radius, (21, 42, 65))
        is_photo = i >= len(nature.CLASSICS) if nature else False
        if is_photo and i not in posters:
            if len(posters) >= 12:
                old = posters.pop(next(iter(posters)))
                if old:
                    gp.GdipDisposeImage(old)
            key = tuple(nature.GALLERY)[i]
            path = Path(__file__).with_name("vistas") / (key+".small.jpg")
            posters[i] = P()
            gp.GdipLoadImageFromFile(str(path), ctypes.byref(posters[i]))
        image = posters[i] if is_photo else gallery
        if not image:
            return
        saved = UI()
        gp.GdipSaveGraphics(gfx, ctypes.byref(saved))
        clip = rounded(x*scale, y*scale, wd*scale, ht*scale, radius*scale)
        gp.GdipSetClipPath(gfx, clip, 0)
        gp.GdipDeletePath(clip)
        gp.GdipSetInterpolationMode(gfx, 7)
        sh = min(124, round(286*ht/wd))
        sw = min(286, round(124*wd/ht))
        left, top = i%3*288+(288-sw)//2, i//3*126+(1 if wd>300 else (126-sh)//2)
        if is_photo:
            sw, sh = 720, round(720*ht/wd)
            left, top = 0, (450-sh)//2
        gp.GdipDrawImageRectRectI(gfx, image, round(x*scale), round(y*scale), px(wd), px(ht),
                                  left, top,
                                  sw, sh, 2, None, None, None)
        gp.GdipRestoreGraphics(gfx, saved)

    def toggle(x, y, on, action, theme):
        color = theme["cpu"] if on else theme["grey"]
        capsule(x, y-9, 33, 18, 9, color, 255 if on else 117)
        dot(x+(24 if on else 9), y, 6.3, theme["bg"] if on else theme["text"])
        if hot(action):
            outline(x-2, y-11, 37, 22, 11, color, 150)

    def header(theme):
        main, sub, accent = theme["text"], theme["title"], theme["cpu"]
        surface(0, 0, DETAIL_WIDTH, PANEL_HEIGHT, 19, theme)
        active = nature.scene_choice(config, time.time())[0] if panel else None
        picture(tuple(nature.GALLERY).index(active) if panel else 0, 7, 7, 362, 91, 14)
        wash(7, 7, 362, 91, 14, (3, 10, 27, 218), (5, 15, 33, 0), True)
        wash(7, 7, 362, 91, 14, (4, 11, 32, 0), (5, 13, 29, 82))
        white, mint = (255, 255, 255), (110, 248, 209)
        glyph("land", 21, 21, 16, mint)
        text("X-DEVQUEU", 41, 28, 118, 10.5, white)
        title = nature.GALLERY[active] if panel else "Điều khiển"
        text(title, 17, 64, 158, min(22, 260/len(title)), white)
        if panel:
            dot(191, 66, 12, white, 82 if hot("next") else 41)
            path([(189, 62), (193, 66), (189, 70)], white, 1.6)
            hits.append((16, 45, 194, 42, "next"))
        power = state["power"]
        percent = power["percent"]
        capsule(231, 17, 94, 23, 11, (6, 17, 33), 175)
        outline(242, 23, 19, 10, 2, mint, 240, 1.1)
        capsule(262, 26, 2, 4, .8, mint)
        if percent:
            capsule(244, 25, max(1, 15*percent/100), 6, .5, mint if percent > 15 else (255, 133, 115))
        text("—" if percent is None else f"{percent}%", 266, 28, 39, 11.6, white, 1)
        if power["source"] == "AC":
            glyph("fast", 304, 22, 12, (255, 206, 99))
        dot(345, 28, 12, (9, 20, 39), 238 if hot("close") else 155)
        for sign in (-1, 1):
            path([(341, 28+sign*4), (349, 28-sign*4)], white, 1.45)
        hits.append((330, 13, 30, 30, "close"))
        tabs = [("menu", "Điều khiển", "balanced"), ("gallery", "Cảnh nền", "land"),
                ("details", "Hiệu năng", "pulse")]
        if not panel:
            tabs.pop(1)
        step = 348 / len(tabs)
        capsule(12, 106, 352, 34, 11, theme["rule"], 20)
        for i, (key, title, icon) in enumerate(tabs):
            x = 14 + i*step
            on = state["view"] == key
            ink = accent if on else main if hot(key) else sub
            if on or hot(key):
                capsule(x, 108, step-1, 30, 9, accent if on else theme["rule"], 43 if on else 17)
            glyph(icon, x+step/2-44, 116, 14, ink)
            text(title, x+step/2-27, 122.5, 79, 11.7, ink, 1)
            hits.append((x, 106, step, 34, key))

    def draw_menu(theme):
        main, sub, rule, accent = theme["text"], theme["title"], theme["rule"], theme["cpu"]
        p = state["power"]
        text("Chế độ nguồn", 13, 158, 174, 13.6, main)
        source = {"AC": "Đang cắm sạc", "DC": "Đang dùng pin"}.get(p["source"], "Chưa rõ nguồn")
        text(source, 210, 158, 153, 10.7, sub, 2, False)
        for i, (mode, label) in enumerate(POWER_MODES.items()):
            x = 14 + i*118
            on = p["selected"] == mode
            ink = (accent, theme["blue"], theme["power"])[i]
            action = "mode:" + mode
            wash(x, 173, 112, 61, 11, (*ink, 57 if on else 32 if hot(action) else 16),
                 (*ink, 22 if on else 8))
            outline(x+.4, 173.4, 111.2, 60.2, 11, ink, 212 if on else 118 if hot(action) else 40, 1.15 if on else .8)
            glyph(mode, x+46, 182, 20, ink)
            text(label, x+2, 218, 108, 11.3, ink if on else main, 1)
            if on:
                dot(x+98, 186, 6, ink)
                path([(x+95, 186), (x+97.5, 188), (x+101, 184)], theme["bg"], 1.45)
            hits.append((x, 173, 112, 61, action))
        note = state["error"] or power_note(p)
        differs = p["saver"] or p["effective"] and p["effective"] != p["selected"]
        indicator = theme["red"] if state["error"] else theme["power"] if differs else accent
        dot(21, 249, 3, indicator)
        text(note, 28, 248.5, 333, 10.7, sub, 0, False)
        capsule(14, 265, 348, 48, 12, rule, 16 if not hot("autoPower") else 31)
        glyph("fast", 25, 280, 18, theme["power"])
        text("Tự đổi khi cắm hoặc rút sạc", 49, 279, 251, 12, main)
        text("Cắm sạc · Hiệu năng cao     Rút sạc · Cân bằng", 49, 297, 256, 10.3, sub, 0, False)
        toggle(316, 289, config["autoPower"], "autoPower", theme)
        hits.append((14, 265, 348, 48, "autoPower"))
        text("Giao diện", 13, 333, 143, 13.5, main)
        studio_link(200, 333, theme)
        for i, (style, title) in enumerate(STYLES.items()):
            x = 14 + i*118
            action = "style:" + style
            on = config["theme"] == style
            capsule(x, 348, 112, 36, 10, rule, 31 if hot(action) else 16)
            if on:
                outline(x+.5, 348.5, 111, 35, 10, accent, 198, 1.1)
            if style == "auto":
                for j in range(4):
                    capsule(x+10+j%2*8, 359+j//2*8, 7, 7, 1, theme["blue"])
            if style == "dark":
                dot(x+18, 366, 7.5, theme["ram"])
                dot(x+21, 363.5, 6.2, theme["top"])
                dot(x+25, 360, 1.4, theme["ram"])
            if style == "light":
                dot(x+18, 366, 4.8, theme["power"])
                for j in range(8):
                    a = math.pi*j/4
                    path([(x+18+r*math.cos(a), 366+r*math.sin(a)) for r in (6.7, 9)], theme["power"], 1.4)
            text(title, x+29, 365, 80, 10.8, accent if on else main, 1)
            hits.append((x, 348, 112, 36, action))
        choices = (("Taskbar", "bar", "nature", panel), ("Desktop", "display", "natureDesktop", panel),
                   ("Thu gọn", "compact", "compact", True), ("Khay hệ thống", "tray", "systemTray", tray_window))
        for i, (label, icon, key, enabled) in enumerate(choices):
            x = 14+i*88
            action = "toggle:" + key
            capsule(x, 397, 84, 63, 12, rule, 29 if hot(action) else 14)
            glyph(icon, x+9, 408, 16, (theme["blue"], theme["ram"], accent, theme["power"])[i])
            toggle(x+42, 416, enabled and config[key], action, theme)
            text(label, x+4, 443, 76, 11.3, main if enabled else theme["grey"], 1)
            if enabled:
                hits.append((x, 397, 84, 63, action))
        path([(16, 474), (360, 474)], rule, .65, 40)
        for x, icon, label, action in ((21, "reload", "Làm mới", "reload"), (274, "quit", "Thoát", "quit")):
            ink = theme["red"] if action == "quit" else accent
            if hot(action):
                capsule(x-7, 480, 96, 29, 9, ink, 22)
            glyph(icon, x, 487, 15, ink)
            text(label, x+19, 494, 69, 11.6, ink)
            hits.append((x-7, 480, 96, 29, action))


    def draw_details(theme):
        main, sub, rule = theme["text"], theme["title"], theme["rule"]
        measures = (("Tải CPU", "cpu", "%", 100), ("Xung nhịp", "blue", "GHz", 0),
                    ("Công suất", "power", "W", 0), ("Nhiệt độ", "red", "°C", 100),
                    ("RAM", "ram", "%", 100))
        index = state["metric"]
        name, accent, _, limit = measures[index]
        color = theme[accent]
        values = [row[index] for row in history]
        peak = series_stats(values)[1]
        wash(14, 151, 348, 119, 13, (*color, 27), (*color, 6))
        text(name, 24, 169, 145, 13, main)
        text(f"{len(history)} mẫu gần nhất", 172, 169, 180, 11, sub, 2, False)
        for y in (195, 226, 257):
            path([(28, y), (348, y)], rule, .7, 45)
        if peak is not None:
            trace(values, 28, 195, 318, 62, limit or max(1, peak*1.08), color, HISTORY)
        for label, x, wd in (("CẢM BIẾN", 14, 91), ("HIỆN TẠI", 125, 82), ("TRUNG BÌNH", 213, 77), ("ĐỈNH", 294, 58)):
            text(label, x, 288, wd, 9.5, sub, 0 if x==14 else 2)
        for i, (label, key, suffix, _) in enumerate(measures):
            y = 316 + i*37
            action = "metric:" + str(i)
            if i == index or hot(action):
                capsule(14, y-16, 348, 33, 9, theme[key], 32 if i==index else 17)
            dot(26, y, 3.7, theme[key])
            text(label, 34, y, 99, 12, main)
            values = [row[i] for row in history]
            for j, value in enumerate((values[-1] if values else None, *series_stats(values))):
                val = "—" if value is None else f"{value:.{2 if suffix=='GHz' else 0}f}"
                if not j and value is not None:
                    val += suffix
                text(val, (127, 210, 292)[j], y, (80, 80, 60)[j], 12.9, main if not j else sub, 2, not j)
            hits.append((14, y-17, 348, 35, action))
        text("Chọn một chỉ số để xem biểu đồ", 16, 495, 344, 10.7, sub, 1, False)

    def studio_link(x, y, theme):
        capsule(x, y-12, 161, 25, 8, theme["cpu"], 56 if hot("studio") else 28)
        glyph("land", x+10, y-7, 15, theme["cpu"])
        text("Mở thư viện 4K  ↗", x+30, y, 124, 11.6, theme["cpu"], 1)
        hits.append((x, y-12, 161, 25, "studio"))

    def draw_gallery(theme):
        main, sub, accent = theme["text"], theme["title"], theme["cpu"]
        active = nature.scene_choice(config, time.time())[0]
        white = (255, 255, 255)
        photos = tuple(nature.VISTAS)
        pages = (len(photos)+7)//8
        page = state.get("catalog_page", 0)
        if pages:
            capsule(224, 51, 130, 28, 10, (6, 17, 33), 178)
            for x, sign, action in ((243, -1, "page-back"), (336, 1, "page-next")):
                if hot(action):
                    dot(x, 65, 11, white, 47)
                path([(x-sign*2, 61), (x+sign*2, 65), (x-sign*2, 69)], white, 1.4)
                hits.append((x-18, 50, 36, 30, action))
            label = "Cổ điển" if page == pages else f"4K  {page+1}/{pages}"
            text(label, 259, 64, 61, 11, white, 1)
        if page < pages:
            names = photos[page*8:page*8+8]
            wash(251, 276, 110, 54, 9, (*accent, 54), (*accent, 30))
            glyph("land", 297, 283, 18, accent)
            text("Xem tất cả  ↗", 253, 316, 106, 11, accent, 1)
            hits.append((251, 276, 110, 54, "studio"))
        else:
            names = nature.CLASSICS
        for i, name in enumerate(names):
            title = nature.GALLERY[name]
            x, y = 15 + i%3*118, 152 + i//3*62
            chosen = name == active
            action = {"natureScene": name}
            picture(tuple(nature.GALLERY).index(name), x, y, 110, 54, 9)
            wash(x, y, 110, 54, 9, (6, 14, 28, 0), (3, 11, 26, 229))
            text(title, x+4, y+41, 102, min(11, 174/len(title)), white, 1)
            if chosen or hot(action):
                outline(x-.8, y-.8, 111.6, 55.6, 10, accent, 255 if chosen else 147, 1.65)
            if chosen:
                dot(x+98, y+12, 7, accent)
                path([(x+94.8, y+12), (x+97.3, y+14.5), (x+101.3, y+9.6)], theme["bg"], 1.5)
            hits.append((x, y, 110, 54, action))
        for i, (title, labels, selected, changes) in enumerate(scene_options(config)):
            y = 340+i*29
            text(title, 14, y+11, 107, 11.4, main)
            capsule(123, y, 238, 24, 8, theme["rule"], 20)
            for j, (label, change) in enumerate(zip(labels, changes)):
                x = 125+j*79
                if selected == j or hot(change):
                    capsule(x, y+2, 76, 20, 6, accent, 43 if selected == j else 20)
                text(label, x, y+11, 76, 10.5, accent if selected == j else sub, 1)
                hits.append((x, y, 78, 24, change))
        action = {"iconsFront": not config["iconsFront"]}
        toggle(15, 497, config["iconsFront"], action, theme)
        text("Ưu tiên biểu tượng", 53, 496, 146, 10.8, main)
        hits.append((11, 484, 188, 26, action))
        if page < pages and not panel.failed and desktop.status != "error":
            action = "classics"
            capsule(208, 484, 151, 25, 8, accent, 47 if hot(action) else 23)
            text("Bộ cảnh cổ điển", 209, 496, 149, 11, accent, 1)
            hits.append((208, 484, 151, 25, action))
        elif panel.failed or desktop.status == "error":
            text("Lỗi GPU taskbar" if panel.failed else "Lỗi desktop", 200, 496, 159, 11, theme["red"], 2)
        else:
            studio_link(200, 496, theme)

    def draw_controls(x, y, ht, theme, language):
        cy, rule = y+ht/2, theme["rule"]
        for start, stop, action in TRAY_TARGETS:
            hits.append((x+start, y, stop-start, ht, action))
            if hot(action):
                capsule(x+start+1, cy-13, stop-start-2, 26, 7, theme["blue"], 43)
        path([(x+9, cy+2.5), (x+14.5, cy-3), (x+20, cy+2.5)], theme["text"], 1.85)
        capsule(x+29, cy-10, 35, 20, 6, theme["blue"], 30)
        text(language, x+29, cy-.5, 35, 11, theme["blue"], 1)
        end = x+CONTROLS_WIDTH
        path([(end, y+ht*.17), (end, y+ht*.83)], rule, .65, 53)

    def draw_tray(theme, geometry, wifi, audio, power, clock):
        (_, _, width, height_px), centers = geometry
        wd, ht = width/scale, height_px/scale
        net, speaker, cell, watch = centers
        # Chừa lề cho số 100% mà vẫn giữ mỗi biểu tượng trong vùng bấm gốc.
        net += 4
        speaker += 4
        clock_left = 2*watch-wd
        cut = clock_left-3
        avail = min(2*(cell-speaker-13), 2*(cut-cell)-2)
        compact = avail < 38
        ink, rule = theme["text"], theme["rule"]
        label, volume, battery, status = tray_module.readings(wifi, audio, power)
        # Nền đặc che chữ gốc ngay cả khi cảnh taskbar để trong suốt.
        if state.get("joined"):
            path([(.25, ht*.17), (.25, ht*.83)], rule, .65, 53)
        else:
            capsule(0, 0, wd, ht, 9, theme["bg"])
            surface(0, 0, wd, ht, 9, theme)
        wash(cut+.5, 1.3, wd-cut-2, ht-2.6, 8, (*theme["blue"], 20), (*theme["blue"], 3), True)
        path([(cut, 7), (cut, ht-7)], rule, .7, 60)
        y, base = ht*.326, ht*.72

        def arc(x, cy, r, start, stop, color, bright):
            path([(x+r*math.cos(a), cy+r*math.sin(a)) for a in
                  (start+(stop-start)*i/12 for i in range(13))], color, 1.65, 255 if bright else 62)

        connected, quality = wifi
        blue = theme["blue"] if connected else theme["grey"]
        for radius, threshold in ((5, 0), (8.5, 34), (12, 67)):
            arc(net, y+5.6, radius, -2.36, -.78, blue, connected and (quality is None or quality >= threshold))
        dot(net, y+5.1, 1.6, blue)
        if connected is False:
            path([(net-6, y-6), (net+6, y+6)], theme["red"], 1.6)
        text(label, net-12, base, 24, 10, ink, 1)

        level, muted = audio
        violet = theme["red"] if muted else theme["ram"] if level is not None else theme["grey"]
        path([(speaker+x, y+dy) for x, dy in ((-8, -2.8), (-5, -2.8), (-1, -6.5), (-1, 6.5),
                                               (-5, 2.8), (-8, 2.8))], violet, filled=True)
        if muted:
            for s in (-1, 1):
                path([(speaker+2, y+2.7*s), (speaker+7.4, y-2.7*s)], violet, 1.55)
        else:
            for r, threshold in ((5, 1), (8.4, 50)):
                arc(speaker-.7, y, r, -.79, .79, violet, level is not None and level >= threshold)
        text(volume, speaker-13, base, 26, 10, ink, 1)

        percent = power["percent"]
        color = theme["red"] if status == "Yếu" else theme["green"] if percent is not None else theme["grey"]
        badge = status in ("AC", "Sạc", "Đầy") or power["saver"]
        cx = cell - (8 if not compact and badge else 1)
        outline(cx-8.8, y-4.8, 17.6, 9.6, 2.3, color, 240, 1.35)
        capsule(cx+10.2, y-2.2, 1.8, 4.4, .85, color)
        if percent:
            length = max(1, 13.8*percent/100)
            capsule(cx-6.9, y-2.95, length, 5.9, min(1.08, length/2), color)
        if compact and status in ("Sạc", "AC", "Đầy"):
            glyph("fast", cx-4.4, y-4.5, 9, theme["power"])
        elif not compact and status:
            if status == "Sạc":
                glyph("fast", cx+13.5, y-6.5, 13, theme["power"])
            elif status in ("AC", "Đầy"):
                for dx in (17, 21):
                    path([(cx+dx, y-6), (cx+dx, y-2)], theme["power"], 1.7)
                capsule(cx+15, y-2.5, 8, 5.8, 1.9, theme["power"])
                path([(cx+19, y+3), (cx+19, y+6)], theme["power"], 1.7)
            elif power["saver"]:
                glyph("eco", cx+13.5, y-6, 12, color)
        label = battery if compact or not status else f"{battery} {status}"
        text(label, cell-avail/2, base, avail, 10.2, color if status == "Yếu" else ink, 1)
        text(clock[0], clock_left, ht*.31, wd-clock_left-1, 16, ink, 1)
        text(clock[1], clock_left, base, wd-clock_left-1, 10.6, theme["title"], 1)

    def present(window, x, y, wd, ht, ox=0, oy=0):
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        pair = ctypes.c_long * 2
        return u.UpdateLayeredWindow(window, None, pair(x, y), pair(wd, ht), memdc, pair(ox, oy), 0, blend, 2)

    def render():
        light = state["light"] if config["theme"] == "auto" else config["theme"] == "light"
        theme = THEMES[light]
        gp.GdipGraphicsClear(gfx, 0)
        view = state["view"]
        expanded = view != "close"
        hint = state["notice"]
        if not hint and state["hover"] in ("switch:eco", "switch:fast"):
            key = state["hover"].split(":")[1]
            hint = POWER_MODES[key] + ("  ·  Nhấn để về Cân bằng" if key == state["power"]["selected"] else "")
        width = max(px(DETAIL_WIDTH), state["width"]) if expanded else state["width"]
        hits.clear()
        offset = px(PANEL_HEIGHT+8) if expanded else px(33) if hint else 0
        state["offset"] = offset
        if expanded:
            header(theme)
            {"gallery": draw_gallery, "details": draw_details, "menu": draw_menu}[view](theme)
        elif hint:
            wd = min(width/scale, max(110, len(hint)*6.25+25))
            surface(width/scale-wd, 0, wd, 28, 10, theme)
            text(hint, width/scale-wd+5, 13.5, wd-10, 11, theme["text"], 1)
        left, top = state["pos"]
        dx = strip_offset(left, state.get("bar", (0,))[0], state["width"], width)
        sample = state.get("tray")
        joined = state.get("joined")
        if sample:
            _, geometry, wifi, audio, language = sample
            (tx, ty, tw, th), _ = geometry
            ox, oy = (width, offset) if joined else (0, height+offset)
            if joined:
                th, ty = height, top
                x, y, wd, ht = dx/scale, offset/scale, (state["width"]+tw)/scale, height/scale
                # Vẽ một nền duy nhất cho cả dải, từ mũi tên đến đồng hồ.
                capsule(x, y, wd, ht, 10, theme["bg"])
                surface(x, y, wd, ht, 10, theme)
                draw_controls(x, y, ht, theme, language)
            local = time.localtime()
            clock = time.strftime("%H:%M", local), time.strftime("%d/%m/%Y", local)
            saved = UI()
            gp.GdipSaveGraphics(gfx, ctypes.byref(saved))
            gp.GdipTranslateWorldTransform(gfx, ox, oy, 0)
            draw_tray(theme, ((tx, ty, tw, th), geometry[1]), wifi, audio, state["power"], clock)
            gp.GdipRestoreGraphics(gfx, saved)
        prefix = CONTROLS_WIDTH if joined else 0
        draw_strip(dx/scale+prefix, offset/scale, state["width"]/scale-prefix,
                   height/scale, theme, state["compact"])
        present(hwnd, left-dx, top-offset, width, height+offset)
        # Chuyển phần phải của cùng bitmap sang lớp cho chuột đi qua.
        if sample and present(tray_window, tx, ty, tw, th, ox, oy):
            u.SetWindowPos(tray_window, w.HWND(-1), 0, 0, 0, 0, 0x0053)
        elif tray_window:
            u.ShowWindow(tray_window, 0)

    def place():
        nonlocal height
        state.update(tray=None, joined=False)
        bar = u.FindWindowW("Shell_TrayWnd", None)
        r = w.RECT()
        if not bar or not u.GetWindowRect(bar, ctypes.byref(r)):
            return
        right = r.right
        tray = u.FindWindowExW(bar, None, "TrayNotifyWnd", None)
        t = w.RECT()
        if tray and u.GetWindowRect(tray, ctypes.byref(t)) and r.left < t.left < r.right:
            right = t.left  # neo sát mép trái khay hệ thống
        state["tray_left"] = right-r.left
        state["bar_top"] = r.top
        state["bar"] = (r.left, r.top, r.right, r.bottom)
        tiles = None
        if panel and panel.enabled and panel.shown and panel.rect == (r.left, r.top, r.right - r.left, r.bottom - r.top):
            tiles = panel.tiles
        state["tray"] = valid_tray(bar)
        height = px(config["size"])
        sample = state["tray"]
        if sample and sample[-1] and not config["offsetX"] and not config["offsetY"]:
            tx, _, tw, _ = sample[1][0]
            slot = joined_slot(tiles, right-r.left, r.right-r.left, tx-r.left, tx+tw-r.left,
                               scale, config["compact"], state.get("scanned_left"))
            if slot:
                left, width, compact = slot
                height = min(r.bottom-r.top, max(px(40), height))
                state.update(joined=True, width=width, compact=compact,
                             pos=(r.left+left, r.top+(r.bottom-r.top-height)//2))
                return
        anchor = right - r.left - round(config["offsetX"] * scale)
        edge, compact = taskbar_slot(tiles, anchor, px(FULL_WIDTH), px(COMPACT_WIDTH), config["compact"])
        state["compact"] = compact
        state["width"] = px(COMPACT_WIDTH if compact else FULL_WIDTH)
        state["pos"] = (r.left + edge - state["width"],
                        r.top + (r.bottom - r.top - height) // 2 + round(config["offsetY"] * scale))

    stop, wake = threading.Event(), threading.Event()
    pending = deque(maxlen=1)

    # Dùng cửa sổ sở hữu riêng để cảnh vẽ phía sau, chuột đi thẳng tới Explorer.
    tray_window = tray_module = None
    tray_samples = deque(maxlen=1)
    tray_wake = threading.Event()
    tray_actions = deque(maxlen=1)

    def tray_worker():
        try:
            provider = tray_module.NativeTray()
        except (OSError, AttributeError):
            return
        try:
            while not stop.is_set():
                tray_wake.clear()
                if not config["systemTray"]:
                    tray_wake.wait()
                    continue
                try:
                    action = tray_actions.pop()
                except IndexError:
                    action = None
                if action:
                    bar = u.FindWindowW("Shell_TrayWnd", None)
                    try:
                        opened = bar and provider.buttons(bar, action)
                    except (OSError, AttributeError):
                        opened = False
                    u.PostMessageW(hwnd, 0x8003, int(bool(opened)), 0)
                try:
                    reading = provider.snapshot(scale)
                except (OSError, AttributeError):
                    reading = None
                # Không xóa mẫu tốt vì một lần Explorer đang mở/đóng bảng bị thiếu dữ liệu.
                if reading:
                    tray_samples.append((time.monotonic(), reading))
                u.PostMessageW(hwnd, 0x8002, 0, 0)
                tray_wake.wait(max(.2, 1-time.time()%1))
        finally:
            provider.close()

    def valid_tray(bar):
        stamp, sample = tray_samples[-1] if tray_samples else (0, None)
        if not tray_window or not config["systemTray"] or not sample or time.monotonic()-stamp > 3:
            return None
        (original, bounds), (rect, _), *_ = sample
        current = tray_module.NativeTray.bounds(bar)
        if original != bar or rect[2] > px(300) or not compatible_tray(bounds, current, scale):
            return None
        return sample

    def worker():
        """Luồng nền: lấy dữ liệu mỗi `intervalSeconds` giây rồi báo luồng giao diện vẽ lại."""
        counters = {}
        previous = None
        try:
            for key, reader in (("mhz", ActualFrequency), ("watts", PackagePower), ("celsius", PackageTemperature)):
                try:
                    counters[key] = reader()
                except (OSError, AttributeError):
                    pass
            while not stop.is_set():
                started = time.monotonic()
                times = system_cpu_times()  # CPU, RAM, GHz là của Windows
                snapshot = {"cpu": cpu_busy(previous, times), "mem": system_memory(), "mhz": None,
                            "watts": None, "celsius": None}
                previous = times
                for key, counter in counters.items():
                    try:
                        snapshot[key] = counter.sample()
                    except OSError:
                        pass
                pending.append(snapshot)
                u.PostMessageW(hwnd, 0x8001, 0, 0)  # WM_APP + 1
                wake.wait(max(0.0, config["intervalSeconds"] - (time.monotonic() - started)))
                wake.clear()
        finally:
            for counter in counters.values():
                counter.close()

    g.GetPixel.argtypes = [P, I, I]
    g.GetPixel.restype = w.DWORD

    def sample_taskbar():
        """Màu taskbar thật (khớp cả khi taskbar đổi màu theo hình nền/màu nhấn).

        Lấy ở mép trên taskbar, bên trái widget, nơi biểu tượng ứng dụng không vẽ tới.
        """
        if "bar_top" not in state:
            return None
        x, y = state["pos"][0] - px(6), state["bar_top"] + px(3)
        if x < 0:
            return None
        dc = u.GetDC(None)
        value = g.GetPixel(dc, x, y)
        u.ReleaseDC(None, dc)
        return None if value == 0xFFFFFFFF else (value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)

    def notify(message):
        state["notice"] = message
        u.SetTimer(hwnd, 19, 3300, None)

    def apply_power(key, toggle_mode):
        updated, error = select_power(device, key, state["power"], toggle_mode)
        state["power"] = updated
        state["error"] = error or ""
        if error:
            notify(error)
            return
        label = POWER_MODES[updated["selected"]]
        if updated["effective"] and updated["selected"] != updated["effective"]:
            label += "  ·  Máy dùng " + POWER_MODES[updated["effective"]]
        notify(label)

    def sync_power():
        power = device.read()
        wanted = automatic_power(config["autoPower"], state["previous"], power)
        if state["power"] != power:
            state["error"] = ""
        state["power"] = power
        if power["selected"]:
            state["previous"] = power["source"]
        if wanted:
            apply_power(wanted, False)

    def refresh():
        nonlocal last_config
        try:
            stamp = config_path.stat().st_mtime_ns
            if stamp != last_config:
                saved = load_config(config_path)
                config.update({key: saved[key] for key in LANDSCAPE})
                last_config = stamp
        except OSError:
            pass
        if panel and nature.shuffled(config) and (config["natureDesktop"] or config["nature"]):
            step = nature.shuffle_step(config, time.time())
            if step and save_style(config_path, step, step):
                config.update(step)
        sync_power()
        runtime = scene_runtime(config, state["power"])
        current = {key: runtime[key] for key in LANDSCAPE}
        if panel and state["scene_config"] != current:
            panel.config = current
            panel.configure()
            desktop.configure(current)
            state["scene_config"] = current
        place()
        state["bg"] = (panel.taskbar_color if panel and panel.shown else None) or sample_taskbar() or state["bg"]
        if state["bg"]:
            state["light"] = is_light(state["bg"])
        render()
        u.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
        if panel and "bar" in state:
            previous_tiles = panel.tiles
            panel.place(state["bar"], state["light"])
            if panel.tiles is not previous_tiles:
                state["scanned_left"] = state["tray_left"]

    def update_settings(changes):
        config.update(changes)
        if not save_style(config_path, config, changes):
            u.MessageBoxW(hwnd, "Không lưu được cấu hình. Lựa chọn chỉ áp dụng trong phiên này.", "X-DevQueu", 0x30)
        if "systemTray" in changes:
            if not config["systemTray"]:
                clicks.busy = False
                tray_actions.clear()
            tray_wake.set()
        if changes.get("autoPower"):
            state["previous"] = None
        refresh()

    def show_view(view):
        state.update(view=view, hover=None, notice="")
        if view != "close":
            u.SetTimer(hwnd, 17, 30000 if view == "details" else 90000, None)
            u.SetTimer(hwnd, 18, 85, None)
        else:
            u.KillTimer(hwnd, 17)
            u.KillTimer(hwnd, 18)
        refresh()

    def target_at(lparam):
        x = (lparam & 0xffff) / scale
        y = ((lparam >> 16) & 0xffff) / scale
        action = hit_action(hits, x, y)
        if action is None and y*scale >= state["offset"]:
            return "details" if state["view"] == "close" else "close"
        return action

    def click(action):
        if state["view"] != "close":
            u.SetTimer(hwnd, 17, 30000 if state["view"] == "details" else 90000, None)
        if isinstance(action, dict):
            if "natureMinutes" in action:
                action = dict(action, natureEpoch=int(time.time()))
                if nature.shuffled(config):
                    action["natureOffset"] = config["natureOffset"]
                elif config["natureScene"] in nature.VISTAS:
                    action.update(natureScene="cinema", naturePlaylist="", natureOrder="")
            update_settings(action)
        elif action in ("menu", "details", "gallery", "close"):
            if action == "gallery":
                photos = tuple(nature.VISTAS)
                active = nature.scene_choice(config, time.time())[0]
                state["catalog_page"] = photos.index(active)//8 if active in photos else 0
            show_view(action)
        elif action in ("page-next", "page-back", "classics"):
            pages = (len(nature.VISTAS)+7)//8
            delta = 1 if action == "page-next" else -1
            state["catalog_page"] = pages if action == "classics" else (state.get("catalog_page", 0)+delta) % (pages+1)
            render()
        elif action.startswith(("mode:", "switch:")):
            apply_power(action.split(":")[1], action.startswith("switch:"))
            if state["view"] in ("details", "gallery"):
                show_view("menu")
            else:
                refresh()
        elif action in ("overflow", "language"):
            if state["view"] != "close":
                show_view("close")
            tray_actions.append(action)
            tray_wake.set()
        elif action == "autoPower":
            update_settings({"autoPower": not config["autoPower"]})
        elif action.startswith("metric:"):
            state["metric"] = int(action.split(":")[1])
            render()
        elif action.startswith("style:"):
            update_settings({"theme": action.split(":")[1]})
        elif action.startswith("toggle:"):
            key = action.split(":")[1]
            update_settings({key: not config[key]})
        elif action == "studio":
            show_view("close")
            try:
                subprocess.Popen([str(Path(__file__).with_name("X-DevQueu.exe"))])
            except OSError:
                u.MessageBoxW(hwnd, "Không mở được thư viện 4K. Hãy cài lại ứng dụng.", "X-DevQueu", 0x30)
        elif action == "next":
            if nature.shuffled(config):
                update_settings(nature.shuffle_step(config, time.time(), advance=True))
            elif config["natureScene"] in ("auto", "cinema"):
                update_settings({"natureOffset": (config["natureOffset"] + 1) % len(nature.rotation(config))})
            else:
                names = tuple(nature.GALLERY)
                index = names.index(nature.scene_choice(config, time.time())[0])
                update_settings({"natureScene": names[(index + 1) % len(names)]})
        elif action == "reload":
            wake.set()
            state["error"] = ""
            refresh()
        elif action == "quit":
            u.PostMessageW(hwnd, 0x0010, 0, 0)

    class Track(ctypes.Structure):
        _fields_ = [("size", UI), ("flags", UI), ("window", w.HWND), ("delay", UI)]

    def hover(action):
        if state["hover"] != action:
            state["hover"] = action
            render()

    def timer(ident):
        if ident == 19:
            u.KillTimer(hwnd, 19)
            state["notice"] = ""
            render()
        if state["view"] == "close":
            return
        if ident == 17:
            show_view("close")
        if ident == 18 and (u.GetAsyncKeyState(1) & 0x8000 or u.GetAsyncKeyState(2) & 0x8000):
            point = w.POINT()
            valid = u.GetCursorPos(ctypes.byref(point)) and u.ScreenToClient(hwnd, ctypes.byref(point))
            width = max(px(DETAIL_WIDTH), state["width"])
            if valid and not (0 <= point.x < width and 0 <= point.y < state["offset"]+height):
                show_view("close")

    wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    def proc(handle, msg, wparam, lparam):
        if msg == 0x8002:
            place()
            render()
            return 0
        if msg == 0x8003:
            clicks.busy = False
            if not wparam:
                notify("Không mở được nút khay Windows")
            return 0
        if msg == 0x8001:
            if pending:
                sample = pending.pop()
                state.update(sample)
                history.append(sample_row(**sample))
            refresh()
            return 0
        if msg == 0x0218 and wparam in (0x000A, 0x0012):  # đổi nguồn hoặc thức dậy
            wake.set()
            return 1
        if msg == 0x0200:  # WM_MOUSEMOVE
            if not state["tracking"]:
                track = Track(ctypes.sizeof(Track), 2, handle, 0)
                state["tracking"] = bool(u.TrackMouseEvent(ctypes.byref(track)))
            hover(hit_action(hits, (lparam & 0xffff)/scale, ((lparam >> 16) & 0xffff)/scale))
            return 0
        if msg in (0x001F, 0x0215, 0x02A3):  # WM_CANCELMODE, WM_CAPTURECHANGED, WM_MOUSELEAVE
            clicks.pressed = None
            if msg == 0x02A3:
                state["tracking"] = False
                hover(None)
                return 0
        if msg == 0x0201:  # WM_LBUTTONDOWN
            clicks.pressed = target_at(lparam)
            return 0
        if msg == 0x0202:  # WM_LBUTTONUP
            target = target_at(lparam)
            if clicks.release(target, time.monotonic()):
                click(target)
            return 0
        if msg == 0x0113:
            timer(wparam)
            return 0
        if msg == 0x0205:
            show_view("close" if state["view"] == "menu" else "menu")
            return 0


        if msg == 0x0010:  # WM_CLOSE, kết thúc tiến trình nền trước khi bộ cài thấy widget đã thoát
            desktop.close()
            u.DestroyWindow(handle)
            return 0
        if msg == 0x0002:  # WM_DESTROY
            u.PostQuitMessage(0)
            return 0
        return u.DefWindowProcW(handle, msg, wparam, lparam)

    callback = wndproc(proc)

    class WndClass(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("proc", wndproc), ("cb", ctypes.c_int), ("wnd", ctypes.c_int),
                    ("inst", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("bg", w.HANDLE),
                    ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    inst = k.GetModuleHandleW(None)
    u.LoadCursorW.restype = w.HANDLE
    cursor = u.LoadCursorW(None, ctypes.cast(32649, w.LPCWSTR))  # IDC_HAND
    u.RegisterClassW(ctypes.byref(WndClass(0, callback, 0, 0, inst, None, cursor, None, None, "DevqWidget")))
    ex_style = 0x00000080 | 0x00000008 | 0x08000000 | 0x00080000  # TOOLWINDOW|TOPMOST|NOACTIVATE|LAYERED
    hwnd = u.CreateWindowExW(ex_style, "DevqWidget", "devq", 0x80000000, 0, 0, state["width"], height,
                             None, None, inst, None)
    if not hwnd:
        return 1
    panel = None
    try:
        nature = load_nature()
        if nature:
            panel = nature.Panel(config, scale, hwnd)
    except Exception:
        logging.getLogger(__name__).debug("Không thể khởi tạo cảnh thiên nhiên", exc_info=True)
        if panel:
            panel.close()
        panel = None
    try:
        tray_module = load_sidecar(TRAY_FILE)
        if tray_module:
            tray_window = u.CreateWindowExW(ex_style | 0x20, "STATIC", "Devq System Tray", 0x80000000,
                                             0, 0, 1, 1, hwnd, None, inst, None)
    except Exception:
        logging.getLogger(__name__).debug("Không thể khởi tạo khay hệ thống", exc_info=True)
    refresh()
    if tray_window:
        threading.Thread(target=tray_worker, daemon=True).start()
    threading.Thread(target=worker, daemon=True).start()
    msg = w.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    stop.set()
    tray_wake.set()
    wake.set()
    desktop.close()
    if gallery:
        gp.GdipDisposeImage(gallery)
    for poster in posters.values():
        if poster:
            gp.GdipDisposeImage(poster)
    if panel:
        panel.close()
    for font in fonts.values():
        gp.GdipDeleteFont(font)
    gp.GdipDeleteFontFamily(family)
    gp.GdipDeleteStringFormat(fmt)
    gp.GdipDeleteGraphics(gfx)
    gp.GdipDisposeImage(bitmap)
    g.SelectObject(memdc, old_dib)
    g.DeleteObject(dib)
    g.DeleteDC(memdc)
    gp.GdiplusShutdown(token.value)
    return 0


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "DevqWidget"
INSTALLED_NAME = "taskbar_widget.py"


def default_dest() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME


def pythonw_path() -> str:
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate if candidate.is_file() else sys.executable)


def run_command(dest: Path, pythonw: str) -> str:
    return f'"{pythonw}" "{dest / INSTALLED_NAME}"'


class WinRegistry:  # pragma: no cover - chỉ có trên Windows
    """Khoá Run của người dùng hiện tại."""

    def get(self, name: str) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    def set(self, name: str, value: str) -> None:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
            return True
        except OSError:
            return False


def stop_running() -> bool:  # pragma: no cover - chỉ có trên Windows
    """Đóng widget đang chạy (nếu có) bằng WM_CLOSE."""
    import ctypes
    from ctypes import wintypes as w
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = w.HWND
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    handle = user32.FindWindowW("DevqWidget", None)
    if handle:
        user32.PostMessageW(handle, 0x0010, 0, 0)
    return bool(handle)


def wait_stopped(seconds: float = 5.0) -> bool:  # pragma: no cover - chỉ có trên Windows
    """Chờ widget cũ thoát hẳn (bản mới có khoá một-bản-duy-nhất, mở sớm sẽ tự thoát)."""
    import ctypes
    import time
    from ctypes import wintypes as w
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = w.HWND
    kernel = ctypes.windll.kernel32
    kernel.OpenMutexW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
    kernel.OpenMutexW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not user32.FindWindowW("DevqWidget", None):
            # Cửa sổ đã đóng nhưng tiến trình có thể vẫn đang giải phóng tài nguyên GPU.
            mutex = kernel.OpenMutexW(0x100000, False, r"Local\DevqWidget")
            if not mutex:
                return True
            kernel.CloseHandle(mutex)
        time.sleep(0.1)
    return False


def start(dest: Path, pythonw: str) -> None:  # pragma: no cover - chỉ có trên Windows
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
    subprocess.Popen([pythonw, str(dest / INSTALLED_NAME)], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_studio(dest, pythonw):  # pragma: no cover - WPF chỉ có trên Windows
    framework = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
    refs = ["System", "System.Core", "System.Xaml", "System.Web.Extensions", "Microsoft.CSharp"]
    refs.extend("WPF/" + name for name in ("PresentationCore", "PresentationFramework", "WindowsBase"))
    app = dest / "X-DevQueu.exe"
    build = dest / "Vistas.build.exe"
    subprocess.run([str(framework / "csc.exe"), "/nologo", "/target:winexe", "/optimize+", "/codepage:65001",
                    "/out:" + str(build), "/win32icon:" + str(dest / "Vistas.ico"),
                    *["/r:" + str(framework / (ref+".dll")) for ref in refs], str(dest / "Vistas.cs")],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    build.replace(app)
    (dest / "pythonw.txt").write_text(pythonw, encoding="utf-8")
    subprocess.run([str(app), "--link"], check=True)



def install(dest: Path, registry, pythonw: str, source: Path | None = None, reset_config: bool = False) -> str:
    """Chép chính file này sang `dest`, tạo config.json mặc định nếu chưa có, rồi bật tự khởi động."""
    source = (source or Path(__file__)).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / INSTALLED_NAME
    if not target.exists() or not source.samefile(target):  # chạy từ chính bản đã cài thì không cần chép
        shutil.copyfile(source, target)
    for filename in SCENE_FILES:
        extra, target = source.with_name(filename), dest / filename
        if extra.is_file() and (not target.exists() or not extra.samefile(target)):
            shutil.copyfile(extra, target)
    for folder in ("vistas", "films"):
        assets = source.with_name(folder)
        if assets.is_dir() and assets.resolve() != (dest / folder).resolve():
            shutil.copytree(assets, dest / folder, dirs_exist_ok=True)
    config = dest / "config.json"
    if reset_config or not config.exists():
        config.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
    command = run_command(dest, pythonw)
    registry.set(NAME, command)
    return command


def uninstall(dest: Path, registry, purge: bool = False) -> tuple[bool, bool]:
    """Trả về (đã xoá khoá Run, đã xoá thư mục)."""
    removed_key = registry.delete(NAME)
    removed_dir = False
    if purge and dest.is_dir():
        shutil.rmtree(dest)
        removed_dir = True
    return removed_key, removed_dir


def status(dest: Path, registry) -> dict:
    return {"files": (dest / INSTALLED_NAME).is_file(), "config": (dest / "config.json").is_file(),
            "autostart": registry.get(NAME)}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m devqueue", description="Widget taskbar Windows: CPU và RAM.")
    sub = parser.add_subparsers(dest="action")
    add = sub.add_parser("install", help="chép widget sang %%LOCALAPPDATA%% và bật tự khởi động")
    add.add_argument("--start", action="store_true", help="chạy widget ngay sau khi cài")
    add.add_argument("--reset-config", action="store_true", help="ghi đè config.json đã cài bằng giá trị mặc định")
    sub.add_parser("status", help="xem trạng thái cài đặt")
    remove = sub.add_parser("uninstall", help="thoát widget và tắt tự khởi động")
    remove.add_argument("--purge", action="store_true", help="xoá cả thư mục đã cài (gồm config.json)")
    runner = sub.add_parser("run", help="(Windows) chạy widget trong tiến trình này")
    runner.add_argument("config", nargs="?", type=Path, help="đường dẫn config.json (mặc định: cạnh file widget)")
    args = parser.parse_args(argv)
    if args.action is None:  # không đối số: autostart gọi `pythonw widget.py`
        args = parser.parse_args(["run"])
    return args


def forward(argv: list[str], *, which=shutil.which, runner=subprocess.run) -> int:
    """Từ WSL: chạy cùng lệnh bằng Python của Windows (qua interop), vì registry và taskbar nằm ở Windows."""
    python = which("python.exe")
    if not python:
        print("widget: không tìm thấy python.exe của Windows trong PATH của WSL. "
              "Cài Python cho Windows hoặc chạy lệnh này từ PowerShell.", file=sys.stderr)
        return 1
    try:
        windows_path = runner(["wslpath", "-w", str(Path(__file__).resolve())], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        print(f"widget: không đổi được đường dẫn sang Windows ({error}).", file=sys.stderr)
        return 1
    return runner([python, windows_path, *argv]).returncode


def cli(argv: list[str], *, windows: bool | None = None, registry=None, dest: Path | None = None,
        pythonw: str | None = None, stop=stop_running, wait=wait_stopped, launch=start, runner=None,
        forwarder=forward) -> int:
    """Điểm vào chung cho `python -m devqueue ...` và `python widget.py ...`. Các tham số còn lại để test thay thế."""
    args = parse_args(argv)
    if windows is None:
        windows = sys.platform == "win32"
    if not windows:
        if args.action == "run":
            print("widget: `run` chỉ chạy trên Windows; dùng `python3 -m devqueue install --start`.", file=sys.stderr)
            return 2
        return forwarder(argv)
    dest, pythonw = dest or default_dest(), pythonw or pythonw_path()
    if args.action == "run":
        config_path = args.config or Path(__file__).with_name("config.json")
        config = load_config(config_path)
        return runner(config) if runner else run(config, config_path)
    if args.action == "install":
        stopped = stop()  # đóng bản cũ để ghi đè được file
        if stopped:
            wait()
        command = install(dest, registry, pythonw, reset_config=args.reset_config)
        if sys.platform == "win32" and isinstance(registry, WinRegistry):  # pragma: no cover - Windows
            try:
                build_studio(dest, pythonw)
            except (OSError, subprocess.CalledProcessError) as error:
                print(f"Lỗi cài thư viện 4K: {error}", file=sys.stderr)
        print(f"Đã cài vào {dest}\nTự khởi động: {command}")
        if args.start or stopped:
            launch(dest, pythonw)
            print("Đã chạy widget.")
    elif args.action == "uninstall":
        if stop():
            wait()
        if sys.platform == "win32" and isinstance(registry, WinRegistry):  # pragma: no cover - Windows
            app = dest / "X-DevQueu.exe"
            if app.is_file():
                subprocess.run([str(app), "--unlink"], check=True)
        removed_key, removed_dir = uninstall(dest, registry, args.purge)
        print(f"Khoá tự khởi động: {'đã xoá' if removed_key else 'không có'}; "
              f"thư mục cài: {'đã xoá' if removed_dir else 'giữ nguyên'}")
    else:
        info = status(dest, registry)
        print(f"Thư mục {dest}: {'có' if info['files'] else 'chưa có'} widget, "
              f"{'có' if info['config'] else 'chưa có'} config\nTự khởi động: {info['autostart'] or 'tắt'}")
    return 0


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - lối vào khi chạy file trực tiếp
    return cli(sys.argv[1:] if argv is None else argv, registry=WinRegistry() if sys.platform == "win32" else None)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
