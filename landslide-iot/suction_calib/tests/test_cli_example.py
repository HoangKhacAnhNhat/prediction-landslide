import json
import runpy
import sys
from pathlib import Path

from suction_calib.__main__ import main

ROOT = Path(__file__).resolve().parents[1]


def build_example(tmp):
    """Sinh dữ liệu GIẢ (vi_du_gia/tao_vi_du_gia.py) rồi chạy ba bước hiệu chỉnh; trả thư mục hiệu chỉnh."""
    ex, out = tmp / "gia", tmp / "hc"
    old = sys.argv
    sys.argv = ["tao_vi_du_gia.py", str(ex)]
    try:
        runpy.run_path(str(ROOT / "vi_du_gia" / "tao_vi_du_gia.py"), run_name="__main__")
    finally:
        sys.argv = old
    assert main(["adc-vwc", str(ex / "GIA_1_say_mau.csv"), "-o", str(out / "adc_vwc.json"), "--vi-du"]) == 0
    assert main(["swcc", str(ex / "GIA_2_giay_loc.csv"), "-o", str(out / "swcc.json"), "--theta-s", "0.45", "--vi-du"]) == 0
    assert main(["recal", str(ex / "GIA_3_cap_tensiometer.csv"), "--dir", str(out), "-o", str(out / "offset.json"),
                 "--vi-du"]) == 0
    return out


def test_example_chain(tmp_path):
    out = build_example(tmp_path)
    rec = json.loads((out / "offset.json").read_text(encoding="utf-8"))
    assert [w["n_cap"] for w in rec["windows"]] == [28, 12, 12]
    swcc = json.loads((out / "swcc.json").read_text(encoding="utf-8"))
    assert swcc["is_example"] is True and swcc["params"]["theta_s"] == 0.45
