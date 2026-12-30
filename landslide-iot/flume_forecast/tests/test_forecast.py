"""python -m unittest discover -s tests   (from flume_forecast/, standard library only)"""
import itertools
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
import show_levels  # noqa: E402

MODEL, CRITICAL = fc.load_model(), fc.load_critical()
KEYS = ("windowEndMillis", fc.TILT, fc.RMS, fc.GYRO)

# Level of every packet of the 14 runs, by packetSeq: (with AI2, without AI2). The LEWS app of the thesis gives the same.
LEVELS = {
    ("run1", "0"): ("23N", "23N"), ("run1", "1"): ("39N", "39N"),
    ("run2", "0"): ("38N 1W 12N 2W 4N 3W 14N 8W 7N", "52N 3W 25N 2W 7N"),
    ("run3", "0"): ("15N 2W 14C", "12N 17W 2N"),
    ("run4", "0"): ("23N 5W 18C", "10N 3W 7N 2W 1N 16W 7N"),
    ("run5", "0"): ("18N 2W 7C 1W 15C", "17N 17W 9N"),
    ("run6", "0"): ("12N 2W 14C 13N", "7N 15W 1N 2W 1N 3W 12N"),
    ("run7", "0"): ("12N 23C", "7N 1W 2N 1W 1N 14W 1N 8W"),
    ("run8", "0"): ("14N 1W 21C", "8N 3W 1N 19W 5N"),
    ("run9", "0"): ("10N 2W 20C", "10N 7W 15N"),
    ("run10", "0"): ("62N", "62N"), ("run11", "0"): ("61N", "61N"),
    ("run12", "0"): ("14N 2W 15C", "14N 17W"),
    ("run13", "0"): ("21N", "21N"), ("run14", "0"): ("61N", "61N"),
}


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


class Levels(unittest.TestCase):
    def test_every_packet_of_the_14_runs(self):
        got = {}
        for key, rows in show_levels.power_ons().items():
            texts = []
            for use_ai2 in (True, False):
                answers = sorted(show_levels.replay(rows, use_ai2), key=lambda a: a["packetSeq"])
                texts.append(" ".join(f"{len(list(g))}{c}" for c, g in itertools.groupby(show_levels.letters(answers))))
            got[key] = tuple(texts)
        self.assertEqual(got, LEVELS)

    def test_order_of_the_rules(self):
        for alarm, p_critical, level in ((False, 0.5, "Critical"), (True, 0.49, "Warning"), (False, 0.49, "Normal"),
                                         (True, None, "Warning"), (None, None, "Normal")):
            self.assertEqual(fc.level_of(alarm, p_critical, 0.5), level)

    def test_critical_not_available(self):
        packets, ai2, _ = SESSIONS[("run6", "0")]
        now, a = packets[:21], ai2[20]
        full, broken = fc.forecast(MODEL, now, a, critical=CRITICAL), fc.forecast(MODEL, now, a)
        self.assertEqual((full["level"], full["critical_available"]), ("Critical", True))
        self.assertEqual((broken["level"], broken["critical_available"], broken["p"]), ("Warning", False, full["p"]))
        no_ai2 = fc.forecast(MODEL, now, None, critical=CRITICAL)
        self.assertEqual((no_ai2["level"], no_ai2["critical_available"], no_ai2["reason"]), ("Warning", False, "AI2_MISSING"))
        with self.assertRaises(ValueError):
            fc.load_critical(fc.MODEL_FILE)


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
            health = json.load(r)
        self.assertEqual((health["model_sha256"], health["critical_model_sha256"]), (fc.MODEL_SHA256, fc.CRITICAL_SHA256))
        packets, ai2, _ = SESSIONS[("run6", "0")]
        self.assertEqual(self.post(json.dumps({"packets": packets, "ai2": ai2[-1]}).encode()),
                         fc.forecast(MODEL, packets, ai2[-1], critical=CRITICAL))

    def test_bad_requests(self):
        for body in (b"x", b"[]", b'{"packets": []}', b'{"packets": [{"packetSeq": 1}]}'):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(body)
            self.assertEqual(e.exception.code, 400)
            e.exception.close()


if __name__ == "__main__":
    unittest.main()
