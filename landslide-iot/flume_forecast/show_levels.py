"""Replay the measured runs from data/ and print the level of every packet: N Normal, W Warning, C Critical.

    python show_levels.py             with the AI2 probabilities stored in the data
    python show_levels.py --no-ai2    as if AI2 did not answer: the tilt rule decides and Critical is never given
"""
import argparse

from forecast import GYRO, RMS, TILT, forecast, load_critical, load_model
from make_labels import LABELED, read_csv


def power_ons():
    """{(run, power_on): rows in the order they arrived}"""
    out = {}
    for r in read_csv(LABELED):
        out.setdefault((r["run_id"], r["power_on"]), []).append(r)
    return out


def replay(rows, use_ai2=True, model=load_model(), critical=load_critical()):
    """The answer of forecast() at the arrival of each packet."""
    packets, out = [], []
    for r in rows:
        packets.append({"packetSeq": int(r["packetSeq"]), **{k: float(r[k]) for k in ("windowEndMillis", TILT, RMS, GYRO)}})
        ai2 = {"Warning": float(r["ai2_p_warning"]), "Critical": float(r["ai2_p_critical"])} if use_ai2 else None
        seen = [p for p in packets if p["packetSeq"] <= packets[-1]["packetSeq"]]  # run1: packet 19 arrives after 23
        out.append(forecast(model, seen, ai2, critical=critical))
    return out


def letters(answers):
    return "".join(a["level"][0] for a in answers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ai2", action="store_true")
    use_ai2 = not ap.parse_args().no_ai2
    for (run, power_on), rows in power_ons().items():
        text = letters(replay(rows, use_ai2))
        first = [f"{name} first at packet {rows[i]['packetSeq']}" + (f", {rows[i]['seconds_to_slide']} s before the slide" if rows[i]["seconds_to_slide"] else "")
                 for name in ("Warning", "Critical") if (i := text.find(name[0])) >= 0]
        print(f"{run}/{power_on}  {text}  {'; '.join(first) or 'always Normal'}")
