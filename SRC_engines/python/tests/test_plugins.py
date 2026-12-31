"""Tests for the EPANET Python plugin host.

Run from the repository root after building EPANET:

    PYTHONPATH=SRC_engines/python python3 -m unittest discover \
        -s SRC_engines/python/tests -v

Integration tests use User_Manual/docs/tutorial.inp and are skipped when
the EPANET shared library has not been built yet.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from epanet_plugins import (  # noqa: E402
    PluginError,
    PluginHost,
    collect_plugins,
    find_library,
    load_plugin_dir,
    load_plugin_file,
    parse_plugin_configs,
)
from epanet_plugins.__main__ import main as cli_main  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
TUTORIAL = REPO_ROOT / "User_Manual" / "docs" / "tutorial.inp"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

try:
    find_library()
    HAVE_LIBRARY = True
except FileNotFoundError:
    HAVE_LIBRARY = False


def write_plugin(directory, name, source):
    path = Path(directory) / name
    path.write_text(source, encoding="utf-8")
    return path


class ConfigParsingTest(unittest.TestCase):
    def test_cli_values_are_json_typed(self):
        configs = parse_plugin_configs([
            "watch.min_pressure=30",
            "watch.enabled=true",
            'watch.nodes=["J1", "J2"]',
            "watch.label=hello",
        ])
        self.assertEqual(configs["watch"], {
            "min_pressure": 30,
            "enabled": True,
            "nodes": ["J1", "J2"],
            "label": "hello",
        })

    def test_config_file_and_cli_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"watch": {"min_pressure": 10}}))
            configs = parse_plugin_configs(
                ["watch.min_pressure=25"], str(path))
        self.assertEqual(configs["watch"]["min_pressure"], 25)

    def test_invalid_config_item(self):
        with self.assertRaises(PluginError):
            parse_plugin_configs(["no-equals-sign"])


class LoadingTest(unittest.TestCase):
    def test_module_level_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plugin(tmp, "rec.py", """
PLUGIN_NAME = "recorder"
PLUGIN_VERSION = "2.0"
def on_load(ctx): pass
def after_hydraulic_step(ctx): pass
""")
            plugin = load_plugin_file(path)
        self.assertEqual(plugin.name, "recorder")
        self.assertEqual(plugin.version, "2.0")
        self.assertEqual(plugin.hooks_present(),
                         ["on_load", "after_hydraulic_step"])

    def test_plugin_class_and_factory(self):
        with tempfile.TemporaryDirectory() as tmp:
            class_path = write_plugin(tmp, "cls.py", """
class Plugin:
    def on_load(self, ctx): pass
""")
            factory_path = write_plugin(tmp, "fac.py", """
def create_plugin(config):
    class P:
        name = "from_factory"
        def on_load(self, ctx): self.seen = config
    return P()
""")
            self.assertEqual(load_plugin_file(class_path).name, "cls")
            plugin = load_plugin_file(factory_path, {"x": 1})
            self.assertEqual(plugin.name, "from_factory")
            self.assertEqual(plugin.config, {"x": 1})

    def test_plugin_without_hooks_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_plugin(tmp, "empty.py", "VALUE = 1\n")
            with self.assertRaises(PluginError):
                load_plugin_file(path)

    def test_missing_plugin_file(self):
        with self.assertRaises(PluginError):
            load_plugin_file("/nonexistent/plugin.py")

    def test_plugin_dir_skips_helpers_and_sorts(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_plugin(tmp, "_helper.py", "def on_load(ctx): pass\n")
            write_plugin(tmp, "b_plugin.py", "def on_load(ctx): pass\n")
            write_plugin(tmp, "a_plugin.py", "def on_load(ctx): pass\n")
            plugins = load_plugin_dir(tmp)
        self.assertEqual([p.name for p in plugins],
                         ["a_plugin", "b_plugin"])

    def test_examples_load(self):
        plugins = collect_plugins(plugin_files=[
            str(EXAMPLES / "pressure_watch.py"),
            str(EXAMPLES / "csv_logger.py"),
            str(EXAMPLES / "pump_control.py"),
        ])
        self.assertEqual([p.name for p in plugins],
                         ["pressure_watch", "csv_logger", "pump_control"])
        for plugin in plugins:
            self.assertTrue(plugin.version, plugin.name)
            self.assertTrue(plugin.description, plugin.name)


@unittest.skipUnless(HAVE_LIBRARY and TUTORIAL.is_file(),
                     "EPANET shared library / tutorial network not available")
class IntegrationTest(unittest.TestCase):
    def run_host(self, plugins, tmp, **kwargs):
        host = PluginHost(plugins, log=lambda message: None,
                          **{k: v for k, v in kwargs.items()
                             if k == "error_policy"})
        return host.run(str(TUTORIAL), str(Path(tmp) / "out.rpt"),
                        str(Path(tmp) / "out.bin"),
                        **{k: v for k, v in kwargs.items()
                           if k != "error_policy"})

    def test_hooks_fire_in_order_and_see_results(self):
        events = []

        class Recorder:
            name = "recorder"

            def on_load(self, ctx):
                events.append(("load", ctx.node_count(), ctx.link_count()))

            def after_hydraulic_step(self, ctx):
                events.append(("hyd", ctx.time, ctx.pressure("3")))

            def after_quality_step(self, ctx):
                events.append(("qual", ctx.time, ctx.quality("3")))

            def on_finish(self, ctx):
                events.append(("finish",))

        from epanet_plugins.host import LoadedPlugin
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_host(
                [LoadedPlugin("recorder", Recorder(), "test")], tmp)
            self.assertTrue((Path(tmp) / "out.rpt").is_file())
            self.assertTrue((Path(tmp) / "out.bin").is_file())

        self.assertEqual(events[0], ("load", 7, 7))
        self.assertEqual(events[-1], ("finish",))
        hyd = [e for e in events if e[0] == "hyd"]
        qual = [e for e in events if e[0] == "qual"]
        self.assertEqual(result.hydraulic_steps, len(hyd))
        self.assertEqual(result.quality_steps, len(qual))
        self.assertEqual(hyd[0][1], 0)
        self.assertEqual(hyd[-1][1], 24 * 3600)
        self.assertGreater(hyd[0][2], 0)  # a real pressure at node 3
        # All hydraulic steps happen before any quality step.
        self.assertLess(events.index(hyd[-1]), events.index(qual[0]))

    def test_plugin_can_control_the_network(self):
        # The pump_control example must actually switch the tutorial pump.
        with tempfile.TemporaryDirectory() as tmp:
            plugin = load_plugin_file(EXAMPLES / "pump_control.py")
            result = self.run_host([plugin], tmp)
        self.assertGreaterEqual(plugin.target.switches, 2)
        self.assertGreater(result.hydraulic_steps, 0)

    def test_config_reaches_plugin(self):
        seen = {}

        class Probe:
            name = "probe"

            def on_load(self, ctx):
                seen.update(ctx.config)

        from epanet_plugins.host import LoadedPlugin
        with tempfile.TemporaryDirectory() as tmp:
            self.run_host([LoadedPlugin("probe", Probe(), "test",
                                        {"min_pressure": 42})], tmp)
        self.assertEqual(seen, {"min_pressure": 42})

    def test_request_stop_ends_run_early(self):
        class Stopper:
            name = "stopper"
            steps = 0

            def after_hydraulic_step(self, ctx):
                self.steps += 1
                if ctx.time >= 3600:
                    ctx.request_stop("enough")

        from epanet_plugins.host import LoadedPlugin
        stopper = Stopper()
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_host(
                [LoadedPlugin("stopper", stopper, "test")], tmp)
        self.assertTrue(result.stopped)
        self.assertEqual(result.stop_reason, "enough")
        self.assertLess(result.hydraulic_steps, 25)
        self.assertEqual(result.quality_steps, 0)

    def test_plugin_error_fails_by_default(self):
        class Boom:
            name = "boom"

            def after_hydraulic_step(self, ctx):
                raise RuntimeError("kaboom")

        from epanet_plugins.host import LoadedPlugin
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PluginError):
                self.run_host([LoadedPlugin("boom", Boom(), "test")], tmp)

    def test_plugin_error_continue_policy_disables_plugin(self):
        calls = []

        class Boom:
            name = "boom"

            def after_hydraulic_step(self, ctx):
                calls.append(ctx.time)
                raise RuntimeError("kaboom")

        from epanet_plugins.host import LoadedPlugin
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_host(
                [LoadedPlugin("boom", Boom(), "test")], tmp,
                error_policy="continue")
        self.assertEqual(len(calls), 1)  # disabled after first failure
        self.assertGreater(result.hydraulic_steps, 1)

    def test_skip_quality_still_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugin = load_plugin_file(EXAMPLES / "pressure_watch.py")
            result = self.run_host([plugin], tmp, run_quality=False)
            report = (Path(tmp) / "out.rpt").read_text(
                encoding="utf-8", errors="replace")
        self.assertEqual(result.quality_steps, 0)
        self.assertIn("Pressure watch", report)

    def test_csv_logger_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "results.csv"
            plugin = load_plugin_file(EXAMPLES / "csv_logger.py",
                                      {"path": str(csv_path)})
            self.run_host([plugin], tmp)
            lines = csv_path.read_text().strip().splitlines()
        self.assertTrue(lines[0].startswith("time_s,pressure_"))
        self.assertGreater(len(lines), 10)

    def test_cli_run_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "cli.rpt"
            code = cli_main([
                "run", str(TUTORIAL), str(report),
                "--plugin", str(EXAMPLES / "pressure_watch.py"),
                "--plugin-config", "pressure_watch.min_pressure=70",
            ])
            self.assertEqual(code, 0)
            self.assertTrue(report.is_file())
        self.assertEqual(cli_main(
            ["list", "--plugin", str(EXAMPLES / "pressure_watch.py")]), 0)
        self.assertEqual(cli_main(
            ["run", str(TUTORIAL), "/tmp/x.rpt",
             "--plugin", "/nonexistent.py"]), 1)


if __name__ == "__main__":
    unittest.main()
