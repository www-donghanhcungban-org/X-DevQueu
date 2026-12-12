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
             "iconsFront": True}
DEFAULTS = {"intervalSeconds": 1, "size": 32, "offsetX": 0, "offsetY": 0, "theme": "auto", "compact": False,
            **LANDSCAPE}
GALLERY_HEIGHT = 463
GIB = 1024 ** 3
STYLES = {"auto": "Theo Windows", "dark": "Đêm", "light": "Ban ngày"}
HISTORY = 60
FULL_WIDTH, COMPACT_WIDTH = 232, 164
DETAIL_WIDTH, DETAIL_HEIGHT = 376, 222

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
SCENE_FILES = (NATURE_FILE, "widget_desktop.py", "widget_lake.py", "lake.glsl", "scenes.png")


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
        current = config[key]
        active = values.index(current) if current in values else None
        changes = [{key: value} for value in values]
        if key == "natureMinutes":
            if config["natureScene"] != "auto":
                active = None
            for change in changes:
                change.update(natureScene="auto", natureOffset=0)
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
    """Nạp module cảnh thiên nhiên nằm cạnh file widget (cả bản trong gói lẫn bản đã cài); thiếu thì None."""
    import importlib.util

    path = (folder or Path(__file__).resolve().parent) / NATURE_FILE
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("devq_widget_nature", path)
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
    u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    u.FindWindowExW.restype = w.HWND
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, I, I, I, I, w.UINT]
    u.UpdateLayeredWindow.argtypes = [w.HWND, P, P, P, P, P, w.COLORREF, P, w.DWORD]
    u.CreatePopupMenu.restype = P
    u.AppendMenuW.argtypes = [P, w.UINT, P, w.LPCWSTR]
    u.TrackPopupMenu.argtypes = [P, w.UINT, I, I, I, w.HWND, P]
    u.DestroyMenu.argtypes = [P]
    u.SetForegroundWindow.argtypes = [w.HWND]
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
    canvas_w, canvas_h = px(DETAIL_WIDTH), height + px(GALLERY_HEIGHT + 8)
    desktop = DesktopProcess()
    hits = []
    gallery = P()
    history = deque(maxlen=HISTORY)
    state = {"cpu": None, "mem": None, "pos": (0, 0), "expanded": False, "gallery": False,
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

        if kind == "cpu":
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
        surface(x, y, wd, ht, min(ht * 0.285, 11), theme)
        a, b = (60, 110) if compact else (92, 151)
        for col in (a, b):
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

    def draw_details(theme):
        surface(0, 0, DETAIL_WIDTH, DETAIL_HEIGHT, 15, theme)
        ink, sub, rule = theme["text"], theme["title"], theme["rule"]
        dot(18, 20, 6, theme["cpu"], 42)
        dot(18, 20, 3, theme["cpu"])
        text("Hiệu năng", 28, 19, 118, 16, ink)
        text(f"{len(history)} mẫu", 158, 20, 76, 11, sub, 2, False)
        if panel:
            capsule(247, 9, 82, 23, 10, theme["cpu"], 31)
            text("Cảnh nền", 248, 20, 80, 11, theme["cpu"], 1)
            hits.append((247, 8, 82, 25, "gallery"))
        for direction in (-1, 1):
            path([(349, 20 + direction*4), (357, 20 - direction*4)], sub, 1.4)
        for label_text, left, space, align in (("CẢM BIẾN", 13, 90, 0), ("LỊCH SỬ", 103, 76, 1),
                                                ("HIỆN TẠI", 182, 67, 2), ("TB", 253, 51, 2),
                                                ("ĐỈNH", 311, 51, 2)):
            text(label_text, left, 45, space, 9.4, sub, align)
        measures = [("Tải CPU", "cpu", "%", 100), ("Xung nhịp", "blue", "GHz", 0),
                    ("Công suất", "power", "W", 0), ("Nhiệt độ", "red", "°C", 100),
                    ("RAM", "ram", "%", 100)]
        for i, (name, accent, unit, limit) in enumerate(measures):
            cy = 71 + i * 32
            color = theme[accent]
            path([(15, cy - 16), (361, cy - 16)], rule, 0.55, 33)
            dot(19, cy, 3.2, color)
            text(name, 27, cy, 76, 12.1, ink)
            values = [row[i] for row in history]
            mean, peak = series_stats(values)
            if peak is not None:
                trace(values, 105, cy - 8, 71, 16, limit or max(1, peak * 1.08), color, HISTORY)
            for j, value in enumerate((values[-1] if values else None, mean, peak)):
                val = "—" if value is None else f"{value:.{2 if unit == 'GHz' else 0}f}"
                if j == 0 and value is not None:
                    val += unit
                text(val, (181, 251, 307)[j], cy, (68, 53, 55)[j], 12.8, ink if j == 0 else sub, 2, j == 0)

    def draw_gallery(theme):
        surface(0, 0, DETAIL_WIDTH, GALLERY_HEIGHT, 16, theme)
        main, sub, accent = theme["text"], theme["title"], theme["cpu"]
        text("Cảnh thiên nhiên", 13, 20, 200, 16, main)
        status = {"error": "Lỗi desktop", "starting": "Đang tải", "waiting": "Chờ Explorer",
                  "covered": "Đang tiết kiệm", "off": "Desktop tắt", "still": "Nền tĩnh"}.get(desktop.status)
        label = status or ("Đồng bộ" if config["nature"] and not config["natureStill"] else "Nền động")
        if panel.failed:
            label = "Lỗi GPU taskbar"
        tint = theme["red"] if label.startswith("Lỗi") else accent
        capsule(221, 9, 109, 23, 11, tint, 29)
        dot(233, 20.5, 2.5, tint)
        text(label, 237, 20, 88, 10.6, tint, 1)
        for sign in (-1, 1):
            path([(348, 20+sign*4), (356, 20-sign*4)], sub, 1.4)
        hits.append((336, 3, 36, 34, "close"))
        if not gallery:
            gp.GdipLoadImageFromFile(str(Path(__file__).with_name("scenes.png")), ctypes.byref(gallery))
        active = nature.scene_choice(config, time.time())[0]
        for i, (name, title) in enumerate(nature.GALLERY.items()):
            x, y = 15 + i % 3 * 118, 43 + i // 3 * 75
            chosen = name == active
            if chosen:
                capsule(x-2, y-2, 114, 70, 10, accent)
            capsule(x, y, 110, 66, 8, theme["bg"])
            if gallery:
                token = UI()
                gp.GdipSaveGraphics(gfx, ctypes.byref(token))
                clip = rounded(x*scale, y*scale, 110*scale, 66*scale, 8*scale)
                gp.GdipSetClipPath(gfx, clip, 0)
                gp.GdipDeletePath(clip)
                gp.GdipSetInterpolationMode(gfx, 6)
                gp.GdipDrawImageRectRectI(gfx, gallery, px(x), px(y), px(110), px(48),
                                          i%3*288, i//3*126, 288, 126, 2, None, None, None)
                gp.GdipRestoreGraphics(gfx, token)
            text(title, x+2, y+56, 106, 10.8, accent if chosen else main, 1)
            if chosen:
                dot(x+98, y+11, 7, accent)
                path([(x+94.8, y+11), (x+97.3, y+13.5), (x+101.3, y+8.6)], theme["bg"], 1.5)
            hits.append((x, y, 110, 66, {"natureScene": name}))
        for i, (title, labels, selected, changes) in enumerate(scene_options(config)):
            y = 272 + i*32
            text(title, 14, y+12, 107, 11.6, main)
            capsule(123, y, 238, 25, 8, theme["rule"], 20)
            for j, (label, change) in enumerate(zip(labels, changes)):
                x = 125 + j*79
                if selected == j:
                    capsule(x, y+2, 76, 21, 6, accent, 43)
                text(label, x, y+12, 76, 10.8, accent if selected == j else sub, 1)
                hits.append((x, y, 78, 25, change))
        front = config["iconsFront"]
        capsule(15, 438, 26, 14, 7, accent if front else theme["grey"])
        dot(34 if front else 22, 445, 5, theme["bg"])
        text("Ưu tiên biểu tượng", 46, 444, 145, 10.8, main)
        text("Hiệu năng  →", 240, 444, 121, 11, accent, 2)
        hits.extend([(11, 432, 188, 26, {"iconsFront": not front}), (240, 432, 121, 26, "details")])

    def render():
        light = state["light"] if config["theme"] == "auto" else config["theme"] == "light"
        theme = THEMES[light]
        gp.GdipGraphicsClear(gfx, 0)
        expanded = state["expanded"]
        width = px(DETAIL_WIDTH) if expanded else state["width"]
        hits.clear()
        panel_height = GALLERY_HEIGHT if state["gallery"] else DETAIL_HEIGHT
        offset = px(panel_height + 8) if expanded else 0
        if expanded:
            if state["gallery"]:
                draw_gallery(theme)
            else:
                draw_details(theme)
        left, top = state["pos"]
        dx = strip_offset(left, state.get("bar", (0,))[0], state["width"], width)
        draw_strip(dx / scale, offset / scale, state["width"] / scale,
                   height / scale, theme, state["compact"])
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        pos = (ctypes.c_long * 2)(left - dx, top - offset)
        size, origin = (ctypes.c_long * 2)(width, height + offset), (ctypes.c_long * 2)(0, 0)
        u.UpdateLayeredWindow(hwnd, None, pos, size, memdc, origin, 0, blend, 2)


    def place():
        bar = u.FindWindowW("Shell_TrayWnd", None)
        r = w.RECT()
        if not bar or not u.GetWindowRect(bar, ctypes.byref(r)):
            return
        right = r.right
        tray = u.FindWindowExW(bar, None, "TrayNotifyWnd", None)
        t = w.RECT()
        if tray and u.GetWindowRect(tray, ctypes.byref(t)) and r.left < t.left < r.right:
            right = t.left  # neo sát mép trái khay hệ thống
        state["bar_top"] = r.top
        state["bar"] = (r.left, r.top, r.right, r.bottom)
        tiles = None
        if panel and panel.enabled and panel.shown and panel.rect == (r.left, r.top, r.right - r.left, r.bottom - r.top):
            tiles = panel.tiles
        anchor = right - r.left - round(config["offsetX"] * scale)
        edge, compact = taskbar_slot(tiles, anchor, px(FULL_WIDTH), px(COMPACT_WIDTH), config["compact"])
        state["compact"] = compact
        state["width"] = px(COMPACT_WIDTH if compact else FULL_WIDTH)
        state["pos"] = (r.left + edge - state["width"],
                        r.top + (r.bottom - r.top - height) // 2 + round(config["offsetY"] * scale))

    stop, wake = threading.Event(), threading.Event()
    pending = deque(maxlen=1)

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

    def refresh():
        place()
        # Lớp phủ cảnh che màu taskbar trên màn hình: lấy màu nền từ ảnh chụp riêng taskbar của nó.
        state["bg"] = (panel.taskbar_color if panel and panel.shown else None) or sample_taskbar() or state["bg"]
        if state["bg"]:
            state["light"] = is_light(state["bg"])
        render()
        u.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)  # giữ trên cùng
        if panel and "bar" in state:
            panel.place(state["bar"], state["light"])

    def change_scenery(changes):
        config.update(changes)
        if not save_style(config_path, config, changes):
            u.MessageBoxW(hwnd, "Không lưu được lựa chọn cảnh vào cấu hình.", "X-DevQueu", 0x30)
        panel.configure()
        desktop.configure(config)
        if state["gallery"]:
            u.SetTimer(hwnd, 17, 90000, None)
        refresh()

    def show_view(view):
        state["expanded"] = view != "close"
        state["gallery"] = view == "gallery"
        if state["expanded"]:
            u.SetTimer(hwnd, 17, 90000 if state["gallery"] else 30000, None)
        else:
            u.KillTimer(hwnd, 17)
        refresh()

    def click(x, y):
        for left, top, wd, ht, action in hits:
            if left <= x < left+wd and top <= y < top+ht:
                if isinstance(action, dict):
                    change_scenery(action)
                else:
                    show_view(action)
                return
        if not state["gallery"] or y > GALLERY_HEIGHT:
            show_view("close" if state["expanded"] else "details")

    def menu():
        pop = u.CreatePopupMenu()
        if panel:
            u.AppendMenuW(pop, 0, 10, "Cảnh nền và Desktop…")
        u.AppendMenuW(pop, 0, 5, "Đóng chi tiết" if state["expanded"] else "Xem chi tiết")
        u.AppendMenuW(pop, 8 if config["compact"] else 0, 6, "Thu gọn")
        u.AppendMenuW(pop, 0x800, 0, None)
        for i, (key, title) in enumerate(STYLES.items()):
            u.AppendMenuW(pop, 8 if key == config["theme"] else 0, 7 + i, "Giao diện · " + title)
        u.AppendMenuW(pop, 0x800, 0, None)
        u.AppendMenuW(pop, 0, 1, "Làm mới")
        if panel:
            u.AppendMenuW(pop, 0, 3, f"Cảnh tiếp theo ({panel.scene_title()})")
            u.AppendMenuW(pop, 8 if config["nature"] else 0, 4, "Cảnh trên taskbar")
            u.AppendMenuW(pop, 8 if config["natureDesktop"] else 0, 11, "Cảnh trên desktop")
            u.AppendMenuW(pop, 0x800, 0, None)
        u.AppendMenuW(pop, 0, 2, "Thoát")
        point = w.POINT()
        u.GetCursorPos(ctypes.byref(point))
        u.SetForegroundWindow(hwnd)
        choice = u.TrackPopupMenu(pop, 0x0100 | 0x0020, point.x, point.y, 0, hwnd, None)  # RETURNCMD|BOTTOMALIGN
        u.DestroyMenu(pop)
        if choice == 1:
            wake.set()
        elif choice == 2:
            u.DestroyWindow(hwnd)
        elif choice == 3:
            if config["natureScene"] == "auto":
                change_scenery({"natureOffset": (config["natureOffset"] + 1) % len(nature.GALLERY)})
            else:
                names = tuple(nature.GALLERY)
                index = names.index(nature.scene_choice(config, time.time())[0])
                change_scenery({"natureScene": names[(index + 1) % len(names)]})
        elif choice == 4:
            change_scenery({"nature": not config["nature"]})
        elif choice == 5:
            show_view("close" if state["expanded"] else "details")
        elif choice == 10:
            show_view("gallery")
        elif choice == 11:
            change_scenery({"natureDesktop": not config["natureDesktop"]})
        elif 6 <= choice <= 9:
            if choice == 6:
                config["compact"] = not config["compact"]
            else:
                config["theme"] = tuple(STYLES)[choice - 7]
            if not save_style(config_path, config):
                u.MessageBoxW(hwnd, "Không ghi được cấu hình. Lựa chọn chỉ áp dụng trong phiên này.", "X-DevQueu", 0x30)
            refresh()

    wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    def proc(handle, msg, wparam, lparam):
        if msg == 0x8001:  # có dữ liệu mới từ luồng nền
            if pending:
                sample = pending.pop()
                state.update(sample)
                history.append(sample_row(**sample))
            refresh()
            return 0
        if msg == 0x0202:
            click((lparam & 0xffff) / scale, ((lparam >> 16) & 0xffff) / scale)
            return 0
        if msg == 0x0113 and wparam == 17 and state["expanded"]:
            show_view("close")
            return 0
        if msg == 0x0205:  # WM_RBUTTONUP
            menu()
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
            panel.configure()
            desktop.configure(config)
    except Exception:
        logging.getLogger(__name__).debug("Không thể khởi tạo cảnh thiên nhiên", exc_info=True)
        if panel:
            panel.close()
        panel = None
    refresh()
    threading.Thread(target=worker, daemon=True).start()
    msg = w.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    stop.set()
    wake.set()
    desktop.close()
    if gallery:
        gp.GdipDisposeImage(gallery)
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
        print(f"Đã cài vào {dest}\nTự khởi động: {command}")
        if args.start or stopped:
            launch(dest, pythonw)
            print("Đã chạy widget.")
    elif args.action == "uninstall":
        if stop():
            wait()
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
