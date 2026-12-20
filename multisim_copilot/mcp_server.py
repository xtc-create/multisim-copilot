"""MCP server: lets Claude, ChatGPT desktop, Cursor or VS Code build Multisim circuits on this PC.

Run:  python -m multisim_copilot mcp      (stdio)
Tools: list_kinds, find_part, part_info, build_circuit, preview.
"""
import base64
import json
import os

from . import render, spec
from .catalog import Catalog
from .writer import default_catalog

try:                                                     # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:                                      # 1.x
    from mcp.server.fastmcp import FastMCP as _Server
from mcp.types import ImageContent, TextContent

server = _Server('multisim-copilot', instructions=(
    'Builds NI Multisim .ms14 circuit files. Call list_kinds first for part kinds and pin names, find_part for '
    'real part names (BC547B, 2N3904...), then build_circuit with a JSON spec. Read the returned report (pin '
    'positions, nets) and look at the preview image; fix the layout and build again if wires cross parts.'))


def _image(path):
    with open(render.render(path), 'rb') as f:
        return ImageContent(type='image', data=base64.b64encode(f.read()).decode(), mimeType='image/png')


def _catalog():
    db = default_catalog()
    return Catalog(db) if db else None


@server.tool()
def list_kinds() -> dict:
    """Part kinds you can place and their pin names. Sources: pin 1 is +. BJT C/B/E, FET D/G/S, diode A/K."""
    return spec.kinds()


@server.tool()
def find_part(query: str, limit: int = 30) -> str:
    """Search the Multisim database for part names containing query (e.g. 'BC54', '2N39', 'TL07')."""
    c = _catalog()
    return '\n'.join(c.find(query, limit)) if c else 'catalog missing: run  python -m multisim_copilot setup'


@server.tool()
def part_info(name: str) -> dict:
    """Family, group, pins, manufacturer, description and SPICE model of a database part."""
    p = _catalog().part(name)
    for s in p['sections']:
        s['model'] = (s['model'] or '')[:1500]
    return p


@server.tool()
def build_circuit(circuit: dict, path: str) -> list:
    """Write a .ms14 file from a circuit spec. Returns a report and a preview image (only you see it).
    circuit = {"title": str, "parts": [{"ref", "kind", "at": [x, y], "rot": 0|90|180|270, "value", "part"}],
               "wires": [["V1.1", "R1.1"], ["R1.2", "Q1.C", "RC.1"]]}   (grid cells, x right, y down)
    value = one number + optional SI prefix/unit ("1", "1.6k", "100n", "12V"). Sources (ac_voltage, ac_power,
    pulse_voltage) also take "freq", "offset", "phase": {"value": "1", "freq": "1k"}. Bad values and parts whose
    drawings or labels overlap are refused with an error; the report lists every value written."""
    path = os.path.abspath(os.path.expanduser(path))
    if not path.lower().endswith('.ms14'):
        path += '.ms14'
    d = spec.build(circuit, path, catalog=_catalog())
    return [TextContent(type='text', text=json.dumps({'file': path, 'report': d.report()})), _image(path)]


@server.tool()
def preview(path: str) -> ImageContent:
    """Look at any .ms14 file as an image (drawn in a temp folder, nothing saved next to it)."""
    return _image(path)


def main():
    server.run()
