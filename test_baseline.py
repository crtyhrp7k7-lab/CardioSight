"""Regression check: reproduces the published baseline and acute-shunt values.

Run with:  python test_baseline.py      (or: pytest)
Takes about 25 seconds.
"""
from model import (TWINS, simulate, with_distensible_pulmonary, pulmonary_flow, exercise,
                   passive_pressure, chamber_pressure, with_ees)

# (no shunt, 6 mm shunt) at rest
EXPECTED = {
    'HFrEF': dict(CO=(4.14, 3.79), PCWP=(22.7, 16.2), RAP=(9.9, 11.4), mPAP=(33.9, 29.9),
                  LVEDV=(195.4, 183.5), LVEF=(29.5, 28.7), QpQs=(1.00, 1.34)),
    'HFpEF': dict(CO=(4.78, 4.46), PCWP=(19.7, 13.7), RAP=(8.9, 10.2), mPAP=(30.6, 26.3),
                  LVEDV=(124, 117), LVEF=(55.3, 54.6), QpQs=(1.00, 1.24)),
}
TOL = dict(CO=0.02, PCWP=0.15, RAP=0.15, mPAP=0.15, LVEDV=1.0, LVEF=0.15, QpQs=0.01)


def test_baseline_and_acute_shunt():
    for kind, p in TWINS.items():
        base, y = simulate(p)
        shunt, _ = simulate(p, 6.0, y0=y)
        for key, (b_exp, s_exp) in EXPECTED[kind].items():
            assert abs(base[key] - b_exp) <= TOL[key], (kind, key, 'base', base[key], b_exp)
            assert abs(shunt[key] - s_exp) <= TOL[key], (kind, key, 'shunt', shunt[key], s_exp)
        # flow continuity at steady state: Qp - Qs equals shunt flow
        assert abs(shunt['Qp'] - shunt['CO'] - shunt['Qsh']) < 0.02, (kind, 'continuity')


def test_distensible_pulmonary():
    # alpha -> 0 recovers the fixed resistance
    p = dict(TWINS['HFpEF'], alpha=1e-9, lin_k=1.0)
    assert abs(pulmonary_flow(30.0, 20.0, p) - 10.0 / p['PVR']) < 1e-3
    # calibration leaves the resting no-shunt state unchanged
    base, y = simulate(TWINS['HFpEF'])
    q, yq = with_distensible_pulmonary(TWINS['HFpEF'], 0.0092, y0=y)
    r, _ = simulate(q, y0=yq)
    for key in ('PCWP', 'mPAP', 'RAP'):
        assert abs(r[key] - base[key]) <= 0.15, ('distensible', key, r[key], base[key])
    assert abs(r['CO'] - base['CO']) <= 0.02
    # with distensible vessels, exercise PVR falls without the fixed 15% scaling
    assert exercise(q, 'HFpEF')['PVR'] == q['PVR']


def test_split_unstressed_volume():
    # a 5-tuple with V0d = V0s reproduces the 4-tuple twin exactly
    p = TWINS['HFpEF']
    q = dict(p, **{c: tuple(p[c]) + (p[c][1],) for c in ('LV', 'RV', 'LA', 'RA')})
    a, _ = simulate(p)
    b, _ = simulate(q)
    for key in ('PCWP', 'RAP', 'mPAP', 'CO', 'LVEDV'):
        assert abs(a[key] - b[key]) < 1e-9, ('split V0', key)
    # V0d moves only the passive curve, V0s only the end-systolic line
    ch = (2.0, 10.0, 1.0, 0.03, 40.0)
    assert abs(passive_pressure(40.0, *ch)) < 1e-12
    assert abs(chamber_pressure(60.0, 1.0, *ch) - 2.0 * 50.0) < 1e-12
    assert abs(with_ees(ch, 1.5)[0] - 3.0) < 1e-12 and with_ees(ch, 1.5)[1:] == ch[1:]


if __name__ == '__main__':
    test_baseline_and_acute_shunt()
    test_distensible_pulmonary()
    test_split_unstressed_volume()
    print('OK: baseline and acute-shunt values reproduced for both twins.')
