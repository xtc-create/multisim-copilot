"""python -m pytest tests  (or python tests/test_build.py). Needs the part library from `multisim-copilot setup`;
the tests are skipped without it."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from multisim_copilot import container, spec, writer, xmlio


def _have_library():
    try:
        writer.default_library()
        return True
    except FileNotFoundError:
        return False


def _skip():
    if _have_library():
        return False
    try:
        import pytest
        pytest.skip('no part library: run  multisim-copilot setup')
    except ImportError:
        print('skip: no part library')
    return True


GND = {'ref': 'GND', 'kind': 'ground', 'at': [8, 15]}


def _rc(source):
    return {'title': 't', 'parts': [dict({'ref': 'V1', 'kind': 'ac_voltage', 'at': [0, 8]}, **source),
                                    {'ref': 'R1', 'kind': 'resistor', 'at': [8, 0], 'value': '1.6k'},
                                    {'ref': 'C1', 'kind': 'capacitor', 'at': [16, 8], 'rot': 90, 'value': '100n'}, GND],
            'wires': [['V1.1', 'R1.1'], ['R1.2', 'C1.1'], ['C1.2', 'GND.1'], ['V1.2', 'GND.1']]}


def _out():
    return os.path.join(tempfile.mkdtemp(), 't.ms14')


def _raises(circuit, *words):
    out = _out()
    try:
        spec.build(circuit, out)
    except ValueError as e:
        msg = str(e)
        assert all(w in msg for w in words), msg
        assert not os.path.exists(out), 'a refused circuit must not write a file'
        return msg
    raise AssertionError('no error for %s' % circuit)


def test_bad_value_rejected():
    if _skip():
        return
    _raises(_rc({'value': '1V 1kHz'}), 'V1', '"value"', '1V 1kHz', 'freq')
    _raises(_rc({'value': '1', 'freq': 'fast'}), 'V1', '"freq"')
    bad_r = _rc({'value': '1'})
    bad_r['parts'][1]['value'] = '1.6 kilo'
    _raises(bad_r, 'R1', '"value"')
    bad_kind = _rc({'value': '1'})
    bad_kind['parts'][1]['freq'] = '1k'
    _raises(bad_kind, 'R1', 'freq')


def test_freq_field_written():
    if _skip():
        return
    out = _out()
    spec.build(_rc({'value': '1V', 'freq': '100Hz', 'phase': '90'}), out)
    root = xmlio.parse(container.read(out))
    v1 = next(c for c in root.iter('CiComponent') if xmlio.unstr(c.get('LocalName', '')) == 'V1')
    params = [xmlio.unstr(p.get('Value')) for p in next(v1.iter('CiaParamList')).find('parameters')]
    assert (params[1], params[5], params[11]) == ('1', '100', '90'), params
    labels = [xmlio.unstr(t.get('Output')) for t in root.iter('CIITSymTextCompValue')]
    assert any(l.startswith('1Vpk') and '100Hz' in l for l in labels), labels
    assert not any('Hz' in l.split('Vpk')[0] for l in labels if 'Vpk' in l), labels


def test_no_private_path_in_file():
    if _skip():
        return
    out = _out()
    spec.build(_rc({'value': '1'}), out)
    xml = container.read(out)
    assert os.path.dirname(out) not in xml and 'C:\\Multisim\\t.ms14' in xml


def test_accents_in_names():
    if _skip():
        return
    c = _rc({'value': '1'})
    c['title'] = 'Pun\u00eb Laboratori'
    out = os.path.join(tempfile.mkdtemp(), 'Pun\u00eb \u0141.ms14')
    spec.build(c, out)
    xml = container.read(out)
    assert all(ord(ch) < 127 for ch in xml) and 'Pune_Laboratori' in xml
    for d in xmlio.parse(xml).iter('RefDesInfoData'):
        assert int(d.get('RefDesStrSize')) == len(xmlio.unstr(d.get('RefDes')).replace('!0', '0')) + 2


def test_overlap_detected():
    if _skip():
        return
    c = _rc({'value': '1'})
    c['parts'][1]['at'] = [3, 8]                   # resistor 3 cells from the source: drawn on top of it
    _raises(c, 'overlap', 'V1', 'R1')
    spec.build(_rc({'value': '1'}), _out())        # the normal spacing still builds


def test_report_echoes_values():
    if _skip():
        return
    rep = spec.build(_rc({'value': '1', 'freq': '1k'}), _out()).report()
    v1 = next(l for l in rep.splitlines() if l.strip().startswith('V1 '))
    assert 'Vpk=1' in v1 and 'F=1k' in v1 and 'at 0,8' in v1, v1
    assert 'R=1.6k' in rep and 'C=100n' in rep, rep


def test_bad_spec_rejected():
    if _skip():
        return
    def part(i, **k):
        c = _rc({'value': '1'})
        c['parts'][i].update(k)
        return c
    _raises(part(1, rot=45), 'R1', 'rot')
    _raises(part(1, at=[1]), 'R1', '"at"')
    _raises(part(1, at=['a', 'b']), 'R1', '"at"')
    _raises(part(1, value='0'), 'R1', 'more than 0')
    _raises(part(0, value='1e999'), 'V1', '"value"')
    _raises(part(0, freq='0'), 'V1', 'more than 0')
    c = _rc({'value': '1'})
    c['wires'].append('V1.1')
    _raises(c, 'wire')


def test_mcp_never_overwrites():
    if _skip():
        return
    try:
        from multisim_copilot import mcp_server
    except ImportError:
        print('skip: mcp not installed')
        return
    out = _out()
    mcp_server.build_circuit(_rc({'value': '1'}), out)
    before = open(out, 'rb').read()
    try:
        mcp_server.build_circuit(_rc({'value': '2'}), out)
        raise AssertionError('existing file was replaced')
    except ValueError as e:
        assert 'already exists' in str(e), e
    assert open(out, 'rb').read() == before
    mcp_server.build_circuit(_rc({'value': '2'}), out, overwrite=True)
    assert open(out, 'rb').read() != before


if __name__ == '__main__':
    if not _have_library():
        sys.exit('skip: no part library (run  multisim-copilot setup)')
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f(); print('ok', k)
