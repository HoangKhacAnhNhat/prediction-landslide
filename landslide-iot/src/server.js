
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

const PORT = 5000;
const SENSOR_TIMEOUT_MS = 30000;
let lastSensorAt = null;

mongoose.connect("mongodb://127.0.0.1:27017/landslide")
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
  acc_magnitude_mean_g: Number,
  dynamic_rms_g: Number,
  dynamic_variance_m_s4: Number,
  gyro_rms_deg_s: Number,
  tilt_reference_mean_deg: Number,
  measurementTime: String,
  time: { type: Date, default: Date.now },
  timeLocal: String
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

function validate(data) {
  if (!data || data.schema !== "mpu6050_m4a2_v1") return false;

  if (!Number.isInteger(data.packetSeq) || data.packetSeq < 0)
    return false;

  if (!validNumber(data.windowStartMillis) ||
      !validNumber(data.windowEndMillis) ||
      data.windowEndMillis < data.windowStartMillis)
    return false;

  if (data.sampleCount !== 100) return false;

  if (!Number.isInteger(data.soilRawMean) ||
      data.soilRawMean < 0 || data.soilRawMean > 4095)
    return false;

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

// HEALTH CHECK
app.get("/", (req, res) => {
  res.json({ status: "Server running", module: "M5" });
});

// HISTORY
app.get("/api/sensor/history", async (req, res) => {
  try {
    const limit = Math.min(
      Math.max(parseInt(req.query.limit) || 300, 1), 5000
    );

    const data = await Sensor.find()
      .sort({ time: -1 })
      .limit(limit)
      .lean();

    res.json(data.reverse());
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// LATEST
app.get("/api/sensor/latest", async (req, res) => {
  try {
    const data = await Sensor.findOne()
      .sort({ time: -1 })
      .lean();

    res.json(data || {});
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// STATUS
app.get("/api/sensor/status", (req, res) => {
  res.json({
    online: lastSensorAt !== null &&
      Date.now() - lastSensorAt.getTime() <= SENSOR_TIMEOUT_MS,
    lastSeen: lastSensorAt
  });
});

// RECEIVE FEATURE
app.post("/api/sensor", async (req, res) => {
  try {
    const data = req.body;

    console.log("FEATURE_RECEIVED:", data);

    if (!validate(data)) {
      console.error("VALIDATION_FAILED");
      return res.status(400).json({
        status: "error",
        message: "Invalid FEATURE data"
      });
    }

    const saved = await Sensor.create({
      dataType: data.schema,
      packetSeq: data.packetSeq,
      windowStartMillis: data.windowStartMillis,
      windowEndMillis: data.windowEndMillis,
      sampleCount: data.sampleCount,
      soilRaw: data.soilRawMean,
      soilMoisture: data.soilMoistureRelativePct,
      soilMoistureRelativePct: data.soilMoistureRelativePct,
      acc_magnitude_mean_g: data.acc_magnitude_mean_g,
      dynamic_rms_g: data.dynamic_rms_g,
      dynamic_variance_m_s4: data.dynamic_variance_m_s4,
      gyro_rms_deg_s: data.gyro_rms_deg_s,
      tilt_reference_mean_deg: data.tilt_reference_mean_deg,
      measurementTime: data.measurementTime || null,
      timeLocal: getLocalTime()
    });

    lastSensorAt = new Date();

    io.emit("sensor-data", saved.toObject());

    console.log(
      `SAVED: seq=${saved.packetSeq}, soil=${saved.soilRaw}, RMS=${saved.dynamic_rms_g}`
    );

    res.status(201).json({
      status: "ok",
      data: saved
    });

  } catch (err) {
    console.error("SAVE_ERROR:", err);

    res.status(500).json({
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
