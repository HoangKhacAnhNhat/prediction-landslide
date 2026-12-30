"""Label the measured flume packets: does the slope slide within the next 120 s?

Input:  data/runs.csv (one row per run: water on, slide time read from the video) and the raw CSVs exported from MongoDB.
Output: data/flume_packets_labeled.csv, one row per 10 s packet.

    python make_labels.py --raw <folder>   write the file again; raw CSVs are found by the SHA256 in runs.csv.
                                           The AI2 columns are copied from the existing file (they are not measured).
    python make_labels.py --check          recompute the label columns of the existing file and compare

label: 1 if the slide starts within 120 s after the packet, 0 if later or if the run has no slide,
       empty if it is not known or if the slide has already started.
"""
import argparse
import csv
import hashlib
import io
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
LABELED, RUNS = DATA / "flume_packets_labeled.csv", DATA / "runs.csv"
HORIZON_S, N_BASE = 120, 6
REBOOT_S = 75  # the first packet comes about 70 s after power-on, so two power-ons are further apart than this
MEASURED = ["packetSeq", "windowStartMillis", "windowEndMillis", "sampleCount", "measurementTime", "timeLocal", "soilRawMean",
            "soilMoistureRelativePct", "acc_magnitude_mean_g", "dynamic_rms_g", "dynamic_variance_m_s4", "gyro_rms_deg_s",
            "tilt_reference_mean_deg", "predictedPorePressureKpa"]
AI2 = ["ai2_p_warning", "ai2_p_critical"]  # computed afterwards with Anh Nhat's AI2 file, not measured
LABELS = ["power_on", "seconds_from_water_on", "seconds_to_slide", "label", "in_locked_training", "why_not_in_training"]
COLUMNS = ["run_id", "provenance", *MEASURED, *AI2, *LABELS]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def seconds(a, b):
    return (datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()


def label_run(run, packets):
    """packets of one run in the order they arrived -> one dict of the LABELS columns per packet."""
    seq = [int(p["packetSeq"]) for p in packets]
    # When the node was switched on, by the clock of the computer. A packet that only arrives late keeps its power-on.
    switched_on = [datetime.fromisoformat(p["timeLocal"]).timestamp() - int(p["windowEndMillis"]) / 1000 for p in packets]
    first = switched_on[0]
    power_on = part = 0
    parts, out = [], []
    for i, s in enumerate(seq):
        if switched_on[i] - first > REBOOT_S:
            power_on, first = power_on + 1, switched_on[i]
        first = min(first, switched_on[i])
        part += i > 0 and s != seq[i - 1] + 1  # part = packets without a gap
        parts.append(part)
        out.append({"power_on": power_on})
    longest = max(set(parts), key=lambda k: (parts.count(k), -k))
    seen = 0
    for p, k, row in zip(packets, parts, out):
        from_water = seconds(p["measurementTime"], run["water_on"]) if run["water_on"] else None
        to_slide = seconds(run["slide"], p["measurementTime"]) if run["slide"] else None
        if run["outcome"] == "no_slide":
            label = 0
        elif to_slide is None or to_slide < 0:
            label = ""
        else:
            label = int(to_slide <= HORIZON_S)
        seen += k == longest
        if run["in_locked_training"] != "1":
            why = "run_not_used"
        elif to_slide is not None and to_slide < 0:
            why = "after_slide"
        elif k != longest:
            why = "packets_missing"
        elif seen <= N_BASE:
            why = "first_6_packets"  # they only give the level at rest
        else:
            why = ""
        num = lambda v: "" if v is None else f"{v:.0f}"
        row.update(seconds_from_water_on=num(from_water), seconds_to_slide=num(to_slide), label=label,
                   in_locked_training=int(not why), why_not_in_training=why)
    return out


def build(raw_dir):
    by_sha = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in Path(raw_dir).iterdir() if p.is_file()}
    old = {(r["run_id"], r["power_on"], r["packetSeq"]): r for r in read_csv(LABELED)} if LABELED.exists() else {}
    rows = []
    for run in read_csv(RUNS):
        if run["raw_sha256"] not in by_sha:
            raise SystemExit(f"{run['run_id']}: no raw CSV with SHA256 {run['raw_sha256']}")
        packets = read_csv(by_sha[run["raw_sha256"]])
        for p, lab in zip(packets, label_run(run, packets)):
            prev = old.get((run["run_id"], str(lab["power_on"]), p["packetSeq"]), {})
            rows.append({"run_id": run["run_id"], "provenance": "PHYSICAL_SENSOR_LAB", **{c: p[c] for c in MEASURED},
                         **{c: prev.get(c, "") for c in AI2}, **lab})
    return rows


def check():
    """Problems found in the labeled file, [] when every label column follows from runs.csv."""
    rows, bad = read_csv(LABELED), []
    for run in read_csv(RUNS):
        packets = [r for r in rows if r["run_id"] == run["run_id"]]
        if len(packets) != int(run["packets"]):
            bad.append(f"{run['run_id']}: {len(packets)} packets, runs.csv says {run['packets']}")
        for p, lab in zip(packets, label_run(run, packets)):
            bad += [f"{run['run_id']} seq {p['packetSeq']}: {c} {p[c]!r} != {v!r}" for c, v in lab.items() if p[c] != str(v)]
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.raw:
        text = io.StringIO()
        w = csv.DictWriter(text, COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(build(a.raw))
        LABELED.write_text(text.getvalue(), encoding="utf-8", newline="\n")
        print(f"written {LABELED}")
    if a.check or not a.raw:
        problems = check()
        print("\n".join(problems) or "labels OK")
        raise SystemExit(bool(problems))
