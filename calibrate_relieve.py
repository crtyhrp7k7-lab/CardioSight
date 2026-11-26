"""Rebuild the paper's HFrEF and HFpEF twins on an alternative chamber parameter set.

Usage: python calibrate_relieve.py <set>        e.g. python calibrate_relieve.py tunay

Input and output: private/relieve_<set>.json (not part of the repository). For each twin it
gives the chamber tuples to use, the LV/RV Ees bounds, and optionally starting circulation
values. Every parameter not given there is taken from the published twin in model.py.

The circulation is then refitted, as in calibrate_twins.py, so the twin starts from the
published twin's resting hemodynamics (PCWP, RAP, mean PA pressure, cardiac output, MAP;
heart rate kept): stressed volume, PVR, SVR, LV Ees and RV Ees are fitted. Chamber passive
curves and ESPVR intercepts stay as given. Exercise settings stay as published.

Run the paper scripts on the result with CARDIOSIGHT_TWINS=<set>, e.g. (bash)
    CARDIOSIGHT_TWINS=tunay python run_acute.py
"""
import copy
import json
import sys
from pathlib import Path

import model
from calibrate_twins import fit_rest

HERE = Path(__file__).resolve().parent
TARGET_KEYS = ('PCWP', 'RAP', 'mPAP', 'CO', 'MAP')


def main(set_name):
    path = HERE / 'private' / f'relieve_{set_name}.json'
    data = json.loads(path.read_text(encoding='utf8'))
    for kind, t in data['twins'].items():
        published = copy.deepcopy(model.TWINS[kind])
        ref, _ = model.simulate(published)
        params = {k: list(v) if isinstance(v, tuple) else v for k, v in published.items()}
        params.update(t.get('start', {}))
        params.update(t['chambers'])
        t['params'] = params
        targets = {'rest': dict({k: ref[k] for k in TARGET_KEYS}, HR=published['HR'])}
        print(f"== {kind}: fit to published twin's resting hemodynamics", flush=True)
        p, got, m, _, hit = fit_rest(kind, t, targets)
        t['params'] = {k: list(v) if isinstance(v, tuple) else v for k, v in p.items()}
        t['calibration']['result'] = {
            'rest [model, target]': got,
            'rest volumes [model, published]': {k: [round(m[k], 1), round(ref[k], 1)] for k in
                                                ('LVEDV', 'LVESV', 'LVEF', 'RVEDV', 'RVEF', 'LAmax', 'RAmax', 'PAs', 'PAd')},
            'at a bound': hit}
        path.write_text(json.dumps(data, indent=1), encoding='utf8')
        print(json.dumps(t['calibration']['result'], indent=1), flush=True)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'tunay')
