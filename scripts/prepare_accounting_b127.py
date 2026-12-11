"""Daily metered series of Dryad building 127 for the energy-saving accounting example (2026-11-20, Claude).

Reads the raw Dryad files (hydronic heating systems in 216 commercial buildings, doi:10.5061/dryad.t4b8gtj8n, CC0)
and writes data/processed/accounting_b127_daily.json: per day, gas input and heat delivered to the building loop
(kWh), mean outdoor and return temperature, and how many hours had valid gas and heat. Days are kept even when
incomplete; the accounting module applies the data-quality gate and reports what it excluded.

Hour filters are the ones used in the stage 1 risk check (docs/research/2026-11-18/risk-validation/check_127.py):
gas hour needs >= 3 readings, 0 < gas < 1.2 x two nameplate inputs (meter glitch above that), heat >= 0.
Needs pyreadr (Anaconda environment). Usage: python prepare_accounting_b127.py <platform root>
"""
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pyreadr

ROOT = Path(sys.argv[1]).resolve()
RAW = ROOT / 'data' / 'raw' / 'hydronic_dryad_2024'
OUT = ROOT / 'data' / 'processed' / 'accounting_b127_daily.json'
TAG = 127
NAMEPLATE_INPUT_W = 2 * 732677.675          # metadata.csv b_input x b_number


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    hhw = pyreadr.read_r(RAW / 'hhw_system_data.rds')[None]
    hhw = hhw[hhw.tag == TAG][['datetime_UTC', 'hw', 't_out', 'ret']]
    anc = pyreadr.read_r(RAW / 'ancilliary_data.rds')[None]
    gas = anc[(anc.tag == TAG) & (anc.variable == 'gas')]
    gas = gas.assign(h=gas.datetime_UTC.dt.floor('h')).groupby('h').value.agg(['mean', 'count']).reset_index()
    gas.columns = ['datetime_UTC', 'gas', 'gas_n']
    df = hhw.merge(gas, on='datetime_UTC', how='left').set_index('datetime_UTC').sort_index()
    ok = (df.gas_n >= 3) & (df.gas > 0) & (df.gas < NAMEPLATE_INPUT_W * 1.2) & df.hw.notna() & (df.hw >= 0) & df.t_out.notna()
    d = df[ok]
    day = d.groupby(d.index.floor('D')).agg(gas=('gas', 'sum'), hw=('hw', 'sum'), hours=('gas', 'size'),
                                            t_out=('t_out', 'mean'), ret=('ret', 'mean'))
    rows = [{'date': t.strftime('%Y-%m-%d'), 'fuel': round(float(r.gas) / 1000, 2), 'service': round(float(r.hw) / 1000, 2),
             't_out': round(float(r.t_out), 2), 'return_temp': None if pd.isna(r.ret) else round(float(r.ret), 2),
             'valid_hours': int(r.hours)} for t, r in day.iterrows()]
    payload = {
        'metadata': {
            'source_id': 'hydronic_dryad_2024_b127', 'building_tag': TAG,
            'title': 'Data from hydronic heating systems in 216 commercial buildings (Dryad), building 127',
            'doi': '10.5061/dryad.t4b8gtj8n', 'license': 'CC0 1.0',
            'nature': 'public_measured', 'medium': 'hot water (condensing gas boilers), not steam',
            'equipment': '2 x Lochinvar Crest FBN2500, nominal efficiency 0.92 (metadata.csv)',
            'time_basis': 'UTC calendar days (source datetime_UTC)',
            'units': {'fuel': 'kWh gas input per day', 'service': 'kWh heat delivered to the building loop per day',
                      't_out': 'degC daily mean of valid hours', 'return_temp': 'degC daily mean', 'valid_hours': 'hours with valid gas and heat'},
            'metering_boundary': 'Station level: building gas meter and loop heat meter; no per-boiler fuel.',
            'hour_filters': 'gas >= 3 readings per hour, 0 < gas < 1.2 x two nameplate inputs, heat >= 0, outdoor temperature present',
            'raw_files': {name: sha256(RAW / name) for name in ('hhw_system_data.rds', 'ancilliary_data.rds')},
            'script': 'scripts/prepare_accounting_b127.py',
            'days': len(rows),
        },
        'rows': rows,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(OUT, len(rows), 'days', rows[0]['date'], rows[-1]['date'], sha256(OUT))


if __name__ == '__main__':
    main()
