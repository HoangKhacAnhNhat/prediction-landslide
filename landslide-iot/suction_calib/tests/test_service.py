import json
import shutil
import threading
import urllib.error
import urllib.request

import pytest
from test_cli_example import build_example

from suction_calib.model import Estimator


def _serve(est):
    import ai_service
    srv = ai_service.make_server("127.0.0.1", 0, est)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture(scope="module")
def calib(tmp_path_factory):
    return build_example(tmp_path_factory.mktemp("vd"))


@pytest.fixture(scope="module")
def url(calib):
    d = calib.parent / "khong_offset"
    d.mkdir()
    for f in ("adc_vwc.json", "swcc.json"):
        shutil.copy(calib / f, d / f)
    srv, u = _serve(Estimator.from_dir(d))
    yield u
    srv.shutdown()


@pytest.fixture(scope="module")
def url_no_adc(calib):
    d = calib.parent / "chi_swcc"
    d.mkdir()
    shutil.copy(calib / "swcc.json", d / "swcc.json")
    srv, u = _serve(Estimator.from_dir(d))
    srv2, u2 = _serve(Estimator.from_dir(d, allow_uncalibrated=True))
    yield u, u2
    srv.shutdown(); srv2.shutdown()


def _post(url, body):
    req = urllib.request.Request(url + "/predict", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_health(url):
    with urllib.request.urlopen(url + "/health") as r:
        h = json.loads(r.read())
    assert h["status"] == "ok" and h["calibration"]["is_example"] is True


def test_predict_adc_negative_and_labelled(url):
    st, r = _post(url, {"soil_raw_adc": 1300})
    assert st == 200
    assert r["predicted_pore_pressure_kpa"] < 0
    assert r["predicted_pore_pressure_kpa"] == r["matric_potential_kpa"] == -r["suction_kpa"]
    assert r["vwc_source"] == "ADC_HIEU_CHINH_SAY_MAU"
    assert "không phải áp lực nước lỗ rỗng đo được" in r["estimate_label"]
    assert "HIEU_CHINH_VI_DU_GIA_KHONG_DUNG_CHO_DO_THAT" in r["flags"]


def test_adc_preferred_over_percent(url):
    st, r = _post(url, {"soil_raw_adc": 1300, "soil_moisture_percent": 6.3})
    assert st == 200 and r["vwc_source"] == "ADC_HIEU_CHINH_SAY_MAU"


def test_percent_refused_without_adc_calibration(url_no_adc):
    strict, loose = url_no_adc
    assert _post(strict, {"soil_moisture_percent": 6.3, "soil_raw_adc": 2300})[0] == 422
    st, r = _post(loose, {"soil_moisture_percent": 25.0})
    assert st == 200 and "VWC_CHUA_HIEU_CHINH" in r["flags"]


def test_saturated_returns_zero_not_positive(url):
    st, r = _post(url, {"soil_raw_adc": 500})
    assert st == 200 and r["predicted_pore_pressure_kpa"] == 0.0
    assert "VWC_DAT_HOAC_VUOT_THETA_S_BAO_HOA" in r["flags"]


@pytest.mark.parametrize("body", [{}, {"soil_raw_adc": "x"}, {"soil_raw_adc": 5000}, {"soil_moisture_percent": True}])
def test_bad_input(url, body):
    assert _post(url, body)[0] == 400


def test_too_dry_is_422(url):
    st, r = _post(url, {"soil_raw_adc": 2300})
    assert st == 422 and "VWC_DUOI_THETA_R_KHONG_TINH_DUOC" in r["flags"]
