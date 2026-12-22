"""python -m pytest tests  (or python tests/test_parts.py). Real parts, supplies and source defaults. Needs the part
library and parts database from `multisim-copilot setup`; skipped without them."""
import os, re, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from multisim_copilot import spec, writer, xmlio
from multisim_copilot.catalog import Catalog
from test_build import _raises, _rc, _skip

GND = {'ref': 'GND', 'kind': 'ground', 'at': [8, 30]}


def _build(*parts, **more):
    db = writer.default_catalog()
    return spec.build(dict({'parts': list(parts) + [GND], 'wires': []}, **more),
                      os.path.join(tempfile.mkdtemp(), 'p.ms14'), catalog=Catalog(db) if db else None)


def _refused(part, *words):
    try:
        _build(part)
    except ValueError as e:
        assert all(w in str(e) for w in words), e
    else:
        raise AssertionError('accepted %s' % part)


def test_model_name_matches_model_text():
    """The netlist calls a model by its own name (D1N4001GP, QBD135, TL071), which is often not the part's name."""
    if _skip():
        return
    for kind, name in (('bjt_npn', 'BC547B'), ('bjt_npn', 'BD139'), ('bjt_pnp', 'BC557B'), ('diode', '1N4148'),
                       ('diode', '1N4007'), ('nmos', 'BS170'), ('opamp', 'TL072CP'), ('opamp', 'LM358N')):
        part = _build({'ref': 'X1', 'kind': kind, 'at': [8, 8], 'part': name}).parts[0]
        s = [xmlio.unstr(i.get('Value', '')) for i in next(part.comp_item.iter('CiaCollString')).find('strings')]
        called = re.search(r'(?im)^\s*\.(?:SUBCKT|MODEL)\s+([^\s(]+)', s[5]).group(1)
        assert s[1] == name and s[3].lower() == called.lower(), (name, s[:4], called)
        template = xmlio.unstr(next(part.comp_item.iter('CiaSpiceTmpltExprt')).get('String'))
        assert set(re.findall(r'%t(\S+)', template)) <= set(part.pins), (name, template, list(part.pins))


def test_saved_like_multisim_saves_it():
    """True for every part in NI's 133 sample files. A TL072 file that broke these rules made Multisim report a
    netlist error."""
    if _skip():
        return
    for kind, name in (('opamp', 'TL072CP'), ('diode', '1N4148'), ('nmos', 'BS170'), ('led', 'LED_blue'), ('bjt_npn', 'BD139'),
                       ('opamp', None), ('diode', None)):
        spec_ = {'ref': 'X1', 'kind': kind, 'at': [8, 8]}
        part = _build(dict(spec_, part=name) if name else spec_).parts[0]
        read = lambda e, k: xmlio.unstr(e.get(k, '')).replace('\ue001', '\n')
        lists = [[read(i, 'Value') for i in c.find('strings')] for c in part.comp_item.iter('CiaCollString')]
        line = read(next(part.comp_item.iter('CiaSpiceTmpltExprt')), 'String')
        assert [s for l in lists for s in l if '%t' in s] == [line[:-1]] and line[-1] == '\n', (name, line)
        assert lists[0][5] == lists[0][5].rstrip(), (name, lists[0][5][-20:])


def test_model_entry_linked():
    """'Invalid subckt definition name': Multisim had to guess the model's name and the text began with a comment."""
    if _skip():
        return
    q = lambda ref, x, kind, **k: dict({'ref': ref, 'kind': kind, 'at': [x, 8]}, **k)
    d = _build(q('U1', 8, 'opamp', part='TL072CP'), q('U2', 34, 'opamp', part='TL072CP'), q('U3', 60, 'opamp'),
               q('D1', 80, 'diode', part='1N4148'), q('D2', 90, 'led', part='LED_blue'), q('R1', 100, 'resistor', value='1k'))
    entries = {i.get('CiID'): i[0] for i in d.root.iter('Item') if i.get('Class') == 'CiModel' and len(i)}
    links = {p.refdes: p.comp_item[0].get('Model') for p in d.parts}
    names = {r: xmlio.unstr(entries[l].get('LocalName')) if l else None for r, l in links.items()}
    assert names == {'U1': 'TL071__OPAMP__1', 'U2': 'TL071__OPAMP__1', 'U3': '741__OPAMP__1', 'D1': '1N4148/NXP__SWITCHING_DIODE__1',
                     'D2': None, 'R1': None, '0': None}, names
    assert links['U1'] == links['U2'] and set(entries) == {i.get('CiID') for i in d.circuit.find('Models')}
    for e in entries.values():
        text = xmlio.unstr(next(e.iter('CiaCString')).get('String')).replace('\ue001', '\n')
        assert re.search(r'(?im)^\s*\.(?:subckt|model)\s+(\S+)', text).group(1) == xmlio.unstr(e.get('LocalName')), text[:300]


def test_wrong_part_refused():
    if _skip():
        return
    _refused({'ref': 'Q1', 'kind': 'bjt_npn', 'at': [8, 8], 'part': 'BC557B'}, 'Q1', 'BJT_PNP', 'use kind "bjt_pnp"')
    _refused({'ref': 'R1', 'kind': 'resistor', 'at': [8, 8], 'value': '1k', 'part': 'BC547B'}, 'does not fit')
    _refused({'ref': 'Q1', 'kind': 'nmos', 'at': [8, 8], 'part': 'BSB008NE2LX'}, 'Tj')


def test_supplies_stay_apart():
    """Every vcc symbol names its own net; they all used to be called 24V, which joined them."""
    if _skip():
        return
    r = lambda n, x: {'ref': n, 'kind': 'resistor', 'at': [x, 10], 'rot': 90, 'value': '1k'}
    d = _build({'ref': 'VCC', 'kind': 'vcc', 'at': [8, 2], 'value': '12'}, {'ref': 'VDD', 'kind': 'vcc', 'at': [20, 2], 'value': '5'},
               r('R1', 8), r('R2', 20), wires=[['VCC.VCC', 'R1.1'], ['VDD.VCC', 'R2.1'], ['R1.2', 'R2.2', 'GND.1']],
               analyses=[{'type': 'op', 'plot': ['V(vcc)-V(vdd)']}])
    names = [xmlio.unstr(i.get('Value')) for e in d.root.iter('Element')
             if e.get('NetModifier') == '&ASCNI_EWB_NET_GLOBAL' for i in e]
    assert sorted(names) == ['VCC', 'VDD'], names
    rep = d.report()
    assert 'V=12' in rep and 'V=5' in rep and '\n  VCC: ' in rep and '\n  VDD: ' in rep, rep


def test_source_defaults_and_required_values():
    if _skip():
        return
    rep = _build({'ref': 'V1', 'kind': 'ac_power', 'at': [8, 8], 'value': '230'},
                 {'ref': 'V2', 'kind': 'pulse_voltage', 'at': [28, 8], 'value': '5'}).report()
    assert 'Vrms=230 offset=0 F=50 phase=0' in rep and 'V1=0 V2=5 delay=0 width=500u period=1m' in rep, rep
    c = _rc({'value': '1'})
    del c['parts'][1]['value']
    _raises(c, 'R1', '"value"')
    c = _rc({'value': '1'})
    c['parts'][2]['ref'] = 'r1'
    _raises(c, 'duplicate')


def test_report_warns():
    if _skip():
        return
    c = _rc({'value': '1'})
    c['parts'].pop()                       # the ground
    c['wires'] = [['V1.1', 'R1.1']]
    rep = spec.build(c, os.path.join(tempfile.mkdtemp(), 'w.ms14')).report()
    assert 'WARNING not connected: V1.2 R1.2' in rep and 'WARNING no ground' in rep, rep


def test_wires_keep_off_labels():
    """In this example the shortest wire from V1 runs through V1's own label; it has to go around, leads kept."""
    if _skip():
        return
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'examples')
    db = writer.default_catalog()
    for name in sorted(os.listdir(here)):
        d = spec.build(os.path.join(here, name), os.path.join(tempfile.mkdtemp(), 'l.ms14'), catalog=Catalog(db) if db else None)
        assert 'WARNING' not in d.report(), (name, d.report())
        for link in d.root.iter('CIITLinkComp'):
            pts = [(int(p.get('X')), int(p.get('Y'))) for p in link.find('Points')] if link.find('Points') is not None else []
            for end, nxt in ((pts[:1], pts[1:2]), (pts[-1:], pts[-2:-1])):
                pin = next((q for p in d.parts for q in p.pins.values() if end and q.xy == end[0]), None)
                if pin:
                    step = (nxt[0][0] - end[0][0]) * pin.out[0] + (nxt[0][1] - end[0][1]) * pin.out[1]
                    assert step >= writer.GRID, (name, pin, pts)                 # one cell straight out of the pin


def test_mcp_error_text_reaches_the_ai():
    if _skip():
        return
    try:
        from multisim_copilot import mcp_server
    except ImportError:
        print('skip: mcp not installed')
        return
    import asyncio
    try:
        r = asyncio.run(mcp_server.server.call_tool('build_circuit', {'circuit': _rc({'value': '1V 1kHz'}), 'path': os.path.join(tempfile.mkdtemp(), 'x.ms14')}))
        text = str(r)
    except Exception as e:
        text = str(e)
    assert 'V1' in text and '1V 1kHz' in text, text


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f(); print('ok', k)
