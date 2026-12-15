import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from devqueue import widget, widget_nature as nature


class ShuffleTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(921)
        photos = patch.object(nature, "VISTAS", dict.fromkeys("abcdef"))
        photos.start()
        self.addCleanup(photos.stop)
        self.cfg = dict(widget.DEFAULTS, natureScene="cinema", natureMinutes=3,
                        natureShuffle=True, natureOffset=2)

    def tick(self, now, advance=False):
        self.cfg.update(nature.shuffle_step(self.cfg, now, advance, self.rng))
        return nature.scene_choice(self.cfg, now)[0]

    def test_rounds(self):
        last = None
        sequences = set()
        for turn in range(24):
            ids = [self.tick(1000+(6*turn+i)*180) for i in range(6)]
            self.assertEqual(set(ids), set("abcdef"))
            self.assertNotEqual(last, ids[0])
            last = ids[-1]
            sequences.add("".join(ids))
        self.assertGreater(len(sequences), 1)

    def test_save_resume_and_manual_advance(self):
        self.assertEqual(self.tick(2000), "c")
        order = self.cfg["natureOrder"].split(",")
        self.assertEqual(nature.shuffle_step(self.cfg, 2179.99), {})
        self.assertEqual(self.tick(2180), order[1])
        self.assertEqual(self.tick(2182, True), order[2])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "config.json")
            path.write_text('{"unrelated": true}')
            self.assertTrue(widget.save_style(path, self.cfg, widget.LANDSCAPE))
            self.assertTrue(json.loads(path.read_text())["unrelated"])
            self.cfg = widget.load_config(path)
        self.assertEqual(self.tick(2361), order[2])
        # After a long sleep only the widget advances once, independent readers stay in sync.
        self.assertEqual(nature.scene_choice(self.cfg, 90000)[0], order[2])
        self.assertEqual(self.tick(90000), order[3])
        self.assertEqual(self.tick(90001), order[3])
        self.assertEqual(self.tick(500), order[3])
        self.assertEqual(self.tick(680), order[4])
        _, labels, active, actions = list(widget.scene_options(self.cfg))[-1]
        self.assertEqual((labels[active], actions[active]["natureMinutes"]), ("3 phút", 3))

    def test_filtered_or_changed_library(self):
        self.cfg.update(naturePlaylist="e,b,d,b,missing", natureOffset=0)
        self.assertEqual(nature.scene_choice(self.cfg, 0)[0], "e")
        self.assertEqual({self.tick(t) for t in (0, 180, 360)}, set("ebd"))
        self.cfg.update(naturePlaylist="", natureOrder="b,e,d", natureOffset=1)
        self.assertEqual(self.tick(400), "e")
        self.assertEqual(self.cfg["natureOrder"].split(",")[:2], ["b", "e"])
        self.assertEqual({self.tick(400+i*180) for i in range(1, 5)}, set("acdf"))
        self.cfg.update(natureOrder="e,e,d", natureOffset=1)
        self.assertEqual(self.tick(1200), "e")
        self.assertEqual(len(set(self.cfg["natureOrder"].split(","))), 6)
        self.cfg.update(naturePlaylist="d", natureOffset=80)
        self.assertEqual(self.tick(1500), "d")
        self.assertEqual(self.tick(1680), "d")

    def test_disabled(self):
        self.cfg.update(natureShuffle=False, natureEpoch=100)
        self.assertEqual(nature.shuffle_step(self.cfg, 280), {})
        self.assertEqual(nature.scene_choice(self.cfg, 280)[0], "d")
        self.cfg.update(natureShuffle=True, natureScene="sky")
        self.assertEqual(nature.shuffle_step(self.cfg, 500), {})
        self.assertEqual(nature.scene_choice(self.cfg, 500)[0], "sky")
        with patch.object(nature, "VISTAS", {}):
            self.cfg.update(natureScene="cinema")
            self.assertEqual(nature.shuffle_step(self.cfg, 500), {})
