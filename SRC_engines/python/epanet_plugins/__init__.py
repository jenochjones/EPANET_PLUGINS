"""Run EPANET 2.2 simulations with Python plugins.

Quick start::

    from epanet_plugins import PluginHost, load_plugin_file

    host = PluginHost([load_plugin_file("my_plugin.py")])
    result = host.run("network.inp", "network.rpt")

See ``SRC_engines/python/README.md`` for the plugin authoring guide.
"""

from .host import (
    HOOKS,
    LoadedPlugin,
    PluginContext,
    PluginError,
    PluginHost,
    RunResult,
    StopSimulation,
    collect_plugins,
    load_entry_point_plugins,
    load_plugin_dir,
    load_plugin_file,
    load_plugin_module,
    parse_plugin_configs,
)
from .toolkit import EpanetError, Toolkit, find_library

__all__ = [
    "HOOKS",
    "EpanetError",
    "LoadedPlugin",
    "PluginContext",
    "PluginError",
    "PluginHost",
    "RunResult",
    "StopSimulation",
    "Toolkit",
    "collect_plugins",
    "find_library",
    "load_entry_point_plugins",
    "load_plugin_dir",
    "load_plugin_file",
    "load_plugin_module",
    "parse_plugin_configs",
]

__version__ = "1.0.0"
