"""Example plugin: switch a pump on/off from a tank level (hysteresis).

    runepanet network.inp network.rpt --plugin pump_control.py \
        --plugin-config pump_control.pump=P1 \
        --plugin-config pump_control.tank=T1 \
        --plugin-config pump_control.low_level=6 \
        --plugin-config pump_control.high_level=10

Defaults match the tutorial network in User_Manual/docs/tutorial.inp
(pump "7" filling tank "7").  A status change made in
after_hydraulic_step takes effect from the next hydraulic step.
"""

PLUGIN_NAME = "pump_control"
PLUGIN_VERSION = "1.0"
PLUGIN_DESCRIPTION = "Control a pump from a tank level with hysteresis."


def create_plugin(config):
    return PumpControl(config)


class PumpControl:
    name = "pump_control"
    version = "1.0"
    description = PLUGIN_DESCRIPTION

    def __init__(self, config):
        self.pump = str(config.get("pump", "7"))
        self.tank = str(config.get("tank", "7"))
        self.low = float(config.get("low_level", 6))
        self.high = float(config.get("high_level", 10))
        self.enabled = False
        self.switches = 0

    def on_load(self, ctx):
        if self.pump not in ctx.link_ids() or self.tank not in ctx.node_ids():
            ctx.log("pump %r or tank %r not in this network; disabled"
                    % (self.pump, self.tank))
            return
        self.enabled = True
        ctx.log("pump %s on at tank %s level <= %.2f, off at >= %.2f"
                % (self.pump, self.tank, self.low, self.high))

    def after_hydraulic_step(self, ctx):
        if not self.enabled:
            return
        level = ctx.tank_level(self.tank)
        is_open = ctx.link_status(self.pump) == 1
        if level <= self.low and not is_open:
            ctx.set_link_status(self.pump, True)
            self.switches += 1
            ctx.log("t=%ds tank %s level %.2f: pump %s ON"
                    % (ctx.time, self.tank, level, self.pump))
        elif level >= self.high and is_open:
            ctx.set_link_status(self.pump, False)
            self.switches += 1
            ctx.log("t=%ds tank %s level %.2f: pump %s OFF"
                    % (ctx.time, self.tank, level, self.pump))

    def on_finish(self, ctx):
        if self.enabled:
            ctx.log("switched pump %s %d time(s)" % (self.pump, self.switches))
