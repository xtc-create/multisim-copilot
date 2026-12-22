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
    for bad in (['V(x)'], ['out'], ['V(out); rm'], [3], ['V(out)/'], ['V(out))('], ['V(out)//2'], ['V(out)+e'], ['V(out)**2']):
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



def test_tran_and_op_written():
    if _skip():
        return
    c = _ffu()
    c['analyses'] += [{'type': 'tran', 'stop': '50m', 'plot': ['V(in)', 'V(out)']},
                      {'type': 'op', 'plot': ['V(out)', 'I(V1)']}]
    out = os.path.join(tempfile.mkdtemp(), 't.ms14')
    rep = spec.build(c, out).report()
    _, s = _simstate(out)
    items, _ = A.parse(s)
    an = A.get(A.get(items, 'SIMULATION_INFO')[2], 'ANALYSES')[2]
    batch = A.get(an, 'ANALYSIS_LIST')[2]
    assert [k for k, _, _ in batch] == ['AC', 'TRAN', 'OP']
    assert [A.get(e, 'ANALYSIS_ID')[2] for _, _, e in batch] == ['1', '2', '3'] and A.get(an, 'CURRENT_ID')[2] == '4'
    tran = {k: v for k, _, v in A.get(batch[1][2], 'ANALYSIS')[2]}
    assert (tran['TSTART'], tran['TSTOP'], tran['TSTEP'], tran['TMAX']) == ('0', '0.05', 'calculate', '5e-05'), tran
    assert A.get(A.get(batch[1][2], 'ANALYSIS')[2], 'TMAX')[1] == 'double'      # text only when automatic
    names = lambda e: [(dict((k, v) for k, _, v in n[2])['NAME'], dict((k, v) for k, _, v in n[2])['TYPE'])
                       for n in A.get(A.get(e, 'NODES')[2], 'Nodes')[2] if n[0] == 'NODE']
    assert names(batch[1][2]) == [('$in', '3'), ('$out', '3')]
    assert names(batch[2][2]) == [('$out', '3'), ('vv1#branch', '4')]
    assert 'transient 0s..50ms' in rep and 'DC operating point' in rep, rep


def test_defaults_from_the_circuit():
    if _skip():
        return
    c = _ffu(sweep='lin')
    c['analyses'].append({'type': 'tran', 'plot': ['V(out)']})
    d = spec.build(c, os.path.join(tempfile.mkdtemp(), 'd.ms14'))
    assert (d.analyses[1]['stop'], d.analyses[1]['step']) == (0.05, 5e-05)      # 5 periods of the 100 Hz source
    an = A.get(A.get(A.parse(xmlio.unstr(next(d.root.iter('CIITDiagram')).get('SimState')).replace('\ue001', '\n'))[0],
                     'SIMULATION_INFO')[2], 'ANALYSES')[2]
    assert A.get(A.get(A.get(an, 'ANALYSIS_LIST')[2][0][2], 'ANALYSIS')[2], 'hscale')[2] == '0'      # linear axis


def test_net_name_shown_on_wire():
    if _skip():
        return
    d = spec.build(_ffu(), os.path.join(tempfile.mkdtemp(), 'n.ms14'))
    shown = [xmlio.unstr(t.get('Output')) for t in d.root.iter('CODNodeTextComp') if t.get('Output')]
    assert sorted(shown) == ['in', 'out'], shown
    c = _ffu()                                      # a net of several wires: all marked, or Multisim shows no name
    c['parts'].append({'ref': 'R2', 'kind': 'resistor', 'at': [25, 8], 'rot': 90, 'value': '10k'})
    c['wires'] += [['R2.1', 'C1.1'], ['R2.2', 'GND.1']]
    d = spec.build(c, os.path.join(tempfile.mkdtemp(), 'n.ms14'))
    wires = {}
    for l in d.root.iter('CIITLinkComp'):
        if l.get('NodeText'):
            wires.setdefault(l.get('NodeText'), []).append(l.get('ShowWhenNetSet'))
    texts = {t.get('ID'): xmlio.unstr(t[0].get('Output')) for t in d.root.iter('Item') if t.get('Class') == 'CODNodeTextComp' and len(t)}
    assert {texts[k]: set(v) for k, v in wires.items() if texts[k]} == {'in': {'1'}, 'out': {'1'}}, (texts, wires)


def test_net_names_can_be_hidden():
    if _skip():
        return
    d = spec.build(dict(_ffu(), show_nets=False), os.path.join(tempfile.mkdtemp(), 'h.ms14'))
    assert not any(t.get('Output') for t in d.root.iter('CODNodeTextComp'))
    assert not any(l.get('ShowWhenNetSet') == '1' for l in d.root.iter('CIITLinkComp'))
    assert {xmlio.unstr(n.get('LocalName')) for n in d.root.iter('CiNode')} == {'0', 'in', 'out'}       # still named
    _raises(dict(_ffu(), show_nets='no'), 'show_nets')


def test_tran_and_op_rejected():
    if _skip():
        return
    def one(a):
        c = _ffu()
        c['analyses'] = [a]
        return c
    _raises(one({'type': 'tran', 'start': '5m', 'stop': '1m', 'plot': ['V(out)']}), 'stop')
    _raises(one({'type': 'tran', 'stop': '1m', 'points': 5, 'plot': ['V(out)']}), 'points')
    _raises(one({'type': 'tran', 'stop': '1m', 'step': '1m', 'plot': ['V(out)']}), 'step')
    _raises(one({'type': 'op', 'plot': ['I(R1)']}), 'voltage sources')
    _raises(one({'type': 'noise', 'plot': ['V(out)']}), 'type')
    c = one({'type': 'op', 'plot': ['V(out)']})
    c['parts'][0] = {'ref': 'V1', 'kind': 'dc_power', 'at': [0, 8], 'value': '5'}
    spec.build(c, os.path.join(tempfile.mkdtemp(), 'dc.ms14'))      # no AC source needed for op


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            if 'written' in k or 'rejected' in k:
                if not _have_library():
                    print('skip', k); continue
            f(); print('ok', k)
