"""
Dịch vụ ước lượng suction từ độ ẩm (thay model hồi quy module_07 cũ).
Giữ nguyên API: GET /health, POST /predict (cổng 8001).

POST /predict nhận JSON:
  {"soil_raw_adc": 1532}                 (ưu tiên: ADC thô, đổi ra VWC bằng hiệu chỉnh sấy mẫu, bước 1)
  {"soil_moisture_percent": 27.4}        (cũ: % "tương đối" của firmware, CHƯA hiệu chỉnh, có cờ cảnh báo)
Trả về "predicted_pore_pressure_kpa" (giữ tên để server.js cũ đọc được) = áp lực mao dẫn ước lượng, kPa, <= 0
(số âm = đất đang hút nước). Đây là ƯỚC LƯỢNG từ đường cong giữ nước, không phải áp lực nước lỗ rỗng đo được,
và không suy ra được áp lực dương (đất bão hòa trả 0 kèm cờ).

Chưa có hiệu chỉnh ADC -> VWC (adc_vwc.json) thì % firmware bị từ chối (HTTP 422), vì bảng % trong firmware chưa
hiệu chỉnh với đất (ví dụ đất ngập vẫn đọc 3–8 %) và đổi nó ra suction sẽ cho số sai. Đặt SUCTION_ALLOW_UNCALIBRATED=1
chỉ để chạy thử đường truyền.

Biến môi trường: AI_HOST, AI_PORT, SUCTION_CALIB_DIR (thư mục chứa adc_vwc.json, swcc.json, offset.json; mặc định
landslide-iot/suction_calib/hieu_chinh), SUCTION_ALLOW_UNCALIBRATED, SUCTION_CALIB_HOME (thư mục chứa gói suction_calib).
Hướng dẫn làm hiệu chỉnh: landslide-iot/suction_calib/README.md.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
for cand in [os.getenv("SUCTION_CALIB_HOME"), _HERE.parent / "suction_calib", _HERE.parent]:
    if cand and (Path(cand) / "suction_calib" / "__init__.py").exists():
        sys.path.insert(0, str(Path(cand)))
        break

from suction_calib import ESTIMATE_LABEL, __version__  # noqa: E402
from suction_calib.model import Estimator, UncalibratedError  # noqa: E402

HOST = os.getenv("AI_HOST", "127.0.0.1")
PORT = int(os.getenv("AI_PORT", "8001"))
CALIB_DIR = Path(os.getenv("SUCTION_CALIB_DIR", str(_HERE.parent / "suction_calib" / "hieu_chinh")))
ALLOW_UNCALIBRATED = os.getenv("SUCTION_ALLOW_UNCALIBRATED", "0") == "1"
MODEL_NAME = "suction_calib_swcc_vg"


def model_type(est):
    t = "SWCC_vanGenuchten(%s)" % est.swcc.get("method")
    if est.adc:
        t = "ADC->VWC(%s)+" % est.adc.get("model") + t
    if est.offset and est.offset.get("latest"):
        p = est.offset["protocol"]
        t += "+offset_R(%d,%d,%d)" % (p["k"], p["r"], p["T"])
    return t


def make_handler(est):
    mtype = model_type(est)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok", "model_name": MODEL_NAME, "model_type": mtype,
                                        "package_version": __version__, "estimate_label": ESTIMATE_LABEL,
                                        "calibration": est.describe()})
            return self._send(404, {"error": "Not found"})

        def do_POST(self):
            if self.path != "/predict":
                return self._send(404, {"error": "Not found"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 1024 * 1024:
                    return self._send(400, {"error": "Invalid request body size"})
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                adc = payload.get("soil_raw_adc")
                pct = payload.get("soil_moisture_percent")
                for name, v in (("soil_raw_adc", adc), ("soil_moisture_percent", pct)):
                    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v)):
                        return self._send(400, {"error": f"{name} must be numeric"})
                if adc is None and pct is None:
                    return self._send(400, {"error": "need soil_raw_adc or soil_moisture_percent"})
                if adc is not None and not 0 <= adc <= 4095:
                    return self._send(400, {"error": "soil_raw_adc must be between 0 and 4095"})
                if pct is not None and not 0 <= pct <= 100:
                    return self._send(400, {"error": "soil_moisture_percent must be between 0 and 100"})
                if adc is not None and not est.adc:
                    adc = None  # chưa có bước 1: chỉ còn % firmware
                try:
                    r = est.estimate(soil_raw_adc=adc, vwc_percent=None if adc is not None else pct)
                except UncalibratedError as exc:
                    return self._send(422, {"error": str(exc)})
                if r["matric_potential_kpa"] is None:
                    return self._send(422, {"error": "cannot estimate suction: " + ",".join(r["flags"]), **r})
                return self._send(200, {
                    "predicted_pore_pressure_kpa": r["matric_potential_kpa"],
                    **r,
                    "input_soil_raw_adc": adc,
                    "input_soil_moisture_percent": pct,
                    "model_name": MODEL_NAME,
                    "model_type": mtype,
                })
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})

        def log_message(self, fmt, *args):
            print("AI_HTTP:", fmt % args, flush=True)

    return Handler


def make_server(host, port, est):
    return HTTPServer((host, port), make_handler(est))


if __name__ == "__main__":
    if not (CALIB_DIR / "swcc.json").exists():
        raise FileNotFoundError(f"Không thấy {CALIB_DIR / 'swcc.json'}. Làm bước 1–2 trong README của suction_calib "
                                "hoặc đặt SUCTION_CALIB_DIR.")
    EST = Estimator.from_dir(CALIB_DIR, ALLOW_UNCALIBRATED)
    print(f"AI_MODEL_LOADED: {CALIB_DIR} ({model_type(EST)})", flush=True)
    if not EST.adc:
        print("CẢNH BÁO: chưa có adc_vwc.json; " + ("dùng % firmware CHƯA hiệu chỉnh." if ALLOW_UNCALIBRATED
                                                  else "% firmware sẽ bị từ chối (422)."), flush=True)
    if EST.is_example:
        print("CẢNH BÁO: đang dùng hiệu chỉnh VÍ DỤ GIẢ, không dùng cho đo thật.", flush=True)
    for part in (EST.adc, EST.swcc, EST.offset):
        for w in (part or {}).get("warnings", []):
            print("CẢNH BÁO:", w, flush=True)
    print(f"AI_SERVICE_RUNNING: http://{HOST}:{PORT}", flush=True)
    make_server(HOST, PORT, EST).serve_forever()
