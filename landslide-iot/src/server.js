const express = require("express");
const mongoose = require("mongoose");
const cors = require("cors");
const http = require("http");
const { Server } = require("socket.io");
const { forecastSlide } = require("./forecast_client");

const app = express();
app.use(cors());
app.use(express.json({ limit: "256kb" }));

const server = http.createServer(app);
const io = new Server(server, { cors: { origin: "*" } });
const PORT = Number(process.env.PORT || 5000);
const MONGODB_URI = process.env.MONGODB_URI || "mongodb://127.0.0.1:27017/landslideds";
const AI_SERVICE_URL = (process.env.AI_SERVICE_URL || "http://127.0.0.1:8001").replace(/\/$/, "");
const AI_TIMEOUT_MS = Number(process.env.AI_TIMEOUT_MS || 5000);
const AI2_SERVICE_URL = (process.env.AI2_SERVICE_URL || "http://127.0.0.1:8002").replace(/\/$/, "");

const SENSOR_SCHEMA = "mpu6050_m4a2_v1";
const ADC_DRY = 2377;
const ADC_SAT = 1620;
const SENSOR_OFFLINE_AFTER_MS = 30000;

const SensorSchema = new mongoose.Schema({
  dataType: { type: String, required: true, index: true },
  schema: { type: String, required: true },
  packetSeq: { type: Number, required: true },
  windowStartMillis: Number,
  windowEndMillis: Number,
  sampleCount: Number,
  measurementTime: String,
  soilRawMean: Number,
  soilRaw: Number,
  soilMoistureRelativePct: Number,
  acc_magnitude_mean_g: Number,
  dynamic_rms_g: Number,
  dynamic_variance_m_s4: Number,
  gyro_rms_deg_s: Number,
  tilt_reference_mean_deg: Number,
  predictedPorePressureKpa: { type: Number, default: null },
  aiPredictionStatus: { type: String, default: "unavailable" },
  aiModelName: { type: String, default: null },
  aiModelType: { type: String, default: null },
  aiPredictedAt: { type: Date, default: null },
  aiError: { type: String, default: null },
  landslideClass: { type: String, default: null },
  landslideClassLabel: { type: String, default: null },
  landslideConfidence: { type: Number, default: null },
  landslideProbabilities: { type: mongoose.Schema.Types.Mixed, default: null },
  landslidePredictionStatus: { type: String, default: "unavailable" },
  landslideModelName: { type: String, default: null },
  landslideModelType: { type: String, default: null },
  landslidePredictedAt: { type: Date, default: null },
  landslideError: { type: String, default: null },
  flumeForecast: { type: mongoose.Schema.Types.Mixed, default: null },
  time: { type: Date, default: Date.now, index: true },
  timeLocal: String,
  receivedAt: { type: Date, default: Date.now }
}, { collection: "sensor_data4", versionKey: false });

const Sensor = mongoose.models.Sensor || mongoose.model("Sensor", SensorSchema);

function isFiniteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}
function validInt(value, min, max) {
  return Number.isInteger(value) && value >= min && value <= max;
}
function validateFeaturePacket(data) {
  if (!data || data.schema !== SENSOR_SCHEMA) return false;
  const requiredNumbers = [
    "soilMoistureRelativePct", "acc_magnitude_mean_g", "dynamic_rms_g",
    "dynamic_variance_m_s4", "gyro_rms_deg_s", "tilt_reference_mean_deg"
  ];
  return validInt(data.packetSeq, 0, Number.MAX_SAFE_INTEGER) &&
    validInt(data.sampleCount, 1, 1000) && validInt(data.soilRawMean, 0, 4095) &&
    requiredNumbers.every((key) => isFiniteNumber(data[key])) &&
    data.soilMoistureRelativePct >= 0 && data.soilMoistureRelativePct <= 100;
}
function getLocalTime(date = new Date()) {
  return date.toLocaleString("sv-SE", { timeZone: "Asia/Ho_Chi_Minh", hour12: false }).replace(" ", "T");
}
function toClientDocument(doc) {
  if (!doc) return null;
  return { ...doc, _id: String(doc._id) };
}
async function getLatestSensor() {
  return Sensor.findOne({ dataType: SENSOR_SCHEMA }).sort({ time: -1 }).lean();
}
async function getSensorStatus() {
  const latest = await getLatestSensor();
  const lastSeen = latest?.receivedAt || latest?.time || null;
  return {
    online: Boolean(lastSeen && Date.now() - new Date(lastSeen).getTime() <= SENSOR_OFFLINE_AFTER_MS),
    lastSeen,
    timeoutMs: SENSOR_OFFLINE_AFTER_MS
  };
}

// AI1 only uses the normalized soil-moisture input, matching Module 7.
async function predictPorePressure(soilMoisturePercent) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), AI_TIMEOUT_MS);
  try {
    const response = await fetch(`${AI_SERVICE_URL}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ soil_moisture_percent: soilMoisturePercent }),
      signal: controller.signal
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `AI service HTTP ${response.status}`);
    if (!isFiniteNumber(result.predicted_pore_pressure_kpa)) {
      throw new Error("AI service returned an invalid prediction");
    }
    return result;
  } finally {
    clearTimeout(timeout);
  }
}

// AI2 classifier uses the seven features from the trained Module 8 model.
async function predictLandslideState(data, predictedPwpKpa) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), AI_TIMEOUT_MS);
  try {
    const response = await fetch(`${AI2_SERVICE_URL}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        feature_soil_moisture_percent: data.soilMoistureRelativePct,
        predicted_pore_pressure_kpa: predictedPwpKpa,
        acc_magnitude_mean_g: data.acc_magnitude_mean_g,
        dynamic_rms_g: data.dynamic_rms_g,
        dynamic_variance_m_s4: data.dynamic_variance_m_s4,
        gyro_rms_deg_s: data.gyro_rms_deg_s,
        tilt_reference_mean_deg: data.tilt_reference_mean_deg
      }),
      signal: controller.signal
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `AI2 service HTTP ${response.status}`);
    if (!["Normal", "Warning", "Critical"].includes(result.predicted_class)) {
      throw new Error("AI2 service returned an unknown class");
    }
    return result;
  } finally {
    clearTimeout(timeout);
  }
}

app.get("/", async (req, res) => {
  res.json({
    status: "Server running", module: "Landslide IoT Monitoring", schema: SENSOR_SCHEMA,
    calibration: { adcDry: ADC_DRY, adcSaturated: ADC_SAT, type: "relative" },
    database: mongoose.connection.readyState === 1 ? "connected" : "disconnected",
    aiService: AI_SERVICE_URL
  });
});

app.get("/api/ai/health", async (req, res) => {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), AI_TIMEOUT_MS);
  try {
    const response = await fetch(`${AI_SERVICE_URL}/health`, { signal: controller.signal });
    const data = await response.json().catch(() => ({}));
    return res.status(response.ok ? 200 : 503).json({ connected: response.ok, ...data });
  } catch (err) {
    return res.status(503).json({ connected: false, error: err.name === "AbortError" ? "AI service timeout" : err.message });
  } finally {
    clearTimeout(timeout);
  }
});

app.get("/api/ai2/health", async (req, res) => {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), AI_TIMEOUT_MS);
  try {
    const response = await fetch(`${AI2_SERVICE_URL}/health`, { signal: controller.signal });
    const data = await response.json().catch(() => ({}));
    return res.status(response.ok ? 200 : 503).json({ connected: response.ok, ...data });
  } catch (err) {
    return res.status(503).json({
      connected: false,
      error: err.name === "AbortError" ? "AI2 service timeout" : err.message
    });
  } finally {
    clearTimeout(timeout);
  }
});

app.post("/api/sensor", async (req, res) => {
  try {
    const data = req.body;
    if (!validateFeaturePacket(data)) {
      return res.status(400).json({ status: "error", message: "Invalid mpu6050_m4a2_v1 packet", expectedSchema: SENSOR_SCHEMA });
    }

    const duplicate = await Sensor.findOne({ dataType: SENSOR_SCHEMA, packetSeq: data.packetSeq }).lean();
    if (duplicate) {
      return res.status(200).json({ status: "duplicate", message: "Packet already exists", data: duplicate });
    }

    const now = new Date();
    const payload = {
      dataType: SENSOR_SCHEMA,
      schema: SENSOR_SCHEMA,
      packetSeq: data.packetSeq,
      windowStartMillis: data.windowStartMillis,
      windowEndMillis: data.windowEndMillis,
      sampleCount: data.sampleCount,
      measurementTime: data.measurementTime == null ? null : String(data.measurementTime),
      soilRawMean: data.soilRawMean,
      soilRaw: data.soilRawMean,
      soilMoistureRelativePct: data.soilMoistureRelativePct,
      acc_magnitude_mean_g: data.acc_magnitude_mean_g,
      dynamic_rms_g: data.dynamic_rms_g,
      dynamic_variance_m_s4: data.dynamic_variance_m_s4,
      gyro_rms_deg_s: data.gyro_rms_deg_s,
      tilt_reference_mean_deg: data.tilt_reference_mean_deg,
      time: now,
      receivedAt: now,
      timeLocal: getLocalTime(now),
      aiPredictionStatus: "pending"
    };

    // Keep sensor ingestion alive even if AI is offline; store the raw packet regardless.
    try {
      const ai = await predictPorePressure(data.soilMoistureRelativePct);
      payload.predictedPorePressureKpa = ai.predicted_pore_pressure_kpa;
      payload.aiPredictionStatus = "success";
      payload.aiModelName = ai.model_name || "module_07_virtual_pwp";
      payload.aiModelType = ai.model_type || null;
      payload.aiPredictedAt = new Date();
    } catch (aiErr) {
      payload.aiPredictionStatus = "error";
      payload.aiError = aiErr.name === "AbortError" ? "AI service timeout" : aiErr.message;
      console.error(`AI_PREDICTION_ERROR seq=${data.packetSeq}:`, payload.aiError);
    }

    // AI2 depends on the PWP output from AI1. Keep sensor ingestion alive if AI2 is offline.
    if (payload.aiPredictionStatus === "success" &&
        isFiniteNumber(payload.predictedPorePressureKpa)) {
      try {
        const classification = await predictLandslideState(
          data,
          payload.predictedPorePressureKpa
        );
        payload.landslideClass = classification.predicted_class;
        payload.landslideClassLabel = classification.class_label || classification.predicted_class;
        payload.landslideConfidence = classification.confidence;
        payload.landslideProbabilities = classification.probabilities || null;
        payload.landslidePredictionStatus = "success";
        payload.landslideModelName = classification.model_name || "random_forest";
        payload.landslideModelType = classification.model_type || null;
        payload.landslidePredictedAt = new Date();
      } catch (ai2Err) {
        payload.landslidePredictionStatus = "error";
        payload.landslideError = ai2Err.name === "AbortError"
          ? "AI2 service timeout" : ai2Err.message;
        console.error(`AI2_PREDICTION_ERROR seq=${data.packetSeq}:`, payload.landslideError);
      }
    } else {
      payload.landslidePredictionStatus = "skipped";
      payload.landslideError = "AI1 PWP prediction unavailable";
    }

    // Slide forecast of the flume (off unless FORECAST_SERVICE_URL is set). Scored once, on arrival; never throws.
    payload.flumeForecast = await forecastSlide(Sensor, payload);

    const saved = await Sensor.create(payload);
    const result = saved.toObject();
    io.emit("sensor-data", toClientDocument(result));
    io.emit("sensor-status", await getSensorStatus());

    console.log(
      `SENSOR_SAVED seq=${result.packetSeq} moisture=${result.soilMoistureRelativePct.toFixed(2)}% ` +
      `AI1=${result.aiPredictionStatus} PWP=${result.predictedPorePressureKpa ?? "null"} kPa ` +
      `AI2=${result.landslidePredictionStatus} CLASS=${result.landslideClass ?? "null"} ` +
      `LEVEL=${result.flumeForecast?.level ?? "null"}`
    );
    return res.status(201).json({ status: "ok", message: "Feature packet saved", data: result });
  } catch (err) {
    if (err && err.code === 11000) return res.status(200).json({ status: "duplicate" });
    console.error("SAVE_ERROR:", err);
    return res.status(500).json({ status: "error", message: err.message });
  }
});

app.get("/api/sensor/latest", async (req, res) => {
  try { res.json(toClientDocument(await getLatestSensor()) || {}); }
  catch (err) { res.status(500).json({ error: err.message }); }
});
app.get("/api/sensor/history", async (req, res) => {
  try {
    const parsedLimit = Number.parseInt(req.query.limit, 10);
    const limit = Math.min(Math.max(parsedLimit || 100, 1), 5000);
    const data = await Sensor.find({ dataType: SENSOR_SCHEMA }).sort({ time: -1 }).limit(limit).lean();
    res.json(data.reverse().map(toClientDocument));
  } catch (err) { res.status(500).json({ error: err.message }); }
});
app.get("/api/sensor/status", async (req, res) => {
  try { res.json(await getSensorStatus()); }
  catch (err) { res.status(500).json({ error: err.message }); }
});

io.on("connection", async (socket) => {
  console.log("CLIENT_CONNECTED:", socket.id);
  try {
    socket.emit("sensor-status", await getSensorStatus());
    const latest = await getLatestSensor();
    if (latest) socket.emit("sensor-data", toClientDocument(latest));
  } catch (err) { console.error("STATUS_ERROR:", err.message); }
});

mongoose.connect(MONGODB_URI)
  .then(() => {
    console.log("MONGODB_CONNECTED");
    server.listen(PORT, "0.0.0.0", () => {
      console.log(`SERVER_RUNNING: http://localhost:${PORT}`);
      console.log(`EXPECTED_SCHEMA: ${SENSOR_SCHEMA}`);
      console.log(`AI_SERVICE_URL: ${AI_SERVICE_URL}`);
      console.log(`SOIL_CALIBRATION: DRY=${ADC_DRY}, SAT=${ADC_SAT}, RELATIVE`);
    });
  })
  .catch((err) => { console.error("MONGODB_ERROR:", err.message); process.exit(1); });
