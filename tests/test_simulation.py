"""python -m pytest tests  (or python tests/test_simulation.py). Reads built .ms14 files back without writer.py, turns
them into a netlist and simulates it with ngspice. Skipped without ngspice, the part library or the parts database."""
import os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from multisim_copilot import container, simulate as sim, spec, writer, xmlio
from multisim_copilot.catalog import Catalog
from test_build import _skip

GND = {'ref': 'GND', 'kind': 'ground', 'at': [10, 40]}


def _text(v):
    return xmlio.unstr(v or '').replace('\ue001', '\n').replace('\r', '')


def netlist(path):
    items = [i for i in xmlio.parse(container.read(path)).iter('Item') if len(i)]
    of = lambda cls: [i for i in items if i.get('Class') == cls]
    net = {p.get('CiID'): _text(n[0].get('LocalName')).lower() for n in of('CiNode') for p in n[0].find('Ports')}
    ports = {}
    for p in of('CiPort'):
        ports.setdefault(p[0].get('Component'), {})[_text(p[0].get('LocalName'))] = p.get('CiID')
    lines, models, entries = [], {}, {m.get('CiID'): m[0] for m in of('CiModel')}
    for c in of('CiComponent'):
        ref, pins = _text(c[0].get('LocalName')), ports.get(c.get('CiID'), {})
        line = next((_text(e.get('String')) for e in c[0].iter('CiaSpiceTmpltExprt')), '')
        values = [e.get('Value') for d in c[0].iter('doubles') for e in d]
        model = ''
        if c[0].get('Model'):                            # like Multisim: name and text come from the linked entry
            entry = entries[c[0].get('Model')]
            model, text = _text(entry.get('LocalName')), _text(next(entry.iter('CiaCString')).get('String'))
            models[model] = re.sub(r'(?<![\w.])(\d[\d.]*(?:e[-+]?\d+)?)A\b', r'\1', text)               # ngspice: A = atto
        line = re.sub(r'%v\d+\?.*?;', '', line, flags=re.S)
        line = re.sub(r'%t(\S+)', lambda m: 'n_' + net.get(pins.get(m.group(1)), 'open_%s_%s' % (ref, m.group(1))), line)
        line = line.replace('%p', ref).replace('%m', model)
        lines.append(re.sub(r'#(\d+)', lambda m: values[int(m.group(1))], line))
    keep = [l for l in '\n'.join(lines).split('\n') if l.strip() and not l.startswith('*')]
    return re.sub(r'\bn_0\b', '0', '\n'.join(keep + list(models.values())))


def simulate(circuit, commands, *names):
    d = tempfile.mkdtemp()
    spec.build(circuit, os.path.join(d, 's.ms14'), catalog=Catalog(writer.default_catalog()))
    with open(os.path.join(d, 's.cir'), 'w') as f:
        f.write('* test\n%s\n.control\n%s\n.endc\n.end\n' % (netlist(os.path.join(d, 's.ms14')), commands))
    out = subprocess.run(['ngspice', '-b', 's.cir'], cwd=d, capture_output=True, text=True, timeout=60).stdout
    found = [re.search(r'(?m)^%s\s*=\s*(\S+)' % re.escape(n), out) for n in names]
    assert all(found), out[-1500:]
    return [float(m.group(1)) for m in found]


def _ready():
    return not _skip() and writer.default_catalog() and shutil.which('ngspice')


def near(got, want, tol=0.02):
    assert abs(got - want) <= abs(want) * tol, (got, want)


def test_divider_and_filter():
    if not _ready():
        return
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'examples')
    v, i = simulate(os.path.join(here, 'divider.json'), 'op\nprint v(n_mid) i(vV1)', 'v(n_mid)', 'i(vv1)')
    near(v, 12 * 4.7 / 14.7)
    near(i, -12 / 14700)
    f3, = simulate(os.path.join(here, 'ffu_bode.json'), 'ac dec 200 1 100k\nmeas ac f3 when vdb(n_out)=-3.0103', 'f3')
    near(f3, 99.47)


def _run(circuit, **said):
    """simulate.run() with ngspice in Multisim's place."""
    def engine(copy, commands, folder, timeout):
        with open(os.path.join(folder, 'net.cir'), 'w') as f:
            f.write('* x\n%s\n.end\n' % re.sub(r'\bn_', '', netlist(copy)))
        with open(commands) as f:
            text = f.read().replace('"', '')                          # ngspice takes the quotes as part of the name
        with open(os.path.join(folder, 'x.cir'), 'w') as f:
            f.write('* x\n.control\n%s\nquit\n.endc\n.end\n' % text)
        done = subprocess.run(['ngspice', '-b', 'x.cir'], cwd=folder, capture_output=True, text=True, timeout=60)
        with open(os.path.join(folder, 'run.log'), 'w') as f:
            f.write(said.pop('log', done.stdout))
        return dict({'version': 'ngspice', 'errors': [], 'picture': None}, **said)
    path = os.path.join(tempfile.mkdtemp(), 's.ms14')
    spec.build(circuit, path, catalog=Catalog(writer.default_catalog()))
    return sim.run(path, engine=engine)[0]


def test_simulate_report():
    if not _ready():
        return
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'examples')
    rows = ['Net   Sheet   Component   Pin  ', '0     x       Ground      1', '0     x       V1          2', '1     x       V1          1',
            '1     x       R1          1', 'mid   x       R1          2', 'mid   x       R2          1', '0     x       R2          2']
    text = _run(os.path.join(here, 'divider.json'), netlist='\r\n'.join(rows))
    assert 'V(mid) = 3.837 V   [R1.2 R2.1]' in text and 'I(V1) = -816.3 uA' in text, text
    text = _run(os.path.join(here, 'ffu_bode.json'))
    assert '3 dB below that at 99.4' in text and '1 kHz: -20.09 dB, -84 deg' in text and 'V(out): min -705' in text, text


def test_simulate_shows_problems():
    if not _ready():
        return
    divider = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'examples', 'divider.json')
    text = _run(divider, errors=['Multisim run: stopped'], log='Command:>source "error.cir"\n' + "Error: Element 'xu1_a:':  Invalid subckt\n" * 2)
    assert 'ERROR Multisim run: stopped' in text and text.count('SIMULATOR') == 1 and 'SIMULATOR Error: Element' in text, text
    try:
        _run(divider, version=None, errors=['Multisim is not installed'])
    except ValueError as e:
        assert 'not installed' in str(e)
    else:
        raise AssertionError('no error without Multisim')


def test_multisim_raw_file():
    """Multisim writes the node number second and the name last; AC values are complex pairs."""
    p = os.path.join(tempfile.mkdtemp(), 'x.raw')
    with open(p, 'w', newline='') as f:
        f.write('Title: x\r\nFlags: complex\r\nNo. Variables: 3\r\nNo. Points: 2\r\nVariables:\r\n\t0\tn1\tfrequency\tfrequency\r\n\t1\tn2\tvoltage\tV(in)\r\n'
                '\t2\tn3\tvoltage\tV(out)\r\nValues:\r\n 0\t1.0e+00,0.0e+00\r\n\t1.0e+00,0.0e+00\r\n\t5.0e-01,-5.0e-01\r\n'
                ' 1\t1.0e+01,0.0e+00\r\n\t1.0e+00,0.0e+00\r\n\t0.0e+00,-1.0e-01\r\n\r\n')
    data = sim.read_raw(p)
    assert data['frequency'] == [1, 10] and sim.values_of('$out/$in', data) == [.5 - .5j, -.1j], data
    assert sim.values_of('$nope', data) is None


def test_real_parts_conduct():
    """Part, model name and pins all right, or the simulation cannot start."""
    if not _ready():
        return
    for kind, part, volts, low, high in (('diode', '1N4148', 12, .5, .9), ('diode', '1N4007', 12, .5, .9),
                                         ('diode', 'BZX55C5V1', -12, -5.4, -4.8), ('led', 'LED_blue', 12, 2.8, 4)):
        c = {'parts': [{'ref': 'V1', 'kind': 'dc_power', 'at': [0, 20], 'value': volts},
                       {'ref': 'R1', 'kind': 'resistor', 'at': [12, 6], 'value': '1k'},
                       {'ref': 'D1', 'kind': kind, 'at': [26, 20], 'part': part}, GND],
             'wires': [['V1.1', 'R1.1'], ['R1.2', 'D1.A'], ['D1.K', 'GND.1', 'V1.2']], 'nets': {'out': 'D1.A'}}
        v, = simulate(c, 'op\nprint v(n_out)', 'v(n_out)')
        assert low < v < high, (part, v)
    for kind, part, on, hi, lo, sign in (('bjt_npn', 'BD139', 'B', 'C', 'E', 1), ('bjt_pnp', 'BC557B', 'B', 'C', 'E', -1),
                                         ('nmos', 'BS170', 'G', 'D', 'S', 1)):
        c = {'parts': [{'ref': 'V1', 'kind': 'dc_power', 'at': [0, 20], 'value': 12 * sign},
                       {'ref': 'V2', 'kind': 'dc_power', 'at': [-14, 20], 'value': 5 * sign},
                       {'ref': 'R1', 'kind': 'resistor', 'at': [14, 20], 'value': '10k'},
                       {'ref': 'R2', 'kind': 'resistor', 'at': [34, 4], 'rot': 90, 'value': '1k'},
                       {'ref': 'Q1', 'kind': kind, 'at': [32, 20], 'part': part}, GND],
             'wires': [['V1.1', 'R2.1'], ['R2.2', 'Q1.' + hi], ['V2.1', 'R1.1'], ['R1.2', 'Q1.' + on],
                       ['Q1.' + lo, 'GND.1', 'V1.2', 'V2.2']], 'nets': {'out': 'R2.2'}}
        v, = simulate(c, 'op\nprint v(n_out)', 'v(n_out)')
        assert abs(v) < 0.5, (part, v)                       # switched on: 12 V supply almost all over R2


def test_op_amp_gain():
    if not _ready():
        return
    for part in ('TL072CP', 'LM358N', None):                # two duals and the default 741
        amp = {'ref': 'U1', 'kind': 'opamp', 'at': [20, 10]}
        c = {'parts': [{'ref': 'VP', 'kind': 'dc_power', 'at': [-12, 8], 'value': 15},
                       {'ref': 'VN', 'kind': 'dc_power', 'at': [-12, 22], 'value': 15},
                       {'ref': 'V1', 'kind': 'dc_power', 'at': [0, 20], 'value': '0.1'},
                       {'ref': 'R1', 'kind': 'resistor', 'at': [10, 30], 'value': '1k'},
                       {'ref': 'R2', 'kind': 'resistor', 'at': [26, 30], 'value': '9k'},
                       dict(amp, part=part) if part else amp, GND],
             'wires': [['VP.1', 'U1.VS+'], ['VN.2', 'U1.VS-'], ['V1.1', 'U1.IN+'], ['R1.2', 'U1.IN-', 'R2.1'],
                       ['R2.2', 'U1.OUT'], ['VP.2', 'VN.1', 'V1.2', 'R1.1', 'GND.1']], 'nets': {'out': 'U1.OUT'}}
        v, = simulate(c, 'op\nprint v(n_out)', 'v(n_out)')
        near(v, 1.0, 0.05)


if __name__ == '__main__':
    for k, f in list(globals().items()):
        if k.startswith('test_'):
            f(); print('ok' if _ready() else 'skip', k)
