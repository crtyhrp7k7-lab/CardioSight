"""
Closed-loop lumped-parameter (0D) cardiovascular model with an interatrial shunt.

Eight compartments: LV, RV, LA, RA (time-varying elastance with an exponential
passive pressure-volume relation), systemic arteries, systemic veins, pulmonary
arteries (capacitance) and a pulmonary venous reservoir.

Units: pressure mmHg, volume mL, time s, resistance mmHg*s/mL, compliance mL/mmHg.

Research model only. Not validated against patient data. Not for clinical use.
"""
import copy
import math
import os

RHO = 1.06        # blood density, g/mL
MMHG = 1333.2     # dyn/cm^2 per mmHg
STATE = ('LV', 'RV', 'LA', 'RA', 'SA', 'SV', 'PA', 'PV')

# ----------------------------------------------------------------------------
# Digital twins.  Chamber tuple = (Ees, V0, A, B) or (Ees, V0s, A, B, V0d):
#   P = e(t)*Ees*(V-V0s) + (1-e(t))*A*(exp(B*(V-V0d))-1),  V0d = V0s if omitted
# ----------------------------------------------------------------------------
HFREF = dict(
    HR=72, Tmax=0.30, Ta=0.17,
    LV=(1.05, 30, 1.60, 0.0170), RV=(0.38, 20, 0.90, 0.0160),
    LA=(0.22, 15, 0.55, 0.0300), RA=(0.30, 10, 0.70, 0.0350),
    Csa=1.10, Csv=70.0, Cpa=2.2, Cpv=9.0,
    SVR=1.15, Rvs=0.03, PVR=0.150, Rpv=0.012,
    Rmv=0.004, Rav=0.03, Rtv=0.004, Rpvv=0.02,
    SBV=1716)

HFPEF = dict(
    HR=70, Tmax=0.30, Ta=0.17,
    LV=(3.2, 10, 0.55, 0.0330), RV=(0.60, 10, 0.80, 0.0220),
    LA=(0.30, 10, 0.50, 0.0420), RA=(0.35, 10, 0.70, 0.0360),
    Csa=0.85, Csv=60.0, Cpa=2.8, Cpv=7.0,
    SVR=1.32, Rvs=0.03, PVR=0.125, Rpv=0.012,
    Rmv=0.004, Rav=0.03, Rtv=0.004, Rpvv=0.02,
    SBV=1350)

TWINS = {'HFrEF': HFREF, 'HFpEF': HFPEF}

# Exercise state: heart rate, SVR scale, LV/RV Ees scale, recruited stressed volume (mL);
# optional 'pvr' = exercise PVR scale with fixed vessels (default 0.85).
EXERCISE = {'HFrEF': dict(HR=110, svr=0.65, ino=1.20, dV=700),
            'HFpEF': dict(HR=100, svr=0.60, ino=1.15, dV=750)}

# Passive leg raise: stressed volume shifted from the legs (mL), heart rate unchanged.
LEG_RAISE = {}

# Cohort twins, loaded from a local file that is not part of the repository
# (private/twins.json; see calibrate_twins.py). COHORT_PHENOTYPE maps each to HFpEF/HFrEF.
COHORT_TWINS, COHORT_PHENOTYPE, COHORT_FIT = {}, {}, {}
ALL_TWINS = dict(TWINS)


def load_cohort_twins(path=None):
    """Read cohort twins from private/twins.json (if present) into COHORT_TWINS, ALL_TWINS,
    EXERCISE, LEG_RAISE and COHORT_FIT (chronic shunt response). Chamber lists become tuples; keys starting with '_' are skipped."""
    import json
    import os
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'private', 'twins.json')
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf8') as f:
        data = json.load(f)
    for name, t in data.get('twins', {}).items():
        COHORT_TWINS[name] = {k: tuple(v) if isinstance(v, list) else v for k, v in t['params'].items()}
        COHORT_PHENOTYPE[name] = t['phenotype']
        if 'exercise' in t:
            EXERCISE[name] = {k: v for k, v in t['exercise'].items() if not k.startswith('_')}
        if 'chronic_fit' in t:                  # from fit_chronic_response.py
            g = t['chronic_fit']['gain']
            COHORT_FIT[name] = dict(gain=float(g), pvr_rise=t['chronic_fit']['pvr_rise'])
        if 'leg_raise' in t:
            LEG_RAISE[name] = {k: v for k, v in t['leg_raise'].items() if not k.startswith('_')}
    ALL_TWINS.update(COHORT_TWINS)
    return COHORT_TWINS


load_cohort_twins()


def load_twin_set(name, path=None):
    """Replace the published HFrEF/HFpEF twins in place with an alternative parameter set
    from private/relieve_<name>.json (see calibrate_relieve.py), so every run script uses it
    unchanged. Selected with the environment variable CARDIOSIGHT_TWINS=<name>."""
    import json
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'private', f'relieve_{name}.json')
    with open(path, encoding='utf8') as f:
        data = json.load(f)
    for kind, t in data['twins'].items():
        TWINS[kind].clear()
        TWINS[kind].update({k: tuple(v) if isinstance(v, list) else v for k, v in t['params'].items()})
        if 'exercise' in t:
            EXERCISE[kind] = {k: v for k, v in t['exercise'].items() if not k.startswith('_')}
    return data


if os.environ.get('CARDIOSIGHT_TWINS'):
    load_twin_set(os.environ['CARDIOSIGHT_TWINS'])


# ----------------------------------------------------------------------------
# Elements
# ----------------------------------------------------------------------------
def e_vent(t, T, Tmax):
    """Ventricular activation, 0..1."""
    t = t % T
    if t < Tmax:
        return 0.5 * (1 - math.cos(math.pi * t / Tmax))
    if t < 1.5 * Tmax:
        return 0.5 * (1 + math.cos(2 * math.pi * (t - Tmax) / Tmax))
    return 0.0


def e_atr(t, T, Ta):
    """Atrial activation, 0..1; atrial systole ends near ventricular onset."""
    t = (t + 0.9 * Ta) % T
    if t < Ta:
        return 0.5 * (1 - math.cos(2 * math.pi * t / Ta))
    return 0.0


def chamber_pressure(V, e, Ees, V0, A, B, V0d=None):
    """Time-varying elastance. V0 is the end-systolic (ESPVR) volume intercept; V0d the
    passive (EDPVR) unstressed volume, which defaults to V0 (the original 4-tuple twins)."""
    V0d = V0 if V0d is None else V0d
    return e * Ees * (V - V0) + (1 - e) * A * (math.exp(B * (V - V0d)) - 1.0)


def passive_pressure(V, Ees, V0, A, B, V0d=None):
    V0d = V0 if V0d is None else V0d
    return A * (math.exp(B * (V - V0d)) - 1.0)


def v0d(chamber):
    """Passive unstressed volume of a chamber tuple (Ees, V0s, A, B[, V0d])."""
    return chamber[4] if len(chamber) > 4 else chamber[1]


def with_ees(chamber, scale):
    """Chamber tuple with Ees scaled; keeps V0d if present."""
    return (chamber[0] * scale,) + tuple(chamber[1:])


import os
SHUNT_CD = float(os.environ.get('SHUNT_CD', 0.7))   # orifice discharge coefficient

# Shunt device presets: name -> (diameter mm, discharge coefficient Cd).
# Ventura: 5.1 mm orifice, Cd 0.88-0.89 from CFD and bench tests, confirmed against TEE
# flow in the RELIEVE-HF open-label cohort (Pfeiffer et al., ESC Heart Fail 2024;11:2499).
DEVICES = {
    'Generic orifice 6 mm (Cd 0.7)': (6.0, 0.70),
    'Ventura 5.1 mm (Cd 0.88)': (5.1, 0.88),
}

# Pulmonary vascular distensibility alpha (fraction per mmHg) from multipoint
# pressure-flow plots (Malhotra et al., Circ Heart Fail 2016;9:e003011):
# controls 1.39 %/mmHg, HFpEF 0.92, HFrEF 0.84, PAH 0.40.
ALPHA = {'control': 0.0139, 'HFpEF': 0.0092, 'HFrEF': 0.0084, 'PAH': 0.0040}


def pulmonary_flow(Ppa, Ppv, p):
    """Flow through the pulmonary resistance (mL/s).

    Fixed resistance by default. If p['alpha'] is set, distensible vessels after
    Linehan et al. (J Appl Physiol 1992): vessel diameter rises by alpha per mmHg, so
    Q = [(1 + a*Ppa)^5 - (1 + a*Ppv)^5] / (5 * a * R0), with R0 = PVR * p['lin_k'] the
    resistance at zero distending pressure. As alpha -> 0 this is (Ppa - Ppv) / R0.
    """
    a = p.get('alpha')
    if not a:
        return (Ppa - Ppv) / p['PVR']
    x1 = max(1.0 + a * Ppa, 0.1)
    x2 = max(1.0 + a * Ppv, 0.1)
    return (x1 ** 5 - x2 ** 5) / (5.0 * a * p['PVR'] * p['lin_k'])


def ed_stiffness(chamber, V):
    """Passive end-diastolic stiffness dP/dV (mmHg/mL) at volume V."""
    A, B = chamber[2], chamber[3]
    return A * B * math.exp(B * (V - v0d(chamber)))


def shunt_flow(dP, d_mm, Cd=None):
    """Sharp-edged orifice. dP = P_LA - P_RA (mmHg). Returns mL/s, + = left to right.
    Cd defaults to SHUNT_CD (0.7, or the SHUNT_CD environment variable)."""
    if Cd is None:
        Cd = SHUNT_CD
    if d_mm <= 0:
        return 0.0
    area = math.pi * (d_mm / 20.0) ** 2             # cm^2
    v = math.sqrt(2 * abs(dP) * MMHG / RHO)         # cm/s
    return math.copysign(Cd * area * v, dP)


def regurgitant_flow(dP, eroa_cm2):
    """Backward flow through an incompetent AV valve (mL/s), orifice law with the
    effective regurgitant orifice area (EROA, cm^2) as the effective area.
    dP = ventricular minus atrial pressure; flow only when dP > 0."""
    if eroa_cm2 <= 0 or dP <= 0:
        return 0.0
    return eroa_cm2 * math.sqrt(2 * dP * MMHG / RHO)


def pressures(y, t, p):
    T = 60.0 / p['HR']
    ev = e_vent(t, T, p['Tmax'])
    ea = 0.0 if p.get('afib') else e_atr(t, T, p['Ta'])    # afib: no atrial contraction
    Vlv, Vrv, Vla, Vra, Vsa, Vsv, Vpa, Vpv = y
    pp = 0.0
    if p.get('peri'):
        Vref, phi, Kp = p['peri']
        x = (Vlv + Vrv + Vla + Vra - Vref) / phi
        if x > 0:
            pp = Kp * (math.exp(x) - 1.0)
    sl = sr = 0.0
    if p.get('septum'):
        # Diastolic ventricular interaction, referenced to the no-shunt beat so that
        # baseline is unchanged: a rise in one ventricle's passive pressure above its
        # baseline value at the same phase is partly transmitted to the other.
        s = p['septum']
        x = (t % T) / s['dt']
        i = int(x) % s['n']
        j = (i + 1) % s['n']
        f = x - int(x)
        base_rv = s['rv'][i] + f * (s['rv'][j] - s['rv'][i])
        base_lv = s['lv'][i] + f * (s['lv'][j] - s['lv'][i])
        sl = s['beta_rl'] * (1 - ev) * (passive_pressure(Vrv, *p['RV']) - base_rv)
        sr = s['beta_lr'] * (1 - ev) * (passive_pressure(Vlv, *p['LV']) - base_lv)
    return dict(
        lv=chamber_pressure(Vlv, ev, *p['LV']) + pp + sl, rv=chamber_pressure(Vrv, ev, *p['RV']) + pp + sr,
        la=chamber_pressure(Vla, ea, *p['LA']) + pp, ra=chamber_pressure(Vra, ea, *p['RA']) + pp,
        sa=Vsa / p['Csa'], sv=Vsv / p['Csv'], pa=Vpa / p['Cpa'], pv=Vpv / p['Cpv'], peri=pp)


def flows(P, p, d_mm):
    pos = lambda x: x if x > 0 else 0.0
    return dict(
        mv=pos(P['la'] - P['lv']) / p['Rmv'], av=pos(P['lv'] - P['sa']) / p['Rav'],
        tv=pos(P['ra'] - P['rv']) / p['Rtv'], pvv=pos(P['rv'] - P['pa']) / p['Rpvv'],
        sys=(P['sa'] - P['sv']) / p['SVR'], vr=(P['sv'] - P['ra']) / p['Rvs'],
        pul=pulmonary_flow(P['pa'], P['pv'], p), pvr=(P['pv'] - P['la']) / p['Rpv'],
        sh=shunt_flow(P['la'] - P['ra'], d_mm),
        mr=regurgitant_flow(P['lv'] - P['la'], p.get('MR', 0.0)),
        tr=regurgitant_flow(P['rv'] - P['ra'], p.get('TR', 0.0)))


def deriv(y, t, p, d_mm):
    Q = flows(pressures(y, t, p), p, d_mm)
    return [Q['mv'] - Q['mr'] - Q['av'], Q['tv'] - Q['tr'] - Q['pvv'],
            Q['pvr'] - Q['mv'] + Q['mr'] - Q['sh'], Q['vr'] - Q['tv'] + Q['tr'] + Q['sh'],
            Q['av'] - Q['sys'], Q['sys'] - Q['vr'],
            Q['pvv'] - Q['pul'], Q['pul'] - Q['pvr']]


def rk4(y, t, dt, p, d_mm):
    k1 = deriv(y, t, p, d_mm)
    k2 = deriv([a + 0.5 * dt * b for a, b in zip(y, k1)], t + 0.5 * dt, p, d_mm)
    k3 = deriv([a + 0.5 * dt * b for a, b in zip(y, k2)], t + 0.5 * dt, p, d_mm)
    k4 = deriv([a + dt * b for a, b in zip(y, k3)], t + dt, p, d_mm)
    return [a + dt / 6 * (b + 2 * c + 2 * d + e) for a, b, c, d, e in zip(y, k1, k2, k3, k4)]


# ----------------------------------------------------------------------------
# Simulation
# ----------------------------------------------------------------------------
def _init_state(p):
    y = [v0d(p['LV']) + 100, v0d(p['RV']) + 100, v0d(p['LA']) + 50, v0d(p['RA']) + 40]
    rest = p['SBV'] - 290
    Ct = p['Csa'] + p['Csv'] + p['Cpa'] + p['Cpv']
    return y + [rest * p[c] / Ct for c in ('Csa', 'Csv', 'Cpa', 'Cpv')]


def _set_sbv(y, p):
    """Make total stressed volume equal p['SBV']; any difference goes to the veins."""
    v0 = sum(v0d(p[c]) for c in ('LV', 'RV', 'LA', 'RA'))   # chamber unstressed volume
    y = list(y)
    y[5] += p['SBV'] - (sum(y) - v0)
    return y


def simulate(p, shunt_mm=0.0, y0=None, dt=0.0005, block=40, maxblocks=8, tol=0.02, trace=False):
    """Run to steady state. Returns (metrics of the final beat, final state).

    Integrates in blocks of `block` beats until mean LA pressure changes by less
    than `tol` mmHg between blocks. `y0` warm-starts from a previous state.
    trace=True adds m['trace']: the final beat's time, chamber volumes and pressures
    (every 4th step), for plotting.
    """
    T = 60.0 / p['HR']
    n = int(round(T / dt))
    y = _set_sbv(y0 if y0 else _init_state(p), p)
    prev = None
    for _ in range(maxblocks):
        for b in range(block):
            last = b == block - 1
            if last:
                rec = []
            for i in range(n):
                t = i * dt
                if last:
                    P = pressures(y, t, p)
                    rec.append((list(y), P, flows(P, p, shunt_mm)))
                y = rk4(y, t, dt, p, shunt_mm)
        mla = sum(r[1]['la'] for r in rec) / len(rec)
        if prev is not None and abs(mla - prev) < tol:
            break
        prev = mla

    mean = lambda f: sum(f(r) for r in rec) / len(rec)
    V = {k: [r[0][i] for r in rec] for i, k in enumerate(STATE)}
    Ppa = [r[1]['pa'] for r in rec]
    Psa = [r[1]['sa'] for r in rec]
    Qs = mean(lambda r: r[2]['av']) * 0.06
    Qp = mean(lambda r: r[2]['pvv']) * 0.06
    mRA = mean(lambda r: r[1]['ra'])
    m = dict(
        HR=p['HR'], CO=Qs, Qp=Qp, QpQs=Qp / Qs, Qsh=mean(lambda r: r[2]['sh']) * 0.06,
        PCWP=mla, LAv=max(r[1]['la'] for r in rec), LVEDP=rec[0][1]['lv'], RAP=mRA,
        LA_RA=mla - mRA,
        PAs=max(Ppa), PAd=min(Ppa), mPAP=sum(Ppa) / len(Ppa),
        Ppv=mean(lambda r: r[1]['pv']), PBV=mean(lambda r: r[0][6] + r[0][7]),
        AoS=max(Psa), AoD=min(Psa), MAP=sum(Psa) / len(Psa),
        LVEDV=max(V['LV']), LVESV=min(V['LV']), LVSV=max(V['LV']) - min(V['LV']),
        LVEF=100 * (max(V['LV']) - min(V['LV'])) / max(V['LV']),
        RVEDV=max(V['RV']), RVSV=max(V['RV']) - min(V['RV']),
        RVEF=100 * (max(V['RV']) - min(V['RV'])) / max(V['RV']),
        LAmax=max(V['LA']), RAmax=max(V['RA']),
        Pperi=mean(lambda r: r[1]['peri']),
        Vheart=max(sum(r[0][:4]) for r in rec), SBV=p['SBV'])
    # Clinical PVR from the simulated pressures and flow: (mPAP - PCWP) / Qp, Wood units.
    # With distensible vessels this is the operating PVR, which falls as flow and pressure rise.
    m['PVR_WU_meas'] = (m['mPAP'] - m['PCWP']) / Qp
    m['Rpul_eff'] = (m['mPAP'] - m['Ppv']) / (mean(lambda r: r[2]['pul']))   # mmHg*s/mL
    # Ventriculo-arterial coupling, Ees/Ea. Ees = the chamber's end-systolic elastance
    # parameter; Ea = end-systolic pressure / stroke volume. End-systole is taken at
    # end-ejection, not at minimum volume: with MR/TR the ventricle keeps emptying
    # backwards through isovolumic relaxation, so minimum volume falls at a much lower
    # pressure and Ea would be underestimated. End-ejection = the last sample of the
    # forward outflow that contains peak ventricular pressure (walking forward from the
    # peak), so a brief valve opening at end-diastole (low PA diastolic pressure) is ignored.
    for ch, i, key, valve in (('RV', 1, 'rv', 'pvv'), ('LV', 0, 'lv', 'av')):
        k = max(range(len(rec)), key=lambda j: rec[j][1][key])
        if rec[k][2][valve] > 0:
            while k + 1 < len(rec) and rec[k + 1][2][valve] > 0:
                k += 1
        else:  # no forward flow at peak pressure: fall back to minimum volume
            k = min(range(len(rec)), key=lambda j: rec[j][0][i])
        Ea = rec[k][1][key] / m[ch + 'SV']
        m[ch + '_Ees'], m[ch + '_Ea'], m[ch + '_coupling'] = p[ch][0], Ea, p[ch][0] / Ea
    # Valve regurgitation per beat (mL) and regurgitant fraction of total stroke volume.
    m['LVFSV'] = sum(r[2]['av'] for r in rec) * dt            # forward (aortic) stroke volume
    m['MR_RVol'] = sum(r[2]['mr'] for r in rec) * dt
    m['TR_RVol'] = sum(r[2]['tr'] for r in rec) * dt
    m['MR_RF'] = 100 * m['MR_RVol'] / m['LVSV'] if m['LVSV'] > 0 else 0.0
    m['TR_RF'] = 100 * m['TR_RVol'] / m['RVSV'] if m['RVSV'] > 0 else 0.0
    if trace:
        sel = rec[::4]
        m['trace'] = dict(
            t=[i * 4 * dt for i in range(len(sel))],
            **{'V' + k: [r[0][i] for r in sel] for i, k in enumerate(STATE[:4])},
            **{'P' + k.upper(): [r[1][k] for r in sel] for k in ('lv', 'rv', 'la', 'ra', 'sa', 'pa')})
    return m, y


# ----------------------------------------------------------------------------
# Scenario helpers
# ----------------------------------------------------------------------------
def with_pericardium(p0, k=0.08, Kp=3.0):
    """Add a pericardial constraint referenced to the twin's own no-shunt heart size.

    P_peri = Kp*(exp((V_heart - V_ref)/(k*V_ref)) - 1) for V_heart > V_ref, else 0,
    so the resting no-shunt state is unchanged. Returns (params, steady state).
    """
    b0, y0 = simulate(p0)
    p = copy.deepcopy(p0)
    p['peri'] = (b0['Vheart'], k * b0['Vheart'], Kp)
    return p, y0


def with_septum(p, y0, beta_rl, beta_lr=0.1, dt=0.0005):
    """Add diastolic ventricular interaction referenced to the no-shunt resting beat.

    beta_rl: fraction of the rise in RV passive pressure (above its baseline value at
    the same phase) transmitted to LV pressure; beta_lr: the reverse. Records one
    baseline beat from the steady state y0. Valid only at the baseline heart rate.
    """
    T = 60.0 / p['HR']
    n = int(round(T / dt))
    y, rv, lv = list(y0), [], []
    for i in range(n):
        rv.append(passive_pressure(y[1], *p['RV']))
        lv.append(passive_pressure(y[0], *p['LV']))
        y = rk4(y, i * dt, dt, p, 0.0)
    q = copy.deepcopy(p)
    q['septum'] = dict(beta_rl=beta_rl, beta_lr=beta_lr, dt=dt, n=n, rv=rv, lv=lv)
    return q


def exercise(p, kind, pvd=False):
    """Exercise state. pvd=True: PVR rises 40% and PA compliance falls 40%
    (pulmonary vascular disease) instead of PVR falling 15%.

    With distensible pulmonary vessels (p['alpha'] set) the fixed 15% fall is not
    applied: the fall in operating PVR comes from vessel distension at higher pressure
    and flow. The pvd changes (resistance x1.40, PA compliance x0.60) still apply."""
    q = copy.deepcopy(p)
    ex = EXERCISE[kind]
    q['HR'] = ex['HR']
    q['Tmax'], q['Ta'] = 0.24, 0.13
    q['SVR'] *= ex['svr']
    q['SBV'] += ex['dV']
    for ch in ('LV', 'RV'):
        q[ch] = with_ees(q[ch], ex['ino'])
    if pvd:
        q['PVR'] *= 1.40
        q['Cpa'] *= 0.60
    elif not q.get('alpha'):
        q['PVR'] *= ex.get('pvr', 0.85)
    return q


def leg_raise(p, kind):
    """Passive leg raise: adds the twin's leg-raise stressed volume; nothing else changes."""
    if kind not in LEG_RAISE:
        raise ValueError(f"No leg-raise state for twin '{kind}' (only cohort twins with RHC leg-raise data).")
    q = copy.deepcopy(p)
    q['SBV'] += LEG_RAISE[kind]['dV']
    return q


def with_distensible_pulmonary(p0, alpha, y0=None, iters=3):
    """Switch the pulmonary resistance to distensible vessels (Linehan), calibrated so
    that the resting no-shunt state is unchanged: the effective resistance at the twin's
    own resting pressures equals its fixed PVR. alpha in fraction per mmHg (see ALPHA).
    Returns (params, steady state). Run before with_pericardium / with_septum."""
    b, y = simulate(p0, y0=y0)
    if not alpha:
        return copy.deepcopy(p0), y
    target = b['Rpul_eff']
    a = alpha
    x1, x2 = 1 + a * b['mPAP'], 1 + a * b['Ppv']
    q = copy.deepcopy(p0)
    q['alpha'] = a
    q['lin_k'] = (x1 ** 5 - x2 ** 5) / (5 * a * (b['mPAP'] - b['Ppv']))   # mean-pressure estimate
    for _ in range(iters):                      # correct for pulsatility
        r, y = simulate(q, y0=y)
        q['lin_k'] *= target / r['Rpul_eff']
    return q, y


def solve_volume_arm(p, gain, map_set, y0, shunt_mm, hi=900.0, iters=9):
    """Steady-state stressed volume added by the volume arm of the reflex.

    dV = gain * (map_set - MAP(dV)), gain in mL/mmHg. gain = float('inf')
    restores mean arterial pressure to map_set. Returns (dV, metrics, params).
    """
    if gain == 0:
        r, _ = simulate(p, shunt_mm, y0=y0)
        return 0.0, r, p
    lo = 0.0
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        q = copy.deepcopy(p)
        q['SBV'] += mid
        r, _ = simulate(q, shunt_mm, y0=y0)
        deficit = map_set - r['MAP']
        g = deficit if gain == float('inf') else gain * max(deficit, 0.0) - mid
        if g > 0:
            lo = mid
        else:
            hi = mid
    return mid, r, q
