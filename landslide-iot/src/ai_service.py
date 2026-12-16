"""
AI Virtual PWP inference API.
Loads the trained Module 7 scikit-learn model once at startup.
"""
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

import joblib
import numpy as np
import pandas as pd

HOST = os.getenv("AI_HOST", "127.0.0.1")
PORT = int(os.getenv("AI_PORT", "8001"))
MODEL_PATH = Path(os.getenv(
    "PWP_MODEL_PATH",
    "outputs/module_07/virtual_pwp/best_virtual_pwp_model.joblib"
))

FEATURE_COL = "feature_soil_moisture_percent"
MODEL_NAME = "module_07_virtual_pwp"

if not MODEL_PATH.exists():
    raise FileNotFoundError(
        f"Không tìm thấy model: {MODEL_PATH}. "
        "Hãy copy best_virtual_pwp_model.joblib từ outputs/module_07/virtual_pwp/"
    )

MODEL = joblib.load(MODEL_PATH)
print(f"AI_MODEL_LOADED: {MODEL_PATH} ({type(MODEL).__name__})", flush=True)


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
            return self._send(200, {
                "status": "ok",
                "model_name": MODEL_NAME,
                "model_type": type(MODEL).__name__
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
            if not np.isfinite(moisture) or moisture < 0 or moisture > 100:
                return self._send(400, {"error": "soil_moisture_percent must be between 0 and 100"})

            X = pd.DataFrame({FEATURE_COL: [moisture]})
            prediction = float(MODEL.predict(X)[0])
            prediction = max(0.0, prediction)

            return self._send(200, {
                "predicted_pore_pressure_kpa": prediction,
                "input_soil_moisture_percent": moisture,
                "model_name": MODEL_NAME,
                "model_type": type(MODEL).__name__
            })
        except Exception as exc:
            return self._send(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print("AI_HTTP:", fmt % args, flush=True)


if __name__ == "__main__":
    print(f"AI_SERVICE_RUNNING: http://{HOST}:{PORT}", flush=True)
    HTTPServer((HOST, PORT), Handler).serve_forever()
