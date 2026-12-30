"""python -m unittest discover -s tests   (from flume_forecast/, standard library only)"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import forecast as fc  # noqa: E402
import forecast_service as service  # noqa: E402
import make_labels  # noqa: E402

MODEL = fc.load_model()
KEYS = ("windowEndMillis", fc.TILT, fc.RMS, fc.GYRO)


def sessions():
    """{(run, power_on): (packets, AI2 of each packet, labeled rows)}"""
    out = {}
    for r in make_labels.read_csv(make_labels.LABELED):
        packets, ai2, rows = out.setdefault((r["run_id"], r["power_on"]), ([], [], []))
        packets.append({"packetSeq": int(r["packetSeq"]), **{k: float(r[k]) for k in KEYS}})
        ai2.append({"Warning": float(r["ai2_p_warning"]), "Critical": float(r["ai2_p_critical"])})
        rows.append(r)
    return out


SESSIONS = sessions()


def replay(key):
    packets, ai2, _ = SESSIONS[key]
    return [fc.forecast(MODEL, packets[: i + 1], a) for i, a in enumerate(ai2)]


class Data(unittest.TestCase):
    def test_labels_follow_from_runs_csv(self):
        self.assertEqual(make_labels.check(), [])

    def test_training_rows(self):
        used = [r["label"] for _, _, rows in SESSIONS.values() for r in rows if r["in_locked_training"] == "1"]
        self.assertEqual((used.count("1"), used.count("0"), len(used)), (76, 65, 141))


class Forecast(unittest.TestCase):
    def test_no_alarm_in_the_dry_runs(self):
        for run, top in (("run10", 0.204), ("run11", 0.088), ("run13", 0.056), ("run14", 0.095)):
            out = replay((run, "0"))
            self.assertFalse(any(o["alarm"] for o in out), run)
            self.assertAlmostEqual(max(o["p"] for o in out if o["p"] is not None), top, places=3)

    def test_run12_starts_with_the_tilt_rule(self):
        out = replay(("run12", "0"))
        first = next(o for o in out if o["alarm"])
        self.assertEqual((first["packetSeq"], first["source"], round(first["p"], 3)), (14, "AI", 0.515))
        self.assertEqual(next(o["packetSeq"] for o in out if o["rule_alarm"]), 14)

    def test_first_six_and_last_seven_are_enough(self):
        packets, ai2, _ = SESSIONS[("run6", "0")]
        for i in range(len(packets)):
            now = packets[: i + 1]
            self.assertEqual(fc.forecast(MODEL, now[:6] + now[-7:], ai2[i]), fc.forecast(MODEL, now, ai2[i]))

    def test_falls_back_to_the_rule(self):
        packets, ai2, _ = SESSIONS[("run6", "0")]
        now = packets[:12]
        self.assertEqual(fc.forecast(MODEL, now, ai2[11])["source"], "AI")
        for given, why in (((now, None), "AI2_MISSING"), ((now[:9] + now[10:], ai2[11]), "PACKET_MISSING"),
                           ((now[:6], ai2[5]), "FEWER_THAN_6_PACKETS_BEFORE"),
                           ((packets[6:20], ai2[19], fc.REST_BY_MS), "FIRST_PACKETS_NOT_STORED")):
            out = fc.forecast(MODEL, *given)
            self.assertEqual((out["source"], out["reason"], out["p"]), ("RULE", why, None))
            self.assertEqual(out["alarm"], out["rule_alarm"])
        self.assertEqual(fc.forecast(MODEL, now[:1], None)["source"], "NONE")
        self.assertIsNone(fc.forecast(MODEL, now[:1], None)["alarm"])

    def test_changed_model_file_is_refused(self):
        with self.assertRaises(ValueError):
            fc.load_model(HERE / "model" / "model_manifest.json")


class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        service.Handler.log_message = lambda *a: None
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.http.server_port}"
        cls.open = staticmethod(urllib.request.build_opener(urllib.request.ProxyHandler({})).open)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def post(self, data):
        with self.open(urllib.request.Request(self.url + "/predict", data), timeout=5) as r:
            return json.load(r)

    def test_health_and_predict(self):
        with self.open(self.url + "/health", timeout=5) as r:
            self.assertEqual(json.load(r)["model_sha256"], fc.MODEL_SHA256)
        packets, ai2, _ = SESSIONS[("run6", "0")]
        self.assertEqual(self.post(json.dumps({"packets": packets, "ai2": ai2[-1]}).encode()),
                         fc.forecast(MODEL, packets, ai2[-1]))

    def test_bad_requests(self):
        for body in (b"x", b"[]", b'{"packets": []}', b'{"packets": [{"packetSeq": 1}]}'):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(body)
            self.assertEqual(e.exception.code, 400)
            e.exception.close()


if __name__ == "__main__":
    unittest.main()
