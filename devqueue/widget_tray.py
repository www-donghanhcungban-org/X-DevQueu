"""Số liệu và vị trí các nút khay Windows. Chỉ gọi API hệ thống từ luồng riêng."""

import ctypes as c
import time
from contextlib import contextmanager
from ctypes import wintypes as w
from itertools import pairwise
from uuid import UUID

P = c.c_void_p
INT = c.c_int


def layout(rows, tray, scale):
    """Chỉ phủ bốn nút liền nhau đã nhận diện chắc chắn trên taskbar chính."""
    cells = sorted((r, name) for aid, name, r in rows if aid == "SystemTrayIcon" and r[2] > r[0])
    kinds = ["SystemTray." + kind for kind in ("AccentButton", "OmniButtonCenter", "AccentButton", "OmniButton")]
    for i in range(len(cells) - 3):
        group = cells[i:i+4]
        if [name for _, name in group] != kinds:
            continue
        rects = [r for r, _ in group]
        x, y, end, bottom = tray
        if not 34 * scale <= bottom-y <= 80 * scale:
            return None
        for (lft, top, right, base), minimum in zip(rects, (22, 22, 22, 40)):
            if lft < x or right > end or top != y or base != bottom or right-lft < minimum*scale:
                return None
        if any(not 0 <= b[0]-a[2] <= 12*scale for a, b in pairwise(rects)):
            return None
        left, right = rects[0][0], rects[-1][2]
        if any(r[2] > left and r[0] < right for r, _ in cells[:i]+cells[i+4:]):
            return None
        height = min(bottom-y, round(scale*41))
        split = [(lft+right_edge-2*left)/(2*scale) for lft, _, right_edge, _ in rects]
        return (left, y+(bottom-y-height)//2, right-left, height), split
    return None


def control(name):
    label = name.strip().casefold()
    if label.startswith(("show hidden icons", "hide hidden icons", "hiển thị biểu tượng ẩn",
                         "hiển thị các biểu tượng ẩn", "ẩn các biểu tượng ẩn")):
        return "overflow"
    if label.startswith(("tray input indicator", "chỉ báo đầu vào", "chỉ báo nhập")):
        return "language"
    return None


def can_join(rows, tray, start):
    """Không che biểu tượng ứng dụng nếu khay có thêm nút chưa nhận diện."""
    before = sorted((r[0], name) for aid, name, r in rows
                    if aid == "SystemTrayIcon" and tray[0] <= r[0] < start and r[2] > r[0])
    return [kind for _, kind in before] == ["overflow", "language"]


def readings(wifi, audio, power):
    """Giữ riêng mất kết nối, tắt tiếng, cắm điện và dữ liệu chưa có."""
    connected, quality = wifi
    level, muted = audio
    pct = power["percent"]
    link = {True: "Wi-Fi", False: "Ngắt", None: "–"}[connected] if quality is None else f"{quality}%"
    volume = "Tắt" if muted else "–" if level is None else f"{level}%"
    battery = "–" if pct is None else f"{pct}%"
    if power["source"] == "AC":
        status = "Đầy" if pct == 100 else "Sạc" if power["charging"] else "AC"
    elif power["source"] == "DC":
        status = "Yếu" if pct is not None and pct <= 20 else "Pin"
    else:
        status = ""
    return link, volume, battery, status


class NativeTray:  # pragma: no cover - COM, Explorer và WLAN của Windows
    def __init__(self):
        self.last, self.rescan = None, 0
        self.ole = c.windll.ole32
        self.user = c.windll.user32
        self.user.FindWindowW.restype = w.HWND
        self.user.FindWindowExW.restype = w.HWND
        self.user.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
        self.user.GetWindowRect.argtypes = [w.HWND, P]
        self.user.IsWindowVisible.argtypes = [w.HWND]
        self.ole.CoCreateInstance.argtypes = [P, P, INT, P, P]
        if self.ole.CoInitializeEx(None, 0) < 0:
            raise OSError("CoInitializeEx")

    def close(self):
        self.ole.CoUninitialize()

    @staticmethod
    def call(ptr, slot, types, *args):
        table = c.cast(ptr, c.POINTER(c.POINTER(P))).contents
        hr = c.WINFUNCTYPE(c.c_long, P, *types)(table[slot])(ptr, *args)
        if hr < 0:
            raise OSError(hr, f"COM {slot}")

    @contextmanager
    def create(self, clsid, iid):
        obj = P()
        if self.ole.CoCreateInstance(UUID(clsid).bytes_le, None, 23, UUID(iid).bytes_le, c.byref(obj)) < 0:
            raise OSError("CoCreateInstance")
        try:
            yield obj
        finally:
            self.call(obj, 2, [])

    @contextmanager
    def child(self, obj, slot, types=(), *args):
        result = P()
        self.call(obj, slot, [*types, P], *args, c.byref(result))
        if not result:
            raise OSError("COM null")
        try:
            yield result
        finally:
            self.call(result, 2, [])

    def string(self, obj, slot):
        value = P()
        self.call(obj, slot, [P], c.byref(value))
        try:
            return c.wstring_at(value) if value else ""
        finally:
            c.windll.oleaut32.SysFreeString(value)

    def buttons(self, bar, action=None):
        """Đọc vị trí theo lô. Chỉ mở nút hệ thống do người dùng vừa nhấn."""
        rows = []
        # IUIAutomation.ElementFromHandle, CreateTrueCondition, CreateCacheRequest.
        with (self.create("ff48dba4-60ef-4201-aa87-54103eef594e", "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee") as ui,
              self.child(ui, 6, [P], bar) as root, self.child(ui, 21) as cond, self.child(ui, 20) as cache):
            for prop in (30001, 30011, 30012):
                self.call(cache, 3, [INT], prop)
            # FindAllBuildCache(TreeScope_Descendants) → IUIAutomationElementArray.
            with self.child(root, 8, [INT, P, P], 4, cond, cache) as items:
                count = INT()
                self.call(items, 3, [P], c.byref(count))
                for i in range(count.value):
                    with self.child(items, 4, [INT], i) as item:
                        r = w.RECT()
                        self.call(item, 75, [P], c.byref(r))
                        aid, kind = self.string(item, 61), self.string(item, 62)
                        if aid == "SystemTrayIcon" and kind == "SystemTray.NormalButton":
                            role = control(self.string(item, 23))
                            if role:
                                kind = role
                                if action == role:
                                    # GetCurrentPattern(UIA_InvokePatternId) → Invoke.
                                    with self.child(item, 16, [INT], 10000) as invoke:
                                        self.call(invoke, 3, [])
                                    return True
                        rows.append((aid, kind, (r.left, r.top, r.right, r.bottom)))
        return rows if action is None else False

    def language(self):
        u = self.user
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, P]
        u.GetKeyboardLayout.restype = P
        thread = u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)
        hkl = u.GetKeyboardLayout(thread)
        code = c.create_unicode_buffer(16)
        if hkl and c.windll.kernel32.GetLocaleInfoW(hkl & 0xffff, 0x67, code, len(code)):
            return code.value.upper()  # ISO 639-2, theo bàn phím của ứng dụng hiện tại
        return "–"

    def audio(self):
        # IMMDeviceEnumerator → thiết bị phát mặc định → IAudioEndpointVolume, chỉ đọc.
        with (self.create("bcde0395-e52f-467c-8e3d-c4579291692e", "a95664d2-9614-4f35-a746-de8db63617e6") as enum,
              self.child(enum, 4, [INT, INT], 0, 0) as device,
              self.child(device, 3, [P, INT, P], UUID("5cdf2c82-841e-4546-9722-0cf74078229a").bytes_le,
                         23, None) as endpoint):
            level, mute = c.c_float(), w.BOOL()
            # GetMasterVolumeLevelScalar và GetMute.
            self.call(endpoint, 9, [P], c.byref(level))
            self.call(endpoint, 15, [P], c.byref(mute))
            return round(100 * level.value), bool(mute.value)

    @staticmethod
    def wifi():
        class Interface(c.Structure):
            _fields_ = [("guid", c.c_byte * 16), ("description", c.c_wchar * 256), ("state", w.DWORD)]

        wlan = c.windll.wlanapi
        handle, version = P(), w.DWORD()
        if wlan.WlanOpenHandle(2, None, c.byref(version), c.byref(handle)):
            return None, None
        interfaces = P()
        try:
            if wlan.WlanEnumInterfaces(handle, None, c.byref(interfaces)):
                return None, None
            count = w.DWORD.from_address(interfaces.value).value
            for adapter in (Interface * count).from_address(interfaces.value + 8):
                if adapter.state != 1:
                    continue
                # wlan_intf_opcode_realtime_connection_quality, không đọc SSID hay BSSID.
                size, data = w.DWORD(), P()
                if wlan.WlanQueryInterface(handle, c.byref(adapter), 19, None, c.byref(size), c.byref(data), None):
                    return True, None
                try:
                    quality = w.DWORD.from_address(data.value + 4).value if size.value >= 8 else 101
                    return True, quality if quality <= 100 else None
                finally:
                    wlan.WlanFreeMemory(data)
            return False, None
        finally:
            if interfaces:
                wlan.WlanFreeMemory(interfaces)
            wlan.WlanCloseHandle(handle, None)

    def snapshot(self, scale):
        bar = self.user.FindWindowW("Shell_TrayWnd", None)
        box = self.bounds(bar)
        if not box:
            return None
        key = bar, box
        now = time.monotonic()
        if key != self.last or now >= self.rescan:
            rows = self.buttons(bar)
            self.geometry = layout(rows, box, scale)
            self.join = self.geometry and can_join(rows, box, self.geometry[0][0])
            self.last, self.rescan = key, now + (5 if self.geometry else 1)
        if not self.geometry:
            return None
        try:
            audio = self.audio()
        except (OSError, AttributeError):
            audio = None, None
        try:
            wifi = self.wifi()
        except (OSError, AttributeError):
            wifi = None, None
        return key, self.geometry, wifi, audio, self.language() if self.join else None

    @staticmethod
    def bounds(bar):
        u = c.windll.user32
        tray = u.FindWindowExW(bar, None, "TrayNotifyWnd", None) if bar else None
        r = w.RECT()
        if (tray and u.IsWindowVisible(tray) and u.GetWindowRect(tray, c.byref(r))
                and r.bottom <= u.GetSystemMetrics(1) and r.top >= 0):
            return r.left, r.top, r.right, r.bottom
        return None
