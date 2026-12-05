"""Cảnh thiên nhiên của widget: lịch đổi cảnh, đo chỗ trống taskbar, hình học và mô phỏng mọi con vật.

Phần vẽ GDI+ chỉ chạy trên Windows; ở đây mọi cảnh vẽ vào `Recorder` để kiểm lệnh vẽ hợp lệ
(lưu/khôi phục cân bằng, màu trong khoảng 0..255, hình không rỗng).
"""
import math
import random
import unittest

from devqueue import widget_nature as nature


def colors(paint):
    if isinstance(paint, (nature.Linear, nature.Radial)):
        return [color for _, color in paint.stops]
    return [paint]


class FixedRandom(random.Random):
    def __init__(self, value):
        super().__init__(0)
        self.value = value

    def random(self):
        return self.value


class Sprites(nature.Recorder):
    """Recorder đếm lời gọi sprite (bản GDI+ lưu đệm theo key)."""

    def __init__(self):
        super().__init__()
        self.sprites = []

    def sprite(self, owner, key, painter, bounds, x, y, size=100.0, face=1.0, angle=0.0):
        self.sprites.append((owner, key, bounds))
        super().sprite(owner, key, painter, bounds, x, y, size, face, angle)


class ScheduleTest(unittest.TestCase):
    def test_scene_changes_on_each_clock_boundary(self):
        self.assertEqual(nature.schedule(0, 5), (0, 0, 0))
        self.assertEqual(nature.schedule(299.5, 5)[1], 0)
        cycle, index, into = nature.schedule(300 * 7 + 12, 5)
        self.assertEqual((cycle, index, into), (7, 2, 12))
        self.assertEqual(nature.SCENES[nature.schedule(301, 5)[1]], "shore")

    def test_offset_skips_ahead_and_minutes_are_at_least_one(self):
        self.assertEqual(nature.schedule(0, 5, offset=1)[1], 1)
        self.assertEqual(nature.schedule(61, 0)[0], 1)
        self.assertEqual(nature.schedule(300 * 5, 5)[1], 0)  # vòng lại cảnh đầu

    def test_every_scene_has_a_title(self):
        self.assertEqual(set(nature.TITLES), set(nature.SCENES))
        self.assertEqual(set(nature.SCENE_TYPES), set(nature.SCENES))


class TaskbarSpaceTest(unittest.TestCase):
    def test_icon_runs_merge_small_gaps_and_get_padding(self):
        busy = [False] * 100
        busy[10:20] = [True] * 10
        busy[22:25] = [True] * 3  # chấm "đang chạy" sát icon: cùng một ô
        busy[40:50] = [True] * 10
        busy[98:100] = [True] * 2
        self.assertEqual(nature.busy_runs(busy, 3, 2), [(8, 27), (38, 52), (96, 100)])

    def test_padding_joins_runs_that_would_overlap(self):
        busy = [True, False, False, False, False, True] + [False] * 4
        self.assertEqual(nature.busy_runs(busy, 1, 2), [(0, 8)])
        self.assertEqual(nature.busy_runs([False] * 5, 1, 2), [])

    def test_dominant_colour_is_the_taskbar_background(self):
        width = 6
        pixels = bytearray([30, 20, 10, 255] * width * 2)
        pixels[(width + 1) * 4:(width + 1) * 4 + 3] = bytes([1, 2, 3])
        self.assertEqual(nature.dominant(bytes(pixels), width, 1, 1), (10, 20, 30))
        self.assertEqual(nature.dominant(bytes(pixels), width, 1, 0), (10, 20, 30))

    def test_busy_columns_compares_against_taskbar_colour(self):
        width, rows = 4, 3
        pixels = bytearray([30, 20, 10, 255] * width * rows)  # BGRA của màu nền (10, 20, 30)
        pixels[(1 * width + 2) * 4:(1 * width + 2) * 4 + 3] = bytes([250, 250, 250])
        busy = nature.busy_columns(bytes(pixels), width, [0, 1, 2], (10, 20, 30))
        self.assertEqual(busy, [False, False, True, False])
        self.assertEqual(nature.busy_columns(bytes(pixels), width, [0], (10, 20, 30)), [False] * 4)


class ShapesTest(unittest.TestCase):
    def test_colour_helpers(self):
        self.assertEqual(nature.mix((0, 0, 0), (100, 200, 50), 0.5), (50, 100, 25))
        self.assertEqual(nature.mix((0, 0, 0, 9), (10, 10, 10), 1), (10, 10, 10, 9))
        self.assertEqual(nature.shade((100, 100, 100), 1), (255, 255, 255))
        self.assertEqual(nature.shade((100, 100, 100), -1), (0, 0, 0))
        self.assertEqual(nature.fade((1, 2, 3), 300), (1, 2, 3, 255))
        self.assertEqual(nature.smooth(-1), 0)
        self.assertEqual(nature.smooth(0.5), 0.5)
        self.assertEqual(nature.argb((255, 0, 0)), 0xFFFF0000)
        self.assertEqual(nature.argb((0, 0, 255, 128)), 0x800000FF)
        self.assertEqual(nature.argb((300, -5, 0, 999)), 0xFFFF0000)

    def test_blob_open_and_closed(self):
        closed = nature.blob([(0, 0), (10, 0), (10, 10)])
        self.assertEqual(closed[0], ("M", 0, 0))
        self.assertEqual(closed[-1], ("Z",))
        self.assertEqual(sum(cmd[0] == "C" for cmd in closed), 3)
        opened = nature.blob([(0, 0), (10, 0), (10, 10)], closed=False)
        self.assertEqual(sum(cmd[0] == "C" for cmd in opened), 2)
        self.assertEqual(opened[-1][-2:], (10, 10))

    def test_area_poly_rect_ellipses(self):
        self.assertEqual(nature.area([(0, 5), (10, 6)], 20)[-3:], (("L", 10, 20), ("L", 0, 20), ("Z",)))
        self.assertEqual(nature.poly([(0, 0), (1, 1)], closed=False), (("M", 0, 0), ("L", 1, 1)))
        self.assertEqual(len(nature.rect(0, 0, 2, 3)), 5)
        self.assertEqual(nature.ellipses([(1, 2, 3, 4)]), (("E", 1, 2, 3, 4),))
        shape = nature.rounded_rect(0, 0, 20, 10, 3)
        self.assertEqual((shape[0], shape[-1]), (("M", 3, 0), ("Z",)))

    def test_ribbon_has_requested_width(self):
        shape = nature.ribbon([(0, 0), (10, 0)], [4, 2])
        points = [cmd[-2:] for cmd in shape if cmd[0] in "MC"]
        self.assertIn((0, 2.0), points)
        self.assertIn((10, -1.0), points)

    def test_ik_bends_the_right_way_and_stretches_when_out_of_reach(self):
        joint, foot = nature.ik((0, 0), (0, 10), 6, 6, forward=True)
        self.assertGreater(joint[0], 0)
        self.assertAlmostEqual(math.dist(joint, foot), 6, places=5)
        joint, _ = nature.ik((0, 0), (0, 10), 6, 6, forward=False)
        self.assertLess(joint[0], 0)
        joint, foot = nature.ik((0, 0), (0, 50), 6, 6, forward=True)
        self.assertAlmostEqual(foot[1], 12, places=2)

    def test_quant_pitch_and_leg_cycle(self):
        self.assertEqual(nature.quant(math.pi, 16), 8)
        self.assertEqual(nature.quant(1.25, 4, 1.0), 1)
        self.assertLess(nature.pitch(-5, 10, 1), 0)
        self.assertGreater(nature.pitch(-5, 10, -1), 0)
        self.assertEqual(nature.pitch(-100, 1, 1, limit=20), -20)
        self.assertEqual(nature.leg_foot(0, 0.5, 20, 5), (10, 0))
        x, y = nature.leg_foot(0.75, 0.5, 20, 5)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, -5)


class CanvasTest(unittest.TestCase):
    def test_fog_tints_every_kind_of_paint(self):
        c = nature.Recorder()
        c.fog = ((200, 200, 200), 0.5)
        c.fill(nature.rect(0, 0, 1, 1), (0, 0, 0))
        c.fill(nature.rect(0, 0, 1, 1), nature.Linear(0, 0, 0, 1, ((0, (0, 0, 0, 10)), (1, (100, 100, 100)))))
        c.oval(0, 0, 1, 1, nature.Radial(0, 0, 1, 1, ((0, (0, 0, 0)), (1, (0, 0, 0)))))
        c.stroke(nature.rect(0, 0, 1, 1), (0, 0, 0, 50), 1)
        fills = [op for op in c.ops if op[0] == "fill"]
        self.assertEqual(fills[0][2], (100, 100, 100, 255))
        self.assertEqual(fills[1][2].stops, ((0, (100, 100, 100, 10)), (1, (150, 150, 150, 255))))
        self.assertEqual(fills[2][2].stops[0][1], (100, 100, 100, 255))
        self.assertEqual(c.ops[-1], ("stroke", nature.rect(0, 0, 1, 1), (100, 100, 100, 50), 1))
        c.fog = None
        c.fill(nature.rect(0, 0, 1, 1), (1, 2, 3))
        self.assertEqual(c.ops[-1][2], (1, 2, 3, 255))

    def test_place_and_sprite_keep_state_balanced(self):
        c = nature.Recorder()
        nature.place(c, 1, 2, 50, face=0.0, angle=10)
        c.restore()
        self.assertEqual(c.ops[:4], [("save",), ("translate", 1, 2), ("rotate", 10), ("scale", 0.02, 0.5)])
        c.sprite(object(), 1, lambda k: k.clip(nature.rect(0, 0, 1, 1)), (0, 0, 1, 1), 0, 0, face=-0.01)
        self.assertEqual(c.depth, 0)
        self.assertIn(("scale", -0.04, 1.0), c.ops)


class ScenesTest(unittest.TestCase):
    def check(self, c):
        self.assertEqual(c.depth, 0)
        for op in c.ops:
            if op[0] in ("fill", "stroke", "clip"):
                self.assertTrue(op[1], op)
            if op[0] in ("fill", "stroke"):
                for color in colors(op[2]):
                    self.assertEqual(len(color), 4)
                    self.assertTrue(all(0 <= v <= 255 for v in color), color)

    def test_every_scene_builds_animates_and_draws(self):
        for name in nature.SCENES:
            for width, seed in ((500, 1), (2600, 42)):
                with self.subTest(scene=name, width=width):
                    scene = nature.make_scene(name, width, seed)
                    backdrop = nature.Recorder()
                    scene.backdrop(backdrop)
                    self.check(backdrop)
                    for step in range(1500):  # 60 giây ở 25 khung/giây
                        scene.update(0.04)
                        if step % 150 == 0:
                            c = Sprites()
                            scene.draw(c)
                            self.check(c)
                            self.assertTrue(c.sprites)
                            for owner, key, bounds in c.sprites:
                                hash(key)
                                self.assertLess(bounds[0], bounds[2])
                                self.assertLess(bounds[1], bounds[3])

    def test_long_runs_keep_animals_inside_the_scene(self):
        for name in nature.SCENES:
            scene = nature.make_scene(name, 900, 7)
            for _ in range(4000):
                scene.update(0.1)
            for creature in scene.creatures:
                x = getattr(creature, "x", 0)
                margin = getattr(creature, "margin", 30)
                self.assertTrue(-margin - 40 <= x <= scene.w + margin + 40, (name, type(creature).__name__, x))

    def test_creature_count_grows_with_width(self):
        small, wide = nature.make_scene("ocean", 400, 1), nature.make_scene("ocean", 3000, 1)
        self.assertGreater(len(wide.creatures), len(small.creatures))
        self.assertEqual(nature.make_scene("forest", 900, 5).creatures[0].x, nature.make_scene("forest", 900, 5).creatures[0].x)


class CreatureBehaviourTest(unittest.TestCase):
    def scene(self, name="ocean", width=1000, seed=3):
        return nature.make_scene(name, width, seed)

    def test_mover_wraps_around_both_edges(self):
        scene = self.scene()
        fish = nature.Fish(scene, "clown", 0.0, 20, 50, 10)
        fish.turn, fish.dir, fish.face, fish.x = 0.0, 1, 1.0, scene.w + fish.margin + 1
        fish.advance(0.01, scene)
        self.assertEqual(fish.x, -fish.margin + fish.face * fish.speed * 0)
        fish.dir, fish.face, fish.x = -1, -1.0, -fish.margin - 1
        fish.advance(0.01, scene)
        self.assertEqual(fish.x, scene.w + fish.margin)

    def test_mover_turns_smoothly(self):
        scene = self.scene()
        fish = nature.Fish(scene, "bluetang", 0.0, 20, 50, 10)
        fish.turn, fish.dir, fish.face = 1e9, 1, 1.0
        fish.advance(0.1, scene)
        self.assertEqual(fish.dir, -1)
        self.assertAlmostEqual(fish.face, 0.76)

    def test_clownfish_stays_near_its_anemone(self):
        scene = self.scene()
        fish = nature.Fish(scene, "clown", 0.0, 20, 70, 30, home=500)
        for _ in range(3000):
            fish.update(0.02, scene)
            self.assertLess(abs(fish.x - 500), 40)

    def test_jelly_bounces_off_the_sides(self):
        scene = self.scene()
        jelly = nature.Jelly(scene, 0.5, 30)
        jelly.x, jelly.drift = scene.w + 25, 3.0
        jelly.update(0.1, scene)
        self.assertLess(jelly.drift, 0)
        self.assertLessEqual(jelly.x, scene.w + 19)

    def test_hopper_rests_between_hops(self):
        scene = self.scene("forest")
        rabbit = nature.Hopper(scene, 0.0, 15, 90, 20, ((150, 120, 92), (230, 220, 206), (40, 30, 30)))
        rabbit.rest, rabbit.hop = 0.0, 0.99
        rabbit.rng = FixedRandom(0.1)  # không đổi hướng (0.1 > turn*dt) nhưng nghỉ (0.1 < 0.35)
        rabbit.update(0.05, scene)
        self.assertEqual(rabbit.hop, 0.0)
        self.assertGreater(rabbit.rest, 0)
        x = rabbit.x
        rabbit.update(0.05, scene)
        self.assertEqual(rabbit.x, x)  # đang nghỉ thì không đi
        c = nature.Recorder()
        rabbit.draw(c)
        self.assertEqual(c.depth, 0)

    def test_wader_switches_between_running_pecking_and_standing(self):
        scene = self.scene("shore")
        bird = nature.Wader(scene, "sandpiper", 0.0, 20, 90, 30)
        seen = set()
        for _ in range(4000):
            bird.update(0.05, scene)
            seen.add(bird.state)
        self.assertEqual(seen, {"run", "peck", "stand"})

    def test_crab_pauses_and_waves(self):
        scene = self.scene("shore")
        crab = nature.Crab(scene, 0.0, 16, 90, 9)
        crab.pause = 1.0
        x = crab.x
        crab.update(0.1, scene)
        self.assertEqual(crab.x, x)
        self.assertGreaterEqual(crab.wave, 0)

    def test_flyer_alternates_flapping_and_gliding(self):
        scene = self.scene("sky")
        bird = nature.Flyer(scene, "eagle", 0.0, 40, 40, 30, soar=3.0)
        glides = set()
        for _ in range(3000):
            bird.update(0.05, scene)
            glides.add(bird.gliding)
        self.assertEqual(glides, {True, False})
        self.assertTrue(0 <= bird.glide <= 1)

    def test_butterfly_stays_in_its_band_and_wraps(self):
        scene = self.scene("meadow")
        fly = nature.Butterfly(scene, 0.0, 9, 40, 60)
        for _ in range(3000):
            fly.update(0.03, scene)
            self.assertTrue(30 < fly.y < 70)
        fly.x, fly.vx = scene.w + 11, 5
        fly.update(0.01, scene)
        self.assertLess(fly.x, 0)
        fly.x, fly.vx = -11, -5
        fly.update(0.01, scene)
        self.assertGreater(fly.x, scene.w)

    def test_deer_stops_to_graze(self):
        scene = self.scene("forest")
        deer = nature.Quad(scene, "deer", 0.0, 40, 90, 14, "walk", grazer=True)
        deer.timer = 0.0
        deer.update(0.05, scene)
        self.assertFalse(deer.moving)
        for _ in range(100):
            deer.update(0.05, scene)
        self.assertLess(deer.go, 0.1)

    def test_particles_recycle(self):
        ocean = self.scene("ocean")
        ocean.bubbles[0][1] = -10
        ocean.tick(0.01)
        self.assertEqual(ocean.bubbles[0][1], 102)
        forest = self.scene("forest")
        forest.leaves[0][1] = 120
        forest.tick(0.01)
        self.assertEqual(forest.leaves[0][1], -5)
        sky = self.scene("sky")
        cloud = sky.clouds[0]
        cloud.x = sky.w + 20
        cloud.update(0.01, sky)
        self.assertLess(cloud.x, 0)

    def test_fish_detail_and_plain_patterns(self):
        c = nature.Recorder()
        nature.draw_fish(c, nature.FISH["sardine"], 1.0)
        nature.draw_fish(c, dict(nature.FISH["clown"], pattern=None), 2.0)
        self.assertEqual(c.depth, 0)
        self.assertGreater(len(c.ops), 20)

    def test_near_animals_are_drawn_after_the_icon_tiles(self):
        scene = nature.make_scene("ocean", 1500, 4)
        order = []

        class Spy(nature.Recorder):
            def sprite(self, owner, key, painter, bounds, x, y, size=100.0, face=1.0, angle=0.0):
                if isinstance(owner, nature.Creature):
                    order.append(owner.z)
                super().sprite(owner, key, painter, bounds, x, y, size, face, angle)

        c = Spy()
        marks = []
        scene.draw(c, between=lambda: marks.append(len(order)))
        self.assertEqual(len(marks), 1)
        far, near = order[:marks[0]], order[marks[0]:]
        self.assertTrue(far and near)
        self.assertTrue(all(z >= 0.25 for z in far))
        self.assertTrue(all(z < 0.25 for z in near))
        self.assertEqual(c.depth, 0)

    def test_base_scene_layers_are_optional(self):
        class Empty(nature.Scene):
            name = "empty"

            def build(self):
                self.creatures.append(nature.Fish(self, "clown", 0.5, 20, 50, 10))

        scene = Empty(300, 1)
        scene.update(0.1)
        c = nature.Recorder()
        scene.draw(c)
        self.assertIsNone(c.fog)
        self.assertEqual(c.depth, 0)

    def test_unknown_coat_falls_back_to_species_colours(self):
        c = nature.Recorder()
        nature.draw_quad(c, nature.QUADS["fox"], "trot", 0.3, 18)
        nature.draw_quad(c, nature.QUADS["horse"], "gallop", 0.7, 48, coat=((1, 1, 1), (2, 2, 2), (3, 3, 3)))
        nature.draw_quad(c, nature.QUADS["deer"], "walk", 0.1, -48, antlers=True)
        self.assertEqual(c.depth, 0)


if __name__ == "__main__":
    unittest.main()
