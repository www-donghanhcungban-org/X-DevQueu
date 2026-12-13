"""Chuyển cảnh, đồng hồ chung và bộ phim cá nhân cho Vistas."""

import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from devqueue import widget
from devqueue import widget_fauna as fauna
from devqueue import widget_film as film


class FilmTests(unittest.TestCase):
    def test_optional_local_media(self):
        with tempfile.TemporaryDirectory() as root:
            src = Path(root)/"widget.py"
            src.write_text("test", encoding="utf-8")
            dest = Path(root)/"installed"
            folder = src.with_name("films")
            self.assertIsNone(film.movie_path("fox", True, folder))
            folder.mkdir()
            (folder/"fox.mp4").touch()
            self.assertEqual(film.movie_path("fox", True, folder), folder/"fox.mp4")
            (folder/"fox.bar.mp4").touch()
            widget.install(dest, Mock(), "pythonw", src)
            self.assertEqual(film.movie_path("fox", True, dest/"films"), dest/"films/fox.bar.mp4")
            self.assertEqual(film.movie_path("fox", False, dest/"films"), dest/"films/fox.mp4")
            self.assertIsNone(film.movie_path("tiger", False, dest/"films"))

    def test_native_framing_and_shared_clock(self):
        for w, h, sh in [(3840, 2400, 2160), (3840, 120, 256), (1080, 1920, 2160)]:
            x, y, sx, sy = film.framing(w, h, 3840, sh)
            self.assertAlmostEqual(sx*3840/(sy*sh), w/h)
            self.assertAlmostEqual(2*x+sx, 1.)
            self.assertAlmostEqual(2*y+sy, 1.)
        desktop, panel = film.Timeline(16.35), film.Timeline(16.334)
        self.assertEqual(desktop.period, panel.period)
        self.assertTrue(panel.target(12.)[2])
        self.assertFalse(panel.target(12.1)[2])
        self.assertTrue(panel.target(15.)[2])
        self.assertTrue(panel.target(14.)[2])
        self.assertEqual(panel.target(16.15), (1, 0., True))
        self.assertEqual(panel.target(87392.5), desktop.target(87392.5))

    def test_new_flight_and_continuous_bound(self):
        def bird(t):
            return next(fauna.actors("moraine", t))

        self.assertNotEqual(bird(0.).y, bird(24.).y)
        self.assertGreater(bird(.1).x, bird(0.).x)
        for t in (1., 1.01, 1.02, 1.03):
            hare = next(a for a in fauna.actors("prairie", t) if a.kind == fauna.HARE)
            self.assertLess(hare.y, hare.ground)

    def test_decoder_waits_for_paint_and_releases_when_closed(self):
        class Fake:
            width = height = 8
            duration = 4.

            def seek(self, t):
                self.t = int(t)

            @contextmanager
            def read(self):
                self.t += .05
                yield self.t, True, False

            def pixels(self, sample):
                return b"frame"

        with patch.object(film, "Reader", side_effect=[OSError(), Fake()]):
            worker = film.Film(None)
            try:
                for now, cycle in [(1.2, 0), (3.7, 1), (21., 5)]:
                    worker.frame(now)
                    deadline = time.monotonic()+3
                    while (not worker.latest or worker.latest[0] != cycle) and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(worker.latest[0], cycle)
                    self.assertEqual(worker.latest[-1], b"frame")
                snapshot = worker.latest
                time.sleep(.025)
                self.assertIs(worker.latest, snapshot)
            finally:
                worker.close()
                worker.thread.join(3)
            self.assertFalse(worker.thread.is_alive())
        with patch.object(film, "Reader", side_effect=OSError()):
            missing = film.Film(None)
            missing.thread.join(3)
            self.assertTrue(missing.failed)
            self.assertIsNone(missing.latest)
