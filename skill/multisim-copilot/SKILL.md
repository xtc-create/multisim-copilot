---
name: multisim-copilot
description: Builds NI Multisim 14 circuit files (.ms14) from a picture, a description or an electronics exercise, using the multisim-copilot tools (MCP server or CLI) and real parts from the user's own Multisim. Use when the user asks to draw, build or generate a Multisim circuit or .ms14 file, or wants a schematic rebuilt in Multisim.
---

# Multisim Copilot

Needs the multisim-copilot package on the user's PC (`pip install -e .` + `multisim-copilot setup` once).
With the MCP server connected, use its tools; otherwise run the CLI.

## Workflow
1. **List the circuit**: parts with values, supply, nets, what the user wants to measure.
2. **Parts**: `list_kinds` (or `multisim-copilot kinds`) for kinds and pin names. Real part numbers with
   `find_part` / `part_info`. Where the user names no part, prefer European types (BC547B, BC557B, BD139,
   1N4148, TL072CP); use American (2N3904, 2N2222A, 1N4001) if the user asks or the picture shows them.
3. **Write the JSON** (format in README): place parts on grid cells the way the picture/textbook draws them:
   input left, output right, supply on top, ground at the bottom. Leave 4+ cells between parts.
   `value` is one number ("1", "1.6k", "100n"); sources take `freq`, `offset`, `phase` as separate fields.
   If the user wants a frequency response / Bode plot / AC analysis: name the input and output nets
   (`"nets": {"in": "V1.1", "out": "C1.1"}`) and add `"analyses": [{"type": "ac", "start": "1", "stop": "1M",
   "plot": ["V(out)/V(in)"], "title": "..."}]` (scale `db` by default). Pick start/stop about 2 decades around
   the interesting frequency (cut-off, resonance). Tell the user: open the file, press Run (F5).
   **Signal over time** (what a scope shows): `{"type": "tran", "plot": ["V(in)", "V(out)"]}`
   (5 periods of the source; `"stop": "20m"` for another length). **DC bias / operating point** (transistor labs, Q-point):
   `{"type": "op", "plot": ["V(base)", "V(coll)-V(emit)", "I(V1)"]}`. Several analyses in one list run
   in order. `I()` works on voltage sources only.
   Net names are written on the wires. If the user wants a clean drawing, add `"show_nets": false` (plots still work).
4. **Build**: `build_circuit(circuit, path)` or `multisim-copilot build circuit.json out.ms14`. Bad values and
   overlapping parts/labels stop the build with an error naming the part: fix the JSON, build again.
5. **Check** the report (values, nets; fix every WARNING line) and the preview image. A wire across a part body or a net
   that differs from the plan means: move parts / swap rot / change pin order, build again.
6. **Simulate**: `simulate(path)` or `multisim-copilot simulate out.ms14` runs the file in the user's Multisim (about
   10 s). Check that each net has the pins you planned and that the numbers fit your own calculation (bias point,
   gain, cut-off). ERROR or SIMULATOR lines, or wrong numbers: fix the JSON, build and simulate again.
7. **Deliver** the file path, the main numbers and what to look at in Multisim.

## Limits (0.1)
- Analyses: AC sweep, transient, DC operating point. No instruments yet; tell the user to add a multimeter / scope in Multisim.
- Symbols come from the user's NI samples (ANSI style).
