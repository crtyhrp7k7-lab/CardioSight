# Interatrial shunt digital twins: HFrEF and HFpEF

A closed-loop, lumped-parameter cardiovascular model used to study why an
interatrial shunt might help in heart failure with reduced ejection fraction
(HFrEF) and harm in heart failure with preserved ejection fraction (HFpEF).

It accompanies the technical paper *Mechanistic Basis for Differential Effects
of Interatrial Shunting in HFrEF and HFpEF: A Lumped-Parameter Digital Twin
Analysis* (Alan Eskuri and Claude, 2026), which sets the model against the
RELIEVE-HF echocardiographic findings of
[Zile et al., JACC Cardiovasc Imaging 2026;19:1-15](https://doi.org/10.1016/j.jcmg.2025.08.005).

> **Research model only.** The two twins are hand-tuned representative patients,
> not fits to patient data. Nothing here has been validated against invasive
> measurements in shunt recipients. Not for clinical use.

## Quick start

Requires Python 3.8 or later. No third-party packages.

```
python test_baseline.py        # about 15 s; confirms your copy reproduces the baseline
python run_acute.py            # baseline vs 6 mm shunt, both twins
python run_acute.py 8          # same, 8 mm shunt
```

Every `run_*.py` script takes the shunt diameter in mm as an optional argument
(default 6), prints a table, and writes JSON to `results/`.

## Desktop interface

```
python launcher.py             # needs matplotlib for the plots: pip install matplotlib
```

**Scenario builder** tab: tune one patient and compare a treated scenario against the
same patient untreated (table of pressures, volumes, flows and coupling; LV, RV and atrial
PV loops; LA/RA/PA pressure waveforms). Controls:

- Patient: HFpEF or HFrEF twin, sinus rhythm or AF, rest or exercise (optionally with
  pulmonary vascular disease), and multipliers on contractility, diastolic stiffness,
  SVR, PVR, PA compliance, venous capacitance and stressed volume; pericardium and septal
  interaction; pulmonary vascular distensibility alpha (0 = fixed PVR).
- Interatrial shunt 0-10 mm, discharge coefficient (or a device preset: generic 6 mm orifice,
  Cd 0.7; Ventura 5.1 mm, Cd 0.88), acute or chronic (reflex volume
  retention and post-shunt PVR rise, with editable gain and PVR rise).
- Mitral and tricuspid regurgitation: none/mild/moderate/severe, modeled as a fixed
  effective regurgitant orifice area (MR 0.10/0.30/0.50 cm^2, TR 0.10/0.30/0.70 cm^2,
  editable), optionally with chronic volume compensation. The resulting regurgitant
  volume and fraction are reported with their guideline class.
- Therapies: baroreflex activation (0-100%), sotatercept (0-100%, a PVR reduction of up
  to 30%), pulmonary artery denervation (yes/no). Effect sizes are assumptions and are
  editable in the panel.

The same engine is available from Python as `scenario.run_scenario` (see `scenario.py`).
A run takes about 40-90 s; the untreated patient is cached when only therapies change.

**Paper scripts** tab: runs the `run_*.py` scripts below and shows their output.

### Sharing the app (Windows)

```
python make_release.py         # writes dist/CardioSight-Shunt-Simulator-<date>-<commit>.zip
```

The recipient extracts the zip and double-clicks `install.bat` (instructions in
`INSTALL.txt`). The installer needs no administrator rights. It copies the app to
`%LOCALAPPDATA%\Programs\CardioSight Shunt Simulator` and finds Python 3.8+, installing it
with winget if it is missing. It then creates a private `.venv` with matplotlib, runs
`test_baseline.py`, and adds Desktop and Start Menu shortcuts. `uninstall.bat` in the
install folder removes everything.

## What each script reproduces

| Script | Paper section | Run time |
| --- | --- | --- |
| `run_acute.py` | Methods baseline table; Results 1, acute effects at rest | ~15 s |
| `run_rv_compliance.py` | Results 1, right-heart compliance in isolation | a few minutes |
| `run_scenarios.py` | Results 2, exercise, pulmonary vascular disease, volume retention | a few minutes |
| `run_reflex.py` | Results 3, cardiac arm against volume arm (gain sweep) | a few minutes |
| `run_echo_matrix.py` | Results 3, settings that match the trial echocardiograms; operating stiffness | a few minutes |
| `run_bat.py` | Results 4, predicted effect of adding baroreflex activation therapy (assumed effect sizes) | about 7 minutes |
| `run_la_volume.py` | Results 3, left atrial volume: extra retention and ventricular interaction (run once per twin: `HFpEF`, `HFrEF`) | about 5 minutes |
| `run_af.py` | Results 3, loss of atrial contraction and left atrial volume (run once per twin) | about 3 minutes |
| `run_padn.py` | Extension: shunt with pulmonary artery denervation (PADN), assumed effect sizes (run once per twin) | about 3 minutes |
| `run_triple.py` | Extension: shunt with BAT and PADN together (run once per twin) | about 4 minutes |
| `run_coupling.py` | Extension: RV and LV ventriculo-arterial coupling (Ees/Ea) for the triple-therapy arms (run once per twin) | about 4 minutes |
| `run_ventura.py` | Extension: generic 6 mm orifice (Cd 0.7) against the Ventura shunt (5.1 mm, Cd 0.88), both twins, rest and exercise | about 30 s |
| `run_distensibility.py` | Extension: distensible pulmonary vessels and the hidden pulmonary vascular disease case, Ventura shunt (run once per twin) | about 3 minutes |

`expected_output/` holds the printed output of each script for a 6 mm shunt, so
you can compare your run with the numbers in the paper.

## The model

`model.py` contains everything: parameters for both twins, the equations, the
integrator and the scenario helpers.

- **Chambers.** LV, RV, LA and RA use time-varying elastance:
  `P = e(t)*Ees*(V-V0s) + (1-e(t))*A*(exp(B*(V-V0d))-1)`. A chamber tuple is
  `(Ees, V0, A, B)` (one intercept, as in the published twins) or
  `(Ees, V0s, A, B, V0d)`, with separate end-systolic and passive unstressed volumes.
- **Vessels.** Systemic arteries, systemic veins, pulmonary arteries and a
  pulmonary venous reservoir are linear capacitances joined by resistances.
  Valves pass forward flow only, unless MR/TR is set (regurgitant orifice, `scenario.py`).
- **Shunt.** Sharp-edged orifice, `Q = Cd*A*sqrt(2*|dP|/rho)`, `Cd = 0.7`,
  driven by the instantaneous LA-RA pressure difference.
- **Pulmonary vessels (optional distensibility).** Fixed resistance by default. With a
  distensibility `alpha` (fraction per mmHg), flow follows Linehan et al. (1992):
  `Q = ((1+a*Ppa)^5 - (1+a*Ppv)^5) / (5*a*R0)`, so the operating PVR falls as pressure
  and flow rise. `with_distensible_pulmonary(p, alpha)` sets `R0` so the resting no-shunt
  state is unchanged. Reference values (Malhotra et al., Circ Heart Fail 2016): controls
  1.39, HFpEF 0.92, HFrEF 0.84, PAH 0.40 %/mmHg (`model.ALPHA`). With distensible vessels,
  exercise does not apply the fixed 15% PVR fall. `PVR_WU_meas` = (mPAP - PCWP) / Qp.
- **Pericardium (optional).** Exponential pressure that engages when total
  heart volume exceeds the twin's own no-shunt resting maximum.
- **Exercise.** Higher heart rate, lower systemic resistance, modest inotropy,
  recruited stressed volume; PVR falls 15%, or rises 40% with PA compliance down
  40% in the pulmonary vascular disease variant.
- **Passive leg raise.** `leg_raise(p, twin)` adds the twin's leg-shifted stressed volume
  (`LEG_RAISE`), heart rate unchanged. Available for cohort twins that define it.
- **Volume arm of the reflex.** Added stressed volume
  `dV = gain*(MAP_set - MAP)`; infinite gain restores pre-shunt arterial pressure.
- **Numerics.** Fourth-order Runge-Kutta, 0.5 ms step, run in 40-beat blocks
  until mean LA pressure changes by less than 0.02 mmHg between blocks.

Units: mmHg, mL, s. Resistances are in mmHg*s/mL (multiply by 16.67 for Wood units).

### Using it for your own patient

```python
import copy
from model import HFPEF, simulate

p = copy.deepcopy(HFPEF)
p['PVR'] *= 1.5                      # for example, raise pulmonary vascular resistance
base, state = simulate(p)            # no shunt
shunt, _ = simulate(p, 8.0, y0=state)  # 8 mm shunt, warm-started
print(base['PCWP'], shunt['PCWP'], shunt['QpQs'])
```

`simulate` returns a dictionary of final-beat metrics (pressures, volumes, flows,
ejection fractions) and the final state.

### Cohort twins (local, not in this repository)

Twins calibrated to confidential data are kept in `private/` (ignored by git) and loaded
at import into `model.COHORT_TWINS` / `model.ALL_TWINS`; the scenario builder lists them.
`private/twins.json` holds each twin's chamber tuples, phenotype, exercise or leg-raise
settings and calibration bounds; `private/rhc_targets.json` holds the cohort medians.
`python calibrate_twins.py [twin]` fits stressed volume, PVR, SVR and LV/RV Ees at rest
(chamber passive curves fixed), then the challenge (exercise or leg raise), and writes the
fit, achieved vs target values and any parameter left on a bound back into the file.
`python fit_chronic_response.py [twin]` then fits the twin's chronic shunt response (volume-arm
gain x post-shunt PVR rise, grid search) to the 12-month remodeling pattern (percent LVEDV, LA,
RV, RA change) that the published twin of the same phenotype gives at its own setting, and
stores it as `chronic_fit`; `scenario.FIT` uses it. Percent atrial changes transfer poorly
between twins with very different atrial sizes, so check the stored error.
Without `private/`, the model and every script behave exactly as before.

## Known limitations

- Two hand-tuned twins. The HFrEF twin matches the RELIEVE-HF baseline medians
  for LVEF (about 29%) and LV end-diastolic volume only.
- The shunt is a 6 mm sharp-edged orifice with `Cd` = 0.7 (effective area
  19.8 mm^2), about 10% more than the Ventura (5.1 mm, `Cd` 0.88 from CFD and bench
  tests, Pfeiffer et al., ESC Heart Fail 2024; 18.0 mm^2). `run_ventura.py` shows the
  difference changes PCWP by about 0.3 mmHg. Use `model.DEVICES` or the GUI preset for
  the Ventura; calibrate `Cd` for any other device.
  Set the `SHUNT_CD` environment variable to change it for any script, e.g.
  `SHUNT_CD=0.8 python run_triple.py HFpEF` (output in
  `expected_output/run_triple_cd08.txt`).
- `run_padn.py` and `run_triple.py` are not yet described in the paper. Their
  BAT and PADN effect sizes are assumptions, so treat the output as predictions.
- Reflex gains, the pulmonary vascular disease severity and arterial pressure
  as the sensed variable are assumptions.
- Chamber properties are fixed: no remodeling. No septal interaction beyond a
  shared pericardial pressure. No baroreflex dynamics; only steady states.
- The right-heart compliance sweep cannot fully match the starting wedge
  pressure at the stiffest setting (the volume search reaches its bound).

### Findings from the distensibility extension (`run_distensibility.py`, HFpEF, Ventura)

- Both twins as published already have a resting PVR above the 1.74 WU exercise cutoff
  that separated responders in REDUCE LAP-HF II (HFpEF 2.3 WU, HFrEF 2.7 WU; exercise
  HFpEF 1.8-2.0 WU). The HFpEF twin therefore sits in the trial's non-responder range.
- Lowering left atrial pressure lowers the pressure that distends the pulmonary vessels,
  so the shunt raises operating PVR by itself (+0.1 to +0.4 WU at rest, more with more
  distensible vessels). This accounts for part of the post-shunt PVR rise assumed in the
  chronic HFpEF fit (`pvr_rise` = 50%), not all of it.
- Low distensibility alone (alpha 0.40) does not abolish the shunt's effect. The hidden
  pulmonary vascular disease result comes from the exercise rise in resistance and fall
  in PA compliance: in the twin as published, exercise RAP climbs to within 1-2 mmHg of
  PCWP, the LA-RA gradient collapses, and exercise PCWP falls by only 0.5-1.3 mmHg
  (against 4.6-6.0 without PVD). With a responder-range resting PVR (x0.6) the same PVD
  change roughly halves the benefit (-3.5 to -4.2 mmHg against -5.9 to -7.0).
- All runs are acute (no reflex volume retention). There is no oxygen saturation output,
  so right-to-left flow is not yet modeled beyond the signed shunt flow.

## Authorship

Alan Eskuri posed the research question, specified the study and proposed the
neurohormonal hypothesis the scripts test. Claude (Anthropic) designed and coded
the model and ran the simulations under his direction. The code has not yet been
independently reviewed.

## License

MIT. See `LICENSE`. To cite, see `CITATION.cff`.
