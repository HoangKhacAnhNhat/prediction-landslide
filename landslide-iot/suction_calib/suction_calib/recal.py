"""Tùy chọn: hiệu chỉnh offset định kỳ R(k, r, T) khi có tensiometer cho mượn theo đợt.

Giao thức (lews-system, experiments/pwp/pwp3_1b/ar.py, hàm `periodic`): cắm tensiometer k ngày đầu (day0 -> day0 + k)
để tính offset ban đầu; sau đó cứ mỗi T ngày cắm lại r ngày (cửa sổ [day0 + jT, day0 + jT + r)). Offset = trung bình
(tensiometer - dự đoán gốc) trong cửa sổ; offset mới dùng từ cuối cửa sổ đến cuối cửa sổ sau. Cửa sổ không có cặp
hợp lệ giữ offset cũ. Mặc định R(7, 3, 60) là giao thức đã thử ở pwp3 (cùng chiều tốt hơn hiệu chỉnh một lần 14 ngày
trên 3 bộ dữ liệu hiện trường, chưa xác nhận thống kê). Đổi k, r, T là giao thức khác, chưa thử.

Dự đoán gốc ở đây là psi = -s(theta) từ SWCC (khác pwp3, nơi gốc là hồi quy tuyến tính B1 học từ các sườn dốc khác).
"""
import datetime as _dt

import numpy as np

from .csvio import read_rows, require, sha256_file

TENS_MIN_KPA = -85.0  # tensiometer nước bị xâm thực (cavitation) dưới khoảng -85 kPa: bỏ cặp
COLS = ["thoi_gian", "tensiometer_kpa"]
DAY = _dt.timedelta(days=1)


def parse_time(s):
    t = _dt.datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"thời gian '{s}' thiếu múi giờ; ghi dạng 2026-12-20T08:00:00+07:00")
    return t.astimezone(_dt.timezone.utc)


def windows(day0, end, k=7, r=3, T=60):
    """[(bắt đầu, kết thúc, tên)] : cửa sổ đầu k ngày rồi các cửa sổ r ngày mỗi T ngày, trước `end`."""
    out = [(day0, day0 + k * DAY, "dau_%dd" % k)]
    j = 1
    while day0 + j * T * DAY < end:
        a = day0 + j * T * DAY
        out.append((a, a + r * DAY, "lan_%d" % j))
        j += 1
    return out


def offsets(times, base, y, day0, k=7, r=3, T=60):
    """Offset của từng cửa sổ. times: list datetime UTC; base, y: mảng kPa (NaN = thiếu)."""
    times = list(times)
    base, y = np.asarray(base, float), np.asarray(y, float)
    ok = np.isfinite(base) & np.isfinite(y) & (y > TENS_MIN_KPA) & (y <= 0.5)
    res, last = [], None
    for a, b, name in windows(day0, max(times) + DAY * 1e-6, k, r, T):
        w = ok & np.array([a <= t < b for t in times])
        if w.any():
            last = float(np.mean(y[w] - base[w]))
            res.append({"cua_so": name, "bat_dau": a.isoformat(), "ket_thuc": b.isoformat(), "n_cap": int(w.sum()),
                        "offset_kpa": last, "dung": True})
        else:
            res.append({"cua_so": name, "bat_dau": a.isoformat(), "ket_thuc": b.isoformat(), "n_cap": 0,
                        "offset_kpa": last, "dung": False})
    return res


def apply(times, base, offs):
    """Dự đoán đã hiệu chỉnh: offset của cửa sổ có hiệu lực từ cuối cửa sổ đó (trước cửa sổ đầu kết thúc: NaN)."""
    base = np.asarray(base, float)
    out = np.full(len(base), np.nan)
    ends = [(_dt.datetime.fromisoformat(o["ket_thuc"]), o["offset_kpa"]) for o in offs]
    for i, t in enumerate(times):
        cur = None
        for e, d in ends:
            if t >= e and d is not None:
                cur = d
        if cur is not None and np.isfinite(base[i]):
            out[i] = min(base[i] + cur, 0.0)
    return out


def fit_csv(path, base_fn, day0=None, k=7, r=3, T=60, is_example=False):
    """CSV cặp (thoi_gian, adc hoặc vwc, tensiometer_kpa) -> offset JSON. base_fn(row) -> psi gốc kPa (<= 0) hoặc None."""
    rows = read_rows(path)
    require(rows, COLS, path)
    times = [parse_time(rw["thoi_gian"]) for rw in rows]
    order = np.argsort(times)
    rows, times = [rows[i] for i in order], [times[i] for i in order]
    base = np.array([np.nan if (b := base_fn(rw)) is None else b for rw in rows], float)
    y = np.array([np.nan if rw["tensiometer_kpa"] in (None, "") else float(rw["tensiometer_kpa"]) for rw in rows])
    d0 = parse_time(day0) if day0 else times[0]
    offs = offsets(times, base, y, d0, k, r, T)
    corr = apply(times, base, offs)
    # Đánh giá chỉ trên các cặp NGOÀI mọi cửa sổ (không dùng để tính offset)
    inwin = np.array([any(_dt.datetime.fromisoformat(o["bat_dau"]) <= t < _dt.datetime.fromisoformat(o["ket_thuc"])
                          for o in offs) for t in times])
    ev = ~inwin & np.isfinite(corr) & np.isfinite(y) & (y > TENS_MIN_KPA)
    used = [o for o in offs if o["dung"]]
    warnings = []
    if not offs[0]["dung"]:
        warnings.append("Cửa sổ đầu %d ngày không có cặp hợp lệ: chưa có offset ban đầu." % k)
    if (k, r, T) != (7, 3, 60):
        warnings.append("R(%d,%d,%d) khác giao thức đã thử R(7,3,60)." % (k, r, T))
    return {
        "kind": "recal_offset", "protocol": {"k": k, "r": r, "T": T}, "day0": d0.isoformat(),
        "windows": offs,
        "latest": used[-1] if used else None,
        "n_eval_ngoai_cua_so": int(ev.sum()),
        "rmse_eval_kpa": {"goc_swcc": float(np.sqrt(np.mean((base[ev] - y[ev]) ** 2))) if ev.any() else None,
                          "da_hieu_chinh": float(np.sqrt(np.mean((corr[ev] - y[ev]) ** 2))) if ev.any() else None},
        "warnings": warnings, "source_file": str(path), "source_sha256": sha256_file(path), "is_example": bool(is_example),
        "created_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }


def current_offset(rec, now=None):
    """(offset kPa hoặc None, flags) để dùng lúc dự đoán."""
    if not rec or not rec.get("latest"):
        return None, []
    lat = rec["latest"]
    now = now or _dt.datetime.now(_dt.timezone.utc)
    T, r = rec["protocol"]["T"], rec["protocol"]["r"]
    flags = []
    if now > _dt.datetime.fromisoformat(lat["ket_thuc"]) + (T + r) * DAY:
        flags.append("HIEU_CHINH_TENSIOMETER_QUA_HAN")
    return lat["offset_kpa"], flags
