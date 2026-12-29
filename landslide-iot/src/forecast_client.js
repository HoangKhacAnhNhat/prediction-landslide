// Asks the flume forecast service (flume_forecast/forecast_service.py) about the packet that has just arrived.
// Off unless FORECAST_SERVICE_URL is set. It never throws: a failure is stored with the packet and nothing else changes.

const FORECAST_SERVICE_URL = (process.env.FORECAST_SERVICE_URL || "").replace(/\/$/, "");
const FORECAST_TIMEOUT_MS = Number(process.env.FORECAST_TIMEOUT_MS || 2000);
const BOOT_TOLERANCE_MS = 60000; // the first packet comes about 70 s after power-on, so two power-ons are further apart
const FIELDS = "packetSeq windowEndMillis tilt_reference_mean_deg dynamic_rms_g gyro_rms_deg_s time";

// Power-on time of the node as the server clock sees it.
const bootTime = (doc) => new Date(doc.time).getTime() - doc.windowEndMillis;

// First 6 (level at rest) and last 7 packets of the power-on that `packet` belongs to, `packet` included.
async function packetsOfThisPowerOn(Sensor, packet) {
  const boot = bootTime(packet);
  const query = { dataType: packet.dataType, time: { $gte: new Date(boot - BOOT_TOLERANCE_MS) } };
  const [oldest, newest] = await Promise.all([
    Sensor.find(query, FIELDS).sort({ time: 1 }).limit(20).lean(),
    Sensor.find(query, FIELDS).sort({ time: -1 }).limit(12).lean()
  ]);
  const same = (docs) => docs
    .filter((d) => Number.isFinite(d.windowEndMillis) && Math.abs(bootTime(d) - boot) <= BOOT_TOLERANCE_MS)
    .sort((a, b) => a.packetSeq - b.packetSeq);
  const first = same(oldest).slice(0, 6);
  const last = same(newest).filter((d) => d.packetSeq < packet.packetSeq).slice(-6);
  const bySeq = new Map([...first, ...last, packet].map((d) => [d.packetSeq, d]));
  return [...bySeq.values()].map((d) => ({
    packetSeq: d.packetSeq,
    windowEndMillis: d.windowEndMillis,
    tilt_reference_mean_deg: d.tilt_reference_mean_deg,
    dynamic_rms_g: d.dynamic_rms_g,
    gyro_rms_deg_s: d.gyro_rms_deg_s
  }));
}

async function forecastSlide(Sensor, packet, { url = FORECAST_SERVICE_URL, timeoutMs = FORECAST_TIMEOUT_MS } = {}) {
  if (!url) return null;
  try {
    if (!Number.isFinite(packet.windowEndMillis)) throw new Error("packet has no windowEndMillis");
    const packets = await packetsOfThisPowerOn(Sensor, packet);
    if (packets.some((p) => p.packetSeq > packet.packetSeq)) throw new Error("packet arrived out of order");
    const response = await fetch(`${url}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ packets, ai2: packet.landslideProbabilities || null }),
      signal: AbortSignal.timeout(timeoutMs)
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `Forecast service HTTP ${response.status}`);
    if (result.packetSeq !== packet.packetSeq) throw new Error("Forecast service answered for another packet");
    return { status: "success", ...result, predictedAt: new Date() };
  } catch (err) {
    const error = err.name === "TimeoutError" ? "Forecast service timeout" : err.message;
    console.error(`FORECAST_ERROR seq=${packet.packetSeq}:`, error);
    return { status: "error", error };
  }
}

module.exports = { forecastSlide, packetsOfThisPowerOn };
