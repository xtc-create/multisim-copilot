"""Build the catalog and the part library from the Multisim installed on this PC (nothing is downloaded).

Reads the master database MSCOMP_S.PRD (read-only) and cuts part bundles from the NI sample circuits that ship
with Multisim. Output goes to ~/.multisim-copilot (or MULTISIM_COPILOT_HOME). Needs: pip install access-parser.
"""
import glob
import json
import logging
import os
import sqlite3
import sys
import time

from . import donors, parts
from .writer import home

TABLES = ['SYS_COMPONENT', 'SYS_MODEL', 'SYS_SYMBOL_PICTURE', 'SYS_MAPPING_COMP_SYMBOL', 'SYS_MAPPING_COMP_MODEL',
          'SYS_CONFIGURATION', 'SYS_CONFIGURATION_GROUPS']
WIN_DB = [r'C:\ProgramData\National Instruments\Circuit Design Suite\1*\database\MSCOMP_S.PRD']
WIN_SAMPLES = [r'C:\Users\Public\Documents\National Instruments\Circuit Design Suite 1*\samples']


def find(patterns):
    hits = sorted(h for p in patterns for h in glob.glob(p))
    return hits[-1] if hits else None


def export_database(prd, out):
    from access_parser import AccessParser          # pip install access-parser
    logging.disable(logging.CRITICAL)
    db = AccessParser(prd)
    if os.path.exists(out):
        os.remove(out)
    con = sqlite3.connect(out)
    conv = lambda v: bytes(v) if isinstance(v, (bytes, bytearray)) else v if isinstance(v, (int, float, str)) or v is None else str(v)
    for t in TABLES:
        tb = db.parse_table(t)
        cols = list(tb)
        con.execute('create table "%s" (%s)' % (t, ','.join('"%s"' % c for c in cols)))
        con.executemany('insert into "%s" values (%s)' % (t, ','.join('?' * len(cols))),
                        ([conv(v) for v in r] for r in zip(*[tb[c] for c in cols])))
        con.commit()
        print('  %-26s %6d rows' % (t, len(tb[cols[0]]) if cols else 0), flush=True)
    fam = [dict(zip(['id', 'group', 'name', 'refdes'], r)) for r in
           con.execute('select Family_ID, Family_Group_ID, Family_Name, Template from SYS_CONFIGURATION')]
    grp = dict(con.execute('select Family_Group_ID, Family_Group from SYS_CONFIGURATION_GROUPS'))
    json.dump({'families': fam, 'groups': grp}, open(os.path.join(os.path.dirname(out), 'families.json'), 'w'))
    con.execute('create index if not exists comp_name on SYS_COMPONENT(Component_Name)')
    con.commit()


def main(prd=None, samples=None):
    out = home()
    os.makedirs(out, exist_ok=True)
    prd = prd or find(WIN_DB)
    samples = samples or find(WIN_SAMPLES)
    if not prd or not samples:
        sys.exit('Multisim not found. Give the paths:  python -m multisim_copilot setup --db MSCOMP_S.PRD --samples SAMPLES_FOLDER')
    t = time.time()
    print('reading parts from', prd)
    export_database(prd, os.path.join(out, 'msdb.sqlite'))
    print('cutting part bundles from', samples)
    lib = {'parts': donors.scan(samples)}
    for f in sorted(glob.glob(os.path.join(samples, '**', '*.ms14'), recursive=True), key=os.path.getsize):
        try:
            lib['net'] = parts.cut_net_pieces(f)
            break
        except StopIteration:
            continue
    parts.save_library(lib, os.path.join(out, 'donors.json'))
    print('done in %ds: %d part kinds -> %s' % (time.time() - t, len(lib['parts']), out))
