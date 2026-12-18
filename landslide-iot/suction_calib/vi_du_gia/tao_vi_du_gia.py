"""Tạo bộ DỮ LIỆU GIẢ để chạy thử gói (seed 17). KHÔNG phải số đo của đất nào; không dùng cho hộp đất thật.

Chạy từ thư mục gốc của gói:  python vi_du_gia/tao_vi_du_gia.py [thư_mục_ra]   (mặc định vi_du_gia/ra/)
Các file sinh ra không được commit (xem .gitignore).
"""
import datetime as dt
import sys
from pathlib import Path

import numpy as np

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "ra"
OUT.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(17)
# "Đất giả": tham số van Genuchten và đường ADC chọn tay, không lấy từ phép đo nào
TRUE = {"theta_r": 0.05, "theta_s": 0.45, "alpha_per_kpa": 0.08, "n": 1.6}
ADC_A, ADC_B = 0.62, -0.000285  # VWC = A + B * ADC


def theta_of_s(s):
    m = 1 - 1 / TRUE["n"]
    return TRUE["theta_r"] + (TRUE["theta_s"] - TRUE["theta_r"]) / (1 + (TRUE["alpha_per_kpa"] * s) ** TRUE["n"]) ** m


def s_of_theta(th):
    m = 1 - 1 / TRUE["n"]
    se = (th - TRUE["theta_r"]) / (TRUE["theta_s"] - TRUE["theta_r"])
    return (se ** (-1 / m) - 1) ** (1 / TRUE["n"]) / TRUE["alpha_per_kpa"]


V = 100.0  # cm3, vòng dao giả
lines = ["ma_mau,adc_trung_binh,khoi_luong_dat_uot_g,khoi_luong_dat_kho_g,the_tich_vong_cm3,ghi_chu"]
for i, th in enumerate(np.linspace(0.08, 0.42, 8), 1):
    adc = (th - ADC_A) / ADC_B + rng.normal(0, 25)
    dry = 135.0 + rng.normal(0, 2)
    lines.append(f"S{i:02d},{adc:.0f},{dry + th * V:.2f},{dry:.2f},{V:.1f},GIA")
(OUT / "GIA_1_say_mau.csv").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

lines = ["ma_mau,nhanh,khoi_luong_dat_uot_g,khoi_luong_dat_kho_g,the_tich_mau_cm3,khoi_luong_giay_uot_g,"
         "khoi_luong_giay_kho_g,suction_kpa,ghi_chu"]
for i, th in enumerate(np.linspace(0.10, 0.36, 8), 1):
    log_s = np.log10(s_of_theta(th)) + rng.normal(0, 0.08)
    wf = (5.327 - log_s) / 0.0779
    if wf >= 45.3:
        wf = (2.412 - log_s) / 0.0135
    pd_ = 0.5200 + rng.normal(0, 0.005)
    dry = 140.0 + rng.normal(0, 2)
    lines.append(f"F{i:02d},lam_kho,{dry + th * 80:.3f},{dry:.3f},80.0,{pd_ * (1 + wf / 100):.4f},{pd_:.4f},,GIA")
(OUT / "GIA_2_giay_loc.csv").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

# 130 ngày, mỗi 6 giờ một cặp; tensiometer chỉ có trong các cửa sổ R(7,3,60); "trôi" 0,05 kPa/ngày
t0 = dt.datetime(2027, 1, 4, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=7)))
lines = ["thoi_gian,adc,vwc_percent,tensiometer_kpa,ghi_chu"]
for h in range(0, 130 * 24, 6):
    t = t0 + dt.timedelta(hours=h)
    d = h / 24
    th = 0.33 + 0.05 * np.sin(2 * np.pi * d / 9.0)
    adc = (th - ADC_A) / ADC_B + rng.normal(0, 8)
    in_win = d < 7 or 60 <= d < 63 or 120 <= d < 123
    tens = (-s_of_theta(th) - 2.0 - 0.05 * d + rng.normal(0, 0.5)) if in_win else None
    lines.append(f"{t.isoformat()},{adc:.0f},,{'' if tens is None else f'{tens:.2f}'},GIA")
(OUT / "GIA_3_cap_tensiometer.csv").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print("Đã tạo 3 file GIA_*.csv trong", OUT)
