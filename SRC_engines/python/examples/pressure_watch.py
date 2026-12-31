"""Example plugin: warn when junction pressure drops too low.

    runepanet network.inp network.rpt --plugin pressure_watch.py \
        --plugin-config pressure_watch.min_pressure=30

Config:
    min_pressure  pressure threshold in network units (default 20)
    nodes         list of node IDs to watch (default: every junction)
"""

PLUGIN_NAME = "pressure_watch"
PLUGIN_VERSION = "1.0"
PLUGIN_DESCRIPTION = "Warn when junction pressure drops below a threshold."

_state = {"nodes": [], "lowest": {}, "warned": set()}


def on_load(ctx):
    _state["nodes"] = ctx.config.get("nodes") or [
        node_id for node_id in ctx.node_ids()
        if ctx.node_type(node_id) == 0  # 0 = junction
    ]
    ctx.log("watching %d junction(s), min pressure %s"
            % (len(_state["nodes"]), ctx.config.get("min_pressure", 20)))


def after_hydraulic_step(ctx):
    threshold = float(ctx.config.get("min_pressure", 20))
    for node_id in _state["nodes"]:
        pressure = ctx.pressure(node_id)
        lowest = _state["lowest"].get(node_id)
        if lowest is None or pressure < lowest[0]:
            _state["lowest"][node_id] = (pressure, ctx.time)
        if pressure < threshold and node_id not in _state["warned"]:
            _state["warned"].add(node_id)
            ctx.log("node %s pressure %.2f below %.2f at t=%ds"
                    % (node_id, pressure, threshold, ctx.time))


def before_report(ctx):
    ctx.write_report_line("")
    ctx.write_report_line("Pressure watch (lowest pressure per junction):")
    for node_id in _state["nodes"]:
        pressure, when = _state["lowest"].get(node_id, (float("nan"), 0))
        ctx.write_report_line("  node %-10s %.2f at t=%ds"
                              % (node_id, pressure, when))


def on_finish(ctx):
    if _state["lowest"]:
        node_id, (pressure, when) = min(
            _state["lowest"].items(), key=lambda item: item[1][0])
        ctx.log("lowest junction pressure %.2f at node %s, t=%ds"
                % (pressure, node_id, when))
