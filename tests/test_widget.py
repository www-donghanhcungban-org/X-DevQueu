import json
import tempfile
import unittest
from pathlib import Path

from devqueue import widget


class ResourceTests(unittest.TestCase):
    MEM = (32 * 1024 ** 3, 12 * 1024 ** 3)  # Windows: tổng, còn trống

    def test_cpu_busy_from_system_times(self):
        before, after = (100, 1000, 500), (150, 1200, 600)  # idle, kernel (gồm idle), user
        self.assertAlmostEqual(widget.cpu_busy(before, after), (300 - 50) / 300 * 100)
        self.assertIsNone(widget.cpu_busy(None, after))
        self.assertIsNone(widget.cpu_busy(before, None))
        self.assertIsNone(widget.cpu_busy(before, before))
        self.assertEqual(widget.cpu_busy(before, (400, 1200, 600)), 0.0)  # idle vượt tổng: chặn ở 0
        self.assertEqual(widget.cpu_busy(before, (100, 1200, 600)), 100.0)

    def test_actual_frequency_prefers_total_and_falls_back_to_valid_cores(self):
        samples = [("0,0", 0, 3600.0), ("0,1", 1, 4200.0), ("_Total", 0, 3800.0),
                   ("0,_Total", 0, 8000.0), ("0,2", 2, 7000.0), ("0,3", 0, float("nan")),
                   ("0,4", 0, float("inf")), ("0,5", 0, -1.0), ("", 0, 6000.0)]
        self.assertEqual(widget.aggregate_actual_frequency(samples), 3800.0)
        self.assertEqual(widget.aggregate_actual_frequency(samples[:2] + samples[3:]), 3900.0)
        self.assertIsNone(widget.aggregate_actual_frequency(samples[3:]))
        self.assertEqual(widget.aggregate_actual_frequency([("_TOTAL", 1, 2500.0)]), 2500.0)

    def test_boxes_are_windows_cpu_and_ram_only(self):
        boxes = widget.boxes(12.4, mem=self.MEM)
        self.assertEqual(len(boxes), 2)
        (cpu,), (ram,) = boxes
        self.assertEqual((cpu[:2], ram[:2]), (("CPU", "12%"), ("RAM", "20/32G")))
        self.assertAlmostEqual(cpu[3], 0.124)
        self.assertAlmostEqual(ram[3], 20 / 32)
        self.assertEqual(widget.boxes(None)[0][0][1], "--")

    def test_ghz_in_cpu_title(self):
        self.assertEqual(widget.boxes(5.0, mhz=3412.0)[0][0][0], "CPU 3.41GHz")
        self.assertEqual(widget.boxes(5.0, mhz=None)[0][0][0], "CPU")
        self.assertEqual((widget.ghz_text(0), widget.ghz_text(None), widget.ghz_text(2000)), ("", "", "2.00GHz"))

    def test_package_energy_meter_selects_package_and_converts_milliwatts(self):
        pkg = "RAPL_Package0_PKG"
        bad = [("_Total", 0, 0), (None, 0, 1200), ("RAPL_Package0_PP0", 0, 43000),
               ("RAPL_Package1_PKG", 0, 25000), (pkg, 2, 54000), (pkg, 1, -1),
               (pkg, 0, float("inf")), (pkg, 0, float("nan"))]
        self.assertIsNone(widget.PackagePower.aggregate(bad))
        self.assertEqual(widget.PackagePower.aggregate(bad + [(pkg.lower(), 1, 55320)]), 55.32)
        self.assertEqual(widget.package_watts([(pkg, 0, 0)]), 0)

    def test_esif_selects_intel_cpu_only_and_rejects_invalid_temperature(self):
        cpu = r"PCI\VEN_8086&DEV_A71D&SUBSYS_0C111028\3&123&0&20_0"
        bad = [("", 0, 72), ("ACPI_TZ_0", 0, 48), (cpu[:-1] + "10", 0, 42), (cpu, 2, 87),
               (cpu, 0, 0), (cpu, 1, 3450), (cpu, 0, float("nan"))]
        self.assertIsNone(widget.PackageTemperature.aggregate(bad))
        self.assertEqual(widget.package_celsius(bad + [(cpu.lower(), 0, 74)]), 74)
        self.assertEqual(widget.package_celsius([(cpu, 1, 102)]), 102)

    def test_cpu_values_keep_load_color_and_show_available_sensors(self):
        for theme in widget.THEMES.values():
            load = ("100%", theme["red"])
            self.assertEqual(widget.cpu_values(*load, None, None, theme), [load])
            self.assertEqual(widget.cpu_values(*load, 55.17, 74, theme),
                             [load, ("55W", theme["blue"]), ("74°C", theme["text"])])
            self.assertEqual(widget.cpu_values(*load, 0, None, theme), [load, ("0W", theme["blue"])])
            for temp, key in [(79, "text"), (80, "orange"), (89, "orange"), (90, "red"), (102, "red")]:
                self.assertEqual(widget.cpu_values(*load, None, temp, theme),
                                 [load, (f"{temp}°C", theme[key])])

    def test_light_and_dark_themes_differ(self):
        dark, light = widget.boxes(10.0, False), widget.boxes(10.0, True)
        self.assertNotEqual(dark[0][0][2], light[0][0][2])
        self.assertNotEqual(widget.THEMES[False]["bg"], widget.THEMES[True]["bg"])

    def test_is_light(self):
        self.assertFalse(widget.is_light((32, 32, 32)))
        self.assertFalse(widget.is_light((16, 48, 90)))
        self.assertTrue(widget.is_light((243, 243, 243)))

    def test_load_color_levels(self):
        for theme in widget.THEMES.values():
            self.assertEqual(theme["orange"], (255, 140, 0))
            levels = [widget.load_color(f, theme) for f in (None, 0, 0.701, 0.801, 0.901)]
            self.assertEqual(len(set(levels)), 5)
            for fraction, key in ((0, "green"), (0.199, "green"), (0.2, "green"), (0.7, "green"),
                                  (0.701, "yellow"), (0.8, "yellow"), (0.801, "orange"),
                                  (0.9, "orange"), (0.901, "red"), (1, "red")):
                self.assertEqual(widget.load_color(fraction, theme), theme[key])
        self.assertEqual(widget.boxes(150.0)[0][0][3], 1.0)
        self.assertEqual(widget.boxes(None, mem=(0.0, 0.0))[1][0][1], "--")
        self.assertEqual(widget.boxes(None, mem=(None, 1.0))[1][0][1], "--")

    def test_ram_values_do_not_have_decimal_places(self):
        total = 32 * widget.GIB
        value = widget.boxes(None, mem=(total, 11.6 * widget.GIB))[1][0][1]
        self.assertEqual(value, "20/32G")

    def test_cpu_and_ram_use_same_thresholds(self):
        total = 1000 * widget.GIB
        for percent, key in ((0, "green"), (19, "green"), (20, "green"), (70, "green"), (71, "yellow"),
                             (80, "yellow"), (81, "orange"), (90, "orange"), (91, "red")):
            with self.subTest(percent=percent):
                cpu, ram = widget.boxes(percent, mem=(total, total * (100 - percent) / 100))
                self.assertEqual(cpu[0][2], widget.THEMES[False][key])
                self.assertEqual(ram[0][2], widget.THEMES[False][key])

class ConfigTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(widget.load_config(None), widget.DEFAULTS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "c.json"
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text(json.dumps({"size": 500, "intervalSeconds": 0, "offsetX": "bad", "distro": "Debian"}))
            config = widget.load_config(path)
            self.assertEqual((config["size"], config["intervalSeconds"], config["offsetX"]), (44, 1, 0))
            self.assertNotIn("distro", config)  # khoá cũ của bản có ô hàng đợi bị bỏ qua
            path.write_text(json.dumps({"nature": False, "natureMinutes": 0, "natureFps": 500}))
            config = widget.load_config(path)
            self.assertEqual((config["nature"], config["natureMinutes"], config["natureFps"]), (False, 1, 60))
            path.write_text(json.dumps({"nature": 1, "natureMinutes": 600, "natureFps": 1}))
            config = widget.load_config(path)
            self.assertEqual((config["nature"], config["natureMinutes"], config["natureFps"]), (True, 120, 5))
            path.write_text("[1]")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text("{oops")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)


class NatureLoaderTests(unittest.TestCase):
    def test_loads_the_scene_module_next_to_the_widget(self):
        module = widget.load_nature()
        self.assertEqual(module.SCENES[0], "ocean")
        self.assertTrue(hasattr(module, "Panel"))

    def test_missing_scene_module_disables_the_scenes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(widget.load_nature(Path(directory)))


class SystemReadersTests(unittest.TestCase):
    def test_worker_dependencies_exist(self):
        # `run()` gọi các hàm này ở luồng nền; thiếu một hàm thì hai ô CPU/RAM kẹt ở "--".
        for name in ("system_cpu_times", "system_memory", "ActualFrequency", "PackagePower",
                     "PackageTemperature", "system_is_light"):
            self.assertTrue(callable(getattr(widget, name, None)), name)

    @unittest.skipUnless(__import__("sys").platform == "win32", "chỉ có trên Windows")
    def test_readers_return_real_values_on_windows(self):
        times, mem = widget.system_cpu_times(), widget.system_memory()
        self.assertEqual(len(times), 3)
        self.assertGreater(mem[0], mem[1] > 0 and 0)

    @unittest.skipUnless(__import__("sys").platform == "win32", "chỉ có trên Windows")
    def test_actual_frequency_counter_when_available(self):
        import time

        try:
            reader = widget.ActualFrequency()
        except (OSError, AttributeError):
            self.skipTest("PDH không khả dụng")
        try:
            self.assertIsNone(reader.sample())
            time.sleep(0.25)
            value = reader.sample()
            if value is None:
                self.skipTest("Windows không cung cấp bộ đếm Actual Frequency")
            self.assertGreater(value, 0)
        finally:
            reader.close()

    @unittest.skipUnless(__import__("sys").platform == "win32", "chỉ có trên Windows")
    def test_optional_pdh_sensors_on_windows(self):
        import time

        for kind in (widget.PackagePower, widget.PackageTemperature):
            with self.subTest(reader=kind.__name__):
                reader = kind()
                try:
                    self.assertIsNone(reader.sample())
                    time.sleep(0.3)
                    sample = reader.sample()
                    if sample is None:
                        self.skipTest("Không có cảm biến tương ứng")
                    self.assertGreaterEqual(sample, 0)
                    if kind is widget.PackageTemperature:
                        self.assertTrue(0 < sample <= 125)
                finally:
                    reader.close()
                self.assertIsNone(reader.sample())
