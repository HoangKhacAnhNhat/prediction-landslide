const express = require("express");
const mongoose = require("mongoose");
const cors = require("cors");
const http = require("http");
const { Server } = require("socket.io");

const app = express();
app.use(cors());
app.use(express.json({ limit: "1mb" }));

const server = http.createServer(app);
const io = new Server(server, { cors: { origin: "*" } });

const PORT = Number(process.env.PORT || 5000);
const AI_SERVICE_URL = process.env.AI_SERVICE_URL || "http://127.0.0.1:8001";
const AI_TIMEOUT_MS = Number(process.env.AI_TIMEOUT_MS || 5000);
const SENSOR_TIMEOUT_MS = 30000;
let lastSensorAt = null;

mongoose.connect(process.env.MONGODB_URI || "mongodb://127.0.0.1:27017/landslide")
  .then(() => console.log("MONGODB_CONNECTED"))
  .catch(err => console.error("MONGODB_ERROR:", err.message));

const SensorSchema = new mongoose.Schema({
  dataType: String,
  packetSeq: { type: Number, required: true, index: true },
  windowStartMillis: Number,
  windowEndMillis: Number,
  sampleCount: Number,
  soilRaw: Number,
  soilMoisture: Number,
  soilMoistureRelativePct: Number,

  // Ước lượng suction từ SWCC (suction_calib). predictedPorePressureKpa giữ tên cũ:
  // = áp lực mao dẫn ước lượng, kPa, <= 0 (âm = đất đang hút). Không phải áp lực nước lỗ rỗng đo được.
  predictedPorePressureKpa: { type: Number, default: null },
  suctionKpa: { type: Number, default: null },
  vwcEstimatedPct: { type: Number, default: null },
  vwcSource: { type: String, default: null },
  estimateLabel: { type: String, default: null },
  estimateFlags: { type: [String], default: [] },
  estimateBand90Kpa: { type: [Number], default: undefined },
  aiPredictionStatus: { type: String, default: "pending" },
  aiModelName: { type: String, default: null },
  aiPredictedAt: { type: Date, default: null },
  aiError: { type: String, default: null },

  acc_magnitude_mean_g: Number,
  dynamic_rms_g: Number,
  dynamic_variance_m_s4: Number,
  gyro_rms_deg_s: Number,
  tilt_reference_mean_deg: Number,
  measurementTime: String,
  time: { type: Date, default: Date.now },
  timeLocal: String,
  receivedAt: Date
}, { collection: "sensor_datas" });

const Sensor = mongoose.model("Sensor", SensorSchema);

function getLocalTime() {
  return new Date().toLocaleString("sv-SE", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour12: false
  }).replace(" ", "T");
}

function validNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function normalizeMeasurementTime(value) {
  if (typeof value !== "string") return null;
  const cleaned = value.trim();
  if (!cleaned || cleaned.toUpperCase() === "TIME_ERROR") return null;
  return cleaned;
}

function validate(data) {
  if (!data || data.schema !== "mpu6050_m4a2_v1") return false;
  if (!Number.isInteger(data.packetSeq) || data.packetSeq < 0) return false;

  if (
    !validNumber(data.windowStartMillis) ||
    !validNumber(data.windowEndMillis) ||
    data.windowEndMillis < data.windowStartMillis
  ) return false;

  if (data.sampleCount !== 100) return false;
  if (!Number.isInteger(data.soilRawMean) ||
      data.soilRawMean < 0 || data.soilRawMean > 4095) return false;

  const fields = [
    "soilMoistureRelativePct",
    "acc_magnitude_mean_g",
    "dynamic_rms_g",
    "dynamic_variance_m_s4",
    "gyro_rms_deg_s",
    "tilt_reference_mean_deg"
  ];
  return fields.every(k => validNumber(data[k]));
}

async function predictPwp(soilMoisturePercent, soilRawAdc) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), AI_TIMEOUT_MS);
  try {
    const response = await fetch(`${AI_SERVICE_URL}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ soil_moisture_percent: soilMoisturePercent, soil_raw_adc: soilRawAdc }),
      signal: controller.signal
    });

    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(result.detail || result.error || `AI service HTTP ${response.status}`);
    }
    // suction_calib trả số <= 0 (âm = suction); không còn chặn số âm.
    if (!validNumber(result.predicted_pore_pressure_kpa)) {
      throw new Error("AI service returned an invalid suction estimate");
    }
    return result;
  } finally {
    clearTimeout(timer);
  }
}

// HEALTH CHECK
app.get("/", (req, res) => {
  res.json({
    status: "Server running",
    module: "M4-M5 + AI Virtual PWP",
    schema: "mpu6050_m4a2_v1",
    aiService: AI_SERVICE_URL
  });
});

// HISTORY
app.get("/api/sensor/history", async (req, res) => {
  try {
    const limit = Math.min(Math.max(parseInt(req.query.limit, 10) || 300, 1), 5000);
    const data = await Sensor.find().sort({ time: -1 }).limit(limit).lean();
    res.json(data.reverse());
  } catch (err) {
    console.error("HISTORY_ERROR:", err.message);
    res.status(500).json({ error: err.message });
  }
});

// LATEST
app.get("/api/sensor/latest", async (req, res) => {
  try {
    const data = await Sensor.findOne().sort({ time: -1 }).lean();
    res.json(data || {});
  } catch (err) {
    console.error("LATEST_ERROR:", err.message);
    res.status(500).json({ error: err.message });
  }
});

// STATUS
app.get("/api/sensor/status", (req, res) => {
  const online = lastSensorAt !== null &&
    Date.now() - lastSensorAt.getTime() <= SENSOR_TIMEOUT_MS;

  res.json({
    online,
    lastSeen: lastSensorAt,
    lastSeenLocal: lastSensorAt
      ? lastSensorAt.toLocaleString("sv-SE", {
          timeZone: "Asia/Ho_Chi_Minh",
          hour12: false
        })
      : null
  });
});

// RECEIVE SENSOR -> AI PREDICTION -> MONGODB -> SOCKET.IO
app.post("/api/sensor", async (req, res) => {
  const data = req.body;
  try {
    console.log("FEATURE_RECEIVED:", data);

    if (!validate(data)) {
      console.error("VALIDATION_FAILED");
      return res.status(400).json({
        status: "error",
        message: "Invalid FEATURE data"
      });
    }

    // Idempotency: do not run AI or save the same measurement window twice.
    const duplicate = await Sensor.findOne({
      dataType: data.schema,
      packetSeq: data.packetSeq,
      windowStartMillis: data.windowStartMillis,
      windowEndMillis: data.windowEndMillis
    }).lean();

    if (duplicate) {
      console.log(`DUPLICATE_IGNORED: seq=${data.packetSeq}`);
      return res.status(200).json({
        status: "duplicate",
        message: "This measurement window has already been saved",
        data: duplicate
      });
    }

    const receivedAt = new Date();
    const measurementTime = normalizeMeasurementTime(data.measurementTime);
    const calibratedSoilMoisture = data.soilMoistureRelativePct;

    // Always preserve the sensor packet. If AI is temporarily unavailable,
    // save raw measurements with aiPredictionStatus="failed" for later diagnosis.
    let aiResult = null;
    let aiPredictionStatus = "failed";
    let aiError = null;

    try {
      aiResult = await predictPwp(calibratedSoilMoisture, data.soilRawMean);
      aiPredictionStatus = "success";
      console.log(
        `AI_PWP_PREDICTED: seq=${data.packetSeq}, moisture=${calibratedSoilMoisture}, pwp=${aiResult.predicted_pore_pressure_kpa} kPa`
      );
    } catch (err) {
      aiError = err.name === "AbortError" ? "AI service timeout" : err.message;
      console.error("AI_PREDICTION_ERROR:", aiError);
    }

    const saved = await Sensor.create({
      dataType: data.schema,
      packetSeq: data.packetSeq,
      windowStartMillis: data.windowStartMillis,
      windowEndMillis: data.windowEndMillis,
      sampleCount: data.sampleCount,
      soilRaw: data.soilRawMean,
      soilMoisture: calibratedSoilMoisture,
      soilMoistureRelativePct: calibratedSoilMoisture,

      predictedPorePressureKpa: aiResult
        ? aiResult.predicted_pore_pressure_kpa
        : null,
      aiPredictionStatus,
      suctionKpa: aiResult && validNumber(aiResult.suction_kpa) ? aiResult.suction_kpa : null,
      vwcEstimatedPct: aiResult && validNumber(aiResult.vwc_percent) ? aiResult.vwc_percent : null,
      vwcSource: aiResult ? (aiResult.vwc_source || null) : null,
      estimateLabel: aiResult ? (aiResult.estimate_label || null) : null,
      estimateFlags: aiResult && Array.isArray(aiResult.flags) ? aiResult.flags : [],
      estimateBand90Kpa: aiResult && Array.isArray(aiResult.band_90_kpa) ? aiResult.band_90_kpa : undefined,
      aiModelName: aiResult ? (aiResult.model_name || "module_07_virtual_pwp") : null,
      aiPredictedAt: aiResult ? new Date() : null,
      aiError,

      acc_magnitude_mean_g: data.acc_magnitude_mean_g,
      dynamic_rms_g: data.dynamic_rms_g,
      dynamic_variance_m_s4: data.dynamic_variance_m_s4,
      gyro_rms_deg_s: data.gyro_rms_deg_s,
      tilt_reference_mean_deg: data.tilt_reference_mean_deg,
      measurementTime,
      time: receivedAt,
      receivedAt,
      timeLocal: getLocalTime()
    });

    lastSensorAt = receivedAt;
    io.emit("sensor-data", saved.toObject());

    console.log(
      `SAVED: seq=${saved.packetSeq}, moisture=${saved.soilMoisture}%, predictedPWP=${saved.predictedPorePressureKpa}, ai=${saved.aiPredictionStatus}`
    );

    return res.status(201).json({
      status: "ok",
      aiPredictionStatus: saved.aiPredictionStatus,
      predictedPorePressureKpa: saved.predictedPorePressureKpa,
      data: saved
    });
  } catch (err) {
    console.error("SAVE_ERROR:", err);
    return res.status(500).json({
      status: "error",
      message: err.message
    });
  }
});

io.on("connection", socket => {
  console.log("CLIENT_CONNECTED:", socket.id);
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`SERVER_RUNNING: http://localhost:${PORT}`);
});
