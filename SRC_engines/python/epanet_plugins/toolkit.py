"""Thin ctypes wrapper around the EPANET 2.2 toolkit (``epanet2_2.h``).

Only the calls the plugin host and typical plugins need are wrapped with a
friendly Python API.  The raw ``ctypes.CDLL`` handle and project pointer are
exposed (``Toolkit.library`` / ``Toolkit.project``) so a plugin can call any
other ``EN_*`` function directly when it needs to.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from pathlib import Path

# --- Enum values, copied from include/epanet2_enums.h -----------------------
# Kept as plain dicts so plugins can pass either the integer code, the C name
# ("EN_PRESSURE") or the friendly name ("pressure").

NODE_PROPERTIES = {
    "elevation": 0, "basedemand": 1, "pattern": 2, "emitter": 3,
    "initqual": 4, "sourcequal": 5, "sourcepat": 6, "sourcetype": 7,
    "tanklevel": 8, "demand": 9, "head": 10, "pressure": 11,
    "quality": 12, "sourcemass": 13, "initvolume": 14, "mixmodel": 15,
    "mixzonevol": 16, "tankdiam": 17, "minvolume": 18, "volcurve": 19,
    "minlevel": 20, "maxlevel": 21, "mixfraction": 22, "tank_kbulk": 23,
    "tankvolume": 24, "maxvolume": 25, "canoverflow": 26,
    "demanddeficit": 27,
}

LINK_PROPERTIES = {
    "diameter": 0, "length": 1, "roughness": 2, "minorloss": 3,
    "initstatus": 4, "initsetting": 5, "kbulk": 6, "kwall": 7,
    "flow": 8, "velocity": 9, "headloss": 10, "status": 11,
    "setting": 12, "energy": 13, "linkqual": 14, "linkpattern": 15,
    "pump_state": 16, "pump_effic": 17, "pump_power": 18,
    "pump_hcurve": 19, "pump_ecurve": 20, "pump_ecost": 21,
    "pump_epat": 22,
}

TIME_PARAMETERS = {
    "duration": 0, "hydstep": 1, "qualstep": 2, "patternstep": 3,
    "patternstart": 4, "reportstep": 5, "reportstart": 6, "rulestep": 7,
    "statistic": 8, "periods": 9, "starttime": 10, "htime": 11,
    "qtime": 12, "haltflag": 13, "nextevent": 14, "nexteventtank": 15,
}

OPTIONS = {
    "trials": 0, "accuracy": 1, "tolerance": 2, "emitexpon": 3,
    "demandmult": 4, "headerror": 5, "flowchange": 6, "headlossform": 7,
    "globaleffic": 8, "globalprice": 9, "globalpattern": 10,
    "demandcharge": 11, "sp_gravity": 12, "sp_viscos": 13,
    "unbalanced": 14, "checkfreq": 15, "maxcheck": 16, "damplimit": 17,
    "sp_diffus": 18, "bulkorder": 19, "wallorder": 20, "tankorder": 21,
    "concenlimit": 22,
}

COUNT_TYPES = {
    "nodecount": 0, "tankcount": 1, "linkcount": 2, "patcount": 3,
    "curvecount": 4, "controlcount": 5, "rulecount": 6,
}

EN_CLOSED = 0
EN_OPEN = 1
EN_NOSAVE = 0
EN_SAVE = 1

_LIBRARY_NAMES = {
    "win32": ("epanet2.dll", "libepanet2.dll"),
    "darwin": ("libepanet2.dylib", "libepanet2.so"),
}
_DEFAULT_LIBRARY_NAMES = ("libepanet2.so", "libepanet2.dylib")


class EpanetError(RuntimeError):
    """An EPANET toolkit call returned an error code (>= 100)."""

    def __init__(self, code, message="", function=""):
        self.code = code
        self.function = function
        text = message or "EPANET error %d" % code
        if function:
            text = "%s failed: %s (code %d)" % (function, text, code)
        super().__init__(text)


def _resolve(table, value, what):
    if isinstance(value, int):
        return value
    key = str(value).strip().lower()
    if key.startswith("en_"):
        key = key[3:]
    if key in table:
        return table[key]
    raise ValueError(
        "unknown %s %r (expected one of: %s)"
        % (what, value, ", ".join(sorted(table)))
    )


def _candidate_library_paths():
    names = _LIBRARY_NAMES.get(sys.platform, _DEFAULT_LIBRARY_NAMES)
    here = Path(__file__).resolve().parent
    # Search, in order: next to this package, an installed tree
    # (<prefix>/share/epanet/python/epanet_plugins -> <prefix>/lib),
    # a build tree (SRC_engines/python/epanet_plugins ->
    # SRC_engines/build/src/solver), then the current directory.
    roots = [
        here,
        here.parent,
        here.parents[2] / "lib" if len(here.parents) > 2 else here,
        here.parents[2] / "bin" if len(here.parents) > 2 else here,
        here.parents[1] / "build" / "src" / "solver"
        if len(here.parents) > 1 else here,
        here.parents[1] / "build" / "src" / "run"
        if len(here.parents) > 1 else here,
        Path.cwd(),
    ]
    seen = set()
    for root in roots:
        for name in names:
            path = root / name
            if path not in seen:
                seen.add(path)
                yield path


def find_library(explicit=None):
    """Locate the EPANET shared library.

    Order: explicit argument, ``$EPANET_LIBRARY``, the usual install/build
    locations relative to this package, then the system library search.
    Returns a path string suitable for ``ctypes.CDLL``.
    """
    if explicit:
        return str(explicit)
    env = os.environ.get("EPANET_LIBRARY")
    if env:
        return env
    for path in _candidate_library_paths():
        if path.is_file():
            return str(path)
    found = ctypes.util.find_library("epanet2")
    if found:
        return found
    names = _LIBRARY_NAMES.get(sys.platform, _DEFAULT_LIBRARY_NAMES)
    raise FileNotFoundError(
        "could not find the EPANET shared library (%s). Build EPANET first, "
        "pass --library PATH, or set EPANET_LIBRARY." % " or ".join(names)
    )


class Toolkit:
    """One EPANET project, driven through the ``EN_*`` toolkit API."""

    def __init__(self, library_path=None):
        self.library_path = find_library(library_path)
        self.library = ctypes.CDLL(self.library_path)
        self._bind()
        self.project = ctypes.c_void_p()
        self._check(
            self.library.EN_createproject(ctypes.byref(self.project)),
            "EN_createproject",
        )
        self._opened = False

    # -- plumbing ---------------------------------------------------------
    def _bind(self):
        lib = self.library
        vp, ip, lp, dp, cp = (
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_double),
            ctypes.c_char_p,
        )
        signatures = {
            "EN_createproject": [ctypes.POINTER(vp)],
            "EN_deleteproject": [vp],
            "EN_open": [vp, cp, cp, cp],
            "EN_close": [vp],
            "EN_getcount": [vp, ctypes.c_int, ip],
            "EN_getnodeindex": [vp, cp, ip],
            "EN_getnodeid": [vp, ctypes.c_int, cp],
            "EN_getnodetype": [vp, ctypes.c_int, ip],
            "EN_getnodevalue": [vp, ctypes.c_int, ctypes.c_int, dp],
            "EN_setnodevalue": [vp, ctypes.c_int, ctypes.c_int, ctypes.c_double],
            "EN_getlinkindex": [vp, cp, ip],
            "EN_getlinkid": [vp, ctypes.c_int, cp],
            "EN_getlinktype": [vp, ctypes.c_int, ip],
            "EN_getlinkvalue": [vp, ctypes.c_int, ctypes.c_int, dp],
            "EN_setlinkvalue": [vp, ctypes.c_int, ctypes.c_int, ctypes.c_double],
            "EN_getoption": [vp, ctypes.c_int, dp],
            "EN_setoption": [vp, ctypes.c_int, ctypes.c_double],
            "EN_gettimeparam": [vp, ctypes.c_int, lp],
            "EN_settimeparam": [vp, ctypes.c_int, ctypes.c_long],
            "EN_openH": [vp], "EN_initH": [vp, ctypes.c_int],
            "EN_saveH": [vp],
            "EN_runH": [vp, lp], "EN_nextH": [vp, lp], "EN_closeH": [vp],
            "EN_openQ": [vp], "EN_initQ": [vp, ctypes.c_int],
            "EN_runQ": [vp, lp], "EN_nextQ": [vp, lp], "EN_closeQ": [vp],
            "EN_report": [vp],
            "EN_writeline": [vp, cp],
            "EN_saveinpfile": [vp, cp],
            "EN_geterror": [ctypes.c_int, cp, ctypes.c_int],
            "EN_getversion": [ip],
        }
        for name, argtypes in signatures.items():
            func = getattr(lib, name)
            func.argtypes = argtypes
            func.restype = ctypes.c_int

    def error_message(self, code):
        buf = ctypes.create_string_buffer(256)
        self.library.EN_geterror(code, buf, 255)
        return buf.value.decode("utf-8", "replace")

    def _check(self, code, function):
        """Return warning codes (< 100); raise EpanetError on real errors."""
        if code >= 100:
            raise EpanetError(code, self.error_message(code), function)
        return code

    def version(self):
        value = ctypes.c_int()
        self._check(self.library.EN_getversion(ctypes.byref(value)),
                    "EN_getversion")
        v = value.value
        return (v // 10000, (v % 10000) // 100, v % 100)

    # -- project lifecycle -------------------------------------------------
    def open(self, input_file, report_file="", output_file=""):
        code = self.library.EN_open(
            self.project,
            str(input_file).encode(),
            str(report_file or "").encode(),
            str(output_file or "").encode(),
        )
        self._check(code, "EN_open")
        self._opened = True
        return code

    def close(self):
        if self._opened:
            self.library.EN_close(self.project)
            self._opened = False

    def delete(self):
        if self.project:
            self.close()
            self.library.EN_deleteproject(self.project)
            self.project = ctypes.c_void_p()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.delete()
        return False

    # -- network access ----------------------------------------------------
    def count(self, what):
        value = ctypes.c_int()
        self._check(
            self.library.EN_getcount(
                self.project, _resolve(COUNT_TYPES, what, "count type"),
                ctypes.byref(value)),
            "EN_getcount",
        )
        return value.value

    def node_count(self):
        return self.count("nodecount")

    def link_count(self):
        return self.count("linkcount")

    def _index(self, kind, id_or_index):
        if isinstance(id_or_index, int):
            return id_or_index
        value = ctypes.c_int()
        func = (self.library.EN_getnodeindex if kind == "node"
                else self.library.EN_getlinkindex)
        self._check(func(self.project, str(id_or_index).encode(),
                         ctypes.byref(value)),
                    "EN_get%sindex" % kind)
        return value.value

    def node_index(self, node_id):
        return self._index("node", node_id)

    def link_index(self, link_id):
        return self._index("link", link_id)

    def _id(self, kind, index):
        buf = ctypes.create_string_buffer(64)
        func = (self.library.EN_getnodeid if kind == "node"
                else self.library.EN_getlinkid)
        self._check(func(self.project, int(index), buf),
                    "EN_get%sid" % kind)
        return buf.value.decode("utf-8", "replace")

    def node_id(self, index):
        return self._id("node", index)

    def link_id(self, index):
        return self._id("link", index)

    def node_ids(self):
        return [self.node_id(i) for i in range(1, self.node_count() + 1)]

    def link_ids(self):
        return [self.link_id(i) for i in range(1, self.link_count() + 1)]

    def node_type(self, node):
        value = ctypes.c_int()
        self._check(self.library.EN_getnodetype(
            self.project, self.node_index(node), ctypes.byref(value)),
            "EN_getnodetype")
        return value.value

    def link_type(self, link):
        value = ctypes.c_int()
        self._check(self.library.EN_getlinktype(
            self.project, self.link_index(link), ctypes.byref(value)),
            "EN_getlinktype")
        return value.value

    def get_node_value(self, node, property):
        value = ctypes.c_double()
        self._check(self.library.EN_getnodevalue(
            self.project, self.node_index(node),
            _resolve(NODE_PROPERTIES, property, "node property"),
            ctypes.byref(value)), "EN_getnodevalue")
        return value.value

    def set_node_value(self, node, property, value):
        return self._check(self.library.EN_setnodevalue(
            self.project, self.node_index(node),
            _resolve(NODE_PROPERTIES, property, "node property"),
            float(value)), "EN_setnodevalue")

    def get_link_value(self, link, property):
        value = ctypes.c_double()
        self._check(self.library.EN_getlinkvalue(
            self.project, self.link_index(link),
            _resolve(LINK_PROPERTIES, property, "link property"),
            ctypes.byref(value)), "EN_getlinkvalue")
        return value.value

    def set_link_value(self, link, property, value):
        return self._check(self.library.EN_setlinkvalue(
            self.project, self.link_index(link),
            _resolve(LINK_PROPERTIES, property, "link property"),
            float(value)), "EN_setlinkvalue")

    # Convenience accessors plugins reach for most.
    def pressure(self, node):
        return self.get_node_value(node, "pressure")

    def head(self, node):
        return self.get_node_value(node, "head")

    def demand(self, node):
        return self.get_node_value(node, "demand")

    def quality(self, node):
        return self.get_node_value(node, "quality")

    def tank_level(self, node):
        """Current water level in a tank (head minus elevation).

        Note EN_TANKLEVEL itself returns the *initial* level, so it cannot
        be used for control decisions during a run.
        """
        return self.head(node) - self.get_node_value(node, "elevation")

    def initial_tank_level(self, node):
        return self.get_node_value(node, "tanklevel")

    def flow(self, link):
        return self.get_link_value(link, "flow")

    def link_status(self, link):
        return int(self.get_link_value(link, "status"))

    def set_link_status(self, link, open_):
        return self.set_link_value(link, "status", EN_OPEN if open_ else EN_CLOSED)

    def link_setting(self, link):
        return self.get_link_value(link, "setting")

    def set_link_setting(self, link, value):
        return self.set_link_value(link, "setting", value)

    def get_option(self, option):
        value = ctypes.c_double()
        self._check(self.library.EN_getoption(
            self.project, _resolve(OPTIONS, option, "option"),
            ctypes.byref(value)), "EN_getoption")
        return value.value

    def set_option(self, option, value):
        return self._check(self.library.EN_setoption(
            self.project, _resolve(OPTIONS, option, "option"), float(value)),
            "EN_setoption")

    def get_time_param(self, param):
        value = ctypes.c_long()
        self._check(self.library.EN_gettimeparam(
            self.project, _resolve(TIME_PARAMETERS, param, "time parameter"),
            ctypes.byref(value)), "EN_gettimeparam")
        return value.value

    def set_time_param(self, param, value):
        return self._check(self.library.EN_settimeparam(
            self.project, _resolve(TIME_PARAMETERS, param, "time parameter"),
            int(value)), "EN_settimeparam")

    def write_report_line(self, line):
        return self._check(self.library.EN_writeline(
            self.project, str(line).encode()), "EN_writeline")

    def save_input_file(self, filename):
        return self._check(self.library.EN_saveinpfile(
            self.project, str(filename).encode()), "EN_saveinpfile")

    # -- stepwise simulation (used by the plugin host) ---------------------
    def open_hydraulics(self):
        return self._check(self.library.EN_openH(self.project), "EN_openH")

    def init_hydraulics(self, save=True):
        return self._check(
            self.library.EN_initH(self.project, EN_SAVE if save else EN_NOSAVE),
            "EN_initH")

    def run_hydraulics_step(self):
        t = ctypes.c_long()
        code = self._check(self.library.EN_runH(self.project, ctypes.byref(t)),
                           "EN_runH")
        return t.value, code

    def next_hydraulics_step(self):
        tstep = ctypes.c_long()
        code = self._check(
            self.library.EN_nextH(self.project, ctypes.byref(tstep)), "EN_nextH")
        return tstep.value, code

    def close_hydraulics(self):
        return self.library.EN_closeH(self.project)

    def save_hydraulics(self):
        """Transfer saved hydraulics to the output file (EN_saveH).

        Required before EN_report when no water-quality run is made.
        """
        return self._check(self.library.EN_saveH(self.project), "EN_saveH")

    def open_quality(self):
        return self._check(self.library.EN_openQ(self.project), "EN_openQ")

    def init_quality(self, save=True):
        return self._check(
            self.library.EN_initQ(self.project, EN_SAVE if save else EN_NOSAVE),
            "EN_initQ")

    def run_quality_step(self):
        t = ctypes.c_long()
        code = self._check(self.library.EN_runQ(self.project, ctypes.byref(t)),
                           "EN_runQ")
        return t.value, code

    def next_quality_step(self):
        tstep = ctypes.c_long()
        code = self._check(
            self.library.EN_nextQ(self.project, ctypes.byref(tstep)), "EN_nextQ")
        return tstep.value, code

    def close_quality(self):
        return self.library.EN_closeQ(self.project)

    def report(self):
        return self._check(self.library.EN_report(self.project), "EN_report")
