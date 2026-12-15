"""Cảnh thiên nhiên của widget: lịch đổi cảnh, đo chỗ trống taskbar, hình học và mô phỏng mọi con vật.

Phần vẽ GDI+ chỉ chạy trên Windows; ở đây mọi cảnh vẽ vào `Recorder` để kiểm lệnh vẽ hợp lệ
(lưu/khôi phục cân bằng, màu trong khoảng 0..255, hình không rỗng).
"""
import ctypes
import math
import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
    def test_animation_delta_keeps_slow_frames_and_limits_sleep(self):
        self.assertEqual(nature.animation_delta(-1, 0), 0)
        self.assertAlmostEqual(nature.animation_delta(0.2, 0), 0.2)  # chế độ 5 FPS
        self.assertAlmostEqual(nature.animation_delta(0.323, 0.323), 0.323)
        self.assertAlmostEqual(nature.animation_delta(5, 0.323), 0.1)
        self.assertEqual(nature.animation_delta(1.5, 1.4), 1.0)

    def test_long_animation_delta_is_split_without_losing_time(self):
        scene = SimpleNamespace(update=Mock())
        nature.advance_scene(scene, 0.323)
        durations = [call.args[0] for call in scene.update.call_args_list]
        self.assertEqual(len(durations), 4)
        self.assertTrue(all(0 < step <= 0.1 for step in durations))
        self.assertAlmostEqual(sum(durations), 0.323)
        scene.update.reset_mock()
        nature.advance_scene(scene, 0)
        scene.update.assert_called_once_with(0)

    def test_panel_accounts_for_render_time_but_not_hidden_time(self):
        class Clock:
            now = 0.323

            def monotonic(self):
                return self.now

            def time(self):
                return 0

        clock = Clock()
        stage = SimpleNamespace(show=Mock(), frame=Mock(side_effect=lambda *args: setattr(clock, "now", clock.now + 0.323)))
        panel = object.__new__(nature.Panel)
        panel.clock, panel.ct, panel.u = clock, ctypes, Mock()
        panel.stage, panel.shown, panel.paused = stage, True, False
        panel.last, panel.render_time, panel.checked, panel.raised = 0, 0.323, 0, 0
        panel.fullscreen, panel.raise_ = lambda: False, lambda: None
        panel.minutes, panel.offset, panel.middle, panel.top = 5, 0, None, None
        panel.rect, panel.hwnd, panel.dc = (0, 0, 1, 1), None, None
        for _ in range(10):
            panel.tick()
        self.assertAlmostEqual(sum(call.args[0] for call in stage.frame.call_args_list), 3.23)
        clock.now += 10
        panel.tick()
        self.assertAlmostEqual(stage.frame.call_args.args[0], 0.1)
        panel.shown = False
        clock.now += 10
        panel.tick()
        self.assertEqual(panel.render_time, 0)
        panel.shown = True
        clock.now += 0.05
        panel.tick()
        self.assertAlmostEqual(stage.frame.call_args.args[0], 0.05)
        panel.fullscreen = lambda: True
        clock.now += 0.05
        panel.checked = clock.now - 2
        frame_count = stage.frame.call_count
        panel.tick()
        self.assertTrue(panel.paused)
        self.assertEqual(stage.frame.call_count, frame_count)
        self.assertEqual(panel.render_time, 0)
        clock.now += 10
        panel.checked = clock.now - 2
        panel.tick()
        self.assertEqual(stage.frame.call_count, frame_count)
        panel.fullscreen = lambda: False
        clock.now += 0.05
        panel.checked = clock.now - 2
        panel.tick()
        self.assertFalse(panel.paused)
        self.assertAlmostEqual(stage.frame.call_args.args[0], 0.05)

    def test_scene_changes_on_each_clock_boundary(self):
        self.assertEqual(nature.schedule(0, 5), (0, 0, 0))
        self.assertEqual(nature.schedule(299.5, 5)[1], 0)
        cycle, index, into = nature.schedule(300 * 8 + 12, 5)
        self.assertEqual((cycle, index, into), (8, 2, 12))
        self.assertEqual(nature.SCENES[nature.schedule(301, 5)[1]], "shore")

    def test_offset_skips_ahead_and_minutes_are_at_least_one(self):
        self.assertEqual(nature.schedule(0, 5, offset=1)[1], 1)
        self.assertEqual(nature.schedule(61, 0)[0], 1)
        self.assertEqual(nature.schedule(300 * len(nature.SCENES), 5)[1], 0)  # vòng lại cảnh đầu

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
    def test_giraffe_spots_form_connected_patches_around_the_body(self):
        for rings, sides, columns, rows in ((32, 20, 6, 6), (24, 20, 7, 6)):
            with self.subTest(rings=rings, sides=sides):
                spots = nature.giraffe_spots(rings, sides, columns, rows)
                self.assertEqual(spots, nature.giraffe_spots(rings, sides, columns, rows))
                marked = [(i, j) for i in range(rings) for j in range(sides) if spots[i][j]]
                self.assertGreater(len(marked), rings * sides * 0.45)
                self.assertLess(len(marked), rings * sides * 0.8)
                connected = sum(any(0 <= ni < rings and spots[ni][nj % sides]
                                    for ni, nj in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)))
                                for i, j in marked)
                self.assertGreater(connected, len(marked) * 0.95)

    def test_elephant_trunk_wrinkles_follow_the_turn(self):
        trunk = ((0, 0, 0), (2, 12, 0), (4, 24, 1), (3, 36, 2), (5, 46, 3), (9, 50, 4))
        widths = (13, 11, 9, 7, 5.5, 4.5)
        poses = []
        for step in range(13):
            shape = nature.trunk_wrinkles(trunk, widths, step * math.pi / 12)
            self.assertTrue(shape)
            self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))
            poses.append(shape)
        self.assertNotEqual(poses[0], poses[6])
        self.assertNotEqual(poses[6], poses[12])

    def test_falling_leaf_turns_edge_on_within_sprite_bounds(self):
        heights = []
        for step in range(24):
            canvas = nature.Recorder()
            nature.draw_falling_leaf(canvas, (200, 140, 40), step * math.tau / 24)
            points = [(x, y) for op in canvas.ops for cmd in op[1]
                      for x, y in zip(cmd[1::2], cmd[2::2])]
            self.assertTrue(all(math.isfinite(x) and math.isfinite(y) and -4 < x < 4 and -3 < y < 3
                                for x, y in points))
            heights.append(max(y for _, y in points) - min(y for _, y in points))
        self.assertLess(heights[6], heights[0] * 0.05)
        self.assertLess(heights[18], heights[12] * 0.05)

    def test_kelp_leaves_stay_inside_cached_sprite_at_each_phase(self):
        ocean = nature.make_scene("ocean", 900, 7)
        for height in (40, 75):
            for width in (3, 5.5):
                for phase in range(20):
                    with self.subTest(height=height, width=width, phase=phase):
                        canvas = nature.Recorder()
                        ocean.paint_kelp(canvas, height, phase * math.tau / 20, width, (70, 120, 40))
                        x, y, stack = 0, 0, []
                        for op in canvas.ops:
                            if op[0] == "save":
                                stack.append((x, y))
                            elif op[0] == "restore":
                                x, y = stack.pop()
                            elif op[0] == "translate":
                                x, y = x + op[1], y + op[2]
                            elif op[0] in ("fill", "stroke"):
                                for cmd in op[1]:
                                    for px, py in zip(cmd[1::2], cmd[2::2]):
                                        self.assertTrue(-24 < x + px < 34)
                                        self.assertTrue(-height - 14 < y + py < 3)
                        self.assertFalse(stack)

    def test_wing_lighting_follows_camera_as_bird_turns(self):
        bird = nature.BIRDS["gull"]
        plan = nature.wing_plan(bird, 0)

        def wing_color(side, yaw):
            canvas = nature.Recorder()
            nature.draw_wing(canvas, bird, plan, 0, 0, side, 28, nature.bird_shoulder(bird), yaw=yaw)
            return next(op[2].stops[0][1] for op in canvas.ops if op[0] == "fill")

        self.assertGreater(wing_color(1, 0)[0], wing_color(1, math.pi)[0])
        self.assertGreater(wing_color(-1, math.pi)[0], wing_color(-1, 0)[0])
        for side in (-1, 1):
            before = wing_color(side, math.pi / 2 - 0.001)
            after = wing_color(side, math.pi / 2 + 0.001)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(before, after)), 1)

    def test_bird_beaks_keep_volume_across_species_and_turns(self):
        for name, bird in nature.BIRDS.items():
            for yaw in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                with self.subTest(name=name, yaw=yaw):
                    mesh = nature.bird_beak_mesh(40, -4, bird["hr"], bird["beak"], yaw, 28)
                    points = [cmd[1:] for shape, _ in mesh for cmd in shape if cmd[0] in ("M", "L")]
                    self.assertTrue(all(math.isfinite(value) for point in points for value in point))
                    self.assertGreater(max(x for x, _ in points) - min(x for x, _ in points), 0.1)
                    self.assertGreater(max(y for _, y in points) - min(y for _, y in points), 0.1)
                    self.assertGreater(max(light for _, light in mesh) - min(light for _, light in mesh), 0.1)

    def test_bird_head_and_neck_share_camera_at_all_angles(self):
        for name, bird in nature.BIRDS.items():
            for yaw in (0, math.pi / 2, math.pi):
                for view in (-30, 28):
                    with self.subTest(name=name, yaw=yaw, view=view), \
                            patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as neck, \
                            patch.object(nature, "turning_bird_head", wraps=nature.turning_bird_head) as head:
                        nature.draw_turning_bird(nature.Recorder(), bird, 0.25, 0, view, yaw)
                        self.assertTrue(neck.called)
                        self.assertEqual(neck.call_args.args[2:], (yaw, view))
                        self.assertTrue(all(call.args[2:] == (yaw, view) for call in neck.call_args_list))
                        head.assert_called_once()
                        self.assertEqual(head.call_args.args[3:], (yaw, view))
                        shape = nature.turning_bird_head(*head.call_args.args)
                        self.assertGreater(sum(cmd[0] == "M" for cmd in shape), 1)
                        self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))

    def test_bird_tail_has_raised_faces_and_turns_with_camera(self):
        points = ((4, -3), (-15, -8), (-25, -5), (-28, 0), (-25, 5), (-15, 8), (4, 3))
        views = []
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            with self.subTest(yaw=yaw):
                faces = nature.bird_tail_mesh(points, -7, yaw, 28)
                self.assertEqual(sum(cmd[0] == "M" for shape, _ in faces for cmd in shape), len(points))
                self.assertTrue(all(math.isfinite(value) for shape, _ in faces for cmd in shape for value in cmd[1:]))
                raised = nature.bird_camera(-7, 1.8, 0, yaw, 28)[:2]
                self.assertTrue(any(cmd[1:] == raised for shape, _ in faces for cmd in shape if cmd[0] in ("M", "L")))
                views.append(faces)
        self.assertNotEqual(views[0], views[-1])

    def test_bird_face_marks_follow_head_and_hide_behind_it(self):
        def mark(side, yaw, offset=0.25, size=0.21):
            return nature.bird_head_mark(40, -6, 12, offset, 0.1, size, side, yaw, 28)

        self.assertTrue(mark(1, 0))
        self.assertFalse(mark(-1, 0))
        self.assertTrue(mark(-1, math.pi))
        self.assertFalse(mark(1, math.pi))
        # Cú có mắt hướng trước nên thấy cả hai mắt khi nhìn chính diện.
        for side in (-1, 1):
            eye_shape = mark(side, math.pi / 2, 0.8)
            self.assertTrue(eye_shape)
            self.assertTrue(all(math.isfinite(value) for cmd in eye_shape for value in cmd[1:]))
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            with self.subTest(yaw=yaw), patch.object(nature, "draw_wing"):
                canvas = nature.Recorder()
                nature.draw_turning_bird(canvas, nature.BIRDS["owl"], 0.25, 0, 28, yaw)
                clips = [op[1] for op in canvas.ops if op[0] == "clip"]
                self.assertEqual(len(clips), 1)
                self.assertEqual(canvas.depth, 0)

    def test_palm_fronds_project_two_rows_of_leaflets_in_all_directions(self):
        projections = []
        for i in range(8):
            leaves, spine = nature.palm_frond_mesh(math.radians(20 + i * 45))
            self.assertEqual(len(leaves), 2)
            self.assertEqual(len(spine), 13)
            for row in leaves:
                self.assertEqual(sum(cmd[0] == "M" for cmd in row), 9)
                self.assertTrue(all(math.isfinite(v) for cmd in row for v in cmd[1:]))
            self.assertTrue(all(math.isfinite(v) for point in spine for v in point))
            projections.append(spine[-1])
        self.assertGreater(max(p[0] for p in projections), 20)
        self.assertLess(min(p[0] for p in projections), -20)
        self.assertGreater(max(p[1] for p in projections) - min(p[1] for p in projections), 20)

    def test_fern_fronds_project_leaflets_and_sort_by_depth(self):
        meshes = []
        for turn in range(-2, 3):
            fronds = nature.fern_fronds(turn * math.pi / 8)
            self.assertEqual(len(fronds), 7)
            depths = [depth for depth, _, _, _ in fronds]
            self.assertEqual(depths, sorted(depths))
            self.assertGreater(depths[-1] - depths[0], 10)
            for _, stem, left, right in fronds:
                self.assertEqual(sum(cmd[0] == "M" for cmd in left), 14)
                self.assertEqual(sum(cmd[0] == "M" for cmd in right), 14)
                self.assertTrue(all(math.isfinite(v) for shape in (stem, left, right) for cmd in shape for v in cmd[1:]))
            meshes.append(fronds)
        self.assertNotEqual(meshes[0], meshes[-1])

    def test_fish_mesh_has_depth_and_moves_with_swimming(self):
        still = nature.fish_mesh(25, 0)
        turning = nature.fish_mesh(25, math.pi / 2)
        self.assertEqual(len(still), 4)
        self.assertEqual(len(turning), len(still))
        self.assertNotEqual(still, turning)
        for shape, light in turning:
            self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))
            self.assertGreaterEqual(light, 0.35)
            self.assertLessEqual(light, 1.15)

    def test_clown_stripes_are_part_of_rotating_mesh(self):
        still = nature.marked_fish_mesh(23, 0, "clown")
        turned = nature.marked_fish_mesh(23, math.pi / 2, "clown")
        self.assertEqual({material for _, _, material in still}, {"body", "white", "edge"})
        self.assertNotEqual(still, turned)
        self.assertTrue(all(math.isfinite(value) for shape, _, _ in turned for cmd in shape for value in cmd[1:]))

    def test_blue_tang_has_surface_markings(self):
        mesh = nature.marked_fish_mesh(30, 0, "tang")
        self.assertEqual({material for _, _, material in mesh}, {"body", "mark"})

    def test_yellow_tang_has_surface_spine(self):
        mesh = nature.marked_fish_mesh(33, 0, "spine")
        self.assertEqual({material for _, _, material in mesh}, {"body", "mark"})

    def test_emperor_fish_has_surface_stripes_and_mask(self):
        mesh = nature.marked_fish_mesh(31, 0, "emperor")
        self.assertEqual({material for _, _, material in mesh}, {"body", "mark", "edge"})

    def test_coral_mesh_is_seeded_and_projects_finite_faces(self):
        mesh = nature.coral_mesh(24, random.Random(7), 4)
        self.assertEqual(mesh, nature.coral_mesh(24, random.Random(7), 4))
        self.assertGreater(sum(cmd[0] == "M" for shape, _ in mesh for cmd in shape), 15 * 4)
        self.assertTrue(all(math.isfinite(value) for shape, _ in mesh for cmd in shape for value in cmd[1:]))
        self.assertEqual(nature.coral_mesh(24, random.Random(7), 0), [])

    def test_coral_terminal_branch_has_rounded_end(self):
        for height, depth in ((24, 1), (2, 4)):
            mesh = nature.coral_mesh(height, FixedRandom(0.5), depth)
            points = [cmd for shape, _ in mesh for cmd in shape if cmd[0] in ("M", "L")]
            self.assertLess(min(point[2] for point in points), -height - 0.7)
            self.assertTrue(all(math.isfinite(value) for point in points for value in point[1:]))

    def test_anemone_tentacles_sway_in_depth_and_fit_sprite(self):
        scene = nature.make_scene("ocean", 1000, 3)
        poses = []
        for step in range(24):
            phase = step * math.tau / 24
            tentacles = nature.anemone_tentacles(phase)
            self.assertEqual(len(tentacles), 14)
            self.assertEqual([item[0] for item in tentacles], sorted(item[0] for item in tentacles))
            self.assertLess(tentacles[0][0], 0)
            self.assertGreater(tentacles[-1][0], 0)
            for _, points, widths in tentacles:
                self.assertEqual(len(points), len(widths))
                for (x, y), width in zip(points, widths):
                    self.assertTrue(-24 + width < x < 24 - width)
                    self.assertTrue(-32 + width < y < 2 - width)
            canvas = nature.Recorder()
            scene.paint_anemone(canvas, (236, 120, 170), phase)
            self.assertEqual(canvas.depth, 0)
            poses.append(tentacles)
        self.assertNotEqual(poses[0], poses[6])

    def test_scallop_shell_has_ridges_and_changes_with_rotation(self):
        geometries = []
        for yaw in (-0.48, 0, 0.48):
            outline, faces, ribs = nature.scallop_shell_mesh(yaw)
            self.assertTrue(outline)
            self.assertGreater(len(faces), 1)
            self.assertEqual(len(ribs), 8)
            self.assertGreater(len({light for _, light in faces}), 1)
            for shape in (outline, *(shape for shape, _ in faces), *ribs):
                for cmd in shape:
                    self.assertTrue(all(math.isfinite(value) and abs(value) < 2 for value in cmd[1:]))
            geometries.append((outline, faces, ribs))
        self.assertNotEqual(geometries[0], geometries[1])
        self.assertNotEqual(geometries[1], geometries[2])

    def test_starfish_mesh_has_five_raised_arms_and_visible_edges(self):
        for angle in (0, math.pi / 10, math.pi / 3):
            with self.subTest(angle=angle):
                outline, sides, faces = nature.starfish_mesh(angle)
                self.assertEqual(sum(cmd[0] == "C" for cmd in outline), 30)
                self.assertGreater(sum(cmd[0] == "M" for cmd in sides), 0)
                self.assertEqual(sum(cmd[0] == "M" for shape, _ in faces for cmd in shape), 40)
                self.assertGreater(len({light for _, light in faces}), 1)
                self.assertTrue(all(math.isfinite(value) for shape in (outline, sides, *(p for p, _ in faces))
                                    for cmd in shape for value in cmd[1:]))
        self.assertNotEqual(nature.starfish_mesh(0), nature.starfish_mesh(math.pi / 10))

    def test_jelly_bell_mesh_changes_with_pulse(self):
        bell = nature.jelly_mesh(30, 26)
        self.assertEqual(len(bell), 32)
        self.assertNotEqual(bell, nature.jelly_mesh(34, 23))
        self.assertTrue(all(math.isfinite(value) for shape, _ in bell for cmd in shape for value in cmd[1:]))

    def test_mesh_batching_preserves_interleaved_depth(self):
        a, b, c = nature.rect(0, 0, 1, 1), nature.rect(1, 0, 1, 1), nature.rect(2, 0, 1, 1)
        faces = [(0, a, 0.5), (1, b, 0.8), (2, c, 0.5)]
        self.assertEqual(nature.merge_mesh_faces(faces), [(a, 0.5), (b, 0.8), (c, 0.5)])

    def test_tube_mesh_follows_curved_spine(self):
        spine = ((0, 0), (2, -8), (8, -12))
        mesh = nature.tube_mesh(spine, (6, 4, 2))
        self.assertGreater(len(mesh), 0)
        self.assertNotEqual(mesh, nature.tube_mesh(spine, (3, 2, 1)))
        self.assertTrue(all(math.isfinite(value) for shape, _ in mesh for cmd in shape for value in cmd[1:]))

    def test_butterfly_wings_project_differently_with_angle_and_side(self):
        points = ((0, 0), (10, -20), (-5, -15))
        front = nature.butterfly_wing(points, 0.7, 1)
        self.assertNotEqual(front, nature.butterfly_wing(points, 0.7, -1))
        self.assertNotEqual(front, nature.butterfly_wing(points, 0.1, 1))

    def test_fish_fin_rotates_in_depth(self):
        points = ((0, 0), (-20, -12), (-15, 12))
        self.assertNotEqual(nature.fish_fin(points, 0, 0), nature.fish_fin(points, 0, math.pi / 2))
        self.assertNotEqual(nature.fish_feature(39, -5, 23, 0), nature.fish_feature(39, -5, 23, math.pi / 2))

    def test_turning_fish_keeps_front_view_thickness(self):
        def width(yaw):
            mesh = nature.turning_fish_mesh(23, yaw, "clown")
            xs = [cmd[1] for shape, _, _ in mesh for cmd in shape if len(cmd) > 1]
            return max(xs) - min(xs)
        self.assertGreater(width(math.pi / 2), width(0) * 0.2)
        self.assertLess(width(math.pi / 2), width(0) * 0.5)
        # Sống uốn theo chiều sâu nên phối cảnh hai phía có thể lệch nhẹ.
        self.assertLess(abs(width(0) - width(math.pi)), width(0) * 0.04)
        for pattern in ("clown", "tang", "spine", "emperor", ""):
            for yaw in (math.pi / 4, math.pi / 2, 3 * math.pi / 4):
                self.assertTrue(nature.turning_fish_mesh(23, yaw, pattern))

    def test_fish_body_bends_and_tail_follows_its_tangent(self):
        self.assertEqual(nature.fish_bend(34, 1), (0, 0))
        for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
            with self.subTest(phase=phase):
                offset, slope = nature.fish_bend(-34, phase)
                before = nature.fish_bend(-34 - 0.001, phase)[0]
                after = nature.fish_bend(-34 + 0.001, phase)[0]
                self.assertAlmostEqual(slope, (after - before) / 0.002, places=7)
                for kind in ("round", "fork", "lunate"):
                    tail = nature.turning_fish_tail(kind, 23, phase)
                    root = tuple((tail[0][i] + tail[-1][i]) / 2 for i in range(3))
                    self.assertAlmostEqual(root[0], -34)
                    self.assertAlmostEqual(root[2], offset)
                    self.assertAlmostEqual((tail[1][2] - root[2]) / (tail[1][0] - root[0]), slope)
        for pattern in ("clown", "tang", "spine", "emperor", ""):
            a = nature.turning_fish_mesh(23, math.pi / 3, pattern, 16, 12, math.pi / 2)
            b = nature.turning_fish_mesh(23, math.pi / 3, pattern, 16, 12, 3 * math.pi / 2)
            self.assertNotEqual(a, b)
            self.assertIn("body", {material for _, _, material in a})

    def test_fish_tail_mesh_has_depth_through_the_turn(self):
        for kind in ("round", "fork", "lunate"):
            poses = []
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                for step in range(13):
                    yaw = step * math.pi / 12
                    with self.subTest(kind=kind, phase=phase, yaw=yaw):
                        faces = nature.turning_fish_tail_mesh(kind, 23, phase, yaw)
                        self.assertTrue(faces)
                        for shape, light in faces:
                            self.assertTrue(0.4 <= light <= 1.1)
                            self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))
                    poses.append(faces)
            self.assertNotEqual(poses[0], poses[6])
            self.assertNotEqual(poses[0], poses[13])

    def test_pectoral_fins_are_paired_and_occluded_by_body(self):
        sp = nature.FISH["clown"]
        depth = sp["depth"] * 50
        for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
            for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
                with self.subTest(phase=phase, yaw=yaw):
                    far, near = nature.fish_pectoral_fins(depth, phase, yaw)
                    self.assertNotEqual(far, near)
                    c = nature.Recorder()
                    nature.draw_turning_fish(c, sp, phase, yaw)
                    fills = [op[1] for op in c.ops if op[0] == "fill"]
                    body = tuple(cmd for shape, _, _ in nature.turning_fish_mesh(depth, yaw, "clown", 16, 12, phase)
                                 for cmd in shape)
                    self.assertLess(fills.index(far), fills.index(body))
                    self.assertLess(fills.index(body), fills.index(near))
                    far_points, near_points = nature.fish_pectoral_fin_points(depth, phase, yaw)
                    for shape, _ in nature.aquatic_flipper_mesh(far_points, yaw):
                        self.assertLess(fills.index(shape), fills.index(body))
                    for shape, _ in nature.aquatic_flipper_mesh(near_points, yaw):
                        self.assertGreater(fills.index(shape), fills.index(body))
        self.assertNotEqual(nature.fish_pectoral_fins(depth, 0, math.pi / 2),
                            nature.fish_pectoral_fins(depth, math.pi / 2, math.pi / 2))

    def test_median_fins_keep_volume_and_follow_bending(self):
        for dorsal in (False, True):
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                for step in range(13):
                    yaw = step * math.pi / 12
                    with self.subTest(dorsal=dorsal, phase=phase, yaw=yaw):
                        faces = nature.fish_median_fin_mesh(23, phase, yaw, dorsal)
                        self.assertTrue(faces)
                        self.assertTrue(all(0.4 <= light <= 1.1 for _, light in faces))
                        xs = [cmd[1] for shape, _ in faces for cmd in shape if len(cmd) >= 3]
                        self.assertGreater(max(xs) - min(xs), 0.5)
                        self.assertTrue(all(math.isfinite(v) for shape, _ in faces for cmd in shape for v in cmd[1:]))
            self.assertNotEqual(nature.fish_median_fin_mesh(23, 0, math.pi / 2, dorsal),
                                nature.fish_median_fin_mesh(23, math.pi / 2, math.pi / 2, dorsal))

    def test_turning_fish_fins_and_snout_fit_sprite(self):
        scene = nature.make_scene("ocean", 1000, 3)
        for kind, sp in nature.FISH.items():
            fish = nature.Fish(scene, kind, 0, 20, 50, 10)
            fish.face = 0
            captured = Sprites()
            fish.draw(captured)
            left, top, right, bottom = captured.sprites[0][2]
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                for yaw in (step * math.pi / 12 for step in range(13)):
                    with self.subTest(kind=kind, phase=phase, yaw=yaw):
                        c = nature.Recorder()
                        nature.draw_turning_fish(c, sp, phase, yaw)
                        self.assertEqual(c.depth, 0)
                        for op in c.ops:
                            if op[0] not in ("fill", "stroke"):
                                continue
                            for cmd in op[1]:
                                if cmd[0] == "E":
                                    _, x, y, rx, ry = cmd
                                    points = ((x - rx, y - ry), (x + rx, y + ry))
                                else:
                                    points = zip(cmd[1::2], cmd[2::2])
                                for x, y in points:
                                    self.assertTrue(left < x < right and top < y < bottom)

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

    def test_colour_mix_cache_preserves_inputs_and_is_bounded(self):
        nature._mix_cached.cache_clear()
        a, b = [0, 20, 40, 70], [100, 120, 140]
        self.assertEqual(nature.mix(a, b, 0.5), (50, 70, 90, 70))
        self.assertEqual(nature.mix(tuple(a), tuple(b), 0.5), (50, 70, 90, 70))
        self.assertEqual(nature._mix_cached.cache_info().hits, 1)
        a[0] = 50
        self.assertEqual(nature.mix(a, b, 0.5), (75, 70, 90, 70))
        self.assertEqual(nature.mix(a, b, 0.25), (62, 45, 65, 70))
        for i in range(8200):
            nature.mix((i, 0, 0), (0, 0, 0), 0.5)
        self.assertEqual(nature._mix_cached.cache_info().currsize, 8192)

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

    def test_negative_phase_wraps_to_same_frame_as_positive_phase(self):
        for value in (-1.9, -0.52, -0.01, 0.01, 0.49, 0.99):
            with self.subTest(value=value):
                self.assertEqual(nature.quant(value, 16, 1.0), nature.quant(value + 1.0, 16, 1.0))
        self.assertEqual(nature.quant(-0.01, 16, 1.0), 15)

    def test_flock_wing_frames_cross_phase_boundary_in_order(self):
        scene = nature.make_scene("sky", 1000, 3)
        flock = nature.Flock(scene, "goose", 0, 1, 20, 40, 20)
        flock.members = [(0, 0, 0.125)]
        frames = []
        for phase in (0.1249, 0.1251):
            flock.phase = phase
            canvas = Sprites()
            flock.draw(canvas)
            frames.append(canvas.sprites[0][1][0])
        self.assertEqual(frames, [15, 0])


class CanvasTest(unittest.TestCase):
    def test_gdi_path_falls_back_if_coordinate_buffer_rejects_input(self):
        class FakeGdi:
            def __init__(self):
                self.calls = []

            def __getattr__(self, name):
                def call(*args):
                    self.calls.append(name)
                return call

        gp = FakeGdi()
        canvas = nature.GdipCanvas(gp, None)
        shape = nature.poly(((0, 0), (2, 0), (1, 2)))
        with patch.object(nature, "array", side_effect=OverflowError("không biểu diễn được")):
            canvas.path(shape)
        self.assertEqual(gp.calls, ["GdipCreatePath", "GdipAddPathPolygon"])
        gp.calls.clear()
        incompatible = type("IncompatibleBuffer", (), {"itemsize": ctypes.sizeof(ctypes.c_float) + 1})()
        with patch.object(nature, "array", return_value=incompatible):
            canvas.path(shape)
        self.assertEqual(gp.calls, ["GdipCreatePath", "GdipAddPathPolygon"])

    def test_gdi_path_batches_closed_contours_in_one_call(self):
        class FakeGdi:
            def __init__(self):
                self.calls = []

            def GdipCreatePath2(self, points, types, count, mode, output):
                self.calls.append((list(points), list(types), count, mode))
                return 0

        gp = FakeGdi()
        canvas = nature.GdipCanvas(gp, None)
        shape = nature.poly(((0, 0), (2, 0), (1, 2))) + nature.poly(((4, 4), (6, 4), (5, 6)))
        canvas.path(shape)
        self.assertEqual(gp.calls, [([0, 0, 2, 0, 1, 2, 4, 4, 6, 4, 5, 6],
                                     [0, 1, 129, 0, 1, 129], 6, 1)])

    def test_gdi_path_batches_closed_curves_and_lines(self):
        class FakeGdi:
            def __init__(self):
                self.calls = []

            def GdipCreatePath2(self, points, types, count, mode, output):
                self.calls.append((list(points), list(types), count, mode))
                return 0

        gp = FakeGdi()
        canvas = nature.GdipCanvas(gp, None)
        shape = (("M", 0, 0), ("C", 1, 0, 2, 1, 2, 2), ("L", 0, 2), ("Z",),
                 ("M", 4, 4), ("C", 5, 4, 6, 5, 4, 4), ("Z",))
        canvas.path(shape)
        self.assertEqual(gp.calls, [([0, 0, 1, 0, 2, 1, 2, 2, 0, 2, 4, 4, 5, 4, 6, 5, 4, 4],
                                     [0, 3, 3, 3, 129, 0, 3, 3, 131], 9, 1)])

    def test_gdi_path_batches_polygons_and_preserves_mixed_segments(self):
        class FakeGdi:
            def __init__(self):
                self.calls = []

            def __getattr__(self, name):
                def call(*args):
                    self.calls.append((name, args))
                return call

        gp = FakeGdi()
        canvas = nature.GdipCanvas(gp, None)
        shape = (("M", 0, 0), ("L", 2, 0), ("L", 1, 2), ("Z",),
                 ("M", 4, 4), ("L", 5, 4), ("C", 6, 4, 6, 5, 7, 5), ("L", 8, 5), ("Z",),
                 ("E", 10, 10, 2, 3))
        canvas.path(shape)
        self.assertEqual([name for name, _ in gp.calls], ["GdipCreatePath", "GdipAddPathPolygon",
                         "GdipStartPathFigure", "GdipAddPathLine2", "GdipAddPathBeziers", "GdipAddPathLine2",
                         "GdipClosePathFigure", "GdipStartPathFigure", "GdipAddPathEllipse"])
        polygon = gp.calls[1][1][1]
        self.assertEqual(list(polygon), [0, 0, 2, 0, 1, 2])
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
    def test_all_scenes_advance_safely_when_frames_are_slow(self):
        for name in nature.SCENES:
            with self.subTest(scene=name):
                scene = nature.make_scene(name, 3200, 7)
                for _ in range(40):
                    nature.advance_scene(scene, 0.323)
                self.assertAlmostEqual(scene.t, 40 * 0.323)
                for creature in scene.creatures:
                    for value in vars(creature).values():
                        if isinstance(value, (int, float)):
                            self.assertTrue(math.isfinite(value), (name, type(creature).__name__, value))

    def test_acacia_crown_has_bounded_faces_and_preserves_random_sequence(self):
        mesh = nature.acacia_crown_mesh()
        self.assertGreater(len({light for _, light in mesh}), 1)
        vertices = [cmd[1:] for shape, _ in mesh for cmd in shape if cmd[0] in ("M", "L")]
        self.assertTrue(vertices)
        self.assertTrue(all(math.isfinite(value) for point in vertices for value in point))
        self.assertTrue(all(abs(x) < 32 and -9 < y < 4 for x, y in vertices))
        scene = nature.make_scene("savanna", 1000, 3)
        rng, reference = random.Random(42), random.Random(42)
        for _ in range(36):
            reference.random()
        canvas = nature.Recorder()
        scene.acacia(canvas, 100, 75, 0.5, rng)
        self.assertEqual(rng.random(), reference.random())
        self.check(canvas)

    def test_clouds_project_depth_and_cache_by_lighting(self):
        scene = nature.make_scene("sky", 1000, 3)
        cloud = scene.clouds[0]
        depths = [p[0] for p in cloud.puffs]
        self.assertEqual(depths, sorted(depths))
        self.assertLess(min(depths), max(depths))
        first, second = Sprites(), Sprites()
        cloud.draw(first)
        cloud.draw(second, lit=(255, 248, 236), dark=(226, 206, 186))
        self.assertNotEqual(first.sprites[0][1], second.sprites[0][1])
        self.assertEqual(first.depth, 0)
        left, top, right, bottom = first.sprites[0][2]
        for _, x, y, rx, ry in cloud.shape:
            self.assertTrue(left < x - rx and x + rx < right and top < y - ry and y + ry < bottom)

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

    def test_anemones_share_sprite_only_when_colours_match(self):
        scene = self.scene()
        pink = (236, 120, 170)
        same_pink = tuple(list(pink))
        purple = (190, 120, 230)
        self.assertIsNot(pink, same_pink)
        scene.kelp = []
        scene.anemones = [[100, pink], [200, same_pink], [300, purple]]
        c = Sprites()
        scene.behind(c)
        self.assertEqual(len(c.sprites), 3)
        self.assertIs(c.sprites[0][0], c.sprites[1][0])
        self.assertIsNot(c.sprites[0][0], c.sprites[2][0])
        self.assertEqual(c.sprites[0][1:], c.sprites[1][1:])

    def test_fish_of_same_species_share_sprite_owner(self):
        scene = self.scene()
        a = nature.Fish(scene, "clown", 0.0, 20, 50, 10)
        b = nature.Fish(scene, "clown", 0.0, 20, 50, 10)
        other = nature.Fish(scene, "bluetang", 0.0, 20, 50, 10)
        c = Sprites()
        for fish in (a, b, other):
            fish.draw(c)
        self.assertIs(c.sprites[0][0], c.sprites[1][0])
        self.assertIsNot(c.sprites[0][0], c.sprites[2][0])
        self.assertEqual(a.size, round(a.size))

    def test_school_uses_reusable_size_buckets(self):
        school = nature.School(self.scene(), 0.6, 80, 13, 40, 26)
        sizes = {member[3] for member in school.members}
        self.assertGreater(len(sizes), 1)
        self.assertLessEqual(len(sizes), 5)

    def test_school_fish_keep_depth_at_all_angles(self):
        school = nature.School(self.scene(), 0.6, 3, 13, 40, 26)
        for face in (-1, 0, 1):
            school.face = face
            c = Sprites()
            school.draw(c)
            self.assertTrue(all(item[1][1] == round((1 - face) * 6) for item in c.sprites))
            self.assertEqual(c.depth, 0)
        coarse = nature.turning_fish_mesh(12, math.pi / 2, "", 8, 8)
        xs = [cmd[1] for shape, _, _ in coarse for cmd in shape if len(cmd) > 1]
        self.assertGreater(max(xs) - min(xs), 5)

    def test_fish_and_school_use_turn_pose_in_middle(self):
        scene = self.scene()
        fish = nature.Fish(scene, "clown", 0, 20, 50, 10)
        school = nature.School(scene, 0.6, 3, 13, 40, 26)
        for animal in (fish, school):
            animal.face = 0
            c = Sprites()
            animal.draw(c)
            self.assertTrue(all(isinstance(sprite[1], tuple) and sprite[1][1] == 6 for sprite in c.sprites))
        for face in (-1, 1):
            for animal in (fish, school):
                animal.face = face
                c = Sprites()
                animal.draw(c)
                self.assertTrue(all(sprite[1][1] == round((1 - face) * 6) for sprite in c.sprites))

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

    def test_jelly_animation_loops_without_a_jump(self):
        jelly = nature.Jelly(self.scene("ocean"), 0.5, 30)
        def render(phase):
            canvas = nature.Recorder()
            jelly.paint(canvas, phase)
            return canvas.ops

        def compare(a, b):
            if isinstance(a, (tuple, list)):
                self.assertEqual(len(a), len(b))
                for x, y in zip(a, b):
                    compare(x, y)
            elif isinstance(a, (int, float)):
                self.assertAlmostEqual(a, b, places=6)
            else:
                self.assertEqual(a, b)

        compare(render(0), render(math.tau))
        self.assertNotEqual(render(0), render(math.pi / 2))

    def test_jelly_tentacles_fit_sprite_during_pulse(self):
        jelly = nature.Jelly(self.scene("ocean"), 0.5, 30)
        for step in range(20):
            canvas = nature.Recorder()
            jelly.paint(canvas, step * math.tau / 20)
            self.assertEqual(canvas.depth, 0)
            for op in canvas.ops:
                if op[0] not in ("fill", "stroke"):
                    continue
                margin = op[3] / 2 if op[0] == "stroke" else 0
                for cmd in op[1]:
                    if cmd[0] == "E":
                        _, x, y, rx, ry = cmd
                        points = ((x - rx, y - ry), (x + rx, y + ry))
                    else:
                        points = zip(cmd[1::2], cmd[2::2])
                    for x, y in points:
                        self.assertTrue(-46 + margin < x < 46 - margin and -36 + margin < y < 112 - margin)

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

    def test_butterfly_turns_and_wings_fit_sprite(self):
        fly = nature.Butterfly(self.scene("meadow"), 0, 20, 40, 60)
        for face in (-1, 0, 1):
            fly.face = face
            canvas = Sprites()
            fly.draw(canvas)
            self.assertEqual(canvas.sprites[0][1][-1], round((1 - face) * 6))
        for turn in range(13):
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                canvas = nature.Recorder()
                fly.paint(canvas, phase, turn * math.pi / 12)
                self.assertEqual(canvas.depth, 0)
                for op in canvas.ops:
                    if op[0] not in ("fill", "stroke"):
                        continue
                    margin = op[3] / 2 if op[0] == "stroke" else 0
                    for cmd in op[1]:
                        for x, y in zip(cmd[1::2], cmd[2::2]):
                            self.assertTrue(-90 + margin < x < 90 - margin and -90 + margin < y < 35 - margin)

    def test_butterfly_antennae_keep_depth_when_turning(self):
        fly = nature.Butterfly(self.scene("meadow"), 0, 20, 40, 60)
        original = nature.turning_trunk_mesh
        antennae = []

        def mesh(points, widths, yaw, *args):
            if widths == (1.8, 1.2, 0.7):
                antennae.append((points, yaw, original(points, widths, yaw, *args)))
            return original(points, widths, yaw, *args)

        with patch.object(nature, "turning_trunk_mesh", side_effect=mesh):
            fly.paint(nature.Recorder(), 0.5, math.pi / 3)
        self.assertEqual(len(antennae), 2)
        self.assertTrue(all(yaw == math.pi / 3 and faces for _, yaw, faces in antennae))
        self.assertLess(antennae[0][0][-1][2], 0)
        self.assertGreater(antennae[1][0][-1][2], 0)

    def test_butterfly_antennae_layer_around_body(self):
        fly = nature.Butterfly(self.scene("meadow"), 0, 20, 40, 60)
        original = nature.turning_trunk_mesh
        for yaw, expected in ((0, [-1, "body", 1]), (math.pi / 2, ["body", -1, 1]),
                              (math.pi, [1, "body", -1])):
            order = []

            def mesh(points, widths, angle, *args):
                order.append((-1 if points[-1][2] < 0 else 1) if widths == (1.8, 1.2, 0.7) else "body")
                return original(points, widths, angle, *args)

            with self.subTest(yaw=yaw), patch.object(nature, "turning_trunk_mesh", side_effect=mesh):
                fly.paint(nature.Recorder(), 0.5, yaw)
            self.assertEqual(order, expected)

    def test_ocean_bubble_batch_preserves_overlap_order(self):
        ocean = self.scene("ocean")
        ocean.kelp = []
        ocean.bubbles = [[20, 40, 2, 0], [80, 40, 2, 0], [81, 40, 2, 0]]
        canvas = nature.Recorder()
        ocean.front(canvas)
        self.assertEqual([op[0] for op in canvas.ops], ["fill", "fill", "stroke", "fill", "fill", "stroke", "fill"])
        self.assertEqual(len(canvas.ops[2][1]), 2)
        self.assertEqual(len(canvas.ops[5][1]), 1)
        ocean.bubbles = []
        empty = nature.Recorder()
        ocean.front(empty)
        self.assertEqual(empty.ops, [])

    def test_ocean_caustics_group_and_fade(self):
        ocean = self.scene("ocean")
        ocean.kelp, ocean.anemones = [], []
        ocean.caustics = [(100, 30, 0, 4), (120, 40, 0, 5)]
        bright, dark = nature.Recorder(), nature.Recorder()
        ocean.t = 0
        ocean.behind(bright)
        ocean.t = -math.pi / 1.6
        ocean.behind(dark)
        def light_ops(canvas):
            return [op for op in canvas.ops if op[0] == "fill" and isinstance(op[2], tuple)
                    and op[2][:3] == (194, 241, 245)]
        self.assertEqual(len(light_ops(bright)), 1)
        self.assertEqual(len(light_ops(bright)[0][1]), 2)
        self.assertEqual(light_ops(dark), [])

    def test_shore_reflections_follow_sun_and_change_over_time(self):
        shore = self.scene("shore")
        rng = random.Random(shore.seed + 1)
        self.assertEqual(shore.sun_x, rng.uniform(shore.w * 0.2, shore.w * 0.8))
        shore.clouds, shore.sparkles = [], []
        shore.reflections = [(0, 50, 0), (0.5, 52, 0)]
        first, second = nature.Recorder(), nature.Recorder()
        shore.t = 0
        shore.behind(first)
        shore.t = math.pi / 3
        shore.behind(second)
        reflections = [op for op in second.ops if op[0] == "fill" and isinstance(op[2], tuple)
                       and op[2][:3] == (255, 237, 184)]
        self.assertEqual(len(reflections), 1)
        self.assertEqual(len(reflections[0][1]), 2)
        self.assertAlmostEqual(reflections[0][1][0][1], shore.sun_x)
        self.assertNotEqual(first.ops, second.ops)

    def test_forest_fireflies_blink_without_changing_positions(self):
        forest = self.scene("forest")
        forest.shafts = []
        forest.fireflies = [(100, 50, 0, 1)]
        dark, bright = nature.Recorder(), nature.Recorder()
        forest.t = 0
        forest.behind(dark)
        forest.t = math.pi / 2
        forest.behind(bright)
        self.assertEqual(dark.ops, [])
        self.assertEqual(len([op for op in bright.ops if op[0] == "fill"]), 2)
        self.assertEqual(forest.fireflies, [(100, 50, 0, 1)])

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
        patterned = nature.Recorder()
        nature.draw_fish(patterned, nature.FISH["clown"], 1.0)
        self.assertGreater(len({op[2] for op in patterned.ops if op[0] == "fill" and isinstance(op[2], tuple)}), 2)
        simplified = nature.Recorder()
        nature.draw_fish(simplified, nature.FISH["sardine"], 1.0, detail=False)
        detailed = nature.Recorder()
        nature.draw_fish(detailed, nature.FISH["sardine"], 1.0)
        self.assertLess(len(simplified.ops), len(detailed.ops))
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


BG = (3, 43, 75)  # nền taskbar xanh navy như máy thật


def bar_image(width, height, paint):
    """Ảnh chụp taskbar BGRA tổng hợp: nền `BG`, `paint` = {(x, y): (r, g, b)}."""
    pixels = bytearray(bytes((BG[2], BG[1], BG[0], 255)) * width * height)
    for (x, y), (r, g, b) in paint.items():
        i = (y * width + x) * 4
        pixels[i:i + 3] = bytes((b, g, r))
    return bytes(pixels)


def alpha(image, width, x, y):
    return image[(y * width + x) * 4 + 3]


class IconCutTest(unittest.TestCase):
    def test_ink_follows_a_dark_blue_taskbar_and_falls_back_to_navy(self):
        self.assertEqual(nature.ink_color(BG), BG)
        self.assertEqual(nature.ink_color((32, 32, 32)), nature.INK)  # xám tối: không phải xanh
        self.assertEqual(nature.ink_color((100, 160, 250)), nature.INK)  # xanh nhưng quá sáng để làm chữ
        self.assertEqual(nature.ink_color(None), nature.INK)

    def test_spans_merge_into_rectangles_down_the_rows(self):
        rects = nature.cut_rects([[(1, 3)], [(1, 3), (5, 6)], [(5, 6)], []])
        self.assertEqual(rects, [(1, 0, 2, 2), (5, 1, 1, 2)])
        self.assertEqual(nature.cut_rects([]), [])

    def test_coloured_icon_is_cut_to_its_core_with_a_soft_rim(self):
        width, height = 30, 12
        paint = {(x, y): (220, 40, 40) for x in range(16, 23) for y in range(3, 9)}
        paint[(23, 5)] = (24, 66, 80)  # mép chống răng cưa: lệch giữa ngưỡng `lo` và `core`
        paint[(15, 5)] = (3, 68, 75)  # lệch ít nhưng sát lõi: vẫn là mép
        paint[(19, 11)] = (3, 73, 75)  # lệch ít, xa lõi: nền
        for x in range(10, 13):  # ô sáng rất mờ của ứng dụng đang mở: bỏ qua
            for y in range(1, 11):
                paint[(x, y)] = (22, 59, 88)
        rects, image = nature.cut_cluster(bar_image(width, height, paint), width, 0, width, 0, height, BG, BG)
        self.assertEqual(rects, [(16, 3, 7, 6)])
        self.assertTrue(0 < alpha(image, width, 23, 5) < 0.6 * 255)
        self.assertGreater(alpha(image, width, 15, 5), 0)
        self.assertEqual(alpha(image, width, 19, 11), 0)
        self.assertEqual(alpha(image, width, 18, 5), 0)  # lõi là lỗ khoét, không vẽ đè
        self.assertFalse(any(alpha(image, width, x, y) for x in range(9, 14) for y in range(height)))

    def test_white_glyphs_are_redrawn_in_ink_with_a_glow_instead_of_cut(self):
        width, height = 20, 10
        paint = {(x, y): (255, 255, 255) for x in range(6, 9) for y in range(3, 7)}
        paint[(9, 4)] = (130, 150, 165)  # mép chữ trắng nửa phủ
        rects, image = nature.cut_cluster(bar_image(width, height, paint), width, 2, 18, 1, height, BG, (16, 52, 120),
                                          spread=2)
        self.assertEqual(rects, [])
        w = 16
        i = ((4 - 1) * w + (7 - 2)) * 4
        self.assertEqual(tuple(image[i:i + 4]), (120, 52, 16, 255))  # BGRA nhân sẵn alpha: đúng màu mực
        self.assertTrue(0 < alpha(image, w, 7 - 2 + 3, 4 - 1) < 255)  # quầng sáng loang ra ngoài nét
        self.assertTrue(0 < alpha(image, w, 7 - 2 + 4, 4 - 1) < alpha(image, w, 7 - 2 + 3, 4 - 1))  # xa hơn mờ hơn
        self.assertEqual(alpha(image, w, 0, 8), 0)


class RigTest(unittest.TestCase):
    def test_vector_helpers(self):
        x, y = nature.rot((10, 0), 90)
        self.assertAlmostEqual(x, 0)
        self.assertAlmostEqual(y, 10)
        self.assertEqual(nature.along((0, 0), (10, 20), 0.5), (5, 10))
        pts = nature.chain((0, 0), (0, 90), (5, 3))
        self.assertAlmostEqual(pts[1][0], -5)
        self.assertAlmostEqual(pts[2][1], 3)

    def test_spline_passes_through_keys_and_holds_the_ends(self):
        keys = ((0, (0.0,)), (0.5, (10.0,)), (1, (0.0,)))
        self.assertEqual(nature.spline(keys, -1), (0.0,))
        self.assertAlmostEqual(nature.spline(keys, 0.5)[0], 10)
        self.assertGreater(nature.spline(keys, 0.25)[0], 4)
        self.assertEqual(nature.spline(keys, 2), (0.0,))

    def test_every_species_draws_every_gait_and_grazes(self):
        for kind, sp in nature.BEASTS.items():
            for gait in sp["speeds"]:
                for phase in (0.0, 0.37, 0.81):
                    with self.subTest(kind=kind, gait=gait, phase=phase):
                        pose = nature.beast_pose(sp, gait, phase, graze=0.5 if gait == "stand" else 0.0)
                        self.assertEqual(len(pose["feet"]), 4)
                        c = nature.Recorder()
                        nature.draw_beast(c, sp, pose)
                        self.assertEqual(c.depth, 0)
                        self.assertGreater(len(c.ops), 30)

    def test_pose_mix_is_halfway(self):
        sp = nature.BEASTS["horse"]
        a, b = nature.beast_pose(sp, "walk", 0.2), nature.beast_pose(sp, "gallop", 0.2)
        mid = nature.mix_pose(a, b, 0.5)
        self.assertAlmostEqual(mid["rise"], (a["rise"] + b["rise"]) / 2)

    def test_coats_patterns_and_species_without_marks(self):
        c = nature.Recorder()
        sp = nature.BEASTS["horse"]
        for coat in nature.HORSE_COATS:
            nature.draw_beast(c, sp, nature.beast_pose(sp, "canter", 0.3), coat)
        pinto = nature.scaled(sp, "pinto", 1.0, 1.0, pattern="pinto")
        nature.draw_beast(c, pinto, nature.beast_pose(pinto, "trot", 0.6))
        elephant = nature.BEASTS["elephant"]
        nature.draw_beast(c, elephant, nature.beast_pose(elephant, "walk", 0.1), {"tusks": False})
        deer = nature.BEASTS["deer"]
        nature.draw_beast(c, deer, nature.beast_pose(deer, "stand", 0), {"antlers": True})
        self.assertEqual(c.depth, 0)
        self.assertEqual(nature.body_marks("horse"), [])
        self.assertEqual(nature.body_marks("zebra"), nature.body_marks("zebra"))  # cố định theo loài


class BeastTest(unittest.TestCase):
    def test_seahorse_dorsal_fin_flutters_and_changes_depth_layer(self):
        fin_shapes = []
        for phase in (math.pi / 6, math.pi / 2):
            fin, rays, depth = nature.seahorse_dorsal_fin(phase, 0)
            fin_shapes.append(fin)
            self.assertEqual(sum(command[0] == "M" for command in rays), 5)
            canvas = nature.Recorder()
            with patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as meshes:
                nature.draw_seahorse(canvas, phase, (236, 170, 60), 0)
                spine = meshes.call_args_list[0]
                body = nature.turning_trunk_mesh(*spine.args)
            body_shape = tuple(command for part, _ in body for command in part)
            body_index = next(i for i, op in enumerate(canvas.ops) if op[0] == "fill" and op[1] == body_shape)
            fin_index = next(i for i, op in enumerate(canvas.ops) if op[0] == "fill" and op[1] == fin)
            self.assertEqual(fin_index > body_index, depth >= 0)
        self.assertNotEqual(*fin_shapes)

    def test_seahorse_muzzle_layers_with_head(self):
        trunk, head = nature.turning_trunk_mesh, nature.seahorse_head
        for yaw, expected in ((math.pi / 2, ["head", "muzzle"]),
                              (-math.pi / 2, ["muzzle", "head"])):
            order = []

            def mesh(points, widths, angle):
                if widths == (6, 4, 3.4):
                    order.append("muzzle")
                return trunk(points, widths, angle)

            def head_mesh(angle):
                order.append("head")
                return head(angle)

            with patch.object(nature, "turning_trunk_mesh", side_effect=mesh), \
                    patch.object(nature, "seahorse_head", side_effect=head_mesh):
                nature.draw_seahorse(nature.Recorder(), 0, (236, 170, 60), yaw)
            self.assertEqual(order, expected)

    def test_seahorse_crest_retains_volume_at_front_view(self):
        faces = nature.seahorse_crest(math.pi / 2)
        self.assertEqual(len(faces), 12)
        areas = []
        for shape, _ in faces:
            points = [cmd[1:] for cmd in shape if cmd[0] in ("M", "L")]
            areas.append(abs(sum(a[0] * b[1] - b[0] * a[1]
                                 for a, b in zip(points, points[1:] + points[:1]))))
        self.assertGreater(max(areas), 0.1)

    def test_seahorse_eyes_clip_at_head_silhouette(self):
        self.assertTrue(nature.seahorse_eye_mark(1, 0, 1.4))
        self.assertFalse(nature.seahorse_eye_mark(-1, 0, 1.4))
        self.assertTrue(nature.seahorse_eye_mark(-1, math.pi, 1.4))
        self.assertFalse(nature.seahorse_eye_mark(1, math.pi, 1.4))
        partial = nature.seahorse_eye_mark(-1, 37 * math.pi / 100, 1.4)
        self.assertGreater(len(partial), 3)
        self.assertLess(len(partial), 17)
        self.assertTrue(all(math.isfinite(value) for cmd in partial for value in cmd[1:]))

    def test_seahorse_body_ridges_remain_continuous_through_front_view(self):
        spine = tuple((0, i * 5, 0) for i in range(9))
        widths = (10,) * len(spine)
        shapes = [nature.seahorse_body_ridges(spine, widths, math.pi / 2 + delta)
                  for delta in (-0.0001, 0.0001)]
        points = [[cmd[1:] for cmd in shape if cmd[0] in ("M", "L")] for shape in shapes]
        self.assertTrue(all(group for group in points))
        for group, other in (points, points[::-1]):
            for x, y in group:
                self.assertLess(min(math.hypot(x - u, y - v) for u, v in other), 0.1)

    def test_seahorse_turns_fit_sprite(self):
        for turn in range(13):
            for phase in (0, math.pi / 2):
                c = nature.Recorder()
                nature.draw_seahorse(c, phase, (236, 170, 60), turn * math.pi / 12)
                self.assertEqual(c.depth, 0)
                for op in c.ops:
                    if op[0] not in ("fill", "stroke"):
                        continue
                    for cmd in op[1]:
                        if cmd[0] == "E":
                            _, x, y, rx, ry = cmd
                            points = ((x - rx, y - ry), (x + rx, y + ry))
                        else:
                            points = zip(cmd[1::2], cmd[2::2])
                        for x, y in points:
                            self.assertTrue(-36 < x < 36 and -65 < y < 35, (turn, phase, x, y))

    def test_crab_depth_and_sprite_bounds(self):
        self.assertNotEqual(nature.crab_shell(0), nature.crab_shell(math.pi / 9))
        crab = nature.Crab(nature.make_scene("shore", 1000, 3), 0, 20, 90, 10)
        captured = Sprites()
        crab.draw(captured)
        left, top, right, bottom = captured.sprites[0][2]
        for step in (i / 12 for i in range(12)):
            for wave in (0, 0.25, 0.5, 0.75, 1):
                for yaw in (-math.pi / 9, -math.pi / 18, 0, math.pi / 18, math.pi / 9):
                    c = nature.Recorder()
                    nature.draw_crab(c, step, wave, yaw)
                    self.assertEqual(c.depth, 0)
                    for op in c.ops:
                        if op[0] not in ("fill", "stroke"):
                            continue
                        margin = op[3] / 2 if op[0] == "stroke" else 0
                        for cmd in op[1]:
                            if cmd[0] == "E":
                                _, x, y, rx, ry = cmd
                                points = ((x - rx, y - ry), (x + rx, y + ry))
                            else:
                                points = zip(cmd[1::2], cmd[2::2])
                            for x, y in points:
                                self.assertTrue(left + margin < x < right - margin and top + margin < y < bottom - margin,
                                                (step, wave, yaw, x, y))

    def test_crab_palm_merges_adjacent_faces_without_changing_materials(self):
        for yaw in (-math.pi / 9, 0, math.pi / 9):
            for side in (-1, 1):
                center = (side * 30, -48, 24)
                original = nature.turning_ellipsoid(center, (8, 9, 6), yaw)
                merged = nature.crab_palm(center, yaw)
                self.assertEqual([(light, seam) for _, light, seam in original],
                                 [(light, seam) for _, light, seam in merged])
                original_count = sum(cmd[0] == "M" for shape, _, _ in original for cmd in shape)
                merged_count = sum(cmd[0] == "M" for shape, _, _ in merged for cmd in shape)
                self.assertLess(merged_count, original_count)

    def test_crab_claws_follow_depth_when_turning(self):
        original_shell, original_pincer = nature.crab_shell, nature.crab_pincer_mesh
        for yaw, fingers_before in ((0, 0), (math.pi / 2, 2), (math.pi, 4)):
            calls = []

            def shell(angle):
                calls.append("shell")
                return original_shell(angle)

            def pincer(points, widths, angle):
                if widths == (6, 4, 0.7):
                    calls.append("pincer")
                return original_pincer(points, widths, angle)

            with self.subTest(yaw=yaw), patch.object(nature, "crab_shell", side_effect=shell), \
                    patch.object(nature, "crab_pincer_mesh", side_effect=pincer):
                nature.draw_crab(nature.Recorder(), 0.25, 0.75, yaw)
                self.assertEqual(calls.count("pincer"), 4)
                self.assertEqual(calls.index("shell"), fingers_before)

    def test_crab_claw_arms_keep_depth_before_projection(self):
        original = nature.crab_pincer_mesh
        arms = []

        def mesh(points, widths, yaw):
            if widths == (5, 5, 4):
                arms.append((points, yaw))
            return original(points, widths, yaw)

        with patch.object(nature, "crab_pincer_mesh", side_effect=mesh):
            nature.draw_crab(nature.Recorder(), 0.25, 0.5, -math.pi / 9)
        self.assertEqual(len(arms), 2)
        self.assertTrue(all(yaw == -math.pi / 9 and [p[2] for p in arm] == [13, 22, 24]
                            for arm, yaw in arms))

    def test_crab_legs_keep_depth_before_projection(self):
        original = nature.crab_pincer_mesh
        legs = []
        shell_seen = False

        def mesh(points, widths, yaw):
            if widths == (3.2, 3.0, 1.5):
                legs.append((points, yaw, shell_seen))
            return original(points, widths, yaw)

        original_shell = nature.crab_shell

        def shell(yaw):
            nonlocal shell_seen
            shell_seen = True
            return original_shell(yaw)

        with patch.object(nature, "crab_pincer_mesh", side_effect=mesh), \
                patch.object(nature, "crab_shell", side_effect=shell):
            nature.draw_crab(nature.Recorder(), 0.25, 0, math.pi / 9)
        self.assertEqual(len(legs), 8)
        self.assertTrue(all(yaw == math.pi / 9 and any(point[2] for point in spine) for spine, yaw, _ in legs))
        self.assertGreater(len({spine[0][2] for spine, _, _ in legs}), 1)
        for spine, yaw, after_shell in legs:
            depth = sum(nature.fish_turn_point(point, yaw)[2] for point in spine) / len(spine)
            self.assertEqual(after_shell, depth >= 0)

    def test_crab_eye_stalks_and_eyeballs_follow_depth(self):
        original_shell = nature.crab_shell
        original_pincer = nature.crab_pincer_mesh
        original_eye = nature.crab_eye
        for yaw in (0, math.pi / 2, math.pi):
            shell_seen = False
            stalks, eyes = [], []

            def shell(angle):
                nonlocal shell_seen
                shell_seen = True
                return original_shell(angle)

            def pincer(points, widths, angle):
                if widths == (2.2, 2.4):
                    stalks.append((points, angle, shell_seen))
                return original_pincer(points, widths, angle)

            def eye(center, angle):
                eyes.append((center, angle, shell_seen))
                return original_eye(center, angle)

            with self.subTest(yaw=yaw), patch.object(nature, "crab_shell", side_effect=shell), \
                    patch.object(nature, "crab_pincer_mesh", side_effect=pincer), \
                    patch.object(nature, "crab_eye", side_effect=eye):
                nature.draw_crab(nature.Recorder(), 0.25, 0.5, yaw)
            self.assertEqual(len(stalks), 2)
            self.assertEqual(len(eyes), 2)
            for (points, angle, after_shell), (center, eye_yaw, eye_after_shell) in zip(stalks, eyes):
                self.assertEqual((center, eye_yaw, eye_after_shell), (points[-1], angle, after_shell))
                self.assertEqual(after_shell, nature.fish_turn_point(center, yaw)[2] >= 0)

    def test_hopper_eye_visibility_follows_head(self):
        original = nature.wader_eye_mark
        colors = ((166, 130, 96), (234, 220, 200), (28, 22, 18))
        for squirrel in (False, True):
            for yaw, expected in ((0, [False, True]), (math.pi / 2, [True, True]), (math.pi, [True, False])):
                visible = []

                def mark(head, center, side, angle, radius):
                    result = original(head, center, side, angle, radius)
                    if radius == 2.2:
                        visible.append(bool(result))
                    return result

                with self.subTest(squirrel=squirrel, yaw=yaw), patch.object(nature, "wader_eye_mark", side_effect=mark):
                    nature.draw_turning_hopper(nature.Recorder(), 0.5, 0.3, 0, 0.2, colors, squirrel, yaw)
                    self.assertEqual(visible, expected)

    def test_hopper_nose_remains_volumetric_when_turning(self):
        original = nature.turning_beast_mesh
        colors = ((166, 130, 96), (234, 220, 200), (28, 22, 18))
        for squirrel in (False, True):
            for yaw in (0, math.pi / 2, math.pi):
                noses = []

                def mesh(*args, **kwargs):
                    result = original(*args, **kwargs)
                    if args[3:] == (4, 6):
                        noses.append(result)
                    return result

                with self.subTest(squirrel=squirrel, yaw=yaw), patch.object(nature, "turning_beast_mesh", side_effect=mesh):
                    nature.draw_turning_hopper(nature.Recorder(), 0.5, 0.3, 0, 0.2, colors, squirrel, yaw)
                    self.assertEqual(len(noses), 1)
                    self.assertTrue(noses[0])

    def test_hoppers_turn_with_limbs_and_fit_sprite(self):
        scene = nature.make_scene("forest", 1000, 3)
        colors = ((166, 130, 96), (234, 220, 200), (28, 22, 18))
        for squirrel in (False, True):
            hopper = nature.Hopper(scene, 0, 40, 95, 10, colors, squirrel)
            for face in (-1, 0, 1):
                hopper.face = face
                captured = Sprites()
                hopper.draw(captured)
                self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
                scale = next(op for op in captured.ops if op[0] == "scale")
                self.assertEqual(scale[1], scale[2])
                self.assertGreater(scale[1], 0)
            left, top, right, bottom = captured.sprites[0][2]
            for air, ear, wave in ((0, -1, -1), (0.5, 0, 0), (1, 1, 1)):
                for yaw in (step * math.pi / 12 for step in range(13)):
                    with self.subTest(squirrel=squirrel, air=air, yaw=yaw):
                        c = nature.Recorder()
                        nature.draw_turning_hopper(c, 1 - air, air, ear, wave, colors, squirrel, yaw)
                        self.assertEqual(c.depth, 0)
                        for op in c.ops:
                            if op[0] not in ("fill", "stroke"):
                                continue
                            for cmd in op[1]:
                                if cmd[0] == "E":
                                    _, x, y, rx, ry = cmd
                                    points = ((x - rx, y - ry), (x + rx, y + ry))
                                else:
                                    points = zip(cmd[1::2], cmd[2::2])
                                for x, y in points:
                                    self.assertTrue(left < x < right and top < y < bottom)

    def test_hopper_limbs_keep_depth_before_projection(self):
        colors = ((166, 130, 96), (234, 220, 200), (28, 22, 18))
        for squirrel in (False, True):
            for yaw in (0, math.pi / 2, math.pi):
                with self.subTest(squirrel=squirrel, yaw=yaw), \
                        patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                    nature.draw_turning_hopper(nature.Recorder(), 0.5, 0.5, 0, 0, colors, squirrel, yaw)
                    self.assertEqual(mesh.call_count, 5 if squirrel else 4)
                    calls = [call for call in mesh.call_args_list if len(call.args[0]) == 3]
                    self.assertEqual(len(calls), 4)
                    spines = [call.args[0] for call in calls]
                    self.assertEqual(sorted({point[2] for spine in spines for point in spine}), [-7, 7])
                    self.assertTrue(all(len(spine) == 3 for spine in spines))
                    self.assertTrue(all(call.args[2] == yaw for call in calls))

    def test_squirrel_tail_swings_in_depth(self):
        colors = ((166, 130, 96), (234, 220, 200), (28, 22, 18))
        tips = []
        for wave in (-1, 1):
            with patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                nature.draw_turning_hopper(nature.Recorder(), 1, 0, 0, wave, colors, True, math.pi / 4)
                tail = mesh.call_args_list[0].args[0]
                self.assertEqual(tail[0][2], 0)
                tips.append(tail[-1][2])
        self.assertLess(tips[0], 0)
        self.assertGreater(tips[1], 0)

    def test_elephant_turn_preserves_trunk_tusks_and_fits_sprite(self):
        scene = nature.make_scene("savanna", 1000, 3)
        animal = nature.Beast(scene, "elephant", 0, 40, 95)
        for face in (-1, 0, 1):
            animal.face = face
            captured = Sprites()
            animal.draw(captured)
            self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
        sp = animal.sp
        for gait in sp["speeds"]:
            for phase, graze in ((0, 0), (0.25, 0.5), (0.5, 1), (0.75, 0)):
                for yaw in (0, math.pi / 12, math.pi / 2, 11 * math.pi / 12, math.pi):
                    with self.subTest(gait=gait, phase=phase, graze=graze, yaw=yaw):
                        pose = nature.beast_pose(sp, gait, phase, graze)
                        c = nature.Recorder()
                        nature.draw_turning_elephant(c, sp, pose, None, yaw)
                        no_tusks = nature.Recorder()
                        nature.draw_turning_elephant(no_tusks, sp, pose, {"tusks": False}, yaw)
                        self.assertGreater(len(c.ops), len(no_tusks.ops))
                        self.assertEqual(c.depth, 0)
                        left, top, right, bottom = nature.turning_beast_bounds(sp, round(yaw * 12 / math.pi))
                        for op in c.ops:
                            if op[0] not in ("fill", "stroke"):
                                continue
                            for cmd in op[1]:
                                if cmd[0] == "E":
                                    _, x, y, rx, ry = cmd
                                    points = ((x - rx, y - ry), (x + rx, y + ry))
                                else:
                                    points = zip(cmd[1::2], cmd[2::2])
                                for x, y in points:
                                    self.assertTrue(left < x < right and top < y < bottom)

    def test_leg_width_follows_perspective(self):
        sp = nature.BEASTS["horse"]
        widths = []
        for scale in (1, 1.5):
            canvas = nature.Recorder()
            nature.draw_leg(canvas, sp, sp["colors"], "fore", False, (0, -50), (0, -30), (0, -10), (0, 0), 0,
                            (scale,) * 4)
            coords = [cmd[1] for cmd in canvas.ops[0][1] if len(cmd) > 1]
            widths.append(max(coords) - min(coords))
        self.assertAlmostEqual(widths[1] / widths[0], 1.5)

    def test_beast_legs_receive_camera_scales(self):
        for kind in ("horse", "elephant", "lion"):
            sp = nature.BEASTS[kind]
            painter = nature.draw_turning_elephant if kind == "elephant" else (
                nature.draw_turning_stocky if kind == "lion" else nature.draw_turning_ungulate)
            for yaw in (0, math.pi / 2, math.pi):
                with self.subTest(kind=kind, yaw=yaw), patch.object(nature, "draw_leg", wraps=nature.draw_leg) as legs:
                    painter(nature.Recorder(), sp, nature.beast_pose(sp, "walk", 0.25), None, yaw)
                    scales = [call.args[-1] for call in legs.call_args_list]
                    self.assertEqual(len(scales), 4)
                    self.assertEqual([call.args[4] for call in legs.call_args_list], [True, True, False, False])
                    self.assertGreater(max(p[0] for p in scales), min(p[0] for p in scales))
                    self.assertTrue(all(all(value > 0 for value in p) for p in scales))
                    depths = []
                    for call in legs.call_args_list:
                        points, rig_yaw = call.kwargs["rig"]
                        self.assertEqual(rig_yaw, yaw)
                        depths.append(points[0][2])
                        for (x, y, z), projected in zip(points, call.args[5:9]):
                            self.assertEqual(nature.bird_camera(x, -y, z, yaw, 7)[:2], projected)
                    self.assertLess(min(depths), 0)
                    self.assertGreater(max(depths), 0)

    def test_zebra_leg_stripes_follow_turning_tube(self):
        points = ((0, -30, 6), (5, -15, 6), (0, 0, 6))
        shapes = []
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            stripes = nature.zebra_leg_stripes(points, (8, 6, 4), yaw)
            self.assertGreaterEqual(sum(cmd[0] == "M" for cmd in stripes), 8)
            self.assertTrue(all(math.isfinite(value) for cmd in stripes for value in cmd[1:]))
            shapes.append(stripes)
        self.assertEqual(len(set(shapes)), len(shapes))

    def test_turning_hoof_has_depth_and_follows_toe(self):
        fet, toe, size = (4, -12, 6), (7, 0, 6), 5
        meshes = []
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            mesh = nature.turning_hoof_mesh(fet, toe, size, yaw)
            self.assertEqual(len(mesh), 6)
            vertices = {tuple(cmd[1:]) for face, _ in mesh for cmd in face if cmd[0] in ("M", "L")}
            for side in (-1, 1):
                projected = nature.bird_camera(toe[0], -toe[1], toe[2] + side * size * 0.45, yaw, 7)
                self.assertIn(projected[:2], vertices)
            self.assertTrue(all(math.isfinite(value) for point in vertices for value in point))
            meshes.append(mesh)
        self.assertEqual(len(set(meshes)), len(meshes))
        self.assertNotEqual(meshes[0], nature.turning_hoof_mesh(fet, (8, 0, 6), size, 0))

    def test_turning_paw_follows_toe_with_depth(self):
        toe, width = (7, 0, 6), 5
        meshes = []
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            mesh = nature.turning_paw_mesh(toe, width, yaw)
            vertices = [cmd[1:] for face, _ in mesh for cmd in face if cmd[0] in ("M", "L")]
            self.assertTrue(vertices)
            self.assertTrue(all(math.isfinite(value) for point in vertices for value in point))
            center = nature.bird_camera(toe[0] + width * 0.12, -(toe[1] - width * 0.12), toe[2], yaw, 7)
            self.assertLess(min(point[0] for point in vertices), center[0])
            self.assertGreater(max(point[0] for point in vertices), center[0])
            self.assertLess(min(point[1] for point in vertices), center[1])
            self.assertGreater(max(point[1] for point in vertices), center[1])
            meshes.append(mesh)
        self.assertEqual(len(set(meshes)), len(meshes))
        self.assertNotEqual(meshes[0], nature.turning_paw_mesh((8, 0, 6), width, 0))

    def test_bear_front_and_hind_feet_share_3d_projection(self):
        sp = nature.BEASTS["bear"]
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            for phase in (0.25, 0.75):
                with self.subTest(yaw=yaw, phase=phase), \
                        patch.object(nature, "draw_leg", wraps=nature.draw_leg) as legs, \
                        patch.object(nature, "turning_paw_mesh", wraps=nature.turning_paw_mesh) as paws:
                    nature.draw_turning_stocky(nature.Recorder(), sp, nature.beast_pose(sp, "walk", phase), None, yaw)
                    self.assertEqual(len(legs.call_args_list), 4)
                    self.assertEqual([call.args[0] for call in paws.call_args_list],
                                     [call.kwargs["rig"][0][3] for call in legs.call_args_list])
                    self.assertTrue(all(call.args[2] == yaw for call in paws.call_args_list))

    def test_elephant_tail_follows_phase_and_turn(self):
        sp = nature.BEASTS["elephant"]
        tails = []
        for phase, yaw in ((0.25, 0), (0.75, 0), (0.25, math.pi / 2)):
            canvas = nature.Recorder()
            nature.draw_turning_elephant(canvas, sp, nature.beast_pose(sp, "walk", phase), None, yaw)
            tails.append(canvas.ops[0][1])
        self.assertTrue(all(tails))
        self.assertNotEqual(tails[0], tails[1])
        self.assertNotEqual(tails[0], tails[2])

    def test_elephant_tusks_are_layered_around_trunk_as_it_turns(self):
        sp = nature.BEASTS["elephant"]
        pose = nature.beast_pose(sp, "walk", 0.25)
        for yaw in (0, math.pi / 3, 2 * math.pi / 3, math.pi):
            with self.subTest(yaw=yaw), patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                nature.draw_turning_elephant(nature.Recorder(), sp, pose, None, yaw)
                head_meshes = [call.args[0] for call in mesh.call_args_list if len(call.args[1]) >= 6]
                self.assertEqual(len(head_meshes), 3)
                far, trunk, near = head_meshes
                self.assertLess(far[0][2] * math.cos(yaw), 0)
                self.assertEqual(trunk[0][2], 0)
                self.assertGreater(near[0][2] * math.cos(yaw), 0)

    def test_elephant_ears_change_lighting_with_view(self):
        sp = nature.BEASTS["elephant"]
        pose = nature.beast_pose(sp, "walk", 0.25)

        def ear_colors(yaw):
            canvas = nature.Recorder()
            nature.draw_turning_elephant(canvas, sp, pose, None, yaw)
            gradients = [canvas.ops[i - 2][2] for i, op in enumerate(canvas.ops)
                         if op[0] == "clip" and i >= 2 and canvas.ops[i - 2][0] == "fill"
                         and isinstance(canvas.ops[i - 2][2], nature.Linear)]
            self.assertEqual(len(gradients), 2)
            return [gradient.stops[1][1] for gradient in gradients]

        side_view = ear_colors(0)
        front_view = ear_colors(math.pi / 2)
        self.assertNotEqual(side_view[0], side_view[1])
        self.assertEqual(front_view[0], front_view[1])

    def test_forest_tails_swing_in_depth(self):
        for kind in ("fox", "wolf", "boar"):
            depths = []
            sp = nature.BEASTS[kind]
            for phase in (0.25, 0.75):
                with self.subTest(kind=kind, phase=phase), \
                        patch.object(nature, "turning_beast_mesh", wraps=nature.turning_beast_mesh) as body, \
                        patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as tube:
                    nature.draw_turning_stocky(nature.Recorder(), sp, nature.beast_pose(sp, "walk", phase), None, math.pi / 3)
                    if kind == "boar":
                        depths.append(tube.call_args_list[0].args[0][-1][2])
                    else:
                        depths.append(body.call_args_list[0].kwargs["sway_depth"])
            self.assertGreater(depths[0], 0)
            self.assertLess(depths[1], 0)

    def test_predator_tail_swings_in_depth(self):
        for kind in ("lion", "cheetah"):
            depths = []
            sp = nature.BEASTS[kind]
            for phase in (0.25, 0.75):
                with self.subTest(kind=kind, phase=phase), \
                        patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                    nature.draw_turning_stocky(nature.Recorder(), sp, nature.beast_pose(sp, "walk", phase), None, math.pi / 3)
                    self.assertGreaterEqual(mesh.call_count, 5)
                    depths.append(mesh.call_args_list[3].args[0][-1][2])
            self.assertGreater(depths[0], 0)
            self.assertLess(depths[1], 0)

    def test_elephant_eyes_follow_head_visibility(self):
        original = nature.wader_eye_mark
        sp = nature.BEASTS["elephant"]
        for yaw, expected in ((0, [False, True]), (math.pi / 2, [True, True]), (math.pi, [True, False])):
            visible = []
            areas = []

            def mark(head, center, side, angle, radius):
                result = original(head, center, side, angle, radius)
                if abs(radius - 1.4 * sp["head"]["scale"]) < 1e-6:
                    visible.append(bool(result))
                    points = [cmd[1:] for cmd in result if cmd[0] in ("M", "L")]
                    areas.append(abs(sum(a[0] * b[1] - b[0] * a[1]
                                         for a, b in zip(points, points[1:] + points[:1]))) / 2)
                return result

            with self.subTest(yaw=yaw), patch.object(nature, "wader_eye_mark", side_effect=mark):
                nature.draw_turning_elephant(nature.Recorder(), sp, nature.beast_pose(sp, "walk", 0.25), None, yaw)
                self.assertEqual(visible, expected)
                if yaw == math.pi / 2:
                    self.assertTrue(all(area > 1 for area in areas))

    def test_stocky_eyes_follow_head_visibility(self):
        original = nature.wader_eye_mark
        for kind in ("fox", "wolf", "bear", "boar", "lion", "cheetah"):
            sp = nature.BEASTS[kind]
            for yaw, expected in ((0, [False, True]), (math.pi / 2, [True, True]), (math.pi, [True, False])):
                visible = []

                def mark(head, center, side, angle, radius):
                    result = original(head, center, side, angle, radius)
                    if abs(radius - 1.3 * sp["head"]["scale"]) < 1e-6:
                        visible.append(bool(result))
                    return result

                with self.subTest(kind=kind, yaw=yaw), patch.object(nature, "wader_eye_mark", side_effect=mark):
                    nature.draw_turning_stocky(nature.Recorder(), sp, nature.beast_pose(sp, "walk", 0.25), None, yaw)
                    self.assertEqual(visible, expected)

    def test_stocky_ears_straddle_head_for_both_facing_directions(self):
        ear_color = (1, 2, 3)
        for kind in ("fox", "wolf", "bear", "boar", "lion", "cheetah"):
            sp = nature.BEASTS[kind]
            for yaw in (0, math.pi / 2, math.pi):
                with self.subTest(kind=kind, yaw=yaw):
                    meshes = []
                    original = nature.turning_beast_mesh

                    def capture(*args, **kwargs):
                        result = original(*args, **kwargs)
                        meshes.append(result)
                        return result

                    canvas = nature.Recorder()
                    with patch.object(nature, "turning_beast_mesh", side_effect=capture):
                        nature.draw_turning_stocky(canvas, sp, nature.beast_pose(sp, "walk", 0.25),
                                                   {"ear": ear_color}, yaw)
                    self.assertTrue(meshes[-1])  # mũi cũng còn thấy sau khi chiếu
                    head = tuple(cmd for shape, _, _ in meshes[-2] for cmd in shape)
                    head_index = next(i for i, op in enumerate(canvas.ops) if op[0] == "fill" and op[1] == head)
                    ears = [i for i, op in enumerate(canvas.ops) if op[0] == "fill" and op[2][:3] == ear_color]
                    self.assertEqual(len(ears), 2)
                    self.assertLess(ears[0], head_index)
                    self.assertGreater(ears[1], head_index)
                    inner_color = nature.mix(ear_color, (213, 153, 143), 0.45)
                    inner = [i for i, op in enumerate(canvas.ops) if op[0] == "fill" and op[2][:3] == inner_color]
                    self.assertEqual(len(inner), 2 if yaw == math.pi / 2 else 1)
                    self.assertGreater(inner[-1], head_index)

    def test_head_surface_lines_follow_visibility(self):
        head = ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6))
        points = tuple((2, y) for y in range(-4, 5))
        self.assertFalse(nature.beast_surface_line(head, points, -1, 0))
        self.assertTrue(nature.beast_surface_line(head, points, 1, 0))
        self.assertTrue(nature.beast_surface_line(head, points, -1, math.pi))
        self.assertFalse(nature.beast_surface_line(head, points, 1, math.pi))
        for side in (-1, 1):
            line = nature.beast_surface_line(head, points, side, math.pi / 2)
            self.assertTrue(line)
            self.assertTrue(all(math.isfinite(value) for cmd in line for value in cmd[1:]))

    def test_head_marks_remain_finite_beyond_profile_ends(self):
        head = ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6))
        for x in (-15, 15):
            with self.subTest(x=x):
                line = nature.beast_surface_line(head, ((x, -1), (x, 1)), 1, 0)
                eye = nature.wader_eye_mark(head, (x, 0), 1, 0, 1)
                self.assertTrue(line)
                self.assertTrue(eye)
                self.assertTrue(all(math.isfinite(value) for cmd in line + eye for value in cmd[1:]))

    def test_eye_surface_is_shared_across_sides_and_camera_angles(self):
        head = ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6))
        nature.eye_surface_samples.cache_clear()
        nature.wader_eye_mark.cache_clear()
        near = nature.wader_eye_mark(head, (2, 0), 1, 0, 1.5)
        far = nature.wader_eye_mark(head, (2, 0), -1, 0, 1.5)
        turned = nature.wader_eye_mark(head, (2, 0), -1, math.pi, 1.5)
        self.assertTrue(near)
        self.assertFalse(far)
        self.assertTrue(turned)
        info = nature.eye_surface_samples.cache_info()
        self.assertEqual((info.misses, info.hits), (1, 2))

    def test_head_marks_handle_descending_sections_and_nan(self):
        narrow = ((0, -1), (0.01, -1), (0.01, 1), (0, 1))
        self.assertGreater(nature.beast_sections(narrow, 10)[0][0], nature.beast_sections(narrow, 10)[-1][0])
        nature.beast_surface_line.cache_clear()
        nature.wader_eye_mark.cache_clear()
        with patch.object(nature, "bisect_left", side_effect=AssertionError("lát không tăng")):
            line = nature.beast_surface_line(narrow, ((0.005, -0.2), (0.005, 0.2)), 1, 0)
            eye = nature.wader_eye_mark(narrow, (0.005, 0), 1, 0, 0.1)
            self.assertEqual([cmd[0] for cmd in line], ["M", "L"])
            self.assertAlmostEqual(line[0][2], -0.19730557566996781)
            self.assertEqual(len(eye), 17)
            head = ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6))
            sections = ((0, -1, 1), (-1, -1, 1), (1, -1, 1))
            with patch.object(nature, "beast_sections", return_value=sections):
                line = nature.beast_surface_line(head, ((0.25, -0.5), (0.25, 0.5)), 1, 0)
                self.assertEqual([cmd[0] for cmd in line], ["M", "L"])
            nan = float("nan")
            self.assertEqual(nature.wader_eye_mark(head, (nan, 0), 1, 0, 1), ())
            self.assertTrue(math.isnan(nature.beast_surface_line(head, ((nan, 0), (nan, 1)), 1, 0)[0][1]))

    def test_zebra_does_not_stroke_hidden_head_stripes(self):
        sp = nature.BEASTS["zebra"]
        canvas = nature.Recorder()
        with patch.object(nature, "beast_surface_line", return_value=()):
            nature.draw_turning_ungulate(canvas, sp, nature.beast_pose(sp, "walk", 0.25), None, 0)
        self.assertFalse(any(op[0] == "stroke" and op[2] == sp["colors"]["marks"] for op in canvas.ops))
        self.assertEqual(canvas.depth, 0)

    def test_ungulate_eyes_follow_head_visibility(self):
        original = nature.wader_eye_mark
        for kind in ("horse", "zebra", "deer", "gazelle", "giraffe", "sheep"):
            sp = nature.BEASTS[kind]
            for yaw, expected in ((0, [False, True]), (math.pi / 2, [True, True]), (math.pi, [True, False])):
                visible = []

                def mark(head, center, side, angle, radius):
                    result = original(head, center, side, angle, radius)
                    if abs(radius - 1.5 * sp["head"]["scale"]) < 1e-6:
                        visible.append(bool(result))
                    return result

                with self.subTest(kind=kind, yaw=yaw), patch.object(nature, "wader_eye_mark", side_effect=mark):
                    nature.draw_turning_ungulate(nature.Recorder(), sp, nature.beast_pose(sp, "walk", 0.25), None, yaw)
                    self.assertEqual(visible, expected)

    def test_ungulate_tail_swings_in_depth_across_species(self):
        for kind in ("horse", "zebra", "deer", "gazelle", "giraffe", "sheep"):
            sp = nature.BEASTS[kind]
            gait = "pace" if kind == "giraffe" else "walk"
            directions = []
            for phase in (0.25, 0.75):
                pose = nature.beast_pose(sp, gait, phase)
                with self.subTest(kind=kind, phase=phase), \
                        patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                    nature.draw_turning_ungulate(nature.Recorder(), sp, pose, None, math.pi / 3)
                    self.assertTrue(mesh.called)
                    directions.append(mesh.call_args_list[0].args[0][-1][2])
            self.assertGreater(directions[0], 0)
            self.assertLess(directions[1], 0)

    def test_cheetah_spots_remain_curved_at_multiple_angles(self):
        body = tuple(nature.BEASTS["cheetah"]["body"])
        for yaw in (0, math.pi / 2, math.pi):
            with self.subTest(yaw=yaw):
                mesh = nature.turning_beast_mesh(body, yaw, "cheetah")
                spots = [shape for shape, _, mark in mesh if mark]
                self.assertTrue(spots)
                commands = [cmd[0] for shape in spots for cmd in shape]
                self.assertGreater(commands.count("M"), 1)
                self.assertEqual(commands.count("C"), commands.count("M") * 8)
                self.assertTrue(all(math.isfinite(value) for shape in spots for cmd in shape for value in cmd[1:]))

    def test_horse_turn_has_volume_and_zebra_surface_marks(self):
        self.assertEqual(nature.beast_sections(((1, 0), (1, 2), (1, 3)), 2), ())
        body = tuple(nature.BEASTS["horse"]["body"])
        def width(yaw):
            mesh = nature.turning_beast_mesh(body, yaw, "")
            xs = [cmd[1] for shape, _, _ in mesh for cmd in shape if len(cmd) > 1]
            return max(xs) - min(xs)
        self.assertGreater(width(math.pi / 2), width(0) * 0.2)
        self.assertLess(width(math.pi / 2), width(0) * 0.6)
        coarse = nature.turning_beast_mesh(body, math.pi / 2, "", 10, 10)
        xs = [cmd[1] for shape, _, _ in coarse for cmd in shape if len(cmd) > 1]
        self.assertGreater(max(xs) - min(xs), width(math.pi / 2) * 0.8)
        sp = nature.BEASTS["horse"]
        pose = nature.beast_pose(sp, "stand", 0)
        feet = [nature.beast_leg(sp, i, foot, lambda p: p)[-2] for i, foot in enumerate(pose["feet"])]
        projected = [nature.bird_camera(p[0], -p[1], -10 if i % 2 == 0 else 10, math.pi / 2, 7)[0]
                     for i, p in enumerate(feet)]
        self.assertGreater(abs(projected[0] - projected[1]), 10)
        self.assertGreater(abs(projected[2] - projected[3]), 10)
        zebra = nature.BEASTS["zebra"]
        mesh = nature.turning_beast_mesh(tuple(zebra["body"]), math.pi / 2, "zebra")
        self.assertEqual({mark for _, _, mark in mesh}, {False, True})
        for kind, pattern in (("giraffe", "giraffe"), ("cheetah", "cheetah"), ("deer", "rump"), ("gazelle", "band")):
            sp = nature.BEASTS[kind]
            mesh = nature.turning_beast_mesh(tuple(sp["body"]), 0 if pattern == "rump" else math.pi / 2, pattern)
            self.assertEqual({mark for _, _, mark in mesh}, {False, True})

    def test_equine_mane_turns_in_depth_and_zebra_keeps_stripes(self):
        for kind in ("horse", "zebra"):
            sp = nature.BEASTS[kind]
            pose = nature.beast_pose(sp, "gallop", 0.25)
            neck, _, _ = nature.turning_beast_neck(sp["neck"]["top"], sp["neck"]["bot"], sp["neck"], pose)
            spine = tuple(neck[i] for i in (6, 5, 4, 3))
            meshes = []
            for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
                mesh = nature.turning_equine_mane(spine, yaw, pose["phase"], pose["speed"], kind == "zebra")
                self.assertEqual(len(mesh), 24)
                self.assertEqual([face[0] for face in mesh], sorted(face[0] for face in mesh))
                self.assertEqual({face[2] for face in mesh}, {-1, 1})
                self.assertEqual({face[3] for face in mesh}, {False, True} if kind == "zebra" else {False})
                self.assertTrue(all(math.isfinite(v) for _, shape, _, _ in mesh for cmd in shape for v in cmd[1:]))
                meshes.append(mesh)
            self.assertNotEqual(meshes[0], meshes[2])
            if kind == "horse":
                self.assertNotEqual(meshes[0], nature.turning_equine_mane(spine, 0, 0.75, pose["speed"], False))

    def test_ungulate_turning_poses_use_bounded_sprites(self):
        scene = nature.make_scene("meadow", 1000, 3)
        for kind in ("horse", "zebra", "deer", "gazelle", "giraffe", "sheep"):
            animal = nature.Beast(scene, kind, 0, 40, 95)
            faces = (-1, 0, 1)
            for face in faces:
                animal.face = face
                c = Sprites()
                animal.draw(c)
                self.assertEqual(c.depth, 0)
                self.assertEqual(c.sprites[0][1][-1], round((1 - face) * 6))
            sp = animal.sp
            for gait in sp["speeds"]:
                for phase, graze in ((0, 0), (0.25, 0.5), (0.5, 1), (0.75, 0)):
                    for yaw in (0, math.pi / 12, math.pi / 2, 11 * math.pi / 12, math.pi):
                        with self.subTest(kind=kind, gait=gait, phase=phase, graze=graze, yaw=yaw):
                            recorder = nature.Recorder()
                            nature.draw_turning_ungulate(recorder, sp, nature.beast_pose(sp, gait, phase, graze), None, yaw)
                            self.assertEqual(recorder.depth, 0)
                            left, top, right, bottom = nature.turning_beast_bounds(sp, round(yaw * 12 / math.pi))
                            for op in recorder.ops:
                                if op[0] not in ("fill", "stroke"):
                                    continue
                                for cmd in op[1]:
                                    if cmd[0] == "E":
                                        _, x, y, rx, ry = cmd
                                        points = ((x - rx, y - ry), (x + rx, y + ry))
                                    else:
                                        points = zip(cmd[1::2], cmd[2::2])
                                    for x, y in points:
                                        self.assertGreater(x, left)
                                        self.assertLess(x, right)
                                        self.assertGreater(y, top)
                                        self.assertLess(y, bottom)

    def test_gazelle_band_stays_on_body(self):
        sp = nature.BEASTS["gazelle"]
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            with self.subTest(yaw=yaw), \
                    patch.object(nature, "turning_beast_mesh", wraps=nature.turning_beast_mesh) as mesh:
                nature.draw_turning_ungulate(nature.Recorder(), sp, nature.beast_pose(sp, "walk", 0.25), None, yaw)
                body, neck = mesh.call_args_list[:2]
                self.assertEqual(body.args[2], "band")
                self.assertTrue(any(mark for _, _, mark in nature.turning_beast_mesh(*body.args)))
                self.assertEqual(neck.args[2], "")
                self.assertFalse(any(mark for _, _, mark in nature.turning_beast_mesh(*neck.args)))

    def test_turning_deer_preserves_antlers(self):
        sp = nature.BEASTS["deer"]
        pose = nature.beast_pose(sp, "stand", 0)
        plain, antlered = nature.Recorder(), nature.Recorder()
        nature.draw_turning_ungulate(plain, sp, pose, None, math.pi / 2)
        nature.draw_turning_ungulate(antlered, sp, pose, {"antlers": True}, math.pi / 2)
        self.assertGreater(sum(op[0] == "fill" for op in antlered.ops),
                           sum(op[0] == "fill" for op in plain.ops))

    def test_turning_horse_preserves_blaze(self):
        sp = nature.BEASTS["horse"]
        pose = nature.beast_pose(sp, "stand", 0)
        plain, blazed = nature.Recorder(), nature.Recorder()
        nature.draw_turning_ungulate(plain, sp, pose, None, math.pi / 2)
        nature.draw_turning_ungulate(blazed, sp, pose, nature.HORSE_COATS[-1], math.pi / 2)
        self.assertGreater(sum(op[0] == "stroke" for op in blazed.ops),
                           sum(op[0] == "stroke" for op in plain.ops))

    def test_turning_gazelle_preserves_horns(self):
        sp = nature.BEASTS["gazelle"]
        pose = nature.beast_pose(sp, "stand", 0)
        plain, horned = nature.Recorder(), nature.Recorder()
        nature.draw_turning_ungulate(plain, sp, pose, {"horns": False}, math.pi / 2)
        nature.draw_turning_ungulate(horned, sp, pose, None, math.pi / 2)
        self.assertGreater(sum(op[0] == "fill" for op in horned.ops),
                           sum(op[0] == "fill" for op in plain.ops))

    def test_carnivores_and_boar_turning_poses_keep_volume_and_fit(self):
        scene = nature.make_scene("forest", 1000, 3)
        for kind in ("fox", "wolf", "bear", "boar", "lion", "cheetah"):
            animal = nature.Beast(scene, kind, 0, 40, 95)
            for face in (-1, 0, 1):
                animal.face = face
                captured = Sprites()
                animal.draw(captured)
                self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
            sp = animal.sp
            for gait in sp["speeds"]:
                for phase, graze in ((0, 0), (0.25, 0.5), (0.5, 1), (0.75, 0)):
                    for yaw in (0, math.pi / 12, math.pi / 2, 11 * math.pi / 12, math.pi):
                        with self.subTest(kind=kind, gait=gait, phase=phase, graze=graze, yaw=yaw):
                            c = nature.Recorder()
                            nature.draw_turning_stocky(c, sp, nature.beast_pose(sp, gait, phase, graze), None, yaw)
                            self.assertEqual(c.depth, 0)
                            left, top, right, bottom = nature.turning_beast_bounds(sp, round(yaw * 12 / math.pi))
                            for op in c.ops:
                                if op[0] not in ("fill", "stroke"):
                                    continue
                                for cmd in op[1]:
                                    if cmd[0] == "E":
                                        _, x, y, rx, ry = cmd
                                        points = ((x - rx, y - ry), (x + rx, y + ry))
                                    else:
                                        points = zip(cmd[1::2], cmd[2::2])
                                    for x, y in points:
                                        self.assertGreater(x, left)
                                        self.assertLess(x, right)
                                        self.assertGreater(y, top)
                                        self.assertLess(y, bottom)

    def test_lion_mane_follows_turn_and_coat_color(self):
        sp = nature.BEASTS["lion"]
        pose = nature.beast_pose(sp, "walk", 0.25, 0.5)
        for yaw in (0, math.pi / 2, math.pi):
            dark, light = nature.Recorder(), nature.Recorder()
            nature.draw_turning_stocky(dark, sp, pose, {"mane": (40, 25, 15)}, yaw)
            nature.draw_turning_stocky(light, sp, pose, {"mane": (170, 120, 70)}, yaw)
            self.assertNotEqual(dark.ops, light.ops)
            self.assertEqual(dark.depth, 0)

    def setUp(self):
        self.scene = nature.make_scene("meadow", 1000, 3)

    def test_speeding_up_walks_then_trots_then_gallops_without_sliding(self):
        horse = nature.Beast(self.scene, "horse", 0.0, 46, 90)
        horse.task, horse.timer, horse.v = "gallop", 1e9, 0.0
        seen = []
        for _ in range(400):
            horse.update(0.02, self.scene)
            if not seen or seen[-1] != horse.gait:
                seen.append(horse.gait)
        self.assertEqual(seen[-1], "gallop")
        self.assertLess(seen.index("walk"), seen.index("trot"))
        self.assertLess(seen.index("trot"), seen.index("gallop"))
        self.assertEqual(horse.prev, "gallop")
        phase = horse.phase
        horse.update(0.02, self.scene)
        # pha bước tăng đúng bằng quãng đi / độ dài một chu kỳ bước: móng không trượt
        self.assertAlmostEqual((horse.phase - phase) % 1.0 * horse.travel("gallop"), 0.02 * horse.v, places=6)
        self.assertEqual(horse.travel("stand"), horse.travel("walk"))

    def test_grazing_lowers_the_head_slowly(self):
        deer = nature.Beast(self.scene, "deer", 0.0, 40, 90)
        deer.task, deer.timer = "graze", 1e9
        deer.update(0.5, self.scene)
        self.assertAlmostEqual(deer.graze, 0.4)
        self.assertEqual(deer.want(), 0.0)

    def test_frame_key_has_one_inbetween_pose(self):
        zebra = nature.Beast(self.scene, "zebra", 0.33, 40, 90)
        self.assertEqual(zebra.z, 0.3)  # độ xa làm tròn để cả đàn chung ảnh đệm
        zebra.gait, zebra.prev = "trot", "walk"
        for blend, expect in ((0.1, ("walk", "walk", 1.0)), (0.5, ("trot", "walk", 0.5)), (0.9, ("trot", "trot", 1.0))):
            zebra.blend = blend
            gait, _, prev, mix, _ = zebra.frame()
            self.assertEqual((gait, prev, mix), expect)
        c = Sprites()
        zebra.draw(c)
        self.assertIs(c.sprites[0][0], nature.look("zebra", None))
        self.assertIsNot(nature.look("horse", {"blaze": True}), nature.look("horse", None))
        self.assertIs(nature.look("horse", {"blaze": True}), nature.look("horse", {"blaze": True}))

    def test_task_choice_survives_rounding_past_the_last_weight(self):
        sheep = nature.Beast(self.scene, "sheep", 0.0, 30, 90, plan=(("walk", 0.1, 1, 1), ("trot", 0.2, 2, 2)))
        sheep.rng = FixedRandom(1.0)
        sheep.choose()
        self.assertEqual((sheep.task, sheep.timer), ("trot", 2))


    def test_beast_shadow_foreshortens_with_turn(self):
        animal = nature.Beast(nature.make_scene("savanna", 1000, 3), "zebra", 0, 40, 90)
        widths = []
        for yaw in (0, math.pi / 2, math.pi):
            canvas = nature.Recorder()
            animal.paint(canvas, "stand", "stand", 0, 1, 0, yaw)
            shadow_shape = canvas.ops[0][1][0]
            widths.append(shadow_shape[3])
        self.assertAlmostEqual(widths[0], widths[2])
        self.assertLess(widths[1], widths[0])
        self.assertGreater(widths[1], 0)


class BirdAndSeaTest(unittest.TestCase):
    def test_manta_tail_has_visible_faces_through_turn(self):
        meshes = [nature.manta_tail_mesh(step * math.pi / 12) for step in range(13)]
        self.assertTrue(all(mesh for mesh in meshes))
        self.assertNotEqual(meshes[0], meshes[6])
        for mesh in meshes:
            for shape, light in mesh:
                self.assertTrue(math.isfinite(light))
                self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))

    def test_manta_turns_without_flattening_and_fits_sprite(self):
        scene = nature.make_scene("ocean", 1000, 3)
        manta = nature.Swimmer(scene, "manta", 0.25, 60, 40, 9)
        for face in (-1, 0, 1):
            manta.face = face
            captured = Sprites()
            manta.draw(captured)
            self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
            scale = next(op for op in captured.ops if op[0] == "scale")
            self.assertEqual(scale[1], scale[2])
            self.assertGreater(scale[1], 0)
        left, top, right, bottom = captured.sprites[0][2]
        for phase in (step * math.pi / 4 for step in range(8)):
            for yaw in (step * math.pi / 12 for step in range(13)):
                with self.subTest(phase=phase, yaw=yaw):
                    _, _, faces = nature.manta_turn_geometry(phase, yaw)
                    self.assertEqual(sum(isinstance(color, nature.Linear) for _, color in faces), 4)
                    c = nature.Recorder()
                    nature.draw_turning_manta(c, phase, yaw)
                    self.assertEqual(c.depth, 0)
                    for op in c.ops:
                        if op[0] not in ("fill", "stroke"):
                            continue
                        for cmd in op[1]:
                            for x, y in zip(cmd[1::2], cmd[2::2]):
                                self.assertTrue(left < x < right and top < y < bottom)

    def test_swimmers_turn_with_volume_inside_sprite(self):
        scene = nature.make_scene("ocean", 1000, 3)
        for kind in ("dolphin", "shark"):
            swimmer = nature.Swimmer(scene, kind, 0.25, 60, 40, 9)
            for face in (-1, 0, 1):
                swimmer.face = face
                captured = Sprites()
                swimmer.draw(captured)
                self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
            left, top, right, bottom = captured.sprites[0][2]
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                for yaw in (step * math.pi / 12 for step in range(13)):
                    with self.subTest(kind=kind, phase=phase, yaw=yaw):
                        c = nature.Recorder()
                        nature.draw_turning_swimmer(c, kind, phase, yaw)
                        self.assertEqual(c.depth, 0)
                        self.assertEqual(sum(op[0] == "fill" and isinstance(op[2], nature.Linear) for op in c.ops), 2)
                        for op in c.ops:
                            if op[0] not in ("fill", "stroke"):
                                continue
                            for cmd in op[1]:
                                if cmd[0] == "E":
                                    _, x, y, rx, ry = cmd
                                    points = ((x - rx, y - ry), (x + rx, y + ry))
                                else:
                                    points = zip(cmd[1::2], cmd[2::2])
                                for x, y in points:
                                    self.assertTrue(left < x < right and top < y < bottom)

    def test_swimmer_pectoral_fins_move_in_depth_and_keep_layer_order(self):
        for kind in ("dolphin", "shark"):
            for yaw in (0, math.pi / 4, math.pi / 2, math.pi):
                with self.subTest(kind=kind, yaw=yaw):
                    a = nature.swimmer_pectoral_fins(kind, math.pi / 2, yaw)
                    b = nature.swimmer_pectoral_fins(kind, 3 * math.pi / 2, yaw)
                    self.assertLessEqual(a[0][0], a[1][0])
                    self.assertNotEqual(a, b)
                    self.assertEqual({fin[1][0][2] for fin in a}, {-5, 5})
                    with patch.object(nature, "aquatic_flipper_mesh", wraps=nature.aquatic_flipper_mesh) as mesh:
                        nature.draw_turning_swimmer(nature.Recorder(), kind, math.pi / 2, yaw)
                        self.assertEqual(mesh.call_count, 2)
                        self.assertTrue(all(mesh_call.args[1] == yaw for mesh_call in mesh.call_args_list))

    def test_swimmer_tail_follows_body_tangent_and_has_visible_faces(self):
        for kind in ("dolphin", "shark"):
            for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                with self.subTest(kind=kind, phase=phase):
                    offset, slope = nature.swimmer_bend(-48, phase)
                    before = nature.swimmer_bend(-48 - 0.001, phase)[0]
                    after = nature.swimmer_bend(-48 + 0.001, phase)[0]
                    self.assertAlmostEqual(slope, (after - before) / 0.002, places=7)
                    points, raised, recessed, _ = nature.swimmer_tail_geometry(kind, phase)
                    root = tuple((points[0][i] + points[-1][i]) / 2 for i in range(3))
                    ridge = tuple((raised[i] + recessed[i]) / 2 for i in range(3))
                    axis = 1 if kind == "dolphin" else 2
                    self.assertAlmostEqual(root[0], -48)
                    self.assertAlmostEqual(root[axis], offset)
                    self.assertAlmostEqual((ridge[axis] - root[axis]) / (ridge[0] - root[0]), slope)
                    for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
                        faces = nature.swimmer_tail_mesh(kind, phase, yaw)
                        self.assertTrue(faces)
                        self.assertTrue(all(math.isfinite(value) for shape, _ in faces
                                            for cmd in shape for value in cmd[1:]))

    def test_turtle_turns_with_volume_and_bounded_flippers(self):
        scene = nature.make_scene("ocean", 1000, 3)
        turtle = nature.Turtle(scene, 0.25, 60, 9, 40)
        for face in (-1, 0, 1):
            turtle.face = face
            captured = Sprites()
            turtle.draw(captured)
            self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
        self.assertEqual({seam for _, _, seam in nature.turning_ellipsoid((-2, -8, 0), (43, 18, 23), math.pi / 2, True)},
                         {False, True})
        self.assertNotEqual(nature.turtle_shell_mottling(0), nature.turtle_shell_mottling(math.pi / 2))
        for phase in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
            for yaw in (step * math.pi / 12 for step in range(13)):
                with self.subTest(phase=phase, yaw=yaw):
                    c = nature.Recorder()
                    nature.draw_turning_turtle(c, phase, yaw)
                    self.assertEqual(c.depth, 0)
                    self.assertTrue(nature.turtle_shell_seams(yaw))
                    self.assertTrue(nature.turtle_shell_mottling(yaw))
                    for op in c.ops:
                        if op[0] not in ("fill", "stroke"):
                            continue
                        for cmd in op[1]:
                            if cmd[0] == "E":
                                _, x, y, rx, ry = cmd
                                points = ((x - rx, y - ry), (x + rx, y + ry))
                            else:
                                points = zip(cmd[1::2], cmd[2::2])
                            for x, y in points:
                                self.assertTrue(-100 < x < 100 and -70 < y < 70)

    def test_turtle_tail_has_volume_at_all_turn_angles(self):
        meshes = [nature.turtle_tail_mesh(i * math.pi / 12) for i in range(13)]
        self.assertTrue(all(len(mesh) >= 2 for mesh in meshes))
        self.assertNotEqual(meshes[0], meshes[6])
        for mesh in meshes:
            for shape, light in mesh:
                self.assertTrue(math.isfinite(light))
                self.assertTrue(all(math.isfinite(value) for cmd in shape for value in cmd[1:]))

    def test_turtle_eye_follows_head_and_clips_when_hidden(self):
        self.assertTrue(nature.turtle_eye_mark(1, 0, 1.8))
        self.assertFalse(nature.turtle_eye_mark(-1, 0, 1.8))
        self.assertTrue(nature.turtle_eye_mark(-1, math.pi, 1.8))
        self.assertFalse(nature.turtle_eye_mark(1, math.pi, 1.8))
        partial = nature.turtle_eye_mark(-1, 43 * math.pi / 100, 1.8)
        self.assertGreater(len(partial), 3)
        self.assertLess(len(partial), 17)
        self.assertTrue(all(math.isfinite(value) for cmd in partial for value in cmd[1:]))
        front = nature.turtle_eye_mark(1, math.pi / 2, 1.8)
        points = [cmd[1:] for cmd in front if cmd[0] in ("M", "L")]
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2
        self.assertGreater(area, 3)

    def test_turtle_beak_and_mouth_turn_with_head(self):
        self.assertTrue(nature.turtle_mouth(1, 0))
        self.assertFalse(nature.turtle_mouth(-1, 0))
        self.assertTrue(nature.turtle_mouth(-1, math.pi))
        self.assertFalse(nature.turtle_mouth(1, math.pi))
        partial = nature.turtle_mouth(-1, math.pi / 3)
        self.assertGreater(len(partial), 1)
        self.assertLess(len(partial), len(nature.turtle_mouth(1, 0)))
        reverse_partial = nature.turtle_mouth(1, -math.pi / 3)
        self.assertGreater(len(reverse_partial), 1)
        self.assertLess(len(reverse_partial), len(nature.turtle_mouth(1, 0)))
        self.assertTrue(nature.turtle_eye_mark(1, 0, 0.55, (61, -4)))
        self.assertFalse(nature.turtle_eye_mark(-1, 0, 0.55, (61, -4)))
        for yaw in (i * math.pi / 12 for i in range(13)):
            with self.subTest(yaw=yaw):
                beak = nature.turning_ellipsoid((63, 0, 0), (4.5, 3.2, 4.2), yaw)
                self.assertTrue(beak)
                c = nature.Recorder()
                nature.draw_turning_turtle(c, 0, yaw)
                fills = [op[1] for op in c.ops if op[0] == "fill"]
                head = nature.turning_ellipsoid((48, -2, 0), (17, 7, 7), yaw)
                self.assertLess(fills.index(tuple(cmd for shape, _, _ in head for cmd in shape)),
                                fills.index(tuple(cmd for shape, _, _ in beak for cmd in shape)))

    def test_turtle_flippers_are_layered_by_depth(self):
        original_flipper = nature.aquatic_flipper_mesh
        original_shell = nature.turning_ellipsoid
        order = []

        def flipper(points, yaw):
            order.append("fin")
            return original_flipper(points, yaw)

        def ellipsoid(center, radii, yaw, *args, **kwargs):
            if center == (-2, -8, 0):
                order.append("shell")
            return original_shell(center, radii, yaw, *args, **kwargs)

        with patch.object(nature, "aquatic_flipper_mesh", side_effect=flipper), \
                patch.object(nature, "turning_ellipsoid", side_effect=ellipsoid):
            nature.draw_turning_turtle(nature.Recorder(), 0, math.pi / 4)
        self.assertEqual(order, ["fin", "fin", "fin", "shell", "fin"])

        before = nature.turtle_fin_color(-0.01, 0)
        after = nature.turtle_fin_color(0.01, 0)
        self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(before, after)))
        self.assertNotEqual(nature.turtle_fin_color(-20, 0), nature.turtle_fin_color(20, 0))

    def test_turtle_flippers_have_visible_3d_faces_at_multiple_angles(self):
        points = ((20, 5, 12), (14, 17, 22), (-16, 23, 40), (3.8, 4, 19))
        meshes = []
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            with self.subTest(yaw=yaw):
                faces = nature.aquatic_flipper_mesh(points, yaw)
                self.assertTrue(faces)
                self.assertTrue(all(0.45 <= light <= 1.125 for _, light in faces))
                self.assertTrue(all(math.isfinite(value) for shape, _ in faces for cmd in shape for value in cmd[1:]))
                with patch.object(nature, "aquatic_flipper_mesh", wraps=nature.aquatic_flipper_mesh) as mesh:
                    nature.draw_turning_turtle(nature.Recorder(), math.pi / 4, yaw)
                    self.assertEqual(mesh.call_count, 4)
                meshes.append(faces)
        self.assertNotEqual(meshes[0], meshes[-1])
    def test_wader_eye_clips_at_head_silhouette(self):
        head = ((-9, 0), (-6, -6), (0, -8), (6, -6), (9, 0), (6, 6), (0, 8), (-6, 6))
        center = (2, -2)
        self.assertTrue(nature.wader_eye_mark(head, center, 1, 0, 1.8))
        self.assertFalse(nature.wader_eye_mark(head, center, -1, 0, 1.8))
        self.assertFalse(nature.wader_eye_mark(head, center, 1, math.pi, 1.8))
        self.assertTrue(nature.wader_eye_mark(head, center, -1, math.pi, 1.8))
        partial = nature.wader_eye_mark(head, center, 1, 114 * math.pi / 200, 1.8)
        self.assertGreater(len(partial), 3)
        self.assertLess(len(partial), len(nature.wader_eye_mark(head, center, 1, 0, 1.8)))
        self.assertTrue(all(math.isfinite(value) for cmd in partial for value in cmd[1:]))

    def test_wader_wing_follows_rotation_and_peck(self):
        for kind, bird in nature.WADERS.items():
            wings = []
            for yaw, peck in ((0, 0), (math.pi / 2, 0), (math.pi / 2, 1), (math.pi, 1)):
                with self.subTest(kind=kind, yaw=yaw, peck=peck):
                    canvas = nature.Recorder()
                    nature.draw_turning_wader(canvas, bird, 0.25, peck, 1, yaw)
                    clips = [op[1] for op in canvas.ops if op[0] == "clip"]
                    self.assertEqual(len(clips), 2)
                    self.assertNotEqual(clips[0], clips[1])
                    self.assertTrue(all(math.isfinite(v) for clip in clips for cmd in clip for v in cmd[1:]))
                    wings.append(clips[0])
            self.assertNotEqual(wings[0], wings[1])
            self.assertNotEqual(wings[1], wings[2])

    def test_wader_wings_have_raised_faces_on_both_sides(self):
        for yaw in (0, math.pi / 4, math.pi / 2, 3 * math.pi / 4, math.pi):
            for peck in (0, 1):
                with self.subTest(yaw=yaw, peck=peck), \
                        patch.object(nature, "wader_wing_mesh", wraps=nature.wader_wing_mesh) as mesh:
                    nature.draw_turning_wader(nature.Recorder(), nature.WADERS["gull"], 0.25, peck, 1, yaw)
                    self.assertEqual(mesh.call_count, 2)
                    self.assertEqual({call.args[1][2] for call in mesh.call_args_list}, {-12, 12})
                    for call in tuple(mesh.call_args_list):
                        faces = nature.wader_wing_mesh(*call.args)
                        self.assertTrue(faces)
                        self.assertTrue(all(math.isfinite(value) for face, _ in faces for cmd in face for value in cmd[1:]))

    def test_wader_bill_has_volume_and_follows_peck(self):
        for kind, bird in nature.WADERS.items():
            colors = {nature.shade(bird["beak"], light) for light in (0.12, 0.04, -0.18, -0.1)}
            projections = []
            for yaw, peck in ((0, 0), (math.pi / 2, 0), (math.pi / 2, 1), (math.pi, 1)):
                with self.subTest(kind=kind, yaw=yaw, peck=peck):
                    canvas = nature.Recorder()
                    nature.draw_turning_wader(canvas, bird, 0.25, peck, 1, yaw)
                    faces = [op[1] for op in canvas.ops if op[0] == "fill" and op[2][:3] in colors]
                    self.assertEqual(len(faces), 4)
                    self.assertTrue(all(math.isfinite(value) for face in faces for cmd in face for value in cmd[1:]))
                    projections.append(faces)
            self.assertNotEqual(projections[0], projections[1])
            self.assertNotEqual(projections[1], projections[2])

    def test_waders_turn_with_two_legs_and_fit_sprite(self):
        scene = nature.make_scene("shore", 1000, 3)
        for kind, sp in nature.WADERS.items():
            wader = nature.Wader(scene, kind, 0, 30, 90, 20)
            for face in (-1, 0, 1):
                wader.face = face
                captured = Sprites()
                wader.draw(captured)
                self.assertEqual(captured.sprites[0][1][-1], round((1 - face) * 6))
            left, top, right, bottom = captured.sprites[0][2]
            for step in (0, 0.25, 0.5, 0.75):
                for peck in (0, 1):
                    for yaw in (0, math.pi / 12, math.pi / 2, 11 * math.pi / 12, math.pi):
                        with self.subTest(kind=kind, step=step, peck=peck, yaw=yaw):
                            c = nature.Recorder()
                            nature.draw_turning_wader(c, sp, step, peck, 1, yaw)
                            self.assertEqual(c.depth, 0)
                            toes = [op for op in c.ops if op[0] == "stroke" and 0.9 < op[3] < 1.7
                                    and sum(cmd[0] == "M" for cmd in op[1]) == 3]
                            self.assertEqual(len(toes), 2)
                            for op in c.ops:
                                if op[0] not in ("fill", "stroke"):
                                    continue
                                for cmd in op[1]:
                                    if cmd[0] == "E":
                                        _, x, y, rx, ry = cmd
                                        points = ((x - rx, y - ry), (x + rx, y + ry))
                                    else:
                                        points = zip(cmd[1::2], cmd[2::2])
                                    for x, y in points:
                                        self.assertTrue(left < x < right and top < y < bottom)

    def test_wader_legs_keep_depth_before_projection(self):
        for kind, sp in nature.WADERS.items():
            for yaw in (0, math.pi / 2, math.pi):
                with self.subTest(kind=kind, yaw=yaw), \
                        patch.object(nature, "turning_trunk_mesh", wraps=nature.turning_trunk_mesh) as mesh:
                    canvas = nature.Recorder()
                    nature.draw_turning_wader(canvas, sp, 0.25, 0, 1, yaw)
                    self.assertEqual(mesh.call_count, 2)
                    self.assertEqual({call.args[0][0][2] for call in mesh.call_args_list}, {-4, 4})
                    self.assertTrue(all(call.args[2] == yaw for call in mesh.call_args_list))
                    toes = [op for op in canvas.ops if op[0] == "stroke" and 0.9 < op[3] < 1.7
                            and sum(cmd[0] == "M" for cmd in op[1]) == 3]
                    self.assertEqual(len(toes), 2)
                    if yaw in (0, math.pi):
                        self.assertNotEqual(toes[0][3], toes[1][3])

    def test_turning_birds_keep_thickness_and_fit_sprite(self):
        sp = nature.BIRDS["eagle"]
        def width(yaw):
            mesh = nature.turning_bird_mesh(sp["len"], sp["depth"], yaw, 28)
            xs = [cmd[1] for shape, _ in mesh for cmd in shape if len(cmd) > 1]
            return max(xs) - min(xs)
        self.assertGreater(width(math.pi / 2), width(0) * 0.2)
        self.assertLess(width(math.pi / 2), width(0) * 0.5)
        for kind, bird in nature.BIRDS.items():
            reach = nature.turning_bird_bounds(bird)[2]
            for yaw in (0, math.pi / 12, math.pi / 2, 11 * math.pi / 12, math.pi):
                xreach = nature.turning_bird_bounds(bird, round(yaw * 12 / math.pi))[2]
                for view in (-30, 28):
                    for phase, glide in ((0, 0), (0.25, 0), (0.5, 0), (0.75, 0), (0.3, 0.5), (0.3, 1)):
                        with self.subTest(kind=kind, yaw=yaw, view=view, phase=phase, glide=glide):
                            c = nature.Recorder()
                            nature.draw_turning_bird(c, bird, phase, glide, view, yaw)
                            self.assertEqual(c.depth, 0)
                            for op in c.ops:
                                if op[0] not in ("fill", "stroke"):
                                    continue
                                for cmd in op[1]:
                                    if cmd[0] == "E":
                                        _, x, y, rx, ry = cmd
                                        points = ((x - rx, y - ry), (x + rx, y + ry))
                                    else:
                                        points = list(zip(cmd[1::2], cmd[2::2]))
                                    for x, y in points:
                                        self.assertLess(abs(x), xreach)
                                        self.assertLess(abs(y) + bird["span"] * 0.03, reach)

    def test_large_bird_wings_attach_inside_chest_near_neck(self):
        for kind in ("eagle", "vulture", "pelican", "stork", "gull"):
            sp = nature.BIRDS[kind]
            for phase in (0, 0.25, 0.5, 0.75):
                for view in (-30, 28):
                    with self.subTest(kind=kind, phase=phase, view=view), patch.object(nature, "draw_wing") as wing:
                        nature.draw_bird(nature.Recorder(), sp, phase, 0, view)
                        self.assertEqual(wing.call_count, 2)
                        for call in wing.call_args_list:
                            x, y = call.args[-1]
                            # Hai mép ở gốc cánh nằm trong thân và gần nơi cổ bắt đầu.
                            side = call.args[-3]
                            front = x + 3 + 0.34 * 4 * side
                            back = x - sp["span"] * sp["chord"] * 1.05 + 0.34 * 4 * side
                            self.assertLess(front, sp["len"] * 0.44)
                            self.assertGreater(back, -sp["len"] * 0.55)
                            self.assertLess(abs(x - sp["len"] * 0.30), sp["len"] * 0.1)
                            self.assertLess(abs(y), sp["depth"])

    def test_large_bird_wings_keep_shoulder_when_turning(self):
        for kind in ("eagle", "vulture", "pelican", "stork", "gull"):
            sp = nature.BIRDS[kind]
            for yaw in (math.pi / 12, math.pi / 2, 11 * math.pi / 12):
                for phase in (0, 0.25, 0.5, 0.75):
                    with self.subTest(kind=kind, yaw=yaw, phase=phase), patch.object(nature, "draw_wing") as wing:
                        nature.draw_turning_bird(nature.Recorder(), sp, phase, 0, 28, yaw)
                        self.assertEqual(wing.call_count, 2)
                        for call in wing.call_args_list:
                            self.assertEqual(call.args[-1], nature.bird_shoulder(sp))
                            self.assertEqual(call.kwargs["yaw"], yaw)

    def test_turning_stork_keeps_legs(self):
        sp = nature.BIRDS["stork"]
        with_legs, without_legs = nature.Recorder(), nature.Recorder()
        with patch.object(nature, "draw_wing"):
            nature.draw_turning_bird(with_legs, sp, 0.25, 0, 28, math.pi / 2)
            nature.draw_turning_bird(without_legs, dict(sp, legs=None), 0.25, 0, 28, math.pi / 2)
        self.assertGreater(sum(op[0] == "fill" for op in with_legs.ops),
                           sum(op[0] == "fill" for op in without_legs.ops))

    def test_flyer_and_flock_use_turning_sprite(self):
        scene = nature.make_scene("sky", 1000, 3)
        birds = (nature.Flyer(scene, "eagle", 0, 30, 40, 20),
                 nature.Flock(scene, "goose", 0, 3, 20, 40, 20))
        for bird in birds:
            for face in (-1, 0, 1):
                bird.face = face
                c = Sprites()
                bird.draw(c)
                self.assertTrue(all(isinstance(sprite[1], tuple) and sprite[1][-1] == round((1 - face) * 6)
                                    for sprite in c.sprites))

    def test_gliding_birds_share_frame_only_when_phase_is_invisible(self):
        scene = nature.make_scene("sky", 1000, 3)
        bird = nature.Flyer(scene, "eagle", 0, 30, 40, 20)
        for glide, expected in ((1.0, (0, 0)), (0.75, (4, 12))):
            keys = []
            for phase in (0.25, 0.75):
                bird.glide, bird.phase = glide, phase
                canvas = Sprites()
                bird.draw(canvas)
                keys.append(canvas.sprites[0][1][0])
            self.assertEqual(tuple(keys), expected)

        def single_precision(value):
            if isinstance(value, float):
                return ctypes.c_float(value).value
            if isinstance(value, (list, tuple)):
                return tuple(single_precision(item) for item in value)
            return value

        for kind, sp in nature.BIRDS.items():
            for view in (-30, 28):
                for yaw in (0, math.pi / 2, math.pi):
                    baseline = nature.Recorder()
                    nature.draw_turning_bird(baseline, sp, 0, 1, view, yaw)
                    for phase in (0.25, 0.5, 0.75):
                        with self.subTest(kind=kind, view=view, yaw=yaw, phase=phase):
                            canvas = nature.Recorder()
                            nature.draw_turning_bird(canvas, sp, phase, 1, view, yaw)
                            self.assertEqual(single_precision(canvas.ops), single_precision(baseline.ops))

    def test_flyers_share_compatible_sprite_owner(self):
        scene = nature.make_scene("sky", 1000, 3)
        a = nature.Flyer(scene, "gull", 0.31, 30, 40, 20, view=28)
        b = nature.Flyer(scene, "gull", 0.34, 30, 40, 20, view=28)
        below = nature.Flyer(scene, "gull", 0.31, 30, 40, 20, view=-30)
        self.assertEqual(a.z, b.z)
        self.assertIs(a.look, b.look)
        self.assertIsNot(a.look, below.look)

    def test_every_bird_flaps_glides_and_is_seen_from_above_and_below(self):
        for kind, sp in nature.BIRDS.items():
            x0, y0, x1, y1 = nature.bird_bounds(sp)
            self.assertTrue(x0 < x1 and y0 < y1)
            for phase, glide, view in ((0.0, 0.0, 28.0), (0.5, 0.0, -30.0), (0.3, 1.0, 28.0)):
                with self.subTest(kind=kind, phase=phase, glide=glide, view=view):
                    c = nature.Recorder()
                    nature.draw_bird(c, sp, phase, glide, view)
                    self.assertEqual(c.depth, 0)

    def test_sparrow_folds_its_wings_and_dips_between_bursts(self):
        scene = nature.make_scene("meadow", 1000, 3)
        bird = nature.Flyer(scene, "sparrow", 0.0, 14, 40, 60)
        bird.gliding, bird.glide, bird.rng = True, 1.0, FixedRandom(0.99)
        y0 = bird.y0
        bird.update(0.5, scene)
        self.assertGreater(bird.y0, y0)  # gập cánh thì rơi
        bird.gliding, bird.glide = False, 0.0
        bird.update(0.5, scene)
        self.assertLess(bird.y0, y0 + 7)  # vỗ cánh thì vọt lên

    def test_dolphin_pod_swims_together_and_seahorse_hovers(self):
        scene = nature.make_scene("ocean", 1200, 5)
        pod = nature.Swimmer(scene, "dolphin", 0.3, 58, 40, 34, count=3)
        self.assertEqual(len(pod.members), 3)
        pod.update(0.1, scene)
        c = Sprites()
        pod.draw(c)
        self.assertEqual(len(c.sprites), 3)
        horse = nature.Seahorse(scene, 0.1, 30, 400, 75)
        for _ in range(100):
            horse.update(0.1, scene)
            self.assertLess(abs(horse.x - 400), 7)
            self.assertLess(abs(horse.y - 75), 5)
        horse.draw(c)
        self.assertEqual(c.depth, 0)


if __name__ == "__main__":
    unittest.main()
