"""Ghép ba bước thành một bộ ước lượng dùng lúc chạy (chỉ cần numpy).

Thư mục hiệu chỉnh (SUCTION_CALIB_DIR) chứa:
  adc_vwc.json   (bước 1, khuyến nghị)  ADC -> VWC
  swcc.json      (bước 2, bắt buộc)     VWC -> suction
  offset.json    (tùy chọn)             offset R(k, r, T) từ tensiometer
"""
import json
from pathlib import Path

import numpy as np

from . import ESTIMATE_LABEL
from .adc_vwc import adc_to_vwc
from .recal import current_offset
from .swcc import s_of_theta, theta_of_s


class UncalibratedError(ValueError):
    """Chỉ có % firmware chưa hiệu chỉnh mà không được phép dùng."""


def _load(p):
    return json.loads(Path(p).read_text(encoding="utf-8")) if Path(p).exists() else None


class Estimator:
    def __init__(self, adc=None, swcc=None, offset=None, allow_uncalibrated=False):
        if swcc is None:
            raise FileNotFoundError("thiếu swcc.json (bước 2)")
        self.adc, self.swcc, self.offset = adc, swcc, offset
        self.allow_uncalibrated = bool(allow_uncalibrated)

    @classmethod
    def from_dir(cls, d, allow_uncalibrated=False):
        d = Path(d)
        return cls(_load(d / "adc_vwc.json"), _load(d / "swcc.json"), _load(d / "offset.json"), allow_uncalibrated)

    @property
    def is_example(self):
        return any(bool(x and x.get("is_example")) for x in (self.adc, self.swcc, self.offset))

    def describe(self):
        return {
            "adc_vwc": None if not self.adc else {k: self.adc.get(k) for k in ("model", "n_points", "adc_range", "loo_rmse", "source_sha256")},
            "swcc": {k: self.swcc.get(k) for k in ("method", "params", "n_points", "rmse_theta", "source_sha256")},
            "offset": None if not self.offset else {"protocol": self.offset.get("protocol"), "latest": self.offset.get("latest")},
            "is_example": self.is_example,
        }

    def vwc(self, soil_raw_adc=None, vwc_percent=None):
        """-> (VWC m3/m3, nguồn, flags)."""
        if soil_raw_adc is not None and self.adc:
            v, fl = adc_to_vwc(float(soil_raw_adc), self.adc)
            return v, "ADC_HIEU_CHINH_SAY_MAU", fl
        if vwc_percent is not None:
            if not self.allow_uncalibrated:
                raise UncalibratedError("chưa có adc_vwc.json (bước 1): % của firmware chưa hiệu chỉnh nên không đổi ra "
                                        "suction. Làm bước 1, hoặc đặt SUCTION_ALLOW_UNCALIBRATED=1 để chạy thử.")
            return float(vwc_percent) / 100.0, "PHAN_TRAM_TU_FIRMWARE_CHUA_HIEU_CHINH", ["VWC_CHUA_HIEU_CHINH"]
        if soil_raw_adc is not None:
            raise ValueError("có soil_raw_adc nhưng chưa có adc_vwc.json (bước 1)")
        raise ValueError("cần soil_raw_adc hoặc soil_moisture_percent")

    def _s(self, theta, params):
        s, _ = s_of_theta(theta, params)
        return s

    def estimate(self, soil_raw_adc=None, vwc_percent=None, now=None):
        theta, src, flags = self.vwc(soil_raw_adc, vwc_percent)
        flags = list(flags)
        p = self.swcc["params"]
        s, fl = s_of_theta(theta, p)
        flags += fl
        out = {
            "vwc_percent": 100.0 * theta, "vwc_source": src, "swcc_method": self.swcc.get("method"),
            "estimate_label": ESTIMATE_LABEL, "is_example": self.is_example,
        }
        if self.is_example:
            flags.append("HIEU_CHINH_VI_DU_GIA_KHONG_DUNG_CHO_DO_THAT")
        if s is None:
            out.update({"matric_potential_kpa": None, "suction_kpa": None, "flags": flags})
            return out
        psi = -s
        off, fl = current_offset(self.offset, now)
        flags += fl
        if off is not None:
            psi = psi + off
            if psi > 0:
                psi = 0.0
                flags.append("OFFSET_DUA_VE_0_KHONG_SUY_RA_AP_DUONG")
            out["tensiometer_offset_kpa"] = off
        band = None
        boot = self.swcc.get("bootstrap_params") or []
        if len(boot) >= 20:
            ss = [self._s(theta, q) for q in boot]
            ss = np.array([x for x in ss if x is not None], float)
            if len(ss) >= 20:
                lo, hi = np.percentile(ss, [5, 95])
                band = [float(min(-hi + (off or 0.0), 0.0)), float(min(-lo + (off or 0.0), 0.0))]
        if psi < -1500:
            flags.append("SUCTION_RAT_LON_GAN_KHO_HOAN_TOAN")
        out.update({"matric_potential_kpa": float(psi), "suction_kpa": float(-psi), "band_90_kpa": band, "flags": flags})
        return out


def theta_curve(params, s_grid):
    return theta_of_s(s_grid, params)
