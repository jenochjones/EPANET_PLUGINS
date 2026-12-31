# EPANET Python plugins

EPANET can run with Python plugins that observe a simulation as it runs,
log or export results, and change the network mid-run (close a pump, change
a demand, adjust an option, ...). Plugins hook into a stepwise run of the
EPANET toolkit (`EN_openH/EN_runH/EN_nextH`, then the quality equivalent),
so they see every hydraulic and water-quality step, not just the final
report.

Requires Python 3.9+ and a built EPANET shared library (`libepanet2.so` /
`.dylib` / `epanet2.dll`). No third-party Python packages are needed.

> Plugins are trusted code running in-process, like any Python extension.
> Only load plugins you would run as scripts.

## Running with plugins

After building and installing EPANET (see below), the normal command line
gains plugin options:

```sh
runepanet network.inp network.rpt output.bin \
    --plugin my_plugin.py \
    --plugin-config my_plugin.min_pressure=20
```

The same thing through Python directly:

```sh
PYTHONPATH=SRC_engines/python python3 -m epanet_plugins run \
    network.inp network.rpt --plugin my_plugin.py
```

Other ways to supply plugins (all repeatable, load order is execution
order):

| Option | Meaning |
| --- | --- |
| `--plugin FILE.py` | load one plugin file |
| `--plugin-dir DIR` | load every `*.py` in DIR, in filename order (`_*.py` files are helpers and are skipped) |
| `--plugin-module MODULE` | load an importable module/package |
| `--entry-points` | load plugins other packages installed under the `epanet.plugins` entry-point group |
| `--plugin-config PLUGIN.KEY=VALUE` | set one config value (VALUE is parsed as JSON when possible) |
| `--plugin-config-file FILE.json` | `{"plugin": {"key": value}}` config for several plugins |
| `--skip-quality` / `--skip-report` | hydraulics only / no formatted report |
| `--plugin-error-policy continue` | disable a plugin that raises instead of aborting the run (default: `fail`) |
| `--library PATH` | EPANET shared library to use (or set `EPANET_LIBRARY`) |

Inspect what a plugin provides without running a simulation:

```sh
python3 -m epanet_plugins list --plugin my_plugin.py
```

Exit codes: `0` success (EPANET warnings included), `1` usage or
plugin-load error, `2` plugin runtime error, `100` EPANET simulation error.

## Writing a plugin

The smallest plugin is a file with hook functions:

```python
PLUGIN_NAME = "low_pressure"
PLUGIN_VERSION = "1.0"
PLUGIN_DESCRIPTION = "Warn about low pressure."

def after_hydraulic_step(ctx):
    for node_id in ctx.node_ids():
        if ctx.node_type(node_id) == 0 and ctx.pressure(node_id) < 20:
            ctx.log("t=%ds node %s pressure %.1f"
                    % (ctx.time, node_id, ctx.pressure(node_id)))
```

Three shapes are supported:

1. **Module-level hook functions** (above). Keep state in module globals.
2. **A `Plugin` class** — instantiated with no arguments; state lives on
   the instance. See `examples/csv_logger.py`.
3. **A `create_plugin(config)` factory** (or a `PLUGIN` object) — receives
   the plugin's config dict at load time. See `examples/pump_control.py`.

### Hooks

Every hook takes one `ctx` argument (`on_error` also gets the exception).
Define only the ones you need.

| Hook | When |
| --- | --- |
| `on_load(ctx)` | input file read; the network can still be modified before solving |
| `before_hydraulics(ctx)` | just before the hydraulic solver opens |
| `after_hydraulic_step(ctx)` | after each hydraulic solution; `ctx.time` is that solution's time in seconds. Changes made here (link status/setting, demands, options) take effect from the next step |
| `after_hydraulics(ctx)` | hydraulic run finished |
| `before_quality(ctx)` | just before the quality solver opens |
| `after_quality_step(ctx)` | after each quality step |
| `after_quality(ctx)` | quality run finished |
| `before_report(ctx)` | before the report is written; `ctx.write_report_line(...)` adds lines to it |
| `on_finish(ctx)` | always last, in reverse load order, even after an error or early stop — flush/close files here |
| `on_error(ctx, error)` | a plugin or EPANET error occurred (best effort) |

Raise `epanet_plugins.StopSimulation` from a hook, or call
`ctx.request_stop("reason")`, to end the run early and gracefully
(`on_finish` still runs; quality/report are skipped if not yet done).

### The context object

`ctx` carries the run state and delegates to the toolkit wrapper, so most
calls are available directly:

- `ctx.time` — current simulation time, seconds; `ctx.phase` —
  `load`/`hydraulics`/`quality`/`report`/`finish`
- `ctx.input_file`, `ctx.report_file`, `ctx.output_file`
- `ctx.config` — this plugin's config dict; `ctx.shared` — a dict shared
  by all plugins for the run; `ctx.log(msg)` — prefixed console output
- Network reads: `node_ids()`, `link_ids()`, `node_count()`,
  `link_count()`, `node_type(id)`, `link_type(id)`
- Values by ID or 1-based index, property by name or code:
  `get_node_value("J1", "pressure")`, `set_node_value("J1", "basedemand", 100)`,
  `get_link_value("P1", "flow")`, `set_link_value("P1", "roughness", 120)`
  (property names are the `EN_*` constants from `epanet2_enums.h`,
  lower-cased, with or without the `EN_` prefix)
- Shortcuts: `pressure()`, `head()`, `demand()`, `quality()`,
  `tank_level()` (current level — note `EN_TANKLEVEL` itself is the
  *initial* level), `flow()`, `link_status()`, `set_link_status(id, open)`,
  `link_setting()`, `set_link_setting(id, value)`
- `get_option()/set_option()`, `get_time_param()/set_time_param()`,
  `write_report_line(text)`, `save_input_file(path)`
- Escape hatch: `ctx.epanet` is the toolkit wrapper; `ctx.epanet.library`
  is the raw `ctypes.CDLL` and `ctx.epanet.project` the `EN_Project`
  handle, so any other `EN_*` function can be called directly.

Units are whatever the network uses (the input file's flow units decide
US-customary vs metric), exactly as with the C toolkit.

### Configuration

```sh
runepanet net.inp net.rpt --plugin watch.py \
    --plugin-config watch.min_pressure=30 \
    --plugin-config 'watch.nodes=["J1", "J2"]'
```

Values are parsed as JSON when possible (`30`, `true`, `["J1"]`), otherwise
kept as strings. Or use `--plugin-config-file`:

```json
{"watch": {"min_pressure": 30, "nodes": ["J1", "J2"]}}
```

The plugin name in config is the plugin's declared name, or its file stem.

### Packaging a plugin for others

A plugin can be an installable Python package that registers an entry
point, so users just pass `--entry-points`:

```toml
[project.entry-points."epanet.plugins"]
my_plugin = "my_package.plugin"        # module with hooks, or
# my_plugin = "my_package.plugin:create_plugin"
```

## Examples

In `examples/`:

- `pressure_watch.py` — module-level hooks; warns on low junction pressure
  and adds a lowest-pressure summary to the report.
- `csv_logger.py` — `Plugin` class; writes pressures/flows to CSV each step.
- `pump_control.py` — `create_plugin` factory; switches a pump on/off from
  a tank level. Defaults match `User_Manual/docs/tutorial.inp`.

Try them against the tutorial network:

```sh
runepanet User_Manual/docs/tutorial.inp tutorial.rpt \
    --plugin SRC_engines/python/examples/pressure_watch.py \
    --plugin SRC_engines/python/examples/pump_control.py
```

## Building / installing

```sh
cmake -S SRC_engines -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
cmake --install build          # installs to build/install by default
build/install/bin/runepanet network.inp network.rpt --plugin my_plugin.py
```

CMake option `EPANET_ENABLE_PYTHON_PLUGINS` (default `ON`) controls whether
the Python package and examples are installed (to
`share/epanet/python/`) and whether `runepanet` accepts the plugin options
above. When plugin options are present, `runepanet` hands the run to the
Python plugin host; without them it runs exactly as before. The Python
interpreter is `python3` on `PATH`, overridable with `EPANET_PYTHON`; the
host package is found relative to the executable, or via
`EPANET_PLUGIN_PYTHONPATH` / `PYTHONPATH`.

Running from a build tree without installing also works: the host finds
`build/src/solver/libepanet2.*` automatically when `PYTHONPATH` points at
`SRC_engines/python`.

## Tests

```sh
PYTHONPATH=SRC_engines/python python3 -m unittest discover \
    -s SRC_engines/python/tests -v
```

Integration tests use the tutorial network and are skipped if the EPANET
shared library has not been built yet.
