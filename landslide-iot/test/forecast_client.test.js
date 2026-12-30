// node --test test/forecast_client.test.js   (no MongoDB and no Python needed)
const test = require("node:test");
const assert = require("node:assert");
const http = require("node:http");
const { forecastSlide, packetsOfThisPowerOn } = require("../src/forecast_client");

const TYPE = "mpu6050_m4a2_v1";
const T0 = Date.parse("2026-12-28T08:00:00Z");
// Packet `seq` of a node switched on at `boot`: windows end 70 s after power-on, then every 10 s.
const packet = (seq, boot = T0, delay = 300) => ({
  dataType: TYPE, packetSeq: seq, windowEndMillis: 70000 + seq * 10000, tilt_reference_mean_deg: seq / 100,
  dynamic_rms_g: 0.004, gyro_rms_deg_s: 0.05, time: new Date(boot + 70000 + seq * 10000 + delay)
});

// Stands in for the mongoose model: find().sort().limit().lean() over an array.
const store = (docs) => ({
  find: (query) => {
    let out = docs.filter((d) => d.dataType === query.dataType && d.time >= query.time.$gte);
    const chain = {
      sort: ({ time }) => { out = [...out].sort((a, b) => time * (a.time - b.time)); return chain; },
      limit: (n) => { out = out.slice(0, n); return chain; },
      lean: async () => out
    };
    return chain;
  }
});

async function withService(handler, run) {
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => { body += c; });
    req.on("end", () => handler(JSON.parse(body), res));
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  try { await run(`http://127.0.0.1:${server.address().port}`); }
  finally { server.closeAllConnections(); server.close(); }
}

test("sends the first 6 and the last 7 packets of this power-on", async () => {
  const old = Array.from({ length: 30 }, (_, i) => packet(i, T0 - 400000)); // ends 10 s before the new power-on
  const now = Array.from({ length: 40 }, (_, i) => packet(i));
  const sent = await packetsOfThisPowerOn(store([...old, ...now]), packet(40));
  assert.deepEqual(sent.map((p) => p.packetSeq), [0, 1, 2, 3, 4, 5, 34, 35, 36, 37, 38, 39, 40]);
  assert.ok(sent.every((p) => p.tilt_reference_mean_deg === p.packetSeq / 100));
});

test("a power-on is not mixed with the one just before it", async () => {
  const old = Array.from({ length: 30 }, (_, i) => packet(i, T0 - 365000));
  const sent = await packetsOfThisPowerOn(store(old), packet(0));
  assert.deepEqual(sent.map((p) => p.packetSeq), [0]);
});

test("off without a URL", async () => {
  assert.equal(await forecastSlide(store([]), packet(0), { url: "" }), null);
});

test("stores the answer and passes the AI2 probabilities on", async () => {
  await withService((body, res) => {
    assert.deepEqual(body.ai2, { Normal: 0.1, Warning: 0.7, Critical: 0.2 });
    res.end(JSON.stringify({ packetSeq: 3, p: 0.6, alarm: true, source: "AI", level: "Warning" }));
  }, async (url) => {
    const p = { ...packet(3), landslideProbabilities: { Normal: 0.1, Warning: 0.7, Critical: 0.2 } };
    const out = await forecastSlide(store([packet(1), packet(2)]), p, { url });
    assert.equal(out.status, "success");
    assert.equal(out.alarm, true);
    assert.equal(out.level, "Warning");
  });
});

test("every failure becomes status error, never an exception", async () => {
  const cases = [
    [(b, res) => { res.statusCode = 400; res.end('{"error":"bad"}'); }, /bad/],
    [(b, res) => res.end("not json"), /another packet/],
    [() => {}, /timeout/]
  ];
  for (const [handler, message] of cases) {
    await withService(handler, async (url) => {
      const out = await forecastSlide(store([]), packet(0), { url, timeoutMs: 200 });
      assert.equal(out.status, "error");
      assert.match(out.error, message);
    });
  }
  const down = await forecastSlide(store([]), packet(0), { url: "http://127.0.0.1:1" });
  assert.equal(down.status, "error");
  const broken = { find: () => { throw new Error("database gone"); } };
  assert.equal((await forecastSlide(broken, packet(0), { url: "http://127.0.0.1:1" })).error, "database gone");
});

test("a late packet that arrives out of order is not scored", async () => {
  const out = await forecastSlide(store([packet(0), packet(2)]), { ...packet(1), time: packet(2).time }, { url: "http://127.0.0.1:1" });
  assert.equal(out.error, "packet arrived out of order");
});
