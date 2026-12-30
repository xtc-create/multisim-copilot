"""MCP server: lets Claude, ChatGPT desktop, Cursor or VS Code build Multisim circuits on this PC.

Run:  python -m multisim_copilot mcp      (stdio)
Tools: list_kinds, find_part, part_info, build_circuit, simulate, preview.
"""
import base64
import json
import os
from functools import lru_cache, wraps

from . import render, simulate as multisim, spec
from .catalog import Catalog
from .writer import default_catalog

try:                                                     # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                                      # 1.x
    from mcp.server.fastmcp import FastMCP as _Server
    from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ImageContent, TextContent

server = _Server('multisim-copilot', instructions=(
    'Builds NI Multisim .ms14 circuit files. Call list_kinds first for part kinds and pin names, find_part for '
    'real part names (BC547B, 2N3904...), then build_circuit with a JSON spec. Read the returned report (pin '
    'positions, nets) and look at the preview image; fix the layout and build again if wires cross parts. '
    'Then call simulate: Multisim itself runs the file; fix the circuit if the numbers or errors are wrong.'))


def tool(fn):
    """Register fn; its error text reaches the AI (SDK 2.x hides the text of anything but a ToolError)."""
    @wraps(fn)
    def run(*args, **kw):
        try:
            return fn(*args, **kw)
        except Exception as e:
            raise ToolError(str(e.args[0]) if isinstance(e, KeyError) and e.args else '%s' % e or type(e).__name__) from e
    server.tool()(run)
    return fn


def _image(path):
    return _png(render.render(path))


def _png(path):
    with open(path, 'rb') as f:
        return ImageContent(type='image', data=base64.b64encode(f.read()).decode(), mimeType='image/png')


@lru_cache(maxsize=1)                                    # one connection for the server's life, not one per call
def _catalog():
    db = default_catalog()
    return Catalog(db) if db else None


NO_CATALOG = 'catalog missing: run  multisim-copilot setup'


@tool
def list_kinds() -> dict:
    """Part kinds you can place and their pin names. Sources: pin 1 is +. BJT C/B/E, FET D/G/S, diode A/K."""
    return spec.kinds()


@tool
def find_part(query: str, limit: int = 30) -> str:
    """Search the Multisim database for part names containing query (e.g. 'BC54', '2N39', 'TL07')."""
    c = _catalog()
    return '\n'.join(c.find(query, limit)) if c else NO_CATALOG


@tool
def part_info(name: str) -> dict:
    """Family, group, pins, manufacturer, description and SPICE model of a database part."""
    c = _catalog()
    if c is None:
        raise ValueError(NO_CATALOG)
    p = c.part(name)
    for s in p['sections']:
        s['model'] = (s['model'] or '')[:1500]
    return p


@tool
def build_circuit(circuit: dict, path: str, overwrite: bool = False) -> list:
    """Write a .ms14 file from a circuit spec. Returns a report and a preview image (only you see it).
    circuit = {"title": str, "parts": [{"ref", "kind", "at": [x, y], "rot": 0|90|180|270, "value", "part"}],
               "wires": [["V1.1", "R1.1"], ["R1.2", "Q1.C", "RC.1"]]}   (grid cells, x right, y down)
    value = one number + optional SI prefix/unit ("1", "1.6k", "100n", "12V"), required for R, C, L, pots, supplies
    and sources. part = a real part of the same type (BC547B on bjt_npn, TL072CP on opamp). Sources (ac_voltage, ac_power,
    pulse_voltage) also take "freq", "offset", "phase": {"value": "1", "freq": "1k"}. Bad values and parts whose
    drawings or labels overlap are refused with an error; the report lists every value written.
    Optional: "nets": {"out": "C1.1"} names the net a pin is on and writes the name on the wire; "show_nets": false
    keeps the names for plots but hides them on the sheet (when the user wants a clean drawing). "analyses": [{"type": "ac", "start": "1",
    "stop": "1M", "points": 100, "sweep": "dec", "scale": "db", "plot": ["V(out)/V(in)"], "title": "Bode"},
    {"type": "tran", "plot": ["V(in)", "V(out)"]}, {"type": "op", "plot": ["V(out)", "I(V1)"]}] saves analyses; the
    user only presses Run (F5). AC needs an AC source; tran shows 5 periods unless "stop" is given; I() only for
    voltage sources. Fix every WARNING line of the report.
    An existing file is never replaced unless overwrite=true (ask the user first)."""
    path = os.path.abspath(os.path.expanduser(path))
    if not path.lower().endswith('.ms14'):
        path += '.ms14'
    if os.path.exists(path) and not overwrite:
        raise ValueError('%s already exists; pick another name, or ask the user and pass overwrite=true' % path)
    d = spec.build(circuit, path, catalog=_catalog())
    return [TextContent(type='text', text=json.dumps({'file': path, 'report': d.report()})), _image(path)]


@tool
def simulate(path: str) -> list:
    """Run a .ms14 in the user's own Multisim (it opens a copy and closes again, about 10 s; the user's windows and
    file are not touched). Returns every net with its DC voltage and [pins], the source currents, the numbers of the
    saved AC sweep / transient (peak, cut-off, min/max), Multisim's errors and Multisim's own picture of the sheet
    (Multisim leaves the values out of this picture; they do show in its window). Compare pins and numbers with what
    the circuit should be. Fix every ERROR and SIMULATOR line and build again."""
    report, picture = multisim.run(path)
    return [TextContent(type='text', text=report)] + ([_png(picture)] if picture else [])


@tool
def preview(path: str) -> ImageContent:
    """Look at any .ms14 file as an image (drawn in a temp folder, nothing saved next to it)."""
    return _image(path)


def main():
    server.run()
