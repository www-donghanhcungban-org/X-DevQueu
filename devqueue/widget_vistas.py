"""Phong cảnh ảnh thật, ánh sáng và chuyển động dựng tại máy bằng OpenGL."""

import ctypes as c
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from . import widget_film as films
    from . import widget_pose as motion
    from .widget_fauna import DOLPHIN, HARE, LEAPS, PARTS, SEA, TROUT, actors
    from .widget_lake import Renderer
else:  # pragma: no cover - bản cài độc lập
    import widget_film as films
    import widget_pose as motion
    from widget_fauna import DOLPHIN, HARE, LEAPS, PARTS, SEA, TROUT, actors
    from widget_lake import Renderer


# Hiệu ứng, tâm cắt dải taskbar, nguồn sáng hoặc đường bờ trong ảnh gốc.
PROFILES = {
    "moraine":    (0, .66, .76, .59),
    "woodland":   (1, .58, .64, .33),
    "borealis":   (2, .59, .63, .68),
    "lagoon":     (3, .49, .28, .46),
    "frost":      (4, .61, .52, 1.),
    "lavender":   (5, .49, .75, .31),
    "milkyway":   (6, .54, .49, .51),
    "boathouse":  (0, .76, .25, .76),
    "highlands":  (7, .37, .78, .32),
    "sakura":     (8, .52, .70, .33),
    "creek":      (7, .73, .53, .62),
    "mists":      (7, .56, .28, .48),
    "turquoise":  (0, .57, .54, .54),
    "nebula":     (10, .53, .54, .43),
    "bamboo":     (1, .53, .5, .43),
    "camp":       (12, .49, .58, .31),
    "polar":      (6, .56, .51, .59),
    "summit":     (12, .53, .72, .29),
    "autumn":     (7, .56, .52, .5),
    "prairie":     (5, .56, .41, .41),
    "mesa":       (7, .43, .63, .33),
    "violet":     (0, .52, .54, .555),
    "hills":      (7, .49, .66, .32),
    "dew":        (1, .53, .26, .36),
    "valley":     (5, .73, .39, .30),
    "cove":       (3, .62, .5, .58),
    "ember":      (1, .37, .43, .26),
    "fox":        (4, .44, .51, 1.),
    "elephant":   (7, .53, .42, .68),
    "pride":      (12, .54, .62, .28),
    "panda":      (1, .52, .34, .16),
    "tiger":      (5, .41, .77, .32),
    "toucan":     (11, .34, .26, .29),
    "zebra":      (7, .53, .68, .35),
    "arctic":     (4, .56, .49, 1.),
    "squirrel":   (12, .61, .56, .31),
    "yak":        (7, .54, .27, .42),
    "giraffe":    (1, .49, .71, .28),
    "geese":      (7, .51, .52, .24),
    "breaker":    (3, .54, .64, .49),
    **{key: (13, level, .45, -.25) for key, (_, level, _) in SEA.items()},
}
FADE = 2.6
ROOT = Path(__file__).with_name("vistas")


def view_rect(width, height, focus):
    """Khung cắt đồng nhất cho cả GPU và ảnh dự phòng, không kéo dãn khung 16:10."""
    aspect = width / height / 1.6
    sx, sy = min(1., aspect), min(1., 1/aspect)
    middle = focus if aspect > 3 else .5
    return (.5-.5*sx, max(0., min(1-sy, middle-.5*sy)), sx, sy)


def fade_amount(seconds):
    t = min(1., max(0., seconds/FADE))
    return t*t*(3-2*t)


@contextmanager
def photo(gp, name):  # pragma: no cover - GDI+ trên Windows
    image = c.c_void_p()
    gp.GdipLoadImageFromFile.argtypes = [c.c_wchar_p, c.c_void_p]
    if gp.GdipLoadImageFromFile(str(ROOT / (name+".jpg")), c.byref(image)):
        raise OSError("Không đọc được cảnh " + name)
    try:
        yield image
    finally:
        gp.GdipDisposeImage(image)


def raster(gp, name, width, height, rect):  # pragma: no cover - GDI+ trên Windows
    pixels = (c.c_ubyte * (width*height*4))()
    target, graphics = c.c_void_p(), c.c_void_p()
    with photo(gp, name) as image:
        if gp.GdipCreateBitmapFromScan0(width, height, width*4, 0x000E200B, pixels, c.byref(target)):
            raise OSError("Không tạo được bộ đệm ảnh")
        try:
            if gp.GdipGetImageGraphicsContext(target, c.byref(graphics)):
                raise OSError("Không tạo được bề mặt vẽ")
            gp.GdipSetInterpolationMode(graphics, 7)  # HighQualityBicubic
            source = [round(x*n) for x, n in zip(rect, (3840, 2400, 3840, 2400))]
            if gp.GdipDrawImageRectRectI(graphics, image, 0, 0, width, height, *source, 2, None, None, None):
                raise OSError("Không vẽ được cảnh " + name)
        finally:
            if graphics:
                gp.GdipDeleteGraphics(graphics)
            gp.GdipDisposeImage(target)
    return pixels


def draw_still(gp, pixels, width, height, name):  # pragma: no cover - GDI+ trên Windows
    """Chỉ giải mã một lần khi đổi ảnh. Vẽ vào DIB đúng kích thước màn hình."""
    area = view_rect(width, height, .5)
    data = raster(gp, name, width, height, area)
    c.memmove(pixels, data, len(data))


class Landscape(Renderer):  # pragma: no cover - OpenGL trên Windows
    fragment = "vistas.glsl"

    def setup(self, width, height):
        self.frame = self.texture(width, height)
        self.prior = self.texture(width, height)
        self.picture = self.texture(3840, 2400)
        self.program("VISTAS")
        self.sampler(b"picture", 0, self.picture)
        self.sampler(b"prior", 1, self.prior)
        self.gl.glTexSubImage2D.argtypes = [c.c_uint, *([c.c_int]*5), c.c_uint, c.c_uint, c.c_void_p]
        self.gl.glCopyTexSubImage2D.argtypes = [c.c_uint, *([c.c_int]*7)]
        self.fade = self.GetUniformLocation(self.active, b"fadeIn")
        self.mode = self.GetUniformLocation(self.active, b"media")
        self.film = self.planes = self.film_size = None
        self.scene = None
        self.start = None
        self.wildlife()
        self.relief = None
        self.posed = self.GetUniformLocation(self.active, b"posed")
        self.shadow = self.GetUniformLocation(self.active, b"sharkOffset")

    def wildlife(self):
        U, I, P = c.c_uint, c.c_int, c.c_void_p
        for name, args in (("GenRenderbuffers", [I, P]), ("BindRenderbuffer", [U, U]),
                           ("RenderbufferStorage", [U, U, I, I]), ("FramebufferRenderbuffer", [U, U, U, U])):
            address = self.gl.wglGetProcAddress(("gl"+name).encode())
            if not address or address in (1, 2, 3, P(-1).value):
                raise OSError("OpenGL không hỗ trợ bộ đệm chiều sâu")
            setattr(self, name, c.WINFUNCTYPE(None, *args)(address))
        self.depth = U()
        self.GenRenderbuffers(1, c.byref(self.depth))
        self.BindRenderbuffer(0x8D41, self.depth)
        self.RenderbufferStorage(0x8D41, 0x81A5, self.width, self.height)
        self.FramebufferRenderbuffer(0x8D40, 0x8D00, 0x8D41, self.depth)
        gl = self.gl
        gl.glColorMask.argtypes = [c.c_ubyte]*4
        gl.glDrawArrays.argtypes = [U, I, I]
        prog = self.surface_program("wildlife.glsl")
        self.fauna = prog
        self.loc = {key: self.GetUniformLocation(prog, key.encode()) for key in
                    ("size", "kind", "anchor", "angles", "motion", "level", "appearance", "mirror")}
        self.UseProgram(prog)
        self.occlude = self.GetUniformLocation(prog, b"occlude")
        self.Uniform1i(self.GetUniformLocation(prog, b"front"), 2)
        self.Uniform2f(self.loc["size"], self.width, self.height)
        self.UseProgram(self.active)
        self.spray = [self.GetUniformLocation(self.active, key) for key in (b"sprayA", b"sprayB", b"shadeA", b"shadeB")]

    def draw_animals(self, animals, alpha, posed):
        gl, loc = self.gl, self.loc
        gl.glEnable(0x0B71)  # GL_DEPTH_TEST
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(0x0302, 0x0303)
        gl.glColorMask(1, 1, 1, 0)
        self.UseProgram(self.fauna)
        self.Uniform1i(self.occlude, posed)
        gl.glClear(0x0100)
        for animal in animals:
            kind, x, y, size, yaw, pitch, roll, phase, flex, floor, opacity = animal
            if x < -.12 or x > 1.12:
                continue
            self.Uniform1i(loc["kind"], kind)
            self.Uniform2f(loc["anchor"], x, y)
            self.Uniform2f(loc["angles"], yaw, roll)
            self.Uniform2f(loc["motion"], phase, flex)
            self.Uniform2f(loc["level"], size, floor)
            self.Uniform2f(loc["appearance"], pitch, opacity*alpha)
            for mirror in ((1., 0.) if kind in (DOLPHIN, TROUT) else (0.,)):
                self.Uniform1f(loc["mirror"], mirror)
                gl.glDrawArrays(4, 0, 24*12*6*PARTS[kind])
        gl.glColorMask(1, 1, 1, 1)
        gl.glDisable(0x0BE2)
        gl.glDisable(0x0B71)
        self.UseProgram(self.active)

    def surface_program(self, filename):
        shader = Path(__file__).with_name(filename).read_bytes()
        prog = self.CreateProgram()
        for stage, directive in ((0x8B31, b"#define VERTEX\n"), (0x8B30, b"")):
            self.AttachShader(prog, self.shader(stage, b"#version 330 compatibility\n"+directive+shader))
        self.LinkProgram(prog)
        self.check(prog, self.GetProgramiv, self.GetProgramInfoLog, 0x8B82)
        return prog

    def prepare_relief(self):
        gl = self.gl
        self.relief = self.surface_program("relief.glsl")
        address = gl.wglGetProcAddress(b"glUniform4fv")
        if not address:
            raise OSError("Thiếu glUniform4fv")
        self.vectors = c.WINFUNCTYPE(None, c.c_int, c.c_int, c.c_void_p)(address)
        self.joint_loc = {s: self.GetUniformLocation(self.relief, s.encode()) for s in
                          ("passId", "owner", "flock", "schooling", "box", "phase", "joints[0]", "eyes[0]",
                           "divisions", "jointCount", "eyeCount", "origin", "span")}
        self.ActiveTexture(0x84C2)
        self.live = self.texture(self.width, self.height)
        self.sampler(b"live", 2, self.live)
        self.UseProgram(self.relief)
        self.Uniform1i(self.GetUniformLocation(self.relief, b"picture"), 0)
        self.Uniform2f(self.GetUniformLocation(self.relief, b"size"), self.width, self.height)
        address = gl.wglGetProcAddress(b"glGenerateMipmap")
        if not address:
            raise OSError("Thiếu glGenerateMipmap")
        self.mipmaps = c.WINFUNCTYPE(None, c.c_uint)(address)
        self.ActiveTexture(0x84C5)
        self.background = self.texture(960, 600)
        self.Uniform1i(self.GetUniformLocation(self.relief, b"clearSet"), 5)
        self.maps = []
        gl.glTexImage2D.argtypes = [c.c_uint, *([c.c_int]*5), c.c_uint, c.c_uint, c.c_void_p]
        for unit, key in ((3, b"visibility"), (4, b"reveal")):
            self.ActiveTexture(0x84C0+unit)
            tex = self.texture(1, 1)
            gl.glBindTexture(0x0DE1, tex)
            self.Uniform1i(self.GetUniformLocation(self.relief, key), unit)
            self.maps.append(tex)
        self.UseProgram(self.active)

    def load_skin(self, name, rect):
        if not self.relief:
            self.prepare_relief()
        gl, loc = self.gl, self.joint_loc
        if name != "shoal":
            data = motion.decode_skin((ROOT / (name+".skin")).read_bytes())
            for slot, (w, h, fmt, channels, offset) in enumerate(
                    ((3840, 2400, 0x8229, 0x1903, 0), (960, 600, 0x822B, 0x8227, 3840*2400))):
                self.ActiveTexture(0x84C3+slot)
                gl.glBindTexture(0x0DE1, self.maps[slot])
                gl.glTexImage2D(0x0DE1, 0, fmt, w, h, 0, channels, 0x1401, data[offset:])
        self.UseProgram(self.relief)
        self.Uniform2f(loc["origin"], *rect[:2])
        self.Uniform2f(loc["span"], *rect[2:])
        self.Uniform1i(loc["schooling"], name == "shoal")
        self.Uniform1i(loc["flock"], name == "geese")
        if name != "shoal":
            self.ActiveTexture(0x84C5)
            gl.glBindTexture(0x0DE1, 0)
            self.Uniform1i(loc["passId"], 2)
            self.FramebufferRenderbuffer(0x8D40, 0x8D00, 0x8D41, 0)
            self.draw(self.background, 960, 600)
            self.FramebufferRenderbuffer(0x8D40, 0x8D00, 0x8D41, self.depth)
            gl.glBindTexture(0x0DE1, self.background)
            gl.glTexParameteri(0x0DE1, 0x2801, 0x2703)
            self.mipmaps(0x0DE1)
        self.UseProgram(self.active)

    def skin(self, name, t):
        gl, loc = self.gl, self.joint_loc
        self.UseProgram(self.relief)
        self.Uniform1f(loc["phase"], t)
        self.Uniform1i(loc["passId"], 0)
        if name == "shoal":
            self.FramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, self.live, 0)
            gl.glViewport(0, 0, self.width, self.height)
        else:
            self.draw(self.live, self.width, self.height)
        self.Uniform1i(loc["passId"], 1)
        gl.glEnable(0x0B71)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(0x0302, 0x0303)
        gl.glClear(0x0100)
        bodies = motion.pose(name, t)
        for body in bodies:
            x, y, x1, y1 = body.rect
            dx, dy = (x1-x)//2, (y1-y)//2
            self.Uniform2f(loc["divisions"], dx, dy)
            self.Uniform1i(loc["owner"], body.owner)
            self.vectors(loc["box"], 1, (c.c_float*4)(*body.rect))
            for part, values in (("joint", body.bones), ("eye", body.eyes)):
                self.Uniform1i(loc[part+"Count"], len(values))
                if values:
                    vector = [v for row in values for v in row]
                    self.vectors(loc[part+"s[0]"], len(vector)//4, (c.c_float*len(vector))(*vector))
            gl.glDrawArrays(4, 0, dx*dy*6)
        gl.glDisable(0x0BE2)
        gl.glDisable(0x0B71)
        self.UseProgram(self.active)
        if name == "shark":
            self.Uniform2f(self.shadow, *bodies[0].bones[0][8:10])

    def close(self):
        if getattr(self, "film", None):
            self.film.close()
            self.film = None
        super().close()

    def dissolve(self, seconds, duration):
        # Lưu đúng hình đang hiện, cả khi đổi cảnh giữa lúc đang chuyển mờ.
        self.ActiveTexture(0x84C1)
        self.gl.glBindTexture(0x0DE1, self.prior)
        self.gl.glCopyTexSubImage2D(0x0DE1, 0, 0, 0, 0, 0, self.width, self.height)
        self.start, self.transition = seconds, duration

    def upload(self, width, height, data):
        gl = self.gl
        if self.planes is None:
            gl.glTexImage2D.argtypes = gl.glTexSubImage2D.argtypes
            self.planes = []
            for i, key in enumerate((b"lumaPlane", b"uvPlane")):
                self.ActiveTexture(0x84C6+i)
                tex = self.texture(1, 1)
                self.sampler(key, 6+i, tex)
                self.planes.append(tex)
        resized = self.film_size != (width, height)
        if resized:
            self.film_size = width, height
            rect = films.framing(self.width, self.height, width, height)
            for key, pair in ((b"filmOrigin", rect[:2]), (b"filmSpan", rect[2:])):
                self.Uniform2f(self.GetUniformLocation(self.active, key), *pair)
        # NV12 từ bộ giải mã giữ nguyên độ phân giải. Không chuyển RGB trên CPU.
        base = c.cast(c.c_char_p(data), c.c_void_p).value
        for i, (fmt, channels, ptr) in enumerate(((0x8229, 0x1903, base), (0x822B, 0x8227, base+width*height))):
            self.ActiveTexture(0x84C6+i)
            gl.glBindTexture(0x0DE1, self.planes[i])
            w, h = width >> i, height >> i
            if resized:
                gl.glTexImage2D(0x0DE1, 0, fmt, w, h, 0, channels, 0x1401, ptr)
            else:
                gl.glTexSubImage2D(0x0DE1, 0, 0, 0, w, h, channels, 0x1401, ptr)

    def video(self, seconds):
        if not self.film or self.film.failed:
            return False
        sample = self.film.frame(seconds)
        if sample is None:
            return False
        cycle, stamp, w, h, data = sample
        if self.last_sample != (cycle, stamp):
            if self.last_sample is None:
                self.dissolve(seconds, .7)
            elif self.last_sample[0] != cycle:
                self.dissolve(seconds, .42)
            self.upload(w, h, data)
            self.last_sample = cycle, stamp
        return True

    def select(self, gp, name, seconds, animate):
        if self.film:
            self.film.close()
            self.film = None
        self.last_sample = None
        self.animated = animate
        self.clip = films.movie_path(name, self.width > 5*self.height) if animate else None
        if self.clip:
            self.film = films.Film(self.clip)
            self.film.frame(seconds)
        if self.scene and animate:
            self.dissolve(seconds, FADE)
        else:
            self.start = None
        image = raster(gp, name, 3840, 2400, (0, 0, 1, 1))
        self.ActiveTexture(0x84C0)
        self.gl.glBindTexture(0x0DE1, self.picture)
        self.gl.glTexSubImage2D(0x0DE1, 0, 0, 0, 3840, 2400, 0x80E1, 0x1401, image)
        style, focus, x, y = PROFILES.get(name, (0, .5, .5, .5))
        left, top, sx, sy = view_rect(self.width, self.height, focus)
        self.Uniform1i(self.GetUniformLocation(self.active, b"style"), style)
        for key, a, b in ((b"origin", left, top), (b"span", sx, sy), (b"source", x, y)):
            self.Uniform2f(self.GetUniformLocation(self.active, key), a, b)
        self.Uniform2f(self.GetUniformLocation(self.active, b"jumpPath"), *(
            (LEAPS[name][2], LEAPS[name][4]) if name in LEAPS else (0., 0.)))
        self.can_pose = not self.clip and name in motion.SCENES and not films.LIBRARY.is_dir()
        if self.can_pose:
            try:
                self.load_skin(name, (left, top, sx, sy))
            except (ValueError, OSError):
                self.can_pose = False
                self.UseProgram(self.active)
        self.scene = name

    def render(self, gp, seconds, pixels, name, animate):
        changed = name != self.scene or animate != self.animated
        if changed:
            self.select(gp, name, seconds, animate)
        # Luôn vẽ ít nhất một hình gốc trước khi dùng nó để chuyển qua phim.
        movie = not changed and self.video(seconds)
        alpha = 1. if self.start is None else fade_amount((seconds-self.start)*FADE/self.transition)
        self.Uniform1f(self.fade, alpha)
        original = not animate or name not in PROFILES or self.clip or (name in motion.SCENES and not self.can_pose)
        self.Uniform1i(self.mode, 2 if movie else 1 if original else 0)
        if original:
            self.present(seconds, pixels)
            return
        t = seconds if animate else 42.
        strip = self.width > 5*self.height
        animals = tuple(actors(name, t, strip)) if name not in ("shoal", "goldfish") else ()
        splashes = [(-2., 0.), (-2., 0.)]
        for a in animals:
            if a.kind in (DOLPHIN, TROUT):
                splashes[int(a.kind == DOLPHIN and a.size < .08)] = (a.flex, a.ground)
        shadows = [(a.x, a.ground) for a in animals if a.kind == HARE]
        for loc, values in zip(self.spray, splashes+(shadows+[(-2., 0.)]*2)[:2]):
            self.Uniform2f(loc, *values)
        posed = self.can_pose and animate
        self.Uniform2f(self.shadow, 0., 0.)
        self.Uniform1i(self.posed, posed)
        if posed:
            self.skin(name, t)
        self.Uniform1f(self.seconds, t)
        self.draw(self.frame, self.width, self.height)
        if animals and alpha > 0:
            self.draw_animals(animals, alpha, posed)
        self.gl.glReadPixels(0, 0, self.width, self.height, 0x80E1, 0x1401, pixels)
        if self.gl.glGetError():
            raise OSError("Không đọc được ảnh phong cảnh")


class Vista:  # pragma: no cover - Windows
    """Tự dùng ảnh tĩnh cục bộ nếu hệ thống không có OpenGL 3.3."""
    def __init__(self, gp, width, height):
        self.gp, self.width, self.height = gp, width, height
        self.cached = self.name = self.engine = None
        try:
            self.engine = Landscape(width, height)
        except OSError:
            pass

    def render(self, seconds, pixels, name, animate=True):
        if self.engine:
            try:
                self.engine.render(self.gp, seconds, pixels, name, animate)
                return
            except OSError:
                self.close()
        if self.name != name:
            rect = view_rect(self.width, self.height, PROFILES.get(name, (0, .5))[1])
            self.cached = raster(self.gp, name, self.width, self.height, rect)
            self.name = name
        c.memmove(pixels, self.cached, len(self.cached))

    def close(self):
        if self.engine:
            self.engine.close()
            self.engine = None
        self.name = self.cached = None


def preview_stream(name):  # pragma: no cover - WPF nhận khung BGRA qua pipe
    import errno
    import sys
    import time

    import widget_nature as n

    if name not in PROFILES:
        raise ValueError("Không có cảnh này")
    gp, token = n.gdiplus(), c.c_size_t()
    if gp.GdiplusStartup(c.byref(token), (c.c_uint32*6)(1), None):
        raise OSError("GDI+")
    width, height = 3840, 2400
    try:
        engine = Landscape(width, height)
        try:
            pixels = (c.c_ubyte * (width*height*4))()
            while True:
                start = time.monotonic()
                engine.render(gp, start, pixels, name, True)
                try:
                    sys.stdout.buffer.write(pixels)
                    sys.stdout.buffer.flush()
                except OSError as error:
                    # Windows trả EINVAL khi đóng ống giữa lúc ghi khung hình lớn.
                    if error.errno not in (errno.EPIPE, errno.EINVAL):
                        raise
                    break
                time.sleep(max(0., 1/16-(time.monotonic()-start)))
        finally:
            engine.close()
    finally:
        gp.GdiplusShutdown(token.value)


if __name__ == "__main__":
    import sys
    preview_stream(sys.argv[1])
