import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import joblib
import pandas as pd

HOST = "0.0.0.0"
PORT = 8002
MODEL_PATH = Path(__file__).resolve().parent / "D:\\IOT\\code\\landslide_module\\outputs\\module_08\\landslide_prediction\\best_landslide_classifier.joblib"

FEATURE_COLUMNS = [
    "feature_soil_moisture_percent",
    "predicted_pore_pressure_kpa",
    "acc_magnitude_mean_g",
    "dynamic_rms_g",
    "dynamic_variance_m_s4",
    "gyro_rms_deg_s",
    "tilt_reference_mean_deg",
]

bundle = joblib.load(MODEL_PATH)
model = bundle["model"]
MODEL_NAME = bundle.get("model_name", "random_forest")
CLASS_ORDER = bundle.get("class_order", ["Normal", "Warning", "Critical"])

if list(bundle.get("feature_columns", [])) != FEATURE_COLUMNS:
    raise RuntimeError("Classifier feature_columns do not match the service schema")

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
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {
                "connected": True,
                "model_name": MODEL_NAME,
                "model_type": type(model).__name__,
                "classes": CLASS_ORDER,
                "feature_columns": FEATURE_COLUMNS,
            })
        return self._send(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/predict":
            return self._send(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 65536:
                return self._send(400, {"error": "Invalid request body length"})
            data = json.loads(self.rfile.read(length).decode("utf-8"))

            values = []
            for key in FEATURE_COLUMNS:
                value = data.get(key)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return self._send(400, {"error": f"Missing or invalid numeric feature: {key}"})
                if not pd.notna(value):
                    return self._send(400, {"error": f"Non-finite feature: {key}"})
                values.append(float(value))

            if not 0 <= values[0] <= 100:
                return self._send(400, {"error": "feature_soil_moisture_percent must be 0..100"})

            frame = pd.DataFrame([values], columns=FEATURE_COLUMNS)
            predicted = str(model.predict(frame)[0])
            probabilities = model.predict_proba(frame)[0]
            probability_map = {
                str(label): float(prob)
                for label, prob in zip(model.classes_, probabilities)
            }
            confidence = probability_map.get(predicted, max(probability_map.values()))

            return self._send(200, {
                "predicted_class": predicted,
                "class_label": predicted,
                "confidence": float(confidence),
                "probabilities": probability_map,
                "model_name": MODEL_NAME,
                "model_type": type(model).__name__,
            })
        except Exception as exc:
            return self._send(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print("[AI2]", fmt % args)

if __name__ == "__main__":
    print(f"AI2 classifier loaded: {MODEL_NAME}")
    print(f"Classes: {CLASS_ORDER}")
    print(f"Listening on http://{HOST}:{PORT}")
    HTTPServer((HOST, PORT), Handler).serve_forever()
