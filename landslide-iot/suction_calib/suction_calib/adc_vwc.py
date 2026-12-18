"""Bước 1: hiệu chỉnh cảm biến ẩm điện dung, ADC -> VWC (m3/m3), từ bảng sấy mẫu.

Mỗi mẫu: ADC trung bình đọc trong vòng dao đất, rồi cân ướt, sấy, cân khô.
VWC thật = (m_ướt - m_khô) / (rho_w * V)  (rho_w = 1 g/cm3, V = thể tích vòng dao, cm3).
"""
import datetime as _dt

import numpy as np

from .csvio import read_rows, require, sha256_file

COLS = ["ma_mau", "adc_trung_binh", "khoi_luong_dat_uot_g", "khoi_luong_dat_kho_g", "the_tich_vong_cm3"]
MODELS = {"linear": 2, "quadratic": 3, "inverse": 2}  # số tham số
MIN_POINTS = {"linear": 4, "quadratic": 6, "inverse": 4}
EXTRAP_MARGIN = 0.02  # ra ngoài khoảng ADC đã hiệu chỉnh quá 2 % độ rộng -> cờ


def vwc_from_oven(m_wet_g, m_dry_g, v_cm3, rho_w=1.0):
    """VWC (m3/m3) của một mẫu sấy (cân cả hộp cũng được: khối lượng hộp tự triệt tiêu)."""
    w = m_wet_g - m_dry_g
    if v_cm3 <= 0:
        raise ValueError("thể tích phải > 0")
    if w < 0:
        raise ValueError("khối lượng ướt nhỏ hơn khối lượng khô")
    return w / rho_w / v_cm3


def _design(adc, model):
    a = np.asarray(adc, float)
    if model == "linear":
        return np.column_stack([np.ones_like(a), a])
    if model == "quadratic":
        return np.column_stack([np.ones_like(a), a, a * a])
    if model == "inverse":
        return np.column_stack([np.ones_like(a), 1.0 / a])
    raise ValueError(f"model phải là một trong {list(MODELS)}")


def fit_coef(adc, vwc, model):
    X = _design(adc, model)
    coef, *_ = np.linalg.lstsq(X, np.asarray(vwc, float), rcond=None)
    return coef


def predict_coef(adc, coef, model):
    return _design(np.atleast_1d(adc), model) @ np.asarray(coef, float)


def loo_rmse(adc, vwc, model):
    """RMSE leave-one-out (m3/m3): bỏ từng mẫu, fit lại, dự đoán mẫu bị bỏ."""
    adc, vwc = np.asarray(adc, float), np.asarray(vwc, float)
    if len(adc) < MIN_POINTS[model] + 1:
        return None
    err = []
    for i in range(len(adc)):
        m = np.arange(len(adc)) != i
        c = fit_coef(adc[m], vwc[m], model)
        err.append(float(predict_coef(adc[i], c, model)[0] - vwc[i]))
    return float(np.sqrt(np.mean(np.square(err))))


def fit_table(rows, model="linear"):
    adc = np.array([float(r["adc_trung_binh"]) for r in rows])
    vwc = np.array([vwc_from_oven(float(r["khoi_luong_dat_uot_g"]), float(r["khoi_luong_dat_kho_g"]),
                                  float(r["the_tich_vong_cm3"]))
                    for r in rows])
    if len(adc) < MIN_POINTS[model]:
        raise ValueError(f"model {model} cần ít nhất {MIN_POINTS[model]} mẫu, mới có {len(adc)}")
    if model == "inverse" and np.any(adc <= 0):
        raise ValueError("model inverse cần ADC > 0")
    coef = fit_coef(adc, vwc, model)
    fitted = predict_coef(adc, coef, model)
    grid = np.linspace(adc.min(), adc.max(), 200)
    g = predict_coef(grid, coef, model)
    warnings = []
    if not (np.all(np.diff(g) <= 1e-12) or np.all(np.diff(g) >= -1e-12)):
        warnings.append("Đường hiệu chỉnh không đơn điệu trong khoảng ADC đã đo: xem lại số liệu hoặc dùng model linear.")
    if np.ptp(vwc) < 0.10:
        warnings.append("Các mẫu chỉ trải %.3f m3/m3 VWC (< 0,10): nên thêm mẫu khô hơn và ướt hơn." % np.ptp(vwc))
    return {
        "kind": "adc_to_vwc",
        "model": model,
        "coef": [float(c) for c in coef],
        "adc_range": [float(adc.min()), float(adc.max())],
        "vwc_range": [float(vwc.min()), float(vwc.max())],
        "n_points": int(len(adc)),
        "rmse_fit": float(np.sqrt(np.mean((fitted - vwc) ** 2))),
        "loo_rmse": {m: loo_rmse(adc, vwc, m) for m in MODELS
                     if len(adc) >= MIN_POINTS[m] and not (m == "inverse" and np.any(adc <= 0))},
        "points": [{"ma_mau": r.get("ma_mau"), "adc": float(a), "vwc": float(v), "vwc_fit": float(f)}
                   for r, a, v, f in zip(rows, adc, vwc, fitted)],
        "warnings": warnings,
    }


def fit_csv(path, model="linear", is_example=False):
    rows = read_rows(path)
    require(rows, COLS, path)
    out = fit_table(rows, model)
    out.update({"source_file": str(path), "source_sha256": sha256_file(path), "is_example": bool(is_example),
                "created_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")})
    return out


def adc_to_vwc(adc, cal):
    """ADC -> (VWC m3/m3, flags)."""
    flags = []
    lo, hi = cal["adc_range"]
    margin = EXTRAP_MARGIN * (hi - lo)
    if adc < lo - margin or adc > hi + margin:
        flags.append("ADC_NGOAI_KHOANG_HIEU_CHINH")
    v = float(predict_coef(float(adc), cal["coef"], cal["model"])[0])
    if v < 0:
        flags.append("VWC_AM_SAU_HIEU_CHINH")
    return v, flags
