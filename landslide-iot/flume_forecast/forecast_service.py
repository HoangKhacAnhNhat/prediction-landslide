"""HTTP service around forecast.py, same style as ai_service.py and ai_classifier_service.py. Keeps no state.

GET  /health
POST /predict  {"packets": [first 6 and last 7 packets of this power-on, or all], "ai2": {"Warning": p, "Critical": p} or null}

python forecast_service.py   (port 8003; FORECAST_HOST and FORECAST_PORT to change)
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from forecast import CRITICAL_SHA256, GYRO, MODEL_SHA256, REST_BY_MS, RMS, TILT, forecast, is_number, load_critical, load_model

HOST, PORT = os.environ.get("FORECAST_HOST", "127.0.0.1"), int(os.environ.get("FORECAST_PORT", "8003"))
MAX_BYTES = 1 << 20
MODEL = load_model()
try:
    CRITICAL = load_critical()
except (OSError, ValueError) as err:  # the forecast and the levels Normal and Warning still work
    CRITICAL = None
    print(f"No Critical level: {err}")


def problem(body):
    """Why the request cannot be used, or None."""
    if not isinstance(body, dict) or not isinstance(body.get("packets"), list) or not body["packets"]:
        return "packets must be a non-empty list"
    for p in body["packets"]:
        if not isinstance(p, dict) or not isinstance(p.get("packetSeq"), int) or isinstance(p["packetSeq"], bool):
            return "packetSeq must be an integer"
        for k in ("windowEndMillis", TILT, RMS, GYRO):
            if not is_number(p.get(k)):
                return f"packet {p['packetSeq']}: missing or invalid {k}"
    return None


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/health":
            return self._send(404, {"error": "Not found"})
        return self._send(200, {"connected": True, "model_id": MODEL["model_id"], "model_sha256": MODEL_SHA256,
                                "status": MODEL["status"], "needs_ai2_sha256": MODEL["ai2_sha256"],
                                "critical_model_id": CRITICAL and CRITICAL["model_id"],
                                "critical_model_sha256": CRITICAL and CRITICAL_SHA256})

    def do_POST(self):
        if self.path != "/predict":
            return self._send(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BYTES:
                return self._send(400, {"error": "Invalid request body length"})
            body = json.loads(self.rfile.read(length))
        except ValueError:
            return self._send(400, {"error": "Body is not valid JSON"})
        if why := problem(body):
            return self._send(400, {"error": why})
        return self._send(200, forecast(MODEL, body["packets"], body.get("ai2"), REST_BY_MS, CRITICAL))

    def log_message(self, fmt, *args):
        print("[FORECAST]", fmt % args)


if __name__ == "__main__":
    print(f"Flume forecast {MODEL['model_id']} on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
