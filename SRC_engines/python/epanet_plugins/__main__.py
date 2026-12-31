"""Command line interface for the EPANET Python plugin host.

    python -m epanet_plugins run network.inp report.rpt [output.bin] \
        --plugin my_plugin.py --plugin-dir ./plugins \
        --plugin-config my_plugin.min_pressure=20

    python -m epanet_plugins list --plugin my_plugin.py

Exit codes: 0 success (EPANET warnings included), 1 usage/plugin-load
error, 2 plugin runtime error, 100 EPANET simulation error.
"""

from __future__ import annotations

import argparse
import sys

from .host import PluginError, PluginHost, collect_plugins, parse_plugin_configs
from .toolkit import EpanetError, Toolkit


def _add_plugin_args(parser):
    parser.add_argument("--plugin", action="append", default=[],
                        metavar="FILE.py",
                        help="plugin file to load (repeatable, load order "
                             "is execution order)")
    parser.add_argument("--plugin-module", action="append", default=[],
                        metavar="MODULE",
                        help="importable plugin module to load (repeatable)")
    parser.add_argument("--plugin-dir", action="append", default=[],
                        metavar="DIR",
                        help="load every *.py plugin in DIR, in filename "
                             "order (repeatable)")
    parser.add_argument("--entry-points", action="store_true",
                        help="also load plugins installed under the "
                             "'epanet.plugins' entry-point group")
    parser.add_argument("--plugin-config", action="append", default=[],
                        metavar="PLUGIN.KEY=VALUE",
                        help="set a plugin config value; VALUE is parsed "
                             "as JSON when possible (repeatable)")
    parser.add_argument("--plugin-config-file", metavar="FILE.json",
                        help='JSON file of {"plugin": {"key": value}}')
    parser.add_argument("--library", metavar="PATH",
                        help="path to the EPANET shared library "
                             "(default: $EPANET_LIBRARY or auto-detect)")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="epanet_plugins",
        description="Run EPANET with Python plugins.")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="run a simulation with plugins")
    run.add_argument("input", help="EPANET input file (.inp)")
    run.add_argument("report", help="report file to write (.rpt)")
    run.add_argument("output", nargs="?", default="",
                     help="binary output file (optional)")
    run.add_argument("--skip-quality", action="store_true",
                     help="run hydraulics only")
    run.add_argument("--skip-report", action="store_true",
                     help="do not write the formatted report")
    run.add_argument("--plugin-error-policy", choices=("fail", "continue"),
                     default="fail",
                     help="fail: abort on a plugin exception (default); "
                          "continue: disable that plugin and keep running")
    _add_plugin_args(run)

    listing = sub.add_parser(
        "list", help="load plugins and show their hooks, without running")
    _add_plugin_args(listing)
    return parser


def _load_plugins(args):
    configs = parse_plugin_configs(args.plugin_config,
                                   args.plugin_config_file)
    return collect_plugins(
        plugin_files=args.plugin,
        plugin_modules=args.plugin_module,
        plugin_dirs=args.plugin_dir,
        use_entry_points=args.entry_points,
        configs=configs,
    )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # Allow the bare form: epanet_plugins network.inp report.rpt --plugin x.py
    if argv and argv[0] not in ("run", "list", "-h", "--help"):
        argv.insert(0, "run")
    args = build_parser().parse_args(argv)
    if not args.command:
        build_parser().print_help()
        return 1

    try:
        plugins = _load_plugins(args)
    except PluginError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    if args.command == "list":
        if not plugins:
            print("no plugins loaded")
            return 0
        for plugin in plugins:
            label = plugin.name
            if plugin.version:
                label += " %s" % plugin.version
            print("%s  (%s)" % (label, plugin.source))
            if plugin.description:
                print("    %s" % plugin.description)
            print("    hooks: %s" % ", ".join(plugin.hooks_present()))
        return 0

    if not plugins:
        print("warning: no plugins specified; running plain EPANET",
              file=sys.stderr)
    try:
        probe = Toolkit(args.library)
        try:
            version = probe.version()
        finally:
            probe.delete()
    except Exception as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    print("... Running EPANET Version %d.%d.%d with %d plugin(s): %s"
          % (version + (len(plugins),
                        ", ".join(p.name for p in plugins) or "none")))

    host = PluginHost(plugins, library_path=args.library,
                      error_policy=args.plugin_error_policy)
    try:
        result = host.run(args.input, args.report, args.output,
                          run_quality=not args.skip_quality,
                          write_report=not args.skip_report)
    except PluginError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except EpanetError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 100

    if result.stopped:
        print("... EPANET stopped early: %s" % result.stop_reason)
    elif result.warning_code:
        print("... EPANET ran with warnings (code %d) - check the report."
              % result.warning_code)
    else:
        print("... EPANET ran successfully "
              "(%d hydraulic steps, %d quality steps)."
              % (result.hydraulic_steps, result.quality_steps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
