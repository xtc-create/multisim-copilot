"""Run a .ms14 in the user's own Multisim and read the numbers back (Windows only, Multisim installed).

Multisim's automation interface is 32-bit, so simulate.ps1 talks to it from the 32-bit PowerShell that is part of
Windows. It opens a copy of the file, lets Multisim make its own netlist of it and runs the analyses on that netlist
with a command file. (The interface itself only returns values of probes placed on the sheet, and hides errors.)
"""
import ast
import bisect
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

from . import analyses as A
from . import container, xmlio

HERE = os.path.dirname(os.path.abspath(__file__))
DONE = 'multisim-copilot-done'                               # simulate.ps1 waits for this line in the log


def _inside(block, *path):
    """What stands under path in a parsed SimState; [] where a file lacks it (NI's own files may)."""
    for name in path:
        block = next((v for k, _, v in block if k == name), [])
    return block


def saved_analyses(path):
    """[{type, title, plot: ['$out/$in', 'vv1#branch'], settings}] of the batch saved in the file, in order."""
    raw = xmlio.unstr(next(xmlio.parse(container.read(path)).iter('CIITDiagram')).get('SimState'))
    items, _ = A.parse(raw.replace('\ue001', '\n'))
    out = []
    for kind, t, block in _inside(items, 'SIMULATION_INFO', 'ANALYSES', 'ANALYSIS_LIST'):
        if t != 'list' or _inside(block, 'ANALYSIS_ID') == []:       # shortcut: A.parse loses its place in a parameter sweep; teach it the arrays when we write sweeps
            continue
        nodes = [{k: v for k, _, v in n[2]} for n in _inside(block, 'NODES', 'Nodes') if n[0] == 'NODE']
        out.append(dict(type=kind.lower(), title=re.sub(r'\\(.)', r'\1', _inside(block, 'PLOT_TITLE') or ''),
                        plot=[n['NAME'] for n in nodes if n.get('GROUP') == A.SELECTED],
                        set={k: v for k, t, v in _inside(block, 'ANALYSIS') if t != 'list'}))
    return out


def command(a):
    """SPICE command of one analysis, None if it is a type this module cannot run."""
    s = a['set']
    if a['type'] == 'ac':
        return 'ac %s %s %s %s' % (s['VARIATION'], s['NPOINTS_PER_VARIATION'], s['FSTART'], s['FSTOP'])
    if a['type'] == 'tran':
        step = (float(s['TSTOP']) - float(s['TSTART'])) / 1000 if s['TMAX'] == 'calculate' else float(s['TMAX'])
        return 'tran %.12g %s %s %.12g' % (step, s['TSTOP'], s['TSTART'], step)
    return 'op' if a['type'] == 'op' else None


def read_raw(path):
    """SPICE raw file (ascii) -> {'v(out)': [values], 'time': [...]}; complex values for AC."""
    head, _, body = open(path, encoding='latin-1').read().replace('\r', '').partition('Values:\n')
    n = int(re.search(r'No\. Variables:\s*(\d+)', head).group(1))
    rows = head.partition('\nVariables:\n')[2].lower().split('\n')[:n]              # Multisim puts the name last, ngspice second
    names = [next((c for c in r.split() if re.fullmatch(r'[vi]\(.*\)|time|frequency', c)), r) for r in rows]
    num = lambda t: complex(*map(float, t.split(','))) if ',' in t else float(t)
    values = [num(t) for i, t in enumerate(body.split()) if i % (n + 1)]             # every point starts with its index
    return {name: values[k::n] for k, name in enumerate(names)}


def values_of(var, data):
    """Values of a plot variable ('$out/$in', 'vv1#branch') from raw data; None if it holds something unknown."""
    m = re.fullmatch(r'(\S+)#branch', var)
    if m:
        return data.get('i(%s)' % m.group(1))
    if not A._is_math(var):
        return None
    names = sorted(set(re.findall(r'\$([a-z0-9_]+)', var)))
    if any('v(%s)' % n not in data for n in names):
        return None
    code = compile(ast.parse(var.replace('$', 'net_'), mode='eval'), 'plot', 'eval')      # _is_math: nets, numbers, + - * /
    out = []
    for row in zip(*[data['v(%s)' % n] for n in names]):
        try:
            out.append(eval(code, {'__builtins__': {}}, {'net_' + n: v for n, v in zip(names, row)}))
        except ZeroDivisionError:
            out.append(math.nan)
    return out


def source_name(element, parts):
    """'vv1' -> 'V1', 'vccvee' -> 'VEE': the part behind a simulator element; None for the helpers Multisim adds."""
    return next((r for r in parts if element in ('v' + r.lower(), 'vcc' + r.lower())), None)


def label(var, parts):
    """'$out/$in' -> 'V(out)/V(in)', 'vv1#branch' -> 'I(V1)'."""
    m = re.fullmatch(r'(\S+)#branch', var)
    if m:
        return 'I(%s)' % (source_name(m.group(1), parts) or m.group(1))
    return re.sub(r'\$([a-z0-9_]+)', r'V(\1)', var)


def eng(v, unit=''):
    """0.0213 -> '21.3 m' + unit."""
    if v != v:
        return 'undefined'
    for p, m in (('G', 1e9), ('M', 1e6), ('k', 1e3), ('', 1), ('m', 1e-3), ('u', 1e-6), ('n', 1e-9), ('p', 1e-12)):
        if abs(v) >= m * 0.99995:
            return '%.4g %s%s' % (v / m, p, unit)
    return '0 ' + unit


def nets_of(report):
    """Multisim's netlist report -> {net: ['R1.2', 'C1.1']}, net names in lower case like the simulator writes them."""
    nets = {}
    for l in report.replace('\r', '').split('\n'):
        r = re.split(r'\s{2,}', l.strip())
        if len(r) == 4 and r[3] != 'Pin' and r[2] != 'Ground':
            nets.setdefault(r[0].lower(), []).append('%s.%s' % (r[2], r[3]))
    return nets


def _tran(name, t, y):
    unit = 'A' if name.startswith('I(') else 'V' if '/' not in name else ''
    area = sum((t[i + 1] - t[i]) * (y[i] + y[i + 1]) / 2 for i in range(len(t) - 1))
    return '%s: min %s, max %s, average %s, at the end %s' % (name, eng(min(y), unit), eng(max(y), unit),
                                                             eng(area / ((t[-1] - t[0]) or 1), unit), eng(y[-1], unit))


def _ac(name, f, y):
    f = [abs(v) for v in f]
    db = [20 * math.log10(abs(v)) if v == v and abs(v) > 0 else -400.0 for v in y]
    top = max(range(len(db)), key=db.__getitem__)
    out = '%s: max %.2f dB at %s' % (name, db[top], eng(f[top], 'Hz'))
    cuts = []
    for i in range(len(f) - 1):                           # where it crosses 3 dB under the maximum
        a, b = db[i] - db[top] + 3.0103, db[i + 1] - db[top] + 3.0103
        if (a > 0) != (b > 0):
            cuts.append(math.exp(math.log(f[i]) + (math.log(f[i + 1]) - math.log(f[i])) * a / (a - b)))
    out += '; 3 dB below that at ' + ', '.join(eng(c, 'Hz') for c in cuts[:6]) if cuts else '; never 3 dB below that'
    marks, x = [], 10 ** math.ceil(math.log10(f[0]) - 1e-9)
    while x <= f[-1] * 1.0001 and len(marks) < 12:
        i = min(bisect.bisect_left(f, x * 0.9999), len(f) - 1)
        marks.append('%s: %.2f dB, %.0f deg' % (eng(f[i], 'Hz'), db[i], math.degrees(math.atan2(complex(y[i]).imag, complex(y[i]).real))))
        x *= 10
    return out + '\n    ' + ' | '.join(marks)


def multisim(circuit, commands, folder, timeout):
    """Run simulate.ps1 on a copy of the circuit; returns what it wrote (dict). Never touches other Multisim windows."""
    shell = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'SysWOW64', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    if os.name != 'nt' or not os.path.exists(shell):
        raise ValueError('simulate needs Windows with Multisim installed')
    p = subprocess.Popen([shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(HERE, 'simulate.ps1'),
                          '-Circuit', circuit, '-Commands', commands, '-Folder', folder],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace',
                         creationflags=0x08000000)                                         # no console window
    try:
        said, late = p.communicate(timeout=timeout)[0], False
    except subprocess.TimeoutExpired:
        p.kill()
        said, late = '', True
        pid = os.path.join(folder, 'multisim.pid')
        for n in open(pid).read().split() if os.path.exists(pid) else []:
            subprocess.run(['taskkill', '/F', '/PID', n], capture_output=True)
    result = os.path.join(folder, 'result.json')
    r = json.load(open(result, encoding='utf-8-sig')) if os.path.exists(result) else None
    if late and r:
        r['errors'] = list(r['errors']) + ['Multisim did not finish in %d s and was closed' % timeout]
    elif not r:
        raise ValueError('Multisim did not finish in %d s (a message box, or a very long simulation)' % timeout if late
                         else 'Multisim did not answer: %s' % (said.strip()[-600:] or 'no message'))
    return r


def run(path, timeout=100, engine=multisim):
    """Simulate a .ms14: the DC operating point, then the analyses saved in it. -> (report text, picture path or None)"""
    path = os.path.abspath(os.path.expanduser(path))
    jobs = [dict(type='op', title='', plot=[], set={})] + [a for a in saved_analyses(path) if a['type'] != 'op']
    folder = tempfile.mkdtemp(prefix='multisim-copilot-')
    file = lambda name: os.path.join(folder, name)
    copy = file('circuit.ms14')                          # a short name, or the columns of Multisim's netlist report break
    shutil.copyfile(path, copy)
    lines = ['source "%s"' % file('net.cir'),          # simulate.ps1 writes it: Multisim's own netlist
             'set filetype=ascii', 'save all']
    for i, a in enumerate(jobs):
        if command(a):
            lines += [command(a), 'write "%s" all' % file('%d.raw' % i)]
    with open(file('run.cir'), 'w') as f:
        f.write('\n'.join(lines + ['echo %s' % DONE]) + '\n')
    said = engine(copy, file('run.cir'), folder, timeout)
    if not said.get('version'):
        raise ValueError('; '.join(said['errors']) or 'Multisim did not start')
    log = open(file('run.log'), encoding='latin-1').read() if os.path.exists(file('run.log')) else ''
    out = ['%s ran %s' % (said['version'], os.path.basename(path))]
    out += ['ERROR ' + e for e in said.get('errors') or []]
    out += ['SIMULATOR ' + l for l in dict.fromkeys(l.strip() for l in log.split('\n'))           # Multisim logs every line twice
            if re.search(r'(?i)\b(error|warning|singular|failed|aborted)\b', l) and not l.startswith(('source ', 'write ', 'Command:'))][:12]
    nets = nets_of(said.get('netlist') or '')
    parts = sorted({pin.split('.')[0] for pins in nets.values() for pin in pins})
    for i, a in enumerate(jobs):
        head = {'op': 'DC operating point', 'tran': 'Transient', 'ac': 'AC sweep'}.get(a['type'], a['type']) + (' "%s"' % a['title'] if a['title'] else '')
        if not command(a):
            out.append('%s: not run, only AC sweep, transient and DC operating point are supported' % head)
            continue
        if not os.path.exists(file('%d.raw' % i)):
            out.append('%s: NO RESULT, the simulator could not finish it' % head)
            continue
        data = read_raw(file('%d.raw' % i))
        if a['type'] == 'op':
            out.append(head + ':')
            out += ['  V(%s) = %s   [%s]' % (n, eng(data['v(%s)' % n][0], 'V'), ' '.join(pins))
                    for n, pins in nets.items() if 'v(%s)' % n in data]
            amps = {source_name(k[2:-1], parts): v[0] for k, v in data.items() if k.startswith('i(')}
            out += ['  I(%s) = %s' % (r, eng(v, 'A')) for r, v in amps.items() if r]
            if any(amps):
                out.append('  (current into the + pin: negative = the source delivers)')
            continue
        x = data['frequency' if a['type'] == 'ac' else 'time']
        out.append('%s, %s .. %s, %d points:' % (head, *(eng(abs(v), 'Hz' if a['type'] == 'ac' else 's') for v in (x[0], x[-1])), len(x)))
        for var in a['plot']:
            y = values_of(var, data)
            out.append('  ' + (label(var, parts) + ': cannot be worked out here, look at it in the Grapher' if y is None
                               else (_ac if a['type'] == 'ac' else _tran)(label(var, parts), x, y)))
    return '\n'.join(out), said.get('picture')
