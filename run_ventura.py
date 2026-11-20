"""Ventura calibration: the generic 6 mm orifice (Cd 0.7) against the Ventura shunt
(5.1 mm, Cd 0.88; Pfeiffer et al., ESC Heart Fail 2024;11:2499).

Usage: python run_ventura.py
Part 1: orifice flow-pressure curves for both settings.
Part 2: both twins, rest and exercise, acute: no shunt / generic 6 mm / Ventura.
Takes about 1 minute.
"""
import json
import math
from pathlib import Path

import model
from model import TWINS, DEVICES, simulate, with_pericardium, exercise, shunt_flow

GENERIC = DEVICES['Generic orifice 6 mm (Cd 0.7)']
VENTURA = DEVICES['Ventura 5.1 mm (Cd 0.88)']
KEYS = ['CO', 'QpQs', 'Qsh', 'PCWP', 'RAP', 'LA_RA', 'mPAP', 'PVR_WU_meas', 'RVEDV', 'RV_coupling']


def area_mm2(d, cd):
    return cd * math.pi * d ** 2 / 4


def mean_flow_over_gradients(d, cd, mu, sd, n=4001):
    """Mean flow (L/min) when the LA-RA gradient is normally distributed across patients.
    Because flow rises with the square root of the gradient, this is below the flow at the
    mean gradient. Negative gradients give right-to-left (negative) flow."""
    tot = wsum = 0.0
    for i in range(n):
        x = mu - 6 * sd + 12 * sd * i / (n - 1)
        w = math.exp(-0.5 * ((x - mu) / sd) ** 2)
        tot += w * shunt_flow(x, d, cd) * 0.06
        wsum += w
    return tot / wsum


def row(tag, r):
    print(f"{tag:24s}" + ' '.join(f"{r[k]:7.2f}" for k in KEYS))


if __name__ == '__main__':
    print('Effective orifice area: generic 6 mm, Cd 0.7 = %.1f mm^2; Ventura 5.1 mm, Cd 0.88 = %.1f mm^2'
          % (area_mm2(*GENERIC), area_mm2(*VENTURA)))
    print('\nSteady flow (L/min) by LA-RA gradient')
    print(f"{'gradient (mmHg)':24s}" + ''.join(f"{g:7d}" for g in (2, 5, 10, 15, 20)))
    for name, (d, cd) in DEVICES.items():
        print(f"{name:24.24s}" + ''.join(f"{shunt_flow(g, d, cd) * 0.06:7.2f}" for g in (2, 5, 10, 15, 20)))
    # TEE comparison quoted in the reviewed paper for the RELIEVE-HF open-label cohort
    # (1137 +/- 463 mL/min at 5.1 +/- 3.9 mmHg). Check these against Pfeiffer 2024 itself.
    d, cd = VENTURA
    print('\nVentura at a single 5.1 mmHg gradient:            %.2f L/min' % (shunt_flow(5.1, d, cd) * 0.06))
    print('Ventura averaged over gradients 5.1 +/- 3.9 mmHg:  %.2f L/min' % mean_flow_over_gradients(d, cd, 5.1, 3.9))
    print('(TEE mean flow quoted in the paper: 1.14 L/min)')

    out = {}
    for kind, p0 in TWINS.items():
        p, y0 = with_pericardium(p0)
        print(f"\n===== {kind}, acute =====\n{'':24s}" + ' '.join(f"{k[:7]:>7s}" for k in KEYS))
        R = {}
        for state in ('rest', 'exercise'):
            q = p if state == 'rest' else exercise(p, kind)
            base, yb = simulate(q, y0=y0)
            R[state + '_none'] = base
            row(f'{state:8s} no shunt', base)
            for tag, (d, cd) in (('generic 6', GENERIC), ('Ventura', VENTURA)):
                model.SHUNT_CD = cd
                r, _ = simulate(q, d, y0=yb)
                R[f'{state}_{tag}'] = r
                row(f'{state:8s} {tag}', r)
        model.SHUNT_CD = GENERIC[1]
        out[kind] = R
    res = Path(__file__).parent / 'results'
    res.mkdir(exist_ok=True)
    (res / 'ventura.json').write_text(json.dumps(out, indent=1))
