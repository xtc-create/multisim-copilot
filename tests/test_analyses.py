"""python -m pytest tests  (or python tests/test_analyses.py). AC sweep + named nets. The SimState round trip needs
no Multisim; the build tests need the part library from `multisim-copilot setup` and are skipped without it."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from multisim_copilot import analyses as A, container, spec, xmlio
from test_build import _have_library, _raises, _rc, _skip


def _simstate(path):
    root = xmlio.parse(container.read(path))
    return root, xmlio.unstr(next(root.iter('CIITDiagram')).get('SimState')).replace('\ue001', '\n')


def test_simstate_roundtrip():
    _, s = _simstate(os.path.join(os.path.dirname(container.__file__), 'data', 'empty.ms14'))
    items, _ = A.parse(s)
    assert A.dump(items, top=True) == s
    assert [k for k, _, _ in A.get(items, 'SIMULATION_INFO')[2]][0] == 'ANALYSES'


def test_plot_vars():
    assert A.plot_vars(['V(out)/V(in)', 'v(OUT)'], {'out', 'in'}) == [('$out/$in', '14'), ('$out', '3')]
    for bad in (['V(x)'], ['out'], ['V(out); rm'], [3]):
        try:
            A.plot_vars(bad, {'out'})
            raise AssertionError('accepted %r' % bad)
        except ValueError:
            pass


def _ffu(**ac):
    c = _rc({'value': '1', 'freq': '100'})
    c['nets'] = {'in': 'V1.1', 'out': 'C1.1'}
    c['analyses'] = [dict({'type': 'ac', 'start': '1', 'stop': '100k', 'plot': ['V(out)/V(in)'], 'title': 'Bode'}, **ac)]
    return c


def test_ac_sweep_written():
    if _skip():
        return
    out = os.path.join(tempfile.mkdtemp(), 'f.ms14')
    rep = spec.build(_ffu(), out).report()
    root, s = _simstate(out)
    assert sorted(xmlio.unstr(n.get('LocalName')) for n in root.iter('CiNode')) == ['0', 'in', 'out']
    labels = {xmlio.unstr(l.get('LastNetName')): l.get('ID') for l in root.iter('CSchDesignNetLabel')}
    wires = {xmlio.unstr(i.get('Value')): i.get('Guid') for e in root.iter('Element')
             if e.get('NetModifier') == '&ASCNI_EWB_NET_NAME' for i in e}
    assert labels == wires and set(labels) == {'in', 'out'}, (labels, wires)
    assert [e.get('ActiveAnalysis') for e in root.iter() if e.get('Class') == 'CMultisimExtension'] == ['&ASCbatched']
    items, _ = A.parse(s)
    assert A.dump(items, top=True) == s
    an = A.get(A.get(items, 'SIMULATION_INFO')[2], 'ANALYSES')[2]
    (kind, _, entry), = A.get(an, 'ANALYSIS_LIST')[2]
    settings = {k: v for k, _, v in A.get(entry, 'ANALYSIS')[2] if k != 'hrange'}
    assert kind == 'AC' and settings == {'VARIATION': 'dec', 'NPOINTS_PER_VARIATION': '100', 'FSTART': '1',
                                         'FSTOP': '100000', 'vscale': '2', 'hscale': '1'}, settings
    nodes = [dict((k, v) for k, _, v in n[2]) for n in A.get(A.get(entry, 'NODES')[2], 'Nodes')[2] if n[0] == 'NODE']
    assert [(n['NAME'], n['TYPE'], n['GROUP']) for n in nodes] == [('$out/$in', '14', '768')]
    assert 'out: R1.2 C1.1' in rep and 'AC sweep 1Hz..100kHz' in rep, rep


def test_ac_sweep_rejected():
    if _skip():
        return
    _raises(_ffu(plot=['V(vout)']), 'vout', 'nets')
    _raises(_ffu(stop='0.5'), 'stop')
    _raises(_ffu(scale='loud'), 'scale')
    _raises(_ffu(points=0), 'points')
    c = _ffu()
    c['nets'] = {'out': 'C1.1', 'in': 'R1.2'}       # R1.2 and C1.1 are the same net
    _raises(c, 'same net')
    c = _ffu()
    c['nets']['gnd2'] = 'C1.2'                       # the ground net
    _raises(c, 'ground')
    c = _ffu()
    c['parts'][0] = {'ref': 'V1', 'kind': 'dc_power', 'at': [0, 8], 'value': '5'}
    _raises(c, 'AC source')
    c = _ffu()
    c['analysis'] = c.pop('analyses')
    _raises(c, 'unknown top-level')


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            if 'build' in k or 'written' in k or 'rejected' in k:
                if not _have_library():
                    print('skip', k); continue
            f(); print('ok', k)
