"""Plugin discovery, lifecycle dispatch and the stepwise simulation loop.

A plugin is a Python module (or an object returned by one) defining any of
these hooks; every hook receives one :class:`PluginContext` argument::

    on_load(ctx)                network read in; may modify it before solving
    before_hydraulics(ctx)
    after_hydraulic_step(ctx)   ctx.time is the solved hydraulic time (sec)
    after_hydraulics(ctx)
    before_quality(ctx)
    after_quality_step(ctx)
    after_quality(ctx)
    before_report(ctx)
    on_finish(ctx)              called in reverse load order, always last
    on_error(ctx, error)        best-effort notification of a failure

A plugin module may be written three ways:

* plain module-level hook functions,
* a ``Plugin`` class (instantiated with no arguments), or
* a ``create_plugin(config)`` factory / ``PLUGIN`` object.

Optional metadata: ``name``/``PLUGIN_NAME``, ``version``/``PLUGIN_VERSION``,
``description``/``PLUGIN_DESCRIPTION`` attributes.

Plugins are trusted code running in-process, exactly like any other Python
extension: only load plugins you would run as scripts.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import inspect
import json
import sys
import traceback
from pathlib import Path

from .toolkit import EpanetError, Toolkit

HOOKS = (
    "on_load",
    "before_hydraulics",
    "after_hydraulic_step",
    "after_hydraulics",
    "before_quality",
    "after_quality_step",
    "after_quality",
    "before_report",
    "on_finish",
    "on_error",
)

ENTRY_POINT_GROUP = "epanet.plugins"


class PluginError(RuntimeError):
    """A plugin failed to load or raised while a hook was running."""


class StopSimulation(Exception):
    """Raise from a hook (or call ctx.request_stop) to end the run early."""


class LoadedPlugin:
    def __init__(self, name, target, source, config=None, metadata=None):
        self.name = name
        self.target = target          # module or plugin object
        self.source = source          # where it was loaded from
        self.config = dict(config or {})
        self.disabled = False
        metadata = metadata or {}
        self.version = str(
            getattr(target, "version", None)
            or getattr(target, "PLUGIN_VERSION", None)
            or metadata.get("version", "") or "")
        self.description = str(
            getattr(target, "description", None)
            or getattr(target, "PLUGIN_DESCRIPTION", None)
            or metadata.get("description", "") or "")

    def hook(self, name):
        fn = getattr(self.target, name, None)
        return fn if callable(fn) else None

    def hooks_present(self):
        return [h for h in HOOKS if self.hook(h) is not None]

    def __repr__(self):
        return "<LoadedPlugin %r from %s>" % (self.name, self.source)


class PluginContext:
    """What every hook receives: the network, the clock and shared state.

    ``ctx.epanet`` is the :class:`~epanet_plugins.toolkit.Toolkit`; the most
    common toolkit calls are also available directly on the context
    (``ctx.pressure("J1")``, ``ctx.set_link_status("P1", False)``, ...).
    ``ctx.config`` holds this plugin's own configuration dict and
    ``ctx.shared`` is a dict shared by all plugins for the whole run.
    """

    def __init__(self, toolkit, input_file, report_file, output_file, log):
        self.epanet = toolkit
        self.input_file = str(input_file)
        self.report_file = str(report_file or "")
        self.output_file = str(output_file or "")
        self.time = 0                # current simulation time, seconds
        self.phase = "load"          # load/hydraulics/quality/report/finish
        self.config = {}
        self.shared = {}
        self.plugin_name = ""        # plugin whose hook is currently running
        self._log = log
        self._stop_reason = None

    def log(self, message):
        self._log("[%s] %s" % (self.plugin_name or "plugin", message))

    def request_stop(self, reason=""):
        """Ask the host to end the simulation after the current hook."""
        self._stop_reason = reason or "stopped by plugin %s" % self.plugin_name

    @property
    def stop_requested(self):
        return self._stop_reason is not None

    @property
    def stop_reason(self):
        return self._stop_reason or ""

    def __getattr__(self, name):
        # Delegate toolkit calls (pressure, flow, node_ids, ...) to ctx.epanet.
        # __getattr__ only runs for names not found on the context itself.
        return getattr(self.__dict__["epanet"], name)


class RunResult:
    def __init__(self):
        self.warning_code = 0        # highest EPANET warning code seen (<100)
        self.hydraulic_steps = 0
        self.quality_steps = 0
        self.stopped = False
        self.stop_reason = ""
        self.plugins = []

    @property
    def ok(self):
        return True


# --- loading ---------------------------------------------------------------

def _plugin_from_module(module, source, config):
    """Turn an imported module into a LoadedPlugin, or raise PluginError."""
    target = None
    factory = getattr(module, "create_plugin", None)
    if callable(factory):
        target = factory(dict(config or {}))
    elif getattr(module, "PLUGIN", None) is not None:
        target = module.PLUGIN
    elif inspect.isclass(getattr(module, "Plugin", None)):
        target = module.Plugin()
    else:
        target = module  # module-level hook functions

    name = (getattr(target, "name", None)
            or getattr(module, "PLUGIN_NAME", None)
            or getattr(module, "name", None)
            or Path(source).stem if source else None)
    plugin = LoadedPlugin(
        str(name), target, source, config,
        metadata={
            "version": getattr(module, "PLUGIN_VERSION", ""),
            "description": getattr(module, "PLUGIN_DESCRIPTION", ""),
        })
    if not plugin.hooks_present():
        raise PluginError(
            "%s defines none of the plugin hooks (%s)"
            % (source, ", ".join(HOOKS)))
    return plugin


def load_plugin_file(path, config=None):
    path = Path(path)
    if not path.is_file():
        raise PluginError("plugin file not found: %s" % path)
    module_name = "epanet_plugin_%s" % "".join(
        ch if ch.isalnum() or ch == "_" else "_" for ch in path.stem)
    # Make sibling modules importable, so a plugin can ship helper files.
    parent = str(path.resolve().parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    if spec is None or spec.loader is None:
        raise PluginError("cannot load plugin file: %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise PluginError("plugin %s failed to load: %s" % (path, exc)) from exc
    return _plugin_from_module(module, str(path), config)


def load_plugin_module(name, config=None):
    """Load an importable module (e.g. an installed plugin package)."""
    try:
        module = importlib.import_module(name)
    except Exception as exc:
        raise PluginError("plugin module %r failed to load: %s"
                          % (name, exc)) from exc
    return _plugin_from_module(module, "module:%s" % name, config)


def load_plugin_dir(directory, configs=None):
    """Load every ``*.py`` plugin in a directory, in filename order.

    Files starting with ``_`` are treated as helpers and skipped.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise PluginError("plugin directory not found: %s" % directory)
    plugins = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        plugins.append(load_plugin_file(path, (configs or {}).get(path.stem)))
    return plugins


def load_entry_point_plugins(configs=None):
    """Load plugins installed by other packages under ``epanet.plugins``."""
    plugins = []
    try:
        entry_points = importlib.metadata.entry_points(group=ENTRY_POINT_GROUP)
    except TypeError:  # very old importlib.metadata
        entry_points = importlib.metadata.entry_points().get(
            ENTRY_POINT_GROUP, [])
    for entry_point in sorted(entry_points, key=lambda ep: ep.name):
        try:
            loaded = entry_point.load()
        except Exception as exc:
            raise PluginError("entry-point plugin %r failed to load: %s"
                              % (entry_point.name, exc)) from exc
        config = (configs or {}).get(entry_point.name)
        if inspect.ismodule(loaded):
            plugin = _plugin_from_module(loaded, "entry-point:%s"
                                         % entry_point.name, config)
        elif callable(loaded) and not any(
                callable(getattr(loaded, h, None)) for h in HOOKS):
            plugin = LoadedPlugin(entry_point.name, loaded(dict(config or {})),
                                  "entry-point:%s" % entry_point.name, config)
        else:
            plugin = LoadedPlugin(entry_point.name, loaded,
                                  "entry-point:%s" % entry_point.name, config)
        if not plugin.hooks_present():
            raise PluginError(
                "entry-point plugin %r defines none of the plugin hooks"
                % entry_point.name)
        plugins.append(plugin)
    return plugins


def collect_plugins(plugin_files=(), plugin_modules=(), plugin_dirs=(),
                    use_entry_points=False, configs=None):
    """Load plugins from all requested sources, preserving load order.

    ``configs`` maps plugin name (or file stem) to its config dict.  A config
    keyed by file stem is applied at load time; one keyed by the plugin's
    declared name is applied afterwards.
    """
    configs = configs or {}
    plugins = []
    for path in plugin_files:
        plugins.append(load_plugin_file(path, configs.get(Path(path).stem)))
    for name in plugin_modules:
        plugins.append(load_plugin_module(name, configs.get(name)))
    for directory in plugin_dirs:
        plugins.extend(load_plugin_dir(directory, configs))
    if use_entry_points:
        plugins.extend(load_entry_point_plugins(configs))
    for plugin in plugins:
        if plugin.name in configs:
            plugin.config = dict(configs[plugin.name])
    return plugins


def parse_config_value(text):
    """Parse a --plugin-config value: JSON if it parses, else the raw string."""
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


def parse_plugin_configs(items, config_file=None):
    """Build {plugin_name: {key: value}} from CLI items and/or a JSON file.

    CLI item form: ``plugin.key=value`` (value parsed as JSON when possible,
    so ``min_pressure=20``, ``enabled=true`` and ``nodes=["J1"]`` all work).
    The JSON file form is ``{"plugin": {"key": value, ...}, ...}``.
    """
    configs = {}
    if config_file:
        with open(config_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise PluginError("plugin config file must contain a JSON object")
        for name, values in data.items():
            if not isinstance(values, dict):
                raise PluginError(
                    "plugin config for %r must be a JSON object" % name)
            configs[name] = dict(values)
    for item in items or ():
        head, sep, value = item.partition("=")
        plugin, dot, key = head.partition(".")
        if not sep or not dot or not plugin or not key:
            raise PluginError(
                "invalid --plugin-config %r (expected plugin.key=value)" % item)
        configs.setdefault(plugin, {})[key] = parse_config_value(value)
    return configs


# --- running ---------------------------------------------------------------

class PluginHost:
    """Runs one EPANET simulation, calling plugin hooks along the way."""

    def __init__(self, plugins, library_path=None, error_policy="fail",
                 log=None):
        if error_policy not in ("fail", "continue"):
            raise ValueError("error_policy must be 'fail' or 'continue'")
        self.plugins = list(plugins)
        self.library_path = library_path
        self.error_policy = error_policy
        self.log = log or (lambda message: print(message, flush=True))

    def _dispatch(self, ctx, hook, reverse=False, error=None):
        plugins = reversed(self.plugins) if reverse else self.plugins
        for plugin in plugins:
            if plugin.disabled:
                continue
            fn = plugin.hook(hook)
            if fn is None:
                continue
            ctx.plugin_name = plugin.name
            ctx.config = plugin.config
            try:
                if hook == "on_error":
                    fn(ctx, error)
                else:
                    fn(ctx)
            except StopSimulation as stop:
                ctx.request_stop(str(stop) or
                                 "stopped by plugin %s" % plugin.name)
            except Exception as exc:
                if hook == "on_error":
                    self.log("[%s] on_error hook failed: %s"
                             % (plugin.name, exc))
                    continue
                wrapped = PluginError(
                    "plugin %r raised in %s: %s" % (plugin.name, hook, exc))
                if self.error_policy == "continue":
                    plugin.disabled = True
                    self.log("%s\n%s(plugin disabled for the rest of the run)"
                             % (wrapped, traceback.format_exc()))
                else:
                    raise wrapped from exc
            finally:
                ctx.plugin_name = ""
                ctx.config = {}

    def run(self, input_file, report_file="", output_file="",
            run_quality=True, write_report=True):
        result = RunResult()
        result.plugins = [p.name for p in self.plugins]
        toolkit = Toolkit(self.library_path)
        ctx = PluginContext(toolkit, input_file, report_file, output_file,
                            self.log)
        failure = None
        try:
            result.warning_code = max(
                result.warning_code,
                toolkit.open(input_file, report_file, output_file))
            ctx.phase = "load"
            self._dispatch(ctx, "on_load")

            if not ctx.stop_requested:
                self._run_hydraulics(ctx, toolkit, result)
            if run_quality and not ctx.stop_requested:
                self._run_quality(ctx, toolkit, result)
            elif write_report and not ctx.stop_requested:
                # EN_report needs saved results; without a quality run
                # they must be transferred with EN_saveH first.
                result.warning_code = max(result.warning_code,
                                          toolkit.save_hydraulics())
            if write_report and not ctx.stop_requested:
                ctx.phase = "report"
                self._dispatch(ctx, "before_report")
                if not ctx.stop_requested:
                    result.warning_code = max(result.warning_code,
                                              toolkit.report())
        except (PluginError, EpanetError) as exc:
            failure = exc
        finally:
            result.stopped = ctx.stop_requested
            result.stop_reason = ctx.stop_reason
            ctx.phase = "finish"
            if failure is not None:
                self._dispatch(ctx, "on_error", reverse=True, error=failure)
            # on_finish always runs (reverse order) so plugins can flush
            # files, even after an error or an early stop.
            try:
                self._dispatch(ctx, "on_finish", reverse=True)
            except PluginError as exc:
                if failure is None:
                    failure = exc
                else:
                    self.log(str(exc))
            toolkit.delete()
        if failure is not None:
            raise failure
        return result

    def _run_hydraulics(self, ctx, toolkit, result):
        ctx.phase = "hydraulics"
        self._dispatch(ctx, "before_hydraulics")
        if ctx.stop_requested:
            return
        toolkit.open_hydraulics()
        try:
            result.warning_code = max(result.warning_code,
                                      toolkit.init_hydraulics(save=True))
            while True:
                ctx.time, code = toolkit.run_hydraulics_step()
                result.warning_code = max(result.warning_code, code)
                result.hydraulic_steps += 1
                self._dispatch(ctx, "after_hydraulic_step")
                tstep, code = toolkit.next_hydraulics_step()
                result.warning_code = max(result.warning_code, code)
                if tstep <= 0 or ctx.stop_requested:
                    break
        finally:
            toolkit.close_hydraulics()
        if not ctx.stop_requested:
            self._dispatch(ctx, "after_hydraulics")

    def _run_quality(self, ctx, toolkit, result):
        ctx.phase = "quality"
        self._dispatch(ctx, "before_quality")
        if ctx.stop_requested:
            return
        toolkit.open_quality()
        try:
            result.warning_code = max(result.warning_code,
                                      toolkit.init_quality(save=True))
            while True:
                ctx.time, code = toolkit.run_quality_step()
                result.warning_code = max(result.warning_code, code)
                result.quality_steps += 1
                self._dispatch(ctx, "after_quality_step")
                tstep, code = toolkit.next_quality_step()
                result.warning_code = max(result.warning_code, code)
                if tstep <= 0 or ctx.stop_requested:
                    break
        finally:
            toolkit.close_quality()
        if not ctx.stop_requested:
            self._dispatch(ctx, "after_quality")
