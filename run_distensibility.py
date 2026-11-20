"""Distensible pulmonary vessels (Linehan) and the hidden pulmonary vascular disease case.

Usage: python run_distensibility.py [twin]      (default HFpEF; or HFrEF)
Shunt: Ventura, 5.1 mm, Cd 0.88; acute; pericardium on (as in run_scenarios.py).

Each pulmonary-vessel setting is calibrated so the resting no-shunt state is the same.
Distensibility alpha (%/mmHg) from Malhotra et al., Circ Heart Fail 2016: controls 1.39,
HFpEF 0.92, PAH 0.40. "PVD remodeling" = the original model's exercise pulmonary vascular
disease change (resistance x1.40, PA compliance x0.60).

Block A: the twin as published (resting PVR about 2.3 WU in HFpEF).
Block B: the same twin with resting PVR x0.6 (about 1.4 WU), the range of the responders
in REDUCE LAP-HF II (exercise PVR < 1.74 WU).
Takes about 5 minutes.
"""
import json
import sys
from pathlib import Path

import model
from model import TWINS, DEVICES, simulate, with_pericardium, with_distensible_pulmonary, exercise

D_MM, CD = DEVICES['Ventura 5.1 mm (Cd 0.88)']
CUTOFF = 1.74          # exercise PVR (WU) separating responders, REDUCE LAP-HF II

# (label, alpha in %/mmHg or None for fixed PVR, PVD remodeling on exercise)
SETTINGS = [
    ('fixed PVR (original)', None, False),
    ('fixed PVR + PVD (original)', None, True),
    ('alpha 1.39 (control)', 1.39, False),
    ('alpha 0.92 (HFpEF)', 0.92, False),
    ('alpha 0.40 (PAH-level)', 0.40, False),
    ('alpha 0.40 + PVD', 0.40, True),
]
BLOCKS = [('A: twin as published', 1.0), ('B: resting PVR x0.6', 0.6)]


def run_setting(p0, kind, alpha, pvd):
    q, y = with_distensible_pulmonary(p0, alpha / 100 if alpha else 0)
    q, y = with_pericardium(q)
    out = {}
    for state in ('rest', 'ex'):
        s = q if state == 'rest' else exercise(q, kind, pvd)
        base, yb = simulate(s, y0=y)
        shunt, _ = simulate(s, D_MM, y0=yb)
        out[state] = dict(base=base, shunt=shunt)
    return out


def fmt_change(b, s, k, f='{:5.1f}'):
    dp = '{:+.2f}' if '.2f' in f else '{:+.1f}'
    return (f + ' -> ' + f + ' (' + dp + ')').format(b[k], s[k], s[k] - b[k])


if __name__ == '__main__':
    kind = sys.argv[1] if len(sys.argv) > 1 else 'HFpEF'
    model.SHUNT_CD = CD
    results = {}
    for bname, mult in BLOCKS:
        p0 = dict(TWINS[kind])
        p0['PVR'] = TWINS[kind]['PVR'] * mult
        print(f"\n=========== {kind}, {bname}; Ventura {D_MM} mm, acute ===========")
        results[bname] = {}
        for label, alpha, pvd in SETTINGS:
            r = run_setting(p0, kind, alpha, pvd)
            results[bname][label] = r
            rb, rs = r['rest']['base'], r['rest']['shunt']
            eb, es = r['ex']['base'], r['ex']['shunt']
            flag = 'NON-RESPONDER range' if eb['PVR_WU_meas'] >= CUTOFF else 'responder range'
            print(f"\n{label}   [exercise PVR {eb['PVR_WU_meas']:.2f} WU: {flag}]")
            print(f"  {'':10s}{'PCWP':>24s}{'RAP':>24s}{'mPAP':>24s}{'PVR (WU)':>28s}{'Qp/Qs':>7s}{'RV Ees/Ea':>22s}")
            for st, b, s in (('rest', rb, rs), ('exercise', eb, es)):
                print(f"  {st:10s}{fmt_change(b, s, 'PCWP'):>24s}{fmt_change(b, s, 'RAP'):>24s}"
                      f"{fmt_change(b, s, 'mPAP'):>24s}{fmt_change(b, s, 'PVR_WU_meas', '{:5.2f}'):>28s}"
                      f"{s['QpQs']:7.2f}{fmt_change(b, s, 'RV_coupling', '{:4.2f}'):>22s}")
    res = Path(__file__).parent / 'results'
    res.mkdir(exist_ok=True)
    (res / f'distensibility_{kind}.json').write_text(json.dumps(results, indent=1))
