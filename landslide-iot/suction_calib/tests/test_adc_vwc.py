import numpy as np
import pytest

from suction_calib import adc_vwc


def test_vwc_from_oven():
    assert adc_vwc.vwc_from_oven(150.0, 120.0, 100.0) == pytest.approx(0.30)
    with pytest.raises(ValueError):
        adc_vwc.vwc_from_oven(100.0, 120.0, 100.0)


def _rows(adc, vwc, v=100.0):
    return [{"ma_mau": f"S{i}", "adc_trung_binh": a, "khoi_luong_dat_uot_g": 130 + t * v,
             "khoi_luong_dat_kho_g": 130.0, "the_tich_vong_cm3": v} for i, (a, t) in enumerate(zip(adc, vwc))]


def test_linear_recovers_coefficients_and_flags_extrapolation():
    adc = np.linspace(1000, 2000, 6)
    vwc = 0.62 - 0.000285 * adc
    cal = adc_vwc.fit_table(_rows(adc, vwc), "linear")
    assert cal["coef"] == pytest.approx([0.62, -0.000285], rel=1e-6)
    assert cal["rmse_fit"] < 1e-9 and cal["loo_rmse"]["linear"] < 1e-9
    v, fl = adc_vwc.adc_to_vwc(1500, cal)
    assert v == pytest.approx(0.62 - 0.000285 * 1500) and fl == []
    _, fl = adc_vwc.adc_to_vwc(2500, cal)
    assert "ADC_NGOAI_KHOANG_HIEU_CHINH" in fl


def test_too_few_points():
    with pytest.raises(ValueError):
        adc_vwc.fit_table(_rows([1000, 1500, 2000], [0.3, 0.2, 0.1]), "linear")


def test_semicolon_decimal_comma(tmp_path):
    p = tmp_path / "say.csv"
    p.write_text("ma_mau;adc_trung_binh;khoi_luong_dat_uot_g;khoi_luong_dat_kho_g;the_tich_vong_cm3\n"
                 + "".join(f"S{i};{a};{130 + (0.62 - 0.000285 * a) * 100:.2f}".replace(".", ",") + ";130,00;100\n"
                           for i, a in enumerate([1000, 1200, 1400, 1600, 1800])), encoding="utf-8")
    cal = adc_vwc.fit_csv(p)
    assert cal["coef"][1] == pytest.approx(-0.000285, rel=1e-2)
