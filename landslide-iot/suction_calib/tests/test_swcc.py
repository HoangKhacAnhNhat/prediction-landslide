import numpy as np
import pytest

from suction_calib import swcc

P = {"theta_r": 0.05, "theta_s": 0.45, "alpha_per_kpa": 0.08, "n": 1.6}


def test_filter_paper_branches_meet_at_break():
    lo, _ = swcc.filter_paper_suction(45.299)
    hi, _ = swcc.filter_paper_suction(45.301)
    assert lo == pytest.approx(hi, rel=0.01)
    s, fl = swcc.filter_paper_suction(30.0)
    assert s == pytest.approx(10 ** (5.327 - 0.0779 * 30.0)) and fl == []
    s, fl = swcc.filter_paper_suction(150.0)
    assert s < 10 and fl  # ngoài khoảng 10–100 000 kPa


def test_round_trip_and_limits():
    for s in [0.5, 5.0, 50.0, 500.0, 5000.0]:
        th = float(swcc.theta_of_s(s, P))
        back, _ = swcc.s_of_theta(th, P)
        assert back == pytest.approx(s, rel=1e-6)
    assert swcc.s_of_theta(0.46, P) == (0.0, ["VWC_DAT_HOAC_VUOT_THETA_S_BAO_HOA"])
    assert swcc.s_of_theta(0.04, P)[0] is None


def test_fit_recovers_noiseless_parameters():
    s = np.logspace(0, 4, 9)
    out = swcc.fit_points(s, swcc.theta_of_s(s, P), n_boot=0)
    for k in P:
        assert out["params"][k] == pytest.approx(P[k], rel=1e-3, abs=1e-4)


def test_fit_with_fixed_theta_s_and_bootstrap():
    rng = np.random.default_rng(1)
    s = np.logspace(0.5, 3.5, 8)
    th = swcc.theta_of_s(s, P) + rng.normal(0, 0.005, len(s))
    out = swcc.fit_points(s, th, theta_s=0.45, n_boot=50)
    assert out["params"]["theta_s"] == 0.45
    assert len(out["bootstrap_params"]) > 30


def test_texture_classes():
    assert swcc.usda_texture_class(92, 5, 3) == "sand"
    assert swcc.usda_texture_class(40, 40, 20) == "loam"
    assert swcc.usda_texture_class(65, 20, 15) == "sandy_loam"
    assert swcc.usda_texture_class(20, 20, 60) == "clay"
    assert swcc.usda_texture_class(10, 70, 20) == "silt_loam"
    assert swcc.usda_texture_class(30, 35, 35) == "clay_loam"


def test_carsel_parrish_alpha_unit():
    out = swcc.from_texture(40, 40, 20, use_rosetta=False)
    assert out["method"].startswith("CARSEL_PARRISH")
    assert out["params"]["alpha_per_kpa"] == pytest.approx(0.036 * 10.197)
