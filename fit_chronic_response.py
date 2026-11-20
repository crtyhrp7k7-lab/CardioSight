"""Fit the chronic shunt response (volume-arm gain, post-shunt PVR rise) of a cohort twin.

Usage: python fit_chronic_response.py [twin ...]   (default: every cohort twin)

The published twins' chronic settings (scenario.FIT) were chosen to match 12-month
echocardiographic remodeling: percent changes in LVEDV, LA, RV and RA volume, shunt
against no shunt at rest. For a cohort twin, this script reproduces the same remodeling
pattern rather than reusing the parameters: it computes the pattern of the published twin
of the same phenotype at its own FIT (6 mm, model.SHUNT_CD, pericardium on, rest, as in
run_echo_matrix.py), then grid-searches gain x PVR rise on the cohort twin for the closest
match (least squares on the four percent changes). The best fit is written to
private/twins.json as the twin's "chronic_fit", which scenario.FIT then uses.
Takes about 10 minutes per twin.
"""
import copy
import json
import sys
from pathlib import Path

import model
import scenario
from model import simulate, with_pericardium, solve_volume_arm

INF = float('inf')
D_MM = 6.0
PCT = ('LVEDV', 'LAmax', 'RVEDV', 'RAmax')
GAINS = (0.0, 10.0, 20.0, 40.0, INF)
RISES = (0.0, 0.25, 0.5, 0.75, 1.0)
TWINS_FILE = Path(__file__).resolve().parent / 'private' / 'twins.json'


def remodeling(p0, gain, rise):
    """Percent volume changes (and absolute pressure changes) for one chronic setting."""
    p, y0 = with_pericardium(p0)
    b, yb = simulate(p, y0=y0)
    q = copy.deepcopy(p)
    q['PVR'] *= 1 + rise
    dv, s, _ = solve_volume_arm(q, gain, b['MAP'], yb, D_MM, hi=scenario.VOLUME_CAP)
    pct = {k: 100 * (s[k] - b[k]) / b[k] for k in PCT}
    dp = {k: s[k] - b[k] for k in ('PCWP', 'RAP', 'mPAP', 'CO', 'MAP')}
    return pct, dp, dv


def main(names):
    data = json.loads(TWINS_FILE.read_text(encoding='utf8'))
    for name in names or list(model.COHORT_TWINS):
        ph = model.COHORT_PHENOTYPE[name]
        ref = scenario.FIT[ph]                  # the published twin's chronic setting
        target, tdp, tdv = remodeling(model.TWINS[ph], ref['gain'], ref['pvr_rise'])
        print(f"== {name}: target = published {ph} twin at gain {ref['gain']}, rise {ref['pvr_rise']}: "
              + ' '.join(f"{k} {v:+.1f}%" for k, v in target.items()) + f" (dV {tdv:.0f})", flush=True)
        best = None
        for g in GAINS:
            for r in RISES:
                pct, dp, dv = remodeling(model.COHORT_TWINS[name], g, r)
                err = sum((pct[k] - target[k]) ** 2 for k in PCT)
                print(f"  gain {str(g):>4s} rise {r:4.2f} | dV {dv:4.0f} | " + ' '.join(f"{pct[k]:+5.1f}" for k in PCT)
                      + f" | err {err:6.1f} | dPCWP {dp['PCWP']:+.1f} dRAP {dp['RAP']:+.1f} dmPAP {dp['mPAP']:+.1f}",
                      flush=True)
                if best is None or err < best[0]:
                    best = (err, g, r, pct, dp, dv)
        err, g, r, pct, dp, dv = best
        data['twins'][name]['chronic_fit'] = dict(
            gain=('inf' if g == INF else g), pvr_rise=r, dV=round(dv, 1), sq_error=round(err, 2),
            achieved_pct={k: round(v, 2) for k, v in pct.items()},
            target_pct={k: round(v, 2) for k, v in target.items()},
            target_source=f"published {ph} twin at its FIT", on_grid_edge=g in (GAINS[0], GAINS[-1]) or r in (RISES[0], RISES[-1]))
        TWINS_FILE.write_text(json.dumps(data, indent=1), encoding='utf8')
        print(f"  best: gain {g}, rise {r}, error {err:.1f}", flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
