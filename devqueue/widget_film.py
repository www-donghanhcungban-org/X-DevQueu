"""Phim cục bộ cho Vistas. Windows Media Foundation giải mã NV12 khi cần khung."""

import ctypes as c
import threading
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

LIBRARY = Path(__file__).with_name("films")
P, U, I64 = c.c_void_p, c.c_uint32, c.c_int64
VIDEO, ALL = 0xFFFFFFFC, 0xFFFFFFFE
TICKS = 10_000_000


def movie_path(name, strip, folder=LIBRARY):
    """Chỉ đọc phim cục bộ của cảnh. Dải cắt riêng giúp giảm tải khi che desktop."""
    for suffix in ((".bar.mp4", ".mp4") if strip else (".mp4",)):
        path = folder / (name+suffix)
        if path.is_file():
            return path
    return None


def framing(width, height, source_width, source_height, focus=.5):
    scale = (width * source_height) / (height * source_width)
    sx, sy = min(1., scale), min(1., 1/scale)
    return ((1-sx)/2, max(0., min(1-sy, focus-sy/2)), sx, sy)


def checked(hr):  # pragma: no cover - HRESULT
    if hr < 0:
        raise OSError("Media Foundation 0x%08X" % (hr & 0xFFFFFFFF))


def guid(value):  # pragma: no cover - Windows
    return UUID(value).bytes_le


def invoke(obj, index, *args):  # pragma: no cover - COM
    # Các tham số ở đây đều là DWORD, BOOL hoặc con trỏ.
    table = c.cast(obj, c.POINTER(c.POINTER(P))).contents
    types = [U if isinstance(a, int) else P for a in args]
    fn = c.WINFUNCTYPE(c.c_long, P, *types)(table[index])
    checked(fn(obj, *args))


def own(stack):  # pragma: no cover - COM
    handle = P()
    stack.callback(lambda: handle and invoke(handle, 2))  # IUnknown::Release
    return handle


def dxgi(mf, stack):  # pragma: no cover - D3D11
    device, lock, manager, attrs = (own(stack) for _ in range(4))
    token = U()
    checked(c.windll.d3d11.D3D11CreateDevice(
        None, 1, None, 0x820, None, 0, 7, c.byref(device), None, None))
    invoke(device, 0, guid("9b7e4e00-342c-4106-a19f-4f2704f689f0"), c.byref(lock))
    invoke(lock, 5, 1)  # ID3D10Multithread::SetMultithreadProtected
    checked(mf.MFCreateDXGIDeviceManager(c.byref(token), c.byref(manager)))
    invoke(manager, 7, device, token.value)  # IMFDXGIDeviceManager::ResetDevice
    checked(mf.MFCreateAttributes(c.byref(attrs), 1))
    invoke(attrs, 27, guid("ec822da2-e1e9-4b29-a0d8-563c7195f526"), manager)
    return attrs


class Reader:  # pragma: no cover - Windows Media Foundation
    def __init__(self, path, gpu, stack):
        ole, mf = c.windll.ole32, c.windll.mfplat
        checked(ole.CoInitializeEx(None, 0))
        stack.callback(ole.CoUninitialize)
        checked(mf.MFStartup(0x20070, 0))
        stack.callback(mf.MFShutdown)
        attrs = dxgi(mf, stack) if gpu else None
        self.reader = r = own(stack)
        checked(c.windll.mfreadwrite.MFCreateSourceReaderFromURL(str(path), attrs, c.byref(r)))
        invoke(r, 4, ALL, 0)
        invoke(r, 4, VIDEO, 1)
        with ExitStack() as media:
            mt, actual = own(media), own(media)
            checked(mf.MFCreateMediaType(c.byref(mt)))
            invoke(mt, 24, guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f"),
                   guid("73646976-0000-0010-8000-00aa00389b71"))
            invoke(mt, 24, guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5"),
                   guid("3231564e-0000-0010-8000-00aa00389b71"))
            invoke(r, 7, VIDEO, None, mt)
            invoke(r, 6, VIDEO, c.byref(actual))
            size = c.c_uint64()
            invoke(actual, 8, guid("1652c33d-d6b2-4012-b834-72030849a37d"), c.byref(size))
            self.width, self.height = size.value >> 32, size.value & 0xFFFFFFFF
        self.length = self.width*self.height*3//2
        value = (I64*3)()
        invoke(r, 12, 0xFFFFFFFF, guid("6c990d33-bb8e-477a-8598-0d5d96fcd88a"), c.byref(value))
        self.duration = value[1]/TICKS
        ole.PropVariantClear(c.byref(value))
        if self.duration <= 0 or self.width % 4 or self.height % 2:
            raise OSError("Định dạng phim không hỗ trợ")

    def seek(self, seconds):
        position = (I64*3)(20, int(seconds*TICKS), 0)  # VT_I8, đơn vị 100 ns
        invoke(self.reader, 8, bytes(16), c.byref(position))

    @contextmanager
    def read(self):
        sample, flags, stamp = P(), U(), I64()
        invoke(self.reader, 9, VIDEO, 0, None, c.byref(flags), c.byref(stamp), c.byref(sample))
        try:
            if flags.value & 1:
                raise OSError("Lỗi đọc phim")
            yield stamp.value/TICKS, sample, bool(flags.value & 2)
        finally:
            if sample:
                invoke(sample, 2)

    def pixels(self, sample):
        with ExitStack() as held:
            buf = own(held)
            invoke(sample, 41, c.byref(buf))  # IMFSample::ConvertToContiguousBuffer
            data, size = P(), U()
            invoke(buf, 3, c.byref(data), None, c.byref(size))
            held.callback(invoke, buf, 4)
            if size.value != self.length:
                raise OSError(f"NV12 {size.value} / {self.length}")
            return c.string_at(data, self.length)



class Timeline:
    """Cùng vị trí phát cho desktop, taskbar và xem thử, bất kể nhịp vẽ."""

    def __init__(self, duration):
        # Dải cắt có thể chênh vài ms do thời lượng âm thanh của tệp nguồn.
        self.period = max(.1, round(duration*2)*.5-.35)
        self.cycle = self.position = None

    def target(self, seconds):
        cycle, offset = divmod(seconds, self.period)
        jump = cycle != self.cycle or offset < self.position or offset-self.position > 1.5
        self.cycle, self.position = cycle, offset
        return cycle, offset, jump


class Film:  # pragma: no cover - luồng Media Foundation trên Windows
    """Không chặn luồng vẽ. Khi desktop bị che, không còn yêu cầu giải mã."""

    def __init__(self, path):
        self.path = path
        self.wake = threading.Event()
        self.closed = self.failed = False
        self.seconds = self.latest = None
        self.thread = threading.Thread(target=self.run, name="Vistas film", daemon=True)
        self.thread.start()

    def close(self):
        self.closed = True
        self.wake.set()

    def frame(self, seconds):
        self.seconds = seconds
        self.wake.set()
        return self.latest

    def run(self):
        for hardware in (True, False):
            try:
                with ExitStack() as stack:
                    reader = Reader(self.path, hardware, stack)
                    self.play(reader)
                return
            except (AttributeError, OSError):
                if self.closed:
                    return
                if self.seconds is not None:
                    self.wake.set()
        self.failed = True
        self.latest = None

    def play(self, reader):
        clock = Timeline(reader.duration)
        stamp = -1.
        while not self.closed:
            self.wake.wait()
            self.wake.clear()
            if self.closed:
                return
            cycle, target, jump = clock.target(self.seconds)
            if jump:
                reader.seek(target)
                stamp = -1.
            # Khi tua, Media Foundation bắt đầu từ khung khóa trước mốc yêu cầu.
            # Bỏ khung quá hạn ngay trên GPU, chỉ sao chép hình sẽ hiển thị.
            while stamp < target-.018 and not self.closed:
                with reader.read() as (when, sample, end):
                    if end:
                        if stamp < 0.:
                            raise OSError("Không đọc được khung hình")
                        break
                    if sample:
                        stamp = when
                        if stamp >= target-.018:
                            self.latest = (cycle, stamp, reader.width, reader.height, reader.pixels(sample))
