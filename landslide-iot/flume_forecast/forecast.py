"""Slide forecast for one power-on of the flume node. Standard library only.

p = probability that the slope slides within the next 120 s (logistic, 7 inputs, locked coefficients in model/).
When p cannot be computed for a packet, the tilt rule decides: tilt changed by at least 0.3 deg within 20 s.

level = Normal, Warning or Critical, for that packet alone (`level_of`). Critical comes from a second locked model on the
same 7 inputs, learned from the simulated flume only: "the soil has moved a lot", not "a slide is certain".
"""
import hashlib
import json
import math
from pathlib import Path
from statistics import median

MODEL_FILE = Path(__file__).resolve().parent / "model" / "m17_7_flume_model_ai2.json"
MODEL_SHA256 = "1493dff5d77626451440110f3be0edf3dec71ea6e11d7949bd80952ef3f8b35a"
CRITICAL_FILE = MODEL_FILE.with_name("m17_7_a5_sim_only_model.json")
CRITICAL_SHA256 = "05358cdb04781bb36e0c32661acb852feda3d5438d68cbb1e1c4704165fe4d89"
FEATURES = ["dtilt20", "dtilt60", "tilt_abs", "vib_log", "gyro_ex", "ai2_warning", "ai2_critical"]
TILT, RMS, GYRO = "tilt_reference_mean_deg", "dynamic_rms_g", "gyro_rms_deg_s"
RULE_DEG, RULE_S, JITTER_S = 0.3, 20.0, 0.5
REST_BY_MS = 125000  # a live power-on whose first stored packet ends later than this has no level at rest (6th: 121 s)


def load_model(path=MODEL_FILE, sha256=MODEL_SHA256):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError(f"{path}: not the locked model file (SHA256 differs)")
    model = json.loads(raw)
    if model["features"] != FEATURES:
        raise ValueError("feature names differ from the code")
    return model


def load_critical(path=CRITICAL_FILE):
    return load_model(path, CRITICAL_SHA256)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def tilt_change(packets):
    """Largest change of the last packet's tilt against the packets of the last 20 s; None when there is none."""
    now = packets[-1]
    earlier = [p[TILT] for p in packets[:-1]
               if 0 < (now["windowEndMillis"] - p["windowEndMillis"]) / 1000 <= RULE_S + JITTER_S]
    return max(abs(now[TILT] - t) for t in earlier) if earlier else None


def features(packets, ai2, n_base, rest_by_ms):
    """(7 inputs of the last packet, None) or (None, why they are missing)."""
    if rest_by_ms is not None and packets[0]["windowEndMillis"] > rest_by_ms:
        return None, "FIRST_PACKETS_NOT_STORED"
    now, by_seq = packets[-1], {p["packetSeq"]: p for p in packets}
    if len(packets) < n_base or now["packetSeq"] - 6 < packets[0]["packetSeq"]:
        return None, "FEWER_THAN_6_PACKETS_BEFORE"
    back2, back6 = by_seq.get(now["packetSeq"] - 2), by_seq.get(now["packetSeq"] - 6)
    if back2 is None or back6 is None:
        return None, "PACKET_MISSING"
    if not (isinstance(ai2, dict) and is_number(ai2.get("Warning")) and is_number(ai2.get("Critical"))):
        return None, "AI2_MISSING"
    rest = {k: median(p[k] for p in packets[:n_base]) for k in (TILT, RMS, GYRO)}
    if now[RMS] <= 0 or rest[RMS] <= 0:
        return None, "VIBRATION_NOT_POSITIVE"
    return [abs(now[TILT] - back2[TILT]), abs(now[TILT] - back6[TILT]), abs(now[TILT] - rest[TILT]),
            math.log10(now[RMS] / rest[RMS]), now[GYRO] - rest[GYRO], ai2["Warning"], ai2["Critical"]], None


def probability(model, x):
    z = model["intercept"] + sum(c * (v - m) / s for c, v, m, s in zip(model["coef"], x, model["mean"], model["scale"]))
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def level_of(alarm, p_critical, tau):
    """Critical does not need Warning first. Without p there is no p_critical, so the tilt rule never gives Critical."""
    if p_critical is not None and p_critical >= tau:
        return "Critical"
    return "Warning" if alarm else "Normal"


def forecast(model, packets, ai2, rest_by_ms=None, critical=None):
    """packets: this power-on up to now. The first 6 and the last 7 are enough; the newest packet is the one scored.
    ai2: {"Warning": p, "Critical": p} that AI2 gave the newest packet, or None.
    rest_by_ms: the service passes REST_BY_MS; None scores a recorded run as in training (run1 starts late).
    critical: the second model (load_critical), or None when its file cannot be used: then no packet is Critical."""
    packets = sorted({p["packetSeq"]: p for p in packets}.values(), key=lambda p: p["packetSeq"])
    x, reason = features(packets, ai2, model["n_base_packets"], rest_by_ms)
    change = tilt_change(packets)
    rule = None if change is None else change >= RULE_DEG
    p = None if x is None else probability(model, x)
    p_critical = None if x is None or critical is None else probability(critical, x)
    alarm = rule if p is None else p >= model["tau"]
    return {"packetSeq": packets[-1]["packetSeq"], "level": level_of(alarm, p_critical, critical["tau"] if critical else None),
            "critical_available": p_critical is not None, "p": p, "p_critical": p_critical, "alarm": alarm,
            "source": "AI" if p is not None else "NONE" if rule is None else "RULE", "reason": reason,
            "tilt_change_20s_deg": change, "rule_alarm": rule, "rest_from_packet": packets[0]["packetSeq"],
            "tau": model["tau"], "horizon_s": model["horizon_s"], "model_id": model["model_id"]}
