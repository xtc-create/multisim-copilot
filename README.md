# Multisim Copilot

Tell an AI what circuit you want and get a real **NI Multisim file** (`.ms14`) you can open, run and hand in.

It runs on your own PC and uses the parts from **your** Multisim, so every transistor, diode or op-amp it puts in
the circuit has its real SPICE model, the same one you'd get if you placed it by hand.

<p align="center"><img src="docs/ce_amp.png" width="45%"> <img src="docs/rc_lowpass.png" width="45%"></p>

> **Early version (0.1).** Basic circuits work: parts, values, wires, ground, named nets and ready analyses
> (AC sweep, transient, DC operating point).
> Instruments (multimeter, scope, Bode plotter) aren't in yet. Always open the file in Multisim and check it.

## What you can do with it
- "Make a voltage divider from 12 V to 5 V" → you get the `.ms14`, with resistor values already picked.
- "Build a common-emitter amp with a BC547B" → the real BC547B model is used, not a generic transistor.
- Use it from **Claude, ChatGPT desktop, Cursor or VS Code** (it's an MCP server), from the command line, or
  from Python.

## How it works (short version)
A `.ms14` file is compressed XML. This project reads and writes that format itself, with no Multisim plugin.
When you build a circuit:
1. Each part is copied from a template that Multisim itself saved (cut out of the sample circuits that come
   with Multisim), so Multisim recognizes it.
2. It gets your values and, if you asked for one, the real model from your Multisim parts database.
3. Parts are placed on the sheet and wires are drawn between the pins. Each wire leaves its pin outward and
   keeps away from other parts.
4. The AI also gets a hidden preview image and a text report (where every pin is, which pins share a net), so it
   can check its own work before handing you the file. You only get the `.ms14`, no extra files.

## Setup (once, about 5 minutes)
You need Windows, Multisim 14.x and Python 3.10+.
```powershell
git clone https://github.com/xtc-create/multisim-copilot
cd multisim-copilot
pip install -e .
multisim-copilot setup
```
`setup` reads your Multisim's parts database (57,000+ parts) and sample circuits, and saves what it needs in
`C:\Users\<you>\.multisim-copilot`. It only **reads** Multisim's files and changes nothing. It takes about 2–3
minutes. Nothing from Multisim is stored in this repo; it all stays on your PC.

## Use it with an AI app
Add this to your app's MCP settings (Claude desktop: Settings → Developer → Edit config):
```json
{ "mcpServers": { "multisim-copilot": { "command": "multisim-copilot", "args": ["mcp"] } } }
```
Restart the app and just ask, e.g. *"Build an RC low-pass filter with a 1 kHz cut-off in Multisim and save it to
my Desktop."* The AI gets these tools: `list_kinds`, `find_part`, `part_info`, `build_circuit`, `simulate`, `preview`.

## Use it from the command line
```powershell
multisim-copilot kinds                                   # what parts you can place + their pin names
multisim-copilot find BC54                               # search real part names
multisim-copilot build examples\rc_lowpass.json rc.ms14  # makes rc.ms14 + prints a report
multisim-copilot simulate rc.ms14                        # runs it in your Multisim, prints the numbers
```

## Let the AI test its own circuit (`simulate`)
After building a file, the AI can run it in your Multisim and read the results, so it finds its own mistakes before
you open anything. It gets back:
- the DC voltage of every net and which pins are on it, and the current of every voltage source
- for a saved AC sweep: the peak, the cut-off frequency and the gain at 1 Hz, 10 Hz, 100 Hz...
- for a saved transient: lowest, highest and average value of each signal
- every error Multisim's simulator reports

It takes about 10 seconds. A Multisim window may open and close by itself, just leave it alone. It works on a copy,
so your file and any circuit you have open stay as they are. Windows only, tested with Multisim 14.2.

## The circuit file (JSON)
This is what the AI writes for you, but it's easy to write by hand too:
```json
{
  "title": "rc_lowpass",
  "parts": [
    {"ref": "V1",  "kind": "ac_voltage", "at": [0, 8],  "value": 1, "freq": "1k"},
    {"ref": "R1",  "kind": "resistor",   "at": [8, 3],  "value": "1k"},
    {"ref": "C1",  "kind": "capacitor",  "at": [16, 8], "rot": 90, "value": "100n"},
    {"ref": "GND", "kind": "ground",     "at": [8, 15]}
  ],
  "wires": [["V1.1", "R1.1"], ["R1.2", "C1.1"], ["C1.2", "GND.1", "V1.2"]]
}
```
- `at` is a spot on the grid (x goes right, y goes down). The whole circuit gets centered on the sheet anyway.
- `rot` turns a part: 0, 90, 180 or 270.
- `value`: one number, like `"4.7k"`, `"100n"`, `12`. For sources (`ac_voltage`, `ac_power`, `pulse_voltage`)
  `value` is the voltage, and `freq`, `offset`, `phase` go in their own fields. Something like `"1V 1kHz"` is refused.
- Parts that sit on top of each other (drawing or labels) are refused too, so you never get a messy file.
- `part`: a real part, e.g. `"BC547B"` on a `bjt_npn` or `"TL072CP"` on an `opamp`. Its real SPICE model goes into
  the file. A part of the wrong type (a PNP on `bjt_npn`) is refused. Dual parts (TL072, LM358) use their first half.
- `wires`: which pins connect. `["C1.2", "GND.1", "V1.2"]` = all three on one net.
- Pin names: sources `1` (+) and `2` (−), BJT `C B E`, FET `D G S`, diode/LED `A K`, op-amp `IN+ IN- OUT VS+ VS-`.

Part kinds (they come from your Multisim's sample circuits, so run `multisim-copilot kinds` to see yours):
resistor, capacitor, inductor, potentiometer, dc_power, ac_voltage, ac_power, pulse_voltage, vcc, ground,
bjt_npn, bjt_pnp, nmos, pmos, diode, led, opamp (741), opamp_virtual, transformer.

## Analyses, ready to run (AC sweep, transient, DC operating point)
Add two things to the circuit JSON: names for the nets you care about, and the analyses.
```json
  "nets": {"in": "V1.1", "out": "C1.1"},
  "analyses": [{"type": "ac", "start": "1", "stop": "100k", "points": 100, "scale": "db",
                "plot": ["V(out)/V(in)"], "title": "FFU - Bode"},
               {"type": "tran", "start": "0", "stop": "50m", "plot": ["V(in)", "V(out)"]},
               {"type": "op", "plot": ["V(out)", "I(V1)"]}]
```
- `nets`: give a name to the net a pin sits on. Multisim shows it on the wire, and you can plot `V(name)`.
- `show_nets`: `true` (default) writes those names on the wires, `false` hides them. Plots work either way.
- `ac` (AC sweep, the Bode plot): `start` / `stop` = frequency range, `points` = points per decade, `sweep` =
  `dec` (default), `oct` or `lin`, `scale` = `db` (default), `log`, `lin` or `oct`. Needs an AC source
  (`ac_voltage`, `ac_power` or `pulse_voltage`).
- `tran` (transient, the signal over time, like a scope): `start` / `stop` in seconds (`"50m"` = 50 ms). Leave
  `stop` out and you get 5 periods of your source. The time step is picked so curves look smooth (or set `step`).
- `op` (DC operating point, the DC voltages and currents, like for a transistor's bias point): no settings.
- `plot`: what to show. `V(out)` for one net, `V(out)/V(in)` or `V(coll)-V(emit)` for a math expression, and
  `I(V1)` for the current through a voltage source.

It's saved the same way Multisim saves a batched analysis, so you open the file, press **Run (F5)** and the
Grapher shows every analysis in its own tab. You can still change everything in Simulate → Analyses and
simulation. Examples: `examples/ffu_bode.json` (100 Hz RC low-pass, Bode + transient) and
`examples/divider.json` (DC operating point), `examples/opamp_tl072.json` (gain of 10) and
`examples/rectifier_1n4007.json`.

## From Python
```python
from multisim_copilot.writer import Design
d = Design('divider')
v  = d.add('dc_power', 'V1', 0, 8, value=12)
r1 = d.add('resistor', 'R1', 10, 4, rot=90, value='10k')
r2 = d.add('resistor', 'R2', 10, 12, rot=90, value='4.7k')
g  = d.add('ground', '0', 5, 18)
d.wire(v['1'], r1['1']); d.wire(r1['2'], r2['1']); d.wire(r2['2'], g['1'], v['2'])
d.save('divider.ms14')
```

## What's next
- [ ] Instruments: multimeter, oscilloscope, function generator, Bode plotter
- [x] Analyses: AC sweep, transient, DC operating point
- [ ] Any part from the database (not only the sample kinds), with European (IEC) or American (ANSI) symbols
- [ ] Automatic layout: give only the connections, it places everything
- [x] Run the circuit in Multisim and read the results (`simulate`)
- [ ] Explain a circuit / solve an exercise step by step

Found a bug? Open an issue with the circuit JSON and a screenshot from Multisim.

## License
MIT. NI Multisim is a trademark of National Instruments / Emerson. This project isn't made by or connected to NI.
