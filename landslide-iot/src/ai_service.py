"""AI1 Virtual PWP inference API (Module 7)."""
import json
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import joblib
import numpy as np
import pandas as pd

HOST = os.getenv("AI_HOST", "127.0.0.1")
PORT = int(os.getenv("AI_PORT", "8001"))
BASE_DIR = Path(__file__).resolve().parent
# Model path: env PWP_MODEL_PATH, else landslide-iot/models/best_virtual_pwp_model.joblib
# (same folder the Docker setup mounts). The .joblib file is not in git.
DEFAULT_MODEL_PATH = BASE_DIR.parent / "models" / "best_virtual_pwp_model.joblib"
_env_model_path = os.getenv("PWP_MODEL_PATH", "").strip()
MODEL_PATH = Path(_env_model_path).expanduser() if _env_model_path else DEFAULT_MODEL_PATH
FEATURE_COL = "feature_soil_moisture_percent"
MODEL_NAME = "module_07_virtual_pwp"

if not MODEL_PATH.is_file():
    source = "PWP_MODEL_PATH" if _env_model_path else "đường dẫn mặc định"
    raise SystemExit(
        f"Không tìm thấy model AI1 ({source}): {MODEL_PATH}\n"
        "Cách sửa, chọn một:\n"
        f"  1) Chép best_virtual_pwp_model.joblib (repo landside, outputs/module_07/virtual_pwp/) vào {DEFAULT_MODEL_PATH.parent}\n"
        "  2) Đặt biến môi trường PWP_MODEL_PATH trỏ tới file, ví dụ trong PowerShell:\n"
        '     $env:PWP_MODEL_PATH="D:\\duong\\dan\\best_virtual_pwp_model.joblib"; python ai_service.py'
    )

MODEL = joblib.load(MODEL_PATH)
print(f"AI_MODEL_LOADED: {MODEL_PATH} ({type(MODEL).__name__})", flush=True)


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {
                "status": "ok", "model_name": MODEL_NAME,
                "model_type": type(MODEL).__name__, "model_file": MODEL_PATH.name
            })
        return self._send(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/predict":
            return self._send(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 1024 * 1024:
                return self._send(400, {"error": "Invalid request body size"})
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            moisture = payload.get("soil_moisture_percent")
            if isinstance(moisture, bool) or not isinstance(moisture, (int, float)):
                return self._send(400, {"error": "soil_moisture_percent must be numeric"})
            moisture = float(moisture)
            if not np.isfinite(moisture) or not 0 <= moisture <= 100:
                return self._send(400, {"error": "soil_moisture_percent must be between 0 and 100"})

            X = pd.DataFrame({FEATURE_COL: [moisture]})
            prediction = max(0.0, float(MODEL.predict(X)[0]))
            return self._send(200, {
                "predicted_pore_pressure_kpa": prediction,
                "input_soil_moisture_percent": moisture,
                "model_name": MODEL_NAME,
                "model_type": type(MODEL).__name__
            })
        except json.JSONDecodeError:
            return self._send(400, {"error": "Invalid JSON"})
        except Exception as exc:
            return self._send(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print("AI_HTTP:", fmt % args, flush=True)


if __name__ == "__main__":
    print(f"AI_SERVICE_RUNNING: http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
