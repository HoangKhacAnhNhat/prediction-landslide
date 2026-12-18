"""Dòng lệnh: python -m suction_calib <lệnh> ...  (xem README.md)."""
import argparse
import json
import sys
from pathlib import Path

from . import adc_vwc, recal, swcc
from .model import Estimator


def _write(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"Đã ghi {path}")


def _warn(obj):
    for w in obj.get("warnings", []):
        print("  CẢNH BÁO:", w)


def _plot_adc(cal, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    pts = cal["points"]
    a = np.array([p["adc"] for p in pts]); v = np.array([p["vwc"] for p in pts])
    g = np.linspace(a.min(), a.max(), 200)
    fig, ax = plt.subplots(figsize=(5, 4))
    ax.plot(a, v, "o", label="mẫu sấy")
    ax.plot(g, adc_vwc.predict_coef(g, cal["coef"], cal["model"]), "-", label=f"fit {cal['model']}")
    ax.set_xlabel("ADC trung bình"); ax.set_ylabel("VWC (m³/m³)"); ax.legend()
    ax.set_title("ADC → VWC" + ("  [VÍ DỤ GIẢ]" if cal.get("is_example") else ""))
    fig.tight_layout(); fig.savefig(png, dpi=130); print(f"Đã vẽ {png}")


def _plot_swcc(cal, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    g = np.logspace(-1, 5, 300)
    fig, ax = plt.subplots(figsize=(5, 4))
    for q in (cal.get("bootstrap_params") or [])[:100]:
        ax.plot(g, swcc.theta_of_s(g, q), color="0.85", lw=0.6)
    ax.plot(g, swcc.theta_of_s(g, cal["params"]), "-", color="C1", label=cal["method"])
    if cal.get("points"):
        ax.plot([p["s_kpa"] for p in cal["points"]], [p["theta"] for p in cal["points"]], "o", color="C0", label="điểm đo")
    ax.set_xscale("log"); ax.set_xlabel("Suction (kPa)"); ax.set_ylabel("VWC (m³/m³)"); ax.legend()
    ax.set_title("SWCC van Genuchten" + ("  [VÍ DỤ GIẢ]" if cal.get("is_example") else ""))
    fig.tight_layout(); fig.savefig(png, dpi=130); print(f"Đã vẽ {png}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m suction_calib")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("adc-vwc", help="Bước 1: bảng sấy mẫu -> adc_vwc.json")
    a.add_argument("csv"); a.add_argument("-o", "--out", required=True)
    a.add_argument("--model", default="linear", choices=list(adc_vwc.MODELS))
    a.add_argument("--plot"); a.add_argument("--vi-du", action="store_true", help="đánh dấu là dữ liệu ví dụ giả")

    s = sub.add_parser("swcc", help="Bước 2: điểm giấy lọc -> swcc.json")
    s.add_argument("csv"); s.add_argument("-o", "--out", required=True)
    s.add_argument("--theta-s", type=float, help="cố định theta_s (m3/m3) nếu đã đo mẫu bão hòa")
    s.add_argument("--theta-r", type=float, help="cố định theta_r (m3/m3)")
    s.add_argument("--curve", default="astm_d5298_w42", choices=list(swcc.FILTER_PAPER_CURVES))
    s.add_argument("--plot"); s.add_argument("--vi-du", action="store_true")

    t = sub.add_parser("texture", help="Dự phòng: thành phần hạt -> swcc.json (Rosetta 3 hoặc Carsel & Parrish)")
    t.add_argument("--sand", type=float, required=True); t.add_argument("--silt", type=float, required=True)
    t.add_argument("--clay", type=float, required=True); t.add_argument("--bd", type=float, help="dung trọng khô g/cm3")
    t.add_argument("--no-rosetta", action="store_true"); t.add_argument("-o", "--out", required=True); t.add_argument("--plot")

    r = sub.add_parser("recal", help="Tùy chọn: cặp tensiometer -> offset.json theo R(k,r,T)")
    r.add_argument("csv"); r.add_argument("--dir", required=True, help="thư mục có adc_vwc.json / swcc.json")
    r.add_argument("-o", "--out", required=True); r.add_argument("--day0")
    r.add_argument("--k", type=int, default=7); r.add_argument("--r", type=int, default=3); r.add_argument("--T", type=int, default=60)
    r.add_argument("--vi-du", action="store_true")

    p = sub.add_parser("predict", help="Thử một giá trị")
    p.add_argument("--dir", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--adc", type=float); g.add_argument("--vwc-percent", type=float)
    p.add_argument("--cho-phep-chua-hieu-chinh", action="store_true", help="cho dùng %% firmware khi chưa có bước 1")

    c = sub.add_parser("check", help="Tóm tắt thư mục hiệu chỉnh")
    c.add_argument("--dir", required=True)

    ns = ap.parse_args(argv)
    if ns.cmd == "adc-vwc":
        cal = adc_vwc.fit_csv(ns.csv, ns.model, ns.vi_du)
        print(f"ADC->VWC {cal['model']}: {cal['n_points']} mẫu, RMSE fit {cal['rmse_fit']:.4f}, LOO {cal['loo_rmse']}")
        _warn(cal); _write(cal, ns.out)
        if ns.plot:
            _plot_adc(cal, ns.plot)
    elif ns.cmd == "swcc":
        cal = swcc.fit_csv(ns.csv, ns.curve, ns.theta_s, ns.theta_r, ns.vi_du)
        print("SWCC:", {k: round(v, 4) for k, v in cal["params"].items() if isinstance(v, float)},
              f"RMSE theta {cal['rmse_theta']:.4f}, {cal['n_points']} điểm, {len(cal['bootstrap_params'])} bootstrap")
        _warn(cal); _write(cal, ns.out)
        if ns.plot:
            _plot_swcc(cal, ns.plot)
    elif ns.cmd == "texture":
        cal = swcc.from_texture(ns.sand, ns.silt, ns.clay, ns.bd, use_rosetta=not ns.no_rosetta)
        print(f"Lớp USDA {cal['texture_class_usda']}, {cal['method']}:", cal["params"])
        _warn(cal); _write(cal, ns.out)
        if ns.plot:
            _plot_swcc(cal, ns.plot)
    elif ns.cmd == "recal":
        est = Estimator.from_dir(ns.dir, allow_uncalibrated=True)

        def base(row):
            try:
                if row.get("adc") not in (None, ""):
                    th, _, _ = est.vwc(soil_raw_adc=float(row["adc"]))
                else:
                    th, _, _ = est.vwc(vwc_percent=float(row["vwc_percent"]))
            except (KeyError, TypeError, ValueError):
                return None
            sv, _ = swcc.s_of_theta(th, est.swcc["params"])
            return None if sv is None else -sv

        rec = recal.fit_csv(ns.csv, base, ns.day0, ns.k, ns.r, ns.T, ns.vi_du)
        for w in rec["windows"]:
            print(f"  {w['cua_so']}: {w['bat_dau'][:16]} -> {w['ket_thuc'][:16]}, {w['n_cap']} cặp, offset {w['offset_kpa']}")
        print("RMSE ngoài cửa sổ (kPa):", rec["rmse_eval_kpa"], f"trên {rec['n_eval_ngoai_cua_so']} cặp")
        _warn(rec); _write(rec, ns.out)
    elif ns.cmd == "predict":
        est = Estimator.from_dir(ns.dir, ns.cho_phep_chua_hieu_chinh)
        print(json.dumps(est.estimate(soil_raw_adc=ns.adc, vwc_percent=ns.vwc_percent), ensure_ascii=False, indent=2))
    elif ns.cmd == "check":
        print(json.dumps(Estimator.from_dir(ns.dir).describe(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
