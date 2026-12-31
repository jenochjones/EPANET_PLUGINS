"""Example plugin: log pressures and flows to a CSV file every step.

    runepanet network.inp network.rpt --plugin csv_logger.py \
        --plugin-config csv_logger.path=results.csv

Config:
    path   CSV file to write (default "epanet_results.csv")
    nodes  node IDs to log pressures for (default: all nodes)
    links  link IDs to log flows for (default: all links)
"""

import csv

PLUGIN_NAME = "csv_logger"
PLUGIN_VERSION = "1.0"
PLUGIN_DESCRIPTION = "Write node pressures and link flows to a CSV file."


class Plugin:
    """Class-based plugin: state lives on the instance."""

    def __init__(self):
        self._file = None
        self._writer = None
        self._nodes = []
        self._links = []
        self._rows = 0

    def on_load(self, ctx):
        self._nodes = ctx.config.get("nodes") or ctx.node_ids()
        self._links = ctx.config.get("links") or ctx.link_ids()
        path = ctx.config.get("path", "epanet_results.csv")
        self._file = open(path, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(
            ["time_s"]
            + ["pressure_%s" % n for n in self._nodes]
            + ["flow_%s" % link for link in self._links])
        ctx.log("logging %d node(s) and %d link(s) to %s"
                % (len(self._nodes), len(self._links), path))

    def after_hydraulic_step(self, ctx):
        if self._writer is None:
            return
        self._writer.writerow(
            [ctx.time]
            + ["%.4f" % ctx.pressure(n) for n in self._nodes]
            + ["%.4f" % ctx.flow(link) for link in self._links])
        self._rows += 1

    def on_finish(self, ctx):
        if self._file is not None:
            self._file.close()
            self._file = None
            self._writer = None
            ctx.log("wrote %d row(s)" % self._rows)
