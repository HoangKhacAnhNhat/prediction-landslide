"""Fit the locked model again from data/flume_packets_labeled.csv, and score it by leaving one run out.

    pip install numpy==2.4.4 pandas==3.0.2 scikit-learn==1.8.0 joblib==1.5.3
    python train.py --ai2 <best_landslide_classifier.joblib>          fit on the 8 runs, compare with the locked file
    python train.py --ai2 <...> --evaluate                            leave one run out (a few seconds)

It never writes the locked file. Each training run also gives 10 altered copies: time after water on stretched, tilt
movement and vibration scaled, tilt noise added. The copies are not measurements and are never used for scoring.
"""
import argparse
import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from forecast import FEATURES, GYRO, RMS, RULE_DEG, TILT, load_model
from make_labels import HORIZON_S, LABELED, N_BASE

SEED, N_COPIES, TILT_SD, LATE_S = 17, 10, 0.03, 20
STRETCH, TILT_SCALE, VIB_SCALE = (0.75, 1.33), (0.7, 1.4), (0.5, 2.0)
VAR, MOIST, ACC = "dynamic_variance_m_s4", "soilMoistureRelativePct", "acc_magnitude_mean_g"
RAW = [TILT, RMS, GYRO, ACC, VAR, MOIST]


def load_runs():
    """{run: (packets with t = seconds after water on, seconds from water on to the slide or inf)}"""
    d, out = pd.read_csv(LABELED), {}
    for run in d.loc[d["in_locked_training"] == 1, "run_id"].unique():
        g = d[(d["run_id"] == run) & (d["why_not_in_training"] != "packets_missing")].reset_index(drop=True)
        slide = (g["seconds_from_water_on"] + g["seconds_to_slide"]).iloc[0]
        t = g["seconds_from_water_on"] if np.isfinite(slide) else (g["windowEndMillis"] - g["windowEndMillis"][0]) / 1000
        out[run] = (g[RAW].assign(t=t.astype(float)), slide if np.isfinite(slide) else np.inf)
    return out


def altered(d, slide, rng):
    stretch, a, v = (rng.uniform(*r) for r in (STRETCH, TILT_SCALE, VIB_SCALE))
    t0, t1 = d["t"].iloc[0], d["t"].iloc[-1]
    t = np.arange(t0, t1 * stretch if t1 > 0 else t1, 10.0)
    e = pd.DataFrame({k: np.interp(np.where(t > 0, t / stretch, t), d["t"], d[k]) for k in RAW})
    tilt0, rms0, gyro0 = d[[TILT, RMS, GYRO]][:N_BASE].median()
    e[TILT] = tilt0 + a * (e[TILT] - tilt0) + rng.normal(0, TILT_SD, len(e))
    ratio = (e[RMS] / rms0) ** (1 + np.log10(v) / 2)
    e[VAR] *= (rms0 * ratio / e[RMS]) ** 2
    e[RMS] = rms0 * ratio
    e[GYRO] = np.maximum(gyro0 + a * (e[GYRO] - gyro0), 0.0)
    return e.assign(t=t), slide * stretch


def rows(d, slide):
    """Inputs (without AI2) and label of every packet up to the slide that has 6 packets before it."""
    g, v, y = d[TILT], d[RMS], d[GYRO]
    b = slice(0, N_BASE)
    f = d.assign(dtilt20=(g - g.shift(2)).abs(), dtilt60=(g - g.shift(6)).abs(), tilt_abs=(g - g[b].median()).abs(),
                 vib_log=np.log10(v / v[b].median()), gyro_ex=y - y[b].median())
    f = f[(d["t"] <= slide) & f["dtilt60"].notna()]
    return f.assign(y=(slide - f["t"] <= HORIZON_S).astype(int))


def add_ai2(f, bundle):
    x = f.rename(columns={MOIST: "feature_soil_moisture_percent"})
    x["predicted_pore_pressure_kpa"] = np.maximum(
        np.asarray(bundle["pwp_model"].predict(x[["feature_soil_moisture_percent"]])).reshape(-1), 0.0)
    p = pd.DataFrame(bundle["model"].predict_proba(x[bundle["feature_columns"]]), columns=bundle["model"].classes_, index=f.index)
    return f.assign(ai2_warning=p["Warning"], ai2_critical=p["Critical"])


def fit(runs, names, bundle):
    rng, parts = np.random.default_rng(SEED), []
    for r in names:
        parts += [rows(*runs[r])] + [rows(*altered(*runs[r], rng)) for _ in range(N_COPIES)]
    f = add_ai2(pd.concat(parts, ignore_index=True), bundle)
    m = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000))
    return m.fit(f[FEATURES], f["y"]), len(f)


def judge(on, t, slide):
    """(alarm 20 to 120 s before the slide, alarm earlier than that or in a run without a slide)"""
    if not np.isfinite(slide):
        return False, bool(on.any())
    return bool((on & (t >= slide - HORIZON_S) & (t <= slide - LATE_S)).any()), bool((on & (t < slide - HORIZON_S)).any())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ai2", required=True)
    ap.add_argument("--evaluate", action="store_true")
    a = ap.parse_args()
    locked, runs = load_model(), load_runs()
    with open(a.ai2, "rb") as fh:
        if hashlib.sha256(fh.read()).hexdigest() != locked["ai2_sha256"]:  # checked before joblib runs the file
            raise SystemExit("not the AI2 file the model learned with")
    bundle = joblib.load(a.ai2)
    bundle["model"].n_jobs = 1
    if a.evaluate:
        out = []
        for r, (d, slide) in runs.items():
            m, _ = fit(runs, [x for x in runs if x != r], bundle)
            f = add_ai2(rows(d, slide), bundle)
            t, rule = d["t"].to_numpy(), (d[TILT] - d[TILT].shift(2)).abs().to_numpy() >= RULE_DEG
            clock = (t >= 90) & (t <= slide) & np.isfinite(slide)
            scored = {"model": (m.predict_proba(f[FEATURES])[:, 1] >= locked["tau"], f["t"].to_numpy()),
                      "tilt rule 0.3 deg": (rule & (t <= slide), t), "clock, 90 s after water on": (clock, t)}
            out += [{"detector": k, "run": r, "caught": h, "too_early_or_false": e}
                    for k, v in scored.items() for h, e in [judge(*v, slide)]]
        print(pd.DataFrame(out).groupby("detector", sort=False)[["caught", "too_early_or_false"]].sum().to_string())
        print(f"{sum(np.isfinite(s) for _, s in runs.values())} runs with a slide, {len(runs)} runs in all")
    else:
        m, n = fit(runs, list(runs), bundle)
        new = np.r_[m[0].mean_, m[0].scale_, m[1].coef_[0], m[1].intercept_[0]]
        old = np.r_[locked["mean"], locked["scale"], locked["coef"], locked["intercept"]]
        gap = np.abs(new - old).max()
        print(json.dumps({"rows": n, "rows_locked": locked["n_rows"], "largest_difference": gap}))
        raise SystemExit(gap > 1e-6 or n != locked["n_rows"])
