"""Nền động chạy độc lập với taskbar. Chỉ tạo cửa sổ con phía dưới biểu tượng Explorer."""
import json
import sys
import time
from queue import Empty, Queue
from threading import Thread


class Wallpaper:  # pragma: no cover - Explorer và GDI+ trên Windows
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w

        import widget_nature as nature

        self.c, self.w, self.nature = c, w, nature
        self.u, self.g, self.gp = c.windll.user32, c.windll.gdi32, nature.gdiplus()
        u, g, gp, P, I = self.u, self.g, self.gp, c.c_void_p, c.c_int
        u.SetProcessDpiAwarenessContext.argtypes = [P]
        u.SetProcessDpiAwarenessContext(P(-4))
        self.token = c.c_size_t()
        if gp.GdiplusStartup(c.byref(self.token), (w.DWORD * 6)(1), None):
            raise OSError("GDI+")
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, I, I, I, I, w.HWND, w.HMENU,
                                      w.HINSTANCE, P]
        u.FindWindowW.restype, u.FindWindowW.argtypes = w.HWND, [w.LPCWSTR, w.LPCWSTR]
        u.FindWindowExW.restype, u.FindWindowExW.argtypes = w.HWND, [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
        u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, P]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, I, I, I, I, w.UINT]
        u.GetClientRect.argtypes = [w.HWND, P]
        u.GetWindowRect.argtypes = [w.HWND, P]
        u.GetParent.restype, u.GetParent.argtypes = w.HWND, [w.HWND]
        u.GetWindow.restype, u.GetWindow.argtypes = w.HWND, [w.HWND, w.UINT]
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, I]
        u.WindowFromPoint.restype, u.WindowFromPoint.argtypes = w.HWND, [w.POINT]
        u.IsWindow.argtypes = u.DestroyWindow.argtypes = [w.HWND]
        u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, c.c_ubyte, w.DWORD]
        g.BitBlt.argtypes = [P, I, I, I, I, P, I, I, w.DWORD]
        u.GetDC.restype, u.GetDC.argtypes = P, [w.HWND]
        u.ReleaseDC.argtypes = [w.HWND, P]
        g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = P, [P]
        g.CreateDIBSection.restype, g.CreateDIBSection.argtypes = P, [P, P, w.UINT, P, P, w.DWORD]
        g.SelectObject.restype, g.SelectObject.argtypes = P, [P, P]
        g.DeleteObject.argtypes, g.DeleteDC.argtypes = [P], [P]
        self.host = self.view = self.hwnd = self.spawned = self.worker = None
        self.dc = self.dib = self.old = self.stage = self.surface = self.lake = self.rect = None
        self.key = None
        self.checked = 0.
        self.visible = False
        self.last = time.monotonic()
        self.last_status = None
        u.DefWindowProcW.restype, u.DefWindowProcW.argtypes = c.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.ValidateRect.argtypes = [w.HWND, P]
        proc = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WindowClass(c.Structure):
            _fields_ = [("style", w.UINT), ("proc", proc), ("cb", I), ("wnd", I),
                        ("inst", P), ("icon", P), ("cursor", P), ("bg", P), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        c.windll.kernel32.GetModuleHandleW.restype = P
        self.instance = c.windll.kernel32.GetModuleHandleW(None)
        self.callback = proc(self.message)
        wc = WindowClass(0, self.callback, 0, 0, self.instance, None, None, None, None, "DevqDesktop")
        if not u.RegisterClassW(c.byref(wc)):
            raise OSError("RegisterClass")

    def message(self, hwnd, msg, wp, lp):
        if msg == 0x0084:  # HTTRANSPARENT
            return -1
        if msg == 0x0014:
            return 1
        if msg == 0x000F:
            if self.dc and self.key:
                self.paint(hwnd)
            self.u.ValidateRect(hwnd, None)
            return 0
        return self.u.DefWindowProcW(hwnd, msg, wp, lp)

    def status(self, label):
        if label != self.last_status:
            print(label, flush=True)
            self.last_status = label

    def shell(self, progman, create):
        result = self.c.c_size_t()
        return self.u.SendMessageTimeoutW(progman, 0x052C, 0xD, int(create), 2, 1000, self.c.byref(result))

    def attach(self):
        u = self.u
        prog = u.FindWindowW("Progman", None)
        if not prog:
            return False
        view = u.FindWindowExW(prog, None, "SHELLDLL_DefView", None)
        worker = u.FindWindowExW(prog, None, "WorkerW", None)
        if not worker and view:
            self.shell(prog, True)
            worker = u.FindWindowExW(prog, None, "WorkerW", None)
            if worker:
                self.spawned = prog
        view = u.FindWindowExW(prog, None, "SHELLDLL_DefView", None)
        if view and worker:
            self.host, self.view, self.worker = prog, view, worker
        else:
            # Bố cục cũ có WorkerW ngang cấp, ngay dưới cửa sổ chứa biểu tượng.
            current = u.FindWindowExW(None, None, "WorkerW", None)
            while current and not u.FindWindowExW(current, None, "SHELLDLL_DefView", None):
                current = u.FindWindowExW(None, current, "WorkerW", None)
            host = current and u.FindWindowExW(None, current, "WorkerW", None)
            if not host or u.FindWindowExW(host, None, "SHELLDLL_DefView", None):
                return False
            self.host, self.view, self.worker = host, None, None
        self.hwnd = u.CreateWindowExW(0x80000 | 0x08000000 | 0x80, "DevqDesktop", "Devq Nature Desktop",
                                       0x40000000, 0, 0, 1, 1, self.host, None, self.instance, None)
        if not self.hwnd or not u.SetLayeredWindowAttributes(self.hwnd, 0, 255, 2):
            raise OSError("Không tạo được lớp nền")
        return True

    def resize(self, width, height):
        self.release()
        c, g = self.c, self.g
        screen = self.u.GetDC(None)
        self.dc, self.pixels = g.CreateCompatibleDC(screen), c.c_void_p()
        header = (c.c_int * 10)(40, width, -height, (32 << 16) | 1)
        self.dib = g.CreateDIBSection(self.dc, header, 0, c.byref(self.pixels), None, 0)
        self.u.ReleaseDC(None, screen)
        if not self.dc or not self.dib or not self.pixels:
            raise OSError("Không cấp được bộ đệm")
        self.old = g.SelectObject(self.dc, self.dib)
        self.rect = width, height

    def release(self):
        if self.lake:
            self.lake.close()
        if self.stage:
            self.stage.close()
            self.surface.close()
        if self.old:
            self.g.SelectObject(self.dc, self.old)
        if self.dib:
            self.g.DeleteObject(self.dib)
        if self.dc:
            self.g.DeleteDC(self.dc)
        self.dc = self.dib = self.old = self.stage = self.surface = self.lake = self.rect = self.key = None

    def detach(self):
        u = self.u
        if self.hwnd and u.IsWindow(self.hwnd) and u.GetParent(self.hwnd) == self.host:
            u.DestroyWindow(self.hwnd)
        self.hwnd = self.host = self.view = None
        self.release()

    def exposed(self):
        # Chỉ kiểm tên lớp ở lưới 9 × 6, không chụp màn hình người dùng.
        r = self.w.RECT()
        self.u.GetWindowRect(self.host, self.c.byref(r))
        buf = self.c.create_unicode_buffer(64)
        for j in range(6):
            for i in range(9):
                x = r.left + (r.right-r.left)*(2*i+1)//18
                y = r.top + (r.bottom-r.top)*(2*j+1)//12
                h = self.u.WindowFromPoint(self.w.POINT(x, y))
                if not self.u.GetClassNameW(h, buf, 64):
                    continue
                if buf.value in ("Progman", "WorkerW", "SysListView32", "SHELLDLL_DefView") and (
                        not self.view or h == self.host or h == self.view or self.u.GetParent(h) == self.view):
                    return True
        return False

    def paint(self, hwnd):
        dc = self.u.GetDC(hwnd)
        try:
            return self.g.BitBlt(dc, 0, 0, *self.rect, self.dc, 0, 0, 0x00CC0020)
        finally:
            self.u.ReleaseDC(hwnd, dc)

    def present(self):
        u = self.u
        position = self.key is None or (self.view and u.GetWindow(self.hwnd, 3) != self.view)
        if position and not u.SetWindowPos(self.hwnd, self.view or self.w.HWND(1), 0, 0, *self.rect, 0x50):
            raise OSError("SetWindowPos")
        if not self.paint(self.hwnd):
            raise OSError("BitBlt")

    def tick(self, config):
        u, c, n = self.u, self.c, self.nature
        now = time.monotonic()
        if self.hwnd and (u.GetParent(self.hwnd) != self.host or
                          (self.view and (u.GetParent(self.view) != self.host or
                                          u.GetParent(self.worker) != self.host))):
            self.detach()
        if not self.hwnd and not self.attach():
            self.status("waiting")
            return 2.
        rect = self.w.RECT()
        if not u.GetClientRect(self.host, c.byref(rect)) or rect.right < 1 or rect.bottom < 1:
            self.detach()
            return 1.
        if self.rect != (rect.right, rect.bottom):
            self.resize(rect.right, rect.bottom)
        if now >= self.checked:
            self.checked = now + .9
            self.visible = self.exposed()
            power = (c.c_ubyte * 12)()
            self.battery = c.windll.kernel32.GetSystemPowerStatus(power) and power[0] == 0
        name, seed = n.scene_choice(config, time.time())
        key = name, seed, config["desktopStill"]
        if self.key == key and (config["desktopStill"] or not self.visible):
            self.status("still" if config["desktopStill"] else "covered")
            self.last = now
            return .42
        photo = name in n.VISTAS
        if photo and config["desktopStill"]:
            from widget_vistas import draw_still
            if self.lake:
                self.lake.close()
                self.lake = None
            if self.stage:
                self.stage.close()
                self.surface.close()
                self.surface = self.stage = None
            draw_still(self.gp, self.pixels, *self.rect, name)
        elif photo or name in n.LAKES:
            if self.lake and self.is_photo != photo:
                self.lake.close()
                self.lake = None
            if self.stage:
                self.stage.close()
                self.surface.close()
                self.surface = self.stage = None
            if not self.lake:
                from widget_lake import Lake
                from widget_vistas import Vista
                self.is_photo = photo
                self.lake = Vista(self.gp, *self.rect) if photo else Lake(*self.rect)
            if photo:
                self.lake.render(now, self.pixels, name, not config["desktopStill"])
            else:
                self.lake.render(now, self.pixels, n.LAKES.index(name))
        else:
            if self.lake:
                self.lake.close()
                self.lake = None
            if not self.stage:
                self.surface = n.Surface(self.gp, *self.rect, self.pixels)
                self.stage = n.Stage(self.gp, self.surface)
            self.stage.show(name, seed, animate=not config["desktopStill"])
            if config["desktopStill"] and self.stage.previous:
                self.stage.drop(self.stage.previous)
                self.stage.previous = None
            self.stage.frame(min(.5, now-self.last))
        self.last = now
        self.present()
        self.key = key
        self.status("still" if config["desktopStill"] else "live" if self.visible else "covered")
        fps = min(config["natureFps"], 6 if self.battery else 24 if self.lake else 8)
        return max(.005, 1/fps - (time.monotonic()-now))

    def close(self):
        self.detach()
        if self.spawned and self.u.FindWindowW("Progman", None) == self.spawned:
            current = self.u.FindWindowExW(self.spawned, None, "WorkerW", None)
            if current and current == self.worker and not self.u.GetWindow(current, 5):
                self.shell(self.spawned, False)
        self.gp.GdiplusShutdown(self.token.value)


def main():  # pragma: no cover - tiến trình con Windows
    changes = Queue()

    def read():
        try:
            for line in sys.stdin:
                changes.put(json.loads(line))
        finally:
            changes.put(None)

    Thread(target=read, daemon=True).start()
    config = changes.get()
    if not config:
        return
    wall = Wallpaper()
    msg = wall.w.MSG()
    try:
        while config:
            while wall.u.PeekMessageW(wall.c.byref(msg), None, 0, 0, 1):
                wall.u.TranslateMessage(wall.c.byref(msg))
                wall.u.DispatchMessageW(wall.c.byref(msg))
            try:
                delay = wall.tick(config)
            except OSError as error:
                wall.status("error")
                print(error, file=sys.stderr)
                wall.detach()
                delay = 4.
            try:
                config = changes.get(timeout=delay)
            except Empty:
                pass
    finally:
        wall.close()


if __name__ == "__main__":
    main()
