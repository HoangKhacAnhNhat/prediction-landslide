"""Bước 2: đường cong giữ nước (SWCC) van Genuchten (1980), fit từ điểm giấy lọc, hoặc ước lượng từ thành phần hạt.

Quy ước: suction s (kPa) >= 0; áp lực mao dẫn (matric) psi = -s <= 0.
theta(s) = theta_r + (theta_s - theta_r) / [1 + (alpha s)^n]^m,  m = 1 - 1/n,  alpha tính theo 1/kPa.
"""
import datetime as _dt

import numpy as np

from .csvio import read_rows, require, sha256_file

CM_PER_KPA = 10.197  # 1 kPa = 10,197 cm cột nước (20 °C)

# Đường hiệu chỉnh giấy lọc Whatman No. 42 theo ASTM D5298: log10(s, kPa) = a - b * w_f (w_f = độ ẩm giấy, %).
# Điểm gãy 45,3 % (ASTM D5298-10, mục 7.2). Hệ số 5,327/0,0779 và 2,412/0,0135: lấy từ tài liệu trích ASTM,
# hai nhánh gặp nhau tại 45,3 % (1,798 và 1,800). Đối chiếu với bản ASTM D5298 lab đang có trước khi dùng.
FILTER_PAPER_CURVES = {
    "astm_d5298_w42": {"break_wf": 45.3, "dry": (5.327, 0.0779), "wet": (2.412, 0.0135), "range_kpa": (10.0, 1.0e5)},
}

SWCC_COLS = ["ma_mau", "khoi_luong_dat_uot_g", "khoi_luong_dat_kho_g", "the_tich_mau_cm3"]


def filter_paper_suction(wf_percent, curve="astm_d5298_w42"):
    """Suction (kPa) từ độ ẩm giấy lọc w_f (%). Trả (s, flags)."""
    c = FILTER_PAPER_CURVES[curve]
    a, b = c["dry"] if wf_percent < c["break_wf"] else c["wet"]
    s = 10.0 ** (a - b * wf_percent)
    flags = []
    lo, hi = c["range_kpa"]
    if s < lo or s > hi:
        flags.append("GIAY_LOC_NGOAI_KHOANG_%g_%g_KPA" % (lo, hi))
    return s, flags


def theta_of_s(s, p):
    s = np.maximum(np.asarray(s, float), 0.0)
    m = 1.0 - 1.0 / p["n"]
    return p["theta_r"] + (p["theta_s"] - p["theta_r"]) / (1.0 + (p["alpha_per_kpa"] * s) ** p["n"]) ** m


def s_of_theta(theta, p):
    """Suction (kPa) từ VWC. Trả (s hoặc None, flags)."""
    flags = []
    se = (theta - p["theta_r"]) / (p["theta_s"] - p["theta_r"])
    if se >= 1.0:
        return 0.0, ["VWC_DAT_HOAC_VUOT_THETA_S_BAO_HOA"]
    if se <= 0.0:
        return None, ["VWC_DUOI_THETA_R_KHONG_TINH_DUOC"]
    m = 1.0 - 1.0 / p["n"]
    s = (1.0 / p["alpha_per_kpa"]) * (se ** (-1.0 / m) - 1.0) ** (1.0 / p["n"])
    rng = p.get("theta_obs_range")
    if rng and not (rng[0] <= theta <= rng[1]):
        flags.append("NGOAI_SUY_NGOAI_KHOANG_DIEM_DO_SWCC")
    return float(s), flags


def _fit(s, th, theta_s=None, theta_r=None):
    from scipy.optimize import least_squares

    names, x0, lo, hi = [], [], [], []
    if theta_r is None:
        names.append("theta_r"); x0.append(0.5 * th.min()); lo.append(0.0); hi.append(max(th.min(), 1e-6))
    if theta_s is None:
        names.append("theta_s"); x0.append(min(th.max() + 0.02, 0.7)); lo.append(th.max()); hi.append(0.75)
    names += ["log10_alpha", "n"]
    x0 += [np.log10(1.0 / np.median(s)), 1.5]
    lo += [-5.0, 1.05]
    hi += [2.0, 8.0]
    x0 = np.clip(x0, np.array(lo) + 1e-9, np.array(hi) - 1e-9)

    def unpack(x):
        d = dict(zip(names, x))
        return {"theta_r": d.get("theta_r", theta_r), "theta_s": d.get("theta_s", theta_s),
                "alpha_per_kpa": 10.0 ** d["log10_alpha"], "n": d["n"]}

    r = least_squares(lambda x: theta_of_s(s, unpack(x)) - th, x0, bounds=(lo, hi))
    return unpack(r.x), len(names)


def fit_points(s_kpa, theta, theta_s=None, theta_r=None, n_boot=200, seed=17):
    """Fit van Genuchten (bình phương tối thiểu trên theta). theta_s/theta_r: cố định nếu đã biết.
    Bootstrap theo điểm (n_boot lần, seed 17) để có dải bất định thô."""
    s, th = np.asarray(s_kpa, float), np.asarray(theta, float)
    ok = np.isfinite(s) & np.isfinite(th) & (s > 0)
    s, th = s[ok], th[ok]
    if len(s) < 4:
        raise ValueError(f"cần ít nhất 4 điểm SWCC hợp lệ, mới có {len(s)}")
    if theta_r is None and len(s) < 6:
        theta_r = 0.0  # ít điểm: cố định theta_r = 0 để còn bậc tự do
    p, k = _fit(s, th, theta_s, theta_r)
    warnings = []
    if len(s) - k < 2:
        warnings.append("Số điểm chỉ hơn số tham số %d: đường cong kém tin cậy, nên đo thêm điểm." % (len(s) - k))
    if s.max() / s.min() < 100:
        warnings.append("Suction đo chỉ trải %.0f lần (< 100): đường cong ngoài khoảng này là ngoại suy." % (s.max() / s.min()))
    if s.min() > 10:
        warnings.append("Không có điểm nào dưới 10 kPa: vùng ướt (quan trọng nhất cho trượt) chỉ do theta_s và hình dạng "
                        "đường cong quyết định. Giấy lọc kém chính xác ở vùng này.")
    if theta_s is None:
        warnings.append("theta_s không cố định: nên đo một mẫu bão hòa rồi chạy lại với --theta-s.")
        if p["theta_s"] >= 0.75 - 1e-3 or p["theta_s"] <= th.max() + 1e-3:
            warnings.append("theta_s fit chạm biên (%.3f): số liệu không xác định được theta_s, kết quả vùng ướt "
                            "vô nghĩa. Bắt buộc đo theta_s." % p["theta_s"])
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(n_boot):
        i = rng.integers(0, len(s), len(s))
        if len(np.unique(i)) < k + 1:
            continue
        try:
            q, _ = _fit(s[i], th[i], theta_s, theta_r)
            boot.append({kk: float(v) for kk, v in q.items()})
        except Exception:  # noqa: BLE001 - một mẫu bootstrap hỏng thì bỏ
            continue
    fitted = theta_of_s(s, p)
    p = {kk: float(v) for kk, v in p.items()}
    p.update({"theta_obs_range": [float(th.min()), float(th.max())], "s_obs_range_kpa": [float(s.min()), float(s.max())]})
    return {
        "kind": "swcc_van_genuchten",
        "method": "FIT_GIAY_LOC",
        "params": p,
        "n_points": int(len(s)), "n_free_params": int(k),
        "fixed": {"theta_s": theta_s, "theta_r": theta_r},
        "rmse_theta": float(np.sqrt(np.mean((fitted - th) ** 2))),
        "bootstrap_params": boot,
        "points": [{"s_kpa": float(a), "theta": float(b), "theta_fit": float(c)} for a, b, c in zip(s, th, fitted)],
        "warnings": warnings,
    }


def fit_csv(path, curve="astm_d5298_w42", theta_s=None, theta_r=None, is_example=False):
    """CSV giấy lọc -> SWCC. Mỗi dòng một mẫu đất: theta từ cân/sấy mẫu đất, suction từ giấy lọc
    (cột khoi_luong_giay_uot_g, khoi_luong_giay_kho_g) hoặc cột suction_kpa nếu đã có."""
    rows = read_rows(path)
    require(rows, SWCC_COLS, path)
    s, th, notes = [], [], []
    for r in rows:
        theta = ((float(r["khoi_luong_dat_uot_g"]) - float(r["khoi_luong_dat_kho_g"])) / float(r["the_tich_mau_cm3"]))
        if r.get("suction_kpa") not in (None, ""):
            sv, fl = float(r["suction_kpa"]), []
        else:
            pw, pd = float(r["khoi_luong_giay_uot_g"]), float(r["khoi_luong_giay_kho_g"])
            sv, fl = filter_paper_suction(100.0 * (pw - pd) / pd, curve)
        s.append(sv); th.append(theta)
        notes.append({"ma_mau": r.get("ma_mau"), "nhanh": r.get("nhanh"), "flags": fl})
    branches = {n["nhanh"] for n in notes if n["nhanh"]}
    out = fit_points(s, th, theta_s=theta_s, theta_r=theta_r)
    if len(branches) > 1:
        out["warnings"].append("Trộn điểm làm khô và làm ướt %s: trễ thủy lực (hysteresis) bị gộp vào một đường." % sorted(branches))
    for pt, n in zip(out["points"], [n for n, a, b in zip(notes, s, th) if a > 0 and np.isfinite(a) and np.isfinite(b)]):
        pt.update(n)
    out.update({"filter_paper_curve": curve, "source_file": str(path), "source_sha256": sha256_file(path),
                "is_example": bool(is_example),
                "created_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")})
    return out


# ------------------------------------------------------------------ dự phòng: thành phần hạt
# Carsel & Parrish (1988), trung bình theo lớp đất USDA: theta_r, theta_s, alpha (1/cm), n.
CARSEL_PARRISH = {
    "sand": (0.045, 0.43, 0.145, 2.68), "loamy_sand": (0.057, 0.41, 0.124, 2.28),
    "sandy_loam": (0.065, 0.41, 0.075, 1.89), "loam": (0.078, 0.43, 0.036, 1.56),
    "silt": (0.034, 0.46, 0.016, 1.37), "silt_loam": (0.067, 0.45, 0.020, 1.41),
    "sandy_clay_loam": (0.100, 0.39, 0.059, 1.48), "clay_loam": (0.095, 0.41, 0.019, 1.31),
    "silty_clay_loam": (0.089, 0.43, 0.010, 1.23), "sandy_clay": (0.100, 0.38, 0.027, 1.23),
    "silty_clay": (0.070, 0.36, 0.005, 1.09), "clay": (0.068, 0.38, 0.008, 1.09),
}


def usda_texture_class(sand, silt, clay):
    """Lớp đất USDA từ % cát/bụi/sét (tổng ~100)."""
    tot = sand + silt + clay
    if not 98.0 <= tot <= 102.0:
        raise ValueError(f"cát + bụi + sét = {tot:.1f} %, phải ~100 %")
    if silt + 1.5 * clay < 15:
        return "sand"
    if silt + 1.5 * clay >= 15 and silt + 2 * clay < 30:
        return "loamy_sand"
    if (7 <= clay < 20 and sand > 52 and silt + 2 * clay >= 30) or (clay < 7 and silt < 50 and silt + 2 * clay >= 30):
        return "sandy_loam"
    if 7 <= clay < 27 and 28 <= silt < 50 and sand <= 52:
        return "loam"
    if (silt >= 50 and 12 <= clay < 27) or (50 <= silt < 80 and clay < 12):
        return "silt_loam"
    if silt >= 80 and clay < 12:
        return "silt"
    if 20 <= clay < 35 and silt < 28 and sand > 45:
        return "sandy_clay_loam"
    if 27 <= clay < 40 and 20 < sand <= 45:
        return "clay_loam"
    if 27 <= clay < 40 and sand <= 20:
        return "silty_clay_loam"
    if clay >= 35 and sand > 45:
        return "sandy_clay"
    if clay >= 40 and silt >= 40:
        return "silty_clay"
    return "clay"


def from_texture(sand, silt, clay, bulk_density=None, th33=None, th1500=None, use_rosetta=True):
    """SWCC ước lượng từ thành phần hạt: Rosetta 3 (gói rosetta-soil) nếu cài được, nếu không thì trung bình
    lớp đất Carsel & Parrish (1988). Đây là ước lượng chung cho loại đất, không phải đất của hộp."""
    cls = usda_texture_class(sand, silt, clay)
    method, extra = None, {}
    if use_rosetta:
        try:
            from rosetta import rosetta  # pip install rosetta-soil
            row = [sand, silt, clay] + [x for x in (bulk_density, th33, th1500) if x is not None]
            mean, sd, code = rosetta(3, [row])
            if int(code[0]) > 0:
                tr, ts, a_cm, n = (float(v) for v in mean[0][:4])
                method = "ROSETTA3"
                extra = {"rosetta_model_code": int(code[0]), "rosetta_sd": [float(v) for v in sd[0][:4]]}
        except ImportError:
            pass
    if method is None:
        tr, ts, a_cm, n = CARSEL_PARRISH[cls]
        method = "CARSEL_PARRISH_1988_TRUNG_BINH_LOP"
    p = {"theta_r": tr, "theta_s": ts, "alpha_per_kpa": a_cm * CM_PER_KPA, "n": n}
    return {
        "kind": "swcc_van_genuchten", "method": method, "params": p, "texture_class_usda": cls,
        "input": {"sand": sand, "silt": silt, "clay": clay, "bulk_density": bulk_density, "th33": th33, "th1500": th1500},
        "bootstrap_params": [], **extra,
        "warnings": ["SWCC ước lượng từ thành phần hạt (pedotransfer), không đo trên đất hộp: sai số lớn, "
                     "chỉ dùng tạm khi chưa có điểm giấy lọc."],
        "is_example": False,
        "created_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }
