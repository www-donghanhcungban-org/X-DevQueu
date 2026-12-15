"""Hồ núi 3D. Dùng WGL ngoài màn hình để chung bề mặt BGRA với GDI+."""
from pathlib import Path


class Renderer:  # pragma: no cover - OpenGL trên Windows
    """Bộ đệm ngoài màn hình dùng chung cho hồ và các cảnh ảnh chụp."""

    def __init__(self, width, height, light=0):
        import ctypes as c
        from ctypes import wintypes as w
        self.c = c
        self.window = self.dc = self.context = None
        self.u, self.g, self.gl = c.windll.user32, c.windll.gdi32, c.windll.opengl32
        self.width, self.height = width, height
        self.light = light
        u, g, gl = self.u, self.g, self.gl
        I, P, U, F, S = c.c_int, c.c_void_p, c.c_uint, c.c_float, c.c_char_p
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, I, I, I, I, w.HWND, w.HMENU,
                                      w.HINSTANCE, P]
        u.GetDC.restype, u.GetDC.argtypes = P, [w.HWND]
        u.ReleaseDC.argtypes = [w.HWND, P]
        u.DestroyWindow.argtypes = [w.HWND]
        g.ChoosePixelFormat.argtypes, g.SetPixelFormat.argtypes = [P, P], [P, I, P]
        gl.wglCreateContext.restype, gl.wglCreateContext.argtypes = P, [P]
        gl.wglMakeCurrent.argtypes = [P, P]
        gl.wglDeleteContext.argtypes = [P]
        gl.wglGetProcAddress.restype, gl.wglGetProcAddress.argtypes = P, [S]
        # PIXELFORMATDESCRIPTOR 32-bit RGBA, không cần depth buffer
        fmt = (c.c_ubyte * 40)(40, 0, 1, 0, 36, 0, 0, 0, 0, 32)
        try:
            self.window = u.CreateWindowExW(0x80, "STATIC", "Devq GL", 0x80000000,
                                             0, 0, 8, 8, None, None, None, None)
            if not self.window:
                raise OSError("Không tạo được cửa sổ WGL")
            self.dc = u.GetDC(self.window)
            index = g.ChoosePixelFormat(self.dc, fmt)
            if not index or not g.SetPixelFormat(self.dc, index, fmt):
                raise OSError("Không có định dạng điểm ảnh OpenGL")
            self.context = gl.wglCreateContext(self.dc)
            if not self.context or not gl.wglMakeCurrent(self.dc, self.context):
                raise OSError("Không tạo được ngữ cảnh OpenGL")
            for name, res, args in (
                    ("CreateShader", U, [U]), ("ShaderSource", None, [U, I, P, P]), ("CompileShader", None, [U]),
                    ("GetShaderiv", None, [U, U, P]), ("GetShaderInfoLog", None, [U, I, P, P]),
                    ("CreateProgram", U, []), ("AttachShader", None, [U, U]), ("LinkProgram", None, [U]),
                    ("GetProgramiv", None, [U, U, P]), ("GetProgramInfoLog", None, [U, I, P, P]),
                    ("UseProgram", None, [U]), ("GetUniformLocation", I, [U, S]), ("Uniform1i", None, [I, I]),
                    ("Uniform1f", None, [I, F]), ("Uniform2f", None, [I, F, F]),
                    ("GenFramebuffers", None, [I, P]), ("BindFramebuffer", None, [U, U]),
                    ("FramebufferTexture2D", None, [U, U, U, U, I]), ("CheckFramebufferStatus", U, [U]),
                    ("ActiveTexture", None, [U])):
                ptr = gl.wglGetProcAddress(("gl" + name).encode())
                if not ptr or ptr in (1, 2, 3, P(-1).value):
                    raise OSError("Cần OpenGL 3.3")
                setattr(self, name, c.WINFUNCTYPE(res, *args)(ptr))
            gl.glGetString.restype = S
            gl.glReadPixels.argtypes = [I, I, I, I, U, U, P]
            self.device = gl.glGetString(0x1F01).decode(errors="replace")
            self.code = Path(__file__).with_name(self.fragment).read_bytes()
            self.vertex = self.shader(0x8B31, b"#version 330 compatibility\nvoid main(){gl_Position=gl_Vertex;}")
            self.fbo = U()
            self.GenFramebuffers(1, c.byref(self.fbo))
            self.BindFramebuffer(0x8D40, self.fbo)
            self.setup(width, height)
            self.seconds = self.GetUniformLocation(self.active, b"time")
        except Exception:
            self.close()
            raise

    def shader(self, kind, source):
        c = self.c
        ident = self.CreateShader(kind)
        self.ShaderSource(ident, 1, c.byref(c.c_char_p(source)), None)
        self.CompileShader(ident)
        self.check(ident, self.GetShaderiv, self.GetShaderInfoLog, 0x8B81)
        return ident

    def check(self, obj, query, log, key):
        ok = self.c.c_int()
        query(obj, key, self.c.byref(ok))
        if not ok.value:
            buf = self.c.create_string_buffer(4096)
            log(obj, len(buf), None, buf)
            raise OSError(buf.value.decode(errors="replace"))

    def program(self, stage):
        source = ("#version 330 compatibility\n#define " + stage + "\n").encode() + self.code
        program = self.active = self.CreateProgram()
        self.AttachShader(program, self.vertex)
        self.AttachShader(program, self.shader(0x8B30, source))
        self.LinkProgram(program)
        self.check(program, self.GetProgramiv, self.GetProgramInfoLog, 0x8B82)
        self.UseProgram(program)
        self.Uniform2f(self.GetUniformLocation(program, b"size"), self.width, self.height)
        self.Uniform1i(self.GetUniformLocation(program, b"season"), self.light)

    def texture(self, width, height, field=False):
        gl, tex = self.gl, self.c.c_uint()
        gl.glGenTextures(1, self.c.byref(tex))
        gl.glBindTexture(0x0DE1, tex)
        for param in (0x2801, 0x2800):
            gl.glTexParameteri(0x0DE1, param, 0x2601)
        for param in (0x2802, 0x2803):
            gl.glTexParameteri(0x0DE1, param, 0x812F)
        gl.glTexImage2D(0x0DE1, 0, 0x822E if field else 0x8058, width, height, 0,
                        0x1903 if field else 0x1908, 0x1406 if field else 0x1401, None)
        gl.glBindTexture(0x0DE1, 0)
        return tex.value

    def sampler(self, name, slot, texture):
        self.ActiveTexture(0x84C0 + slot)
        self.gl.glBindTexture(0x0DE1, texture)
        self.Uniform1i(self.GetUniformLocation(self.active, name), slot)

    def draw(self, dest, width, height, tiled=False):
        gl = self.gl
        self.FramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, dest, 0)
        if self.CheckFramebufferStatus(0x8D40) != 0x8CD5:
            raise OSError("Không tạo được bộ đệm GPU")
        rows = max(16, 600000 // width) if tiled else height
        for y in range(0, height, rows):
            gl.glViewport(0, y, width, min(height - y, rows))
            gl.glRecti(-1, -1, 1, 1)
            if tiled:
                gl.glFinish()
        if gl.glGetError():
            raise OSError("Lỗi dựng cảnh OpenGL")

    def present(self, seconds, pixels):
        self.Uniform1f(self.seconds, seconds)
        self.draw(self.frame, self.width, self.height)
        self.gl.glReadPixels(0, 0, self.width, self.height, 0x80E1, 0x1401, pixels)
        if self.gl.glGetError():
            raise OSError("Không đọc được khung hình")

    def close(self):
        if self.context:
            self.gl.wglMakeCurrent(None, None)
            self.gl.wglDeleteContext(self.context)
            self.context = None
        if self.dc:
            self.u.ReleaseDC(self.window, self.dc)
            self.dc = None
        if self.window:
            self.u.DestroyWindow(self.window)
            self.window = None


class Lake(Renderer):  # pragma: no cover - OpenGL trên Windows
    fragment = "lake.glsl"

    def setup(self, width, height):
        self.field = self.texture(2048, 2048, True)
        self.scenery = self.texture(width, height)
        self.frame = self.texture(width, height)
        self.program("FIELD")
        self.draw(self.field, 2048, 2048)
        self.program("TERRAIN")
        self.sampler(b"terrain", 0, self.field)
        self.draw(self.scenery, width, height, tiled=True)
        self.program("WATER")
        self.sampler(b"lake", 0, self.scenery)

    def render(self, seconds, pixels, light=None):
        if light is not None and light != self.light:
            self.light = light
            self.Uniform1i(self.GetUniformLocation(self.active, b"season"), light)
        self.present(seconds, pixels)
