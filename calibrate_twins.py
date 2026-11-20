"""Calibrate cohort twins to right-heart-catheterization cohort medians.

Usage: python calibrate_twins.py [twin ...]      (default: every twin in private/twins.json)

Inputs live in private/ (not part of the repository):
  private/twins.json        cohort twins: chamber tuples, starting circulation, and per twin
                            "calibration": {cohort, assumed (e.g. MAP), ees_bounds, challenge}
  private/rhc_targets.json  cohort medians at rest and on the challenge, and paired changes
                            (written by private/rhc_targets.py)

Chamber passive and end-systolic parameters stay as given, except LV and RV Ees, which are
fitted inside the bounds given for the twin (lv_ees_bounds, rv_ees_bounds). Steps:
  1. Rest: stressed volume, PVR, SVR, LV Ees and RV Ees are fitted to PCWP, RAP, mPAP, CO
     (cohort medians) and MAP (assumed, the RHC sheet has none). RV Ees sets RV size and so
     RAP; LV Ees sets stroke volume.
  2. Challenge, from the fitted rest state:
     exercise   recruited volume, SVR scale and PVR scale fitted to the exercise medians
                (heart rate = cohort median; inotropy kept; pericardium on, as in scenarios);
     leg_raise  shifted stressed volume fitted to the median paired PCWP change.
Writes the fitted values back into private/twins.json, with achieved vs target values and
any fitted value that ended on a bound.
Takes a few minutes per twin.
"""
import copy
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

import model

HERE = Path(__file__).resolve().parent
TWINS_FILE = HERE / 'private' / 'twins.json'
TARGETS_FILE = HERE / 'private' / 'rhc_targets.json'

# residual scales: 1 mmHg for pressures, 0.2 L/min for CO, 5 mmHg for MAP
SCALE = dict(PCWP=1.0, RAP=1.0, mPAP=1.0, CO=0.2, MAP=5.0)


class Sim:
    """simulate() with a warm start carried between calls."""
    def __init__(self):
        self.y = None

    def __call__(self, p):
        m, y = model.simulate(p, y0=self.y)
        self.y = y
        return m


def rest_params(base, x):
    p = copy.deepcopy(base)
    p['SBV'], p['PVR'], p['SVR'], lv_ees, rv_ees = x
    p['LV'] = model.with_ees(p['LV'], lv_ees / p['LV'][0])
    p['RV'] = model.with_ees(p['RV'], rv_ees / p['RV'][0])
    return p


def at_bound(x, lo, hi, names):
    """Names of fitted values that ended within 1% of a bound (the fit wanted to go further)."""
    return [n for n, v, a, b in zip(names, x, lo, hi) if v - a < 0.01 * (b - a) or b - v < 0.01 * (b - a)]


def fit_rest(name, t, targets):
    cal = t['calibration']
    goal = dict(targets['rest'])
    goal.update(cal.get('assumed', {}))
    keys = [k for k in SCALE if k in goal]
    base = {k: tuple(v) if isinstance(v, list) else v for k, v in t['params'].items()}
    base['HR'] = targets['rest']['HR']
    clip = lambda v, b: min(max(v, b[0]), b[1])
    lvb, rvb = cal['lv_ees_bounds'], cal['rv_ees_bounds']
    x0 = [base['SBV'], base['PVR'], base['SVR'], clip(base['LV'][0], lvb), clip(base['RV'][0], rvb)]
    lo = [300.0, 0.01, 0.4, lvb[0], rvb[0]]
    hi = [4000.0, 0.40, 3.0, lvb[1], rvb[1]]
    sim = Sim()

    def res(x):
        m = sim(rest_params(base, x))
        r = [(m[k] - goal[k]) / SCALE[k] for k in keys]
        print(f"  {name} rest " + ' '.join(f"{k} {m[k]:.2f}" for k in keys), flush=True)
        return r

    sol = least_squares(res, x0, bounds=(lo, hi), x_scale=[200, 0.02, 0.1, 0.2, 0.05],
                        diff_step=0.01, max_nfev=60)
    p = rest_params(base, sol.x)
    m = sim(p)
    hit = at_bound(sol.x, lo, hi, ['SBV', 'PVR', 'SVR', 'LV Ees', 'RV Ees'])
    return p, {k: [round(m[k], 2), round(goal[k], 2)] for k in keys}, m, sim.y, hit


def fit_exercise(name, p, y_rest, targets, ex0):
    goal = targets['challenge_values']
    keys = [k for k in ('PCWP', 'RAP', 'mPAP', 'CO') if goal.get(k) is not None]
    # as in scenario runs: pericardium on, referenced to the twin's own resting heart volume
    p, y_rest = model.with_pericardium(p)
    sim = Sim()
    sim.y = y_rest

    def state(x):
        model.EXERCISE[name] = dict(ex0, HR=goal['HR'], dV=x[0], svr=x[1], pvr=x[2])
        return model.exercise(p, name)

    def res(x):
        m = sim(state(x))
        print(f"  {name} exercise " + ' '.join(f"{k} {m[k]:.2f}" for k in keys), flush=True)
        return [(m[k] - goal[k]) / SCALE[k] for k in keys]

    lo, hi = [0, 0.3, 0.4], [2500, 1.2, 1.5]
    x0 = [ex0.get('dV', 700), ex0.get('svr', 0.6), ex0.get('pvr', 0.85)]
    sol = least_squares(res, x0, bounds=(lo, hi), x_scale=[100, 0.05, 0.1], diff_step=0.01, max_nfev=40)
    m = sim(state(sol.x))
    ex = dict(ex0, HR=goal['HR'], dV=round(float(sol.x[0]), 1), svr=round(float(sol.x[1]), 3),
              pvr=round(float(sol.x[2]), 3))
    hit = at_bound(sol.x, lo, hi, ['exercise dV', 'exercise SVR scale', 'exercise PVR scale'])
    return ex, {k: [round(m[k], 2), round(goal[k], 2)] for k in keys}, hit


def fit_leg_raise(name, p, y_rest, m_rest, targets):
    d = targets['paired_change']
    sim = Sim()
    sim.y = y_rest
    goal_pcwp = m_rest['PCWP'] + d['PCWP']

    def run(dv):
        q = copy.deepcopy(p)
        q['SBV'] += dv
        return sim(q)

    lo, hi = 0.0, 1500.0
    for _ in range(12):                          # PCWP rises monotonically with volume
        mid = 0.5 * (lo + hi)
        if run(mid)['PCWP'] < goal_pcwp:
            lo = mid
        else:
            hi = mid
    m = run(mid)
    print(f"  {name} leg raise dV {mid:.0f} mL", flush=True)
    keys = [k for k in ('PCWP', 'RAP', 'mPAP', 'CO') if d.get(k) is not None]
    return {'dV': round(mid, 1)}, {k: [round(m[k] - m_rest[k], 2), round(d[k], 2)] for k in keys}


def main(names):
    data = json.loads(TWINS_FILE.read_text(encoding='utf8'))
    tg = json.loads(TARGETS_FILE.read_text(encoding='utf8'))
    for name in names or list(data['twins']):
        t = data['twins'][name]
        cal = t['calibration']
        targets = tg[cal['cohort']]
        print(f"== {name}: rest fit to {cal['cohort']} medians", flush=True)
        p, got, m, y, hit = fit_rest(name, t, targets)
        t['params'] = {k: list(v) if isinstance(v, tuple) else v for k, v in p.items()}
        report = {'rest [model, target]': got,
                  'rest volumes': {k: round(m[k], 1) for k in
                                   ('LVEDV', 'LVESV', 'LVEF', 'RVEDV', 'RVEF', 'LAmax', 'RAmax', 'Vheart')}}
        if cal['challenge'] == 'exercise':
            ex, got, hit_ex = fit_exercise(name, p, y, targets, {k: v for k, v in t['exercise'].items()
                                                                  if not k.startswith('_')})
            hit += hit_ex
            t['exercise'] = ex
            report['exercise [model, target]'] = got
        elif cal['challenge'] == 'leg_raise':
            lr, got = fit_leg_raise(name, p, y, m, targets)
            t['leg_raise'] = lr
            report['leg raise change [model, target]'] = got
        report['at a bound'] = hit
        t['calibration']['result'] = report
        TWINS_FILE.write_text(json.dumps(data, indent=1), encoding='utf8')
        print(json.dumps(report, indent=1), flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
