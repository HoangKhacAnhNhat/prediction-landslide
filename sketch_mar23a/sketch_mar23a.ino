#include <Wire.h>
#include <math.h>
#include "LoRa_E32.h"

#define MPU_ADDR 0x68
#define SOIL_PIN 34
#define G0 9.80665f
#define ACC_LSB_PER_G 16384.0f       // MPU6050 +/-2g
#define GYRO_LSB_PER_DPS 131.0f     // MPU6050 +/-250 deg/s

static const uint32_t SAMPLE_RATE_HZ = 10;
static const uint32_t SAMPLE_INTERVAL_US = 100000UL;
static const uint16_t WINDOW_SAMPLES = 100;
static const uint32_t CALIBRATION_SAMPLES = 600; // 60 seconds at 10 Hz
static const float GRAVITY_EMA_ALPHA = 0.08f;

// Set to 1 only when raw per-sample CSV logging is specifically needed.
#define ENABLE_RAW_CSV 0

LoRa_E32 e32(&Serial2, 255, 32, 33);

// Must exactly match the receiver structure.
typedef struct __attribute__((packed)) {
  uint16_t magic;
  uint8_t version;
  uint8_t reserved;
  uint32_t packetSeq;
  uint32_t windowStartMillis;
  uint32_t windowEndMillis;
  uint16_t sampleCount;
  uint16_t soilRawMean;
  float soilMoistureRelativePct;
  float acc_magnitude_mean_g;
  float dynamic_rms_g;
  float dynamic_variance_m_s4;
  float gyro_rms_deg_s;
  float tilt_reference_mean_deg;
} FeaturePackage;

static const uint16_t PACKET_MAGIC = 0x4C53; // 'LS'
static const uint8_t PACKET_VERSION = 1;
static_assert(sizeof(FeaturePackage) == 44, "FeaturePackage layout mismatch");

struct RawSample {
  uint32_t sampleMillis;
  int16_t axRaw, ayRaw, azRaw;
  int16_t gxRaw, gyRaw, gzRaw;
  uint16_t soilRaw;
  float ax, ay, az;       // m/s^2, calibrated gyro-compensated units
  float gx, gy, gz;       // deg/s, gyro bias removed
  float gravX, gravY, gravZ;
  float dynX, dynY, dynZ;
  float accMagnitudeG;
  float dynamicMagnitudeMS2;
  float gyroMagnitudeDps;
  float tiltRelativeDeg;
};

RawSample windowBuf[WINDOW_SAMPLES];
uint16_t windowIndex = 0;
uint32_t packetSequence = 0;
uint32_t nextSampleUs = 0;
uint32_t windowStartMillis = 0;

float gyroBiasX = 0, gyroBiasY = 0, gyroBiasZ = 0;
float gravityX = 0, gravityY = 0, gravityZ = G0;
float initialTiltDeg = 0;
bool gravityInitialized = false;

// ---------- Relative soil-moisture calibration (provisional) ----------
// These are ADC endpoints selected for the current preliminary calibration.
// DRY = 2377, SATURATED = 1620. This is NOT absolute VWC.
static const float ADC_DRY = 2377.0f;
static const float ADC_SAT = 1620.0f;

float calibrateSoilMoistureRelative(uint16_t raw) {
  float moisture = (ADC_DRY - (float)raw) /
                   (ADC_DRY - ADC_SAT) * 100.0f;

  if (moisture < 0.0f) moisture = 0.0f;
  if (moisture > 100.0f) moisture = 100.0f;
  return moisture;
}

bool writeMPURegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool readMPURaw(RawSample &s) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(MPU_ADDR, (uint8_t)14, (uint8_t)true) != 14) {
    while (Wire.available()) Wire.read();
    return false;
  }
  s.axRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  s.ayRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  s.azRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  Wire.read(); Wire.read(); // MPU temperature, intentionally not used
  s.gxRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  s.gyRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  s.gzRaw = (int16_t)((Wire.read() << 8) | Wire.read());
  return true;
}

void calibrateAtRest() {
  Serial.println();
  Serial.println(F("=== MPU6050 REST CALIBRATION ==="));
  Serial.println(F("Keep the sensor fixed in the soil. Do not touch the rig."));
  Serial.println(F("Calibration duration: 60 seconds, 600 samples at 10 Hz."));
  Serial.println(F("Collecting..."));

  double axSum = 0, aySum = 0, azSum = 0;
  double gxSum = 0, gySum = 0, gzSum = 0;
  double gxSqSum = 0, gySqSum = 0, gzSqSum = 0;
  uint32_t good = 0;

  const uint32_t intervalUs = 100000UL;
  uint32_t nextUs = micros();

  while (good < CALIBRATION_SAMPLES) {
    while ((int32_t)(micros() - nextUs) < 0) {
      delayMicroseconds(100);
    }
    nextUs += intervalUs;

    RawSample s{};
    if (!readMPURaw(s)) {
      Serial.println(F("CALIBRATION_READ_ERROR; retrying sample"));
      continue;
    }

    const double axG = (double)s.axRaw / ACC_LSB_PER_G;
    const double ayG = (double)s.ayRaw / ACC_LSB_PER_G;
    const double azG = (double)s.azRaw / ACC_LSB_PER_G;
    const double gxDps = (double)s.gxRaw / GYRO_LSB_PER_DPS;
    const double gyDps = (double)s.gyRaw / GYRO_LSB_PER_DPS;
    const double gzDps = (double)s.gzRaw / GYRO_LSB_PER_DPS;

    axSum += axG * G0;
    aySum += ayG * G0;
    azSum += azG * G0;

    gxSum += gxDps;
    gySum += gyDps;
    gzSum += gzDps;

    gxSqSum += gxDps * gxDps;
    gySqSum += gyDps * gyDps;
    gzSqSum += gzDps * gzDps;

    ++good;

    if (good % 60 == 0) {
      Serial.printf("CALIBRATION_PROGRESS,%lu/%lu samples\n",
                    (unsigned long)good,
                    (unsigned long)CALIBRATION_SAMPLES);
    }
  }

  const double n = (double)good;
  gyroBiasX = (float)(gxSum / n);
  gyroBiasY = (float)(gySum / n);
  gyroBiasZ = (float)(gzSum / n);

  // Keep the measured gravity vector. Do NOT subtract the full accelerometer
  // mean as an offset: in this fixed orientation it contains real gravity.
  gravityX = (float)(axSum / n);
  gravityY = (float)(aySum / n);
  gravityZ = (float)(azSum / n);

  const double gxVar = fmax(0.0, gxSqSum / n - (gxSum / n) * (gxSum / n));
  const double gyVar = fmax(0.0, gySqSum / n - (gySum / n) * (gySum / n));
  const double gzVar = fmax(0.0, gzSqSum / n - (gzSum / n) * (gzSum / n));

  const float gravityMagnitude = sqrtf(
      gravityX * gravityX + gravityY * gravityY + gravityZ * gravityZ);
  initialTiltDeg = atan2f(gravityX, gravityZ) * 180.0f / PI;

  gravityInitialized = true;

  Serial.println(F("CALIBRATION_RESULT"));
  Serial.printf("CALIBRATION_SAMPLES,%lu\n", (unsigned long)good);
  Serial.printf("GYRO_BIAS_DPS,%.6f,%.6f,%.6f\n",
                gyroBiasX, gyroBiasY, gyroBiasZ);
  Serial.printf("GYRO_NOISE_STD_DPS,%.6f,%.6f,%.6f\n",
                sqrt(gxVar), sqrt(gyVar), sqrt(gzVar));
  Serial.printf("ACC_GRAVITY_BASELINE_M_S2,%.6f,%.6f,%.6f\n",
                gravityX, gravityY, gravityZ);
  Serial.printf("ACC_GRAVITY_MAGNITUDE_G,%.6f\n",
                gravityMagnitude / G0);
  Serial.printf("INITIAL_TILT_REFERENCE_DEG,%.6f\n", initialTiltDeg);
  Serial.println(F("CALIBRATION_DONE"));
  Serial.println(F("Note: accelerometer bias cannot be separated from gravity with one fixed orientation."));
  Serial.println(F("The 3-axis gravity baseline is retained; gyro bias is subtracted from all later samples."));
}
void printRawCsvHeader() {
  Serial.println(F("record_type,window_seq,sample_index,sample_ms,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,soil_raw,ax_m_s2,ay_m_s2,az_m_s2,gx_dps,gy_dps,gz_dps,gravity_x,gravity_y,gravity_z,dyn_x_m_s2,dyn_y_m_s2,dyn_z_m_s2,acc_magnitude_g,dynamic_magnitude_m_s2,gyro_magnitude_dps,tilt_relative_deg"));
}

void printRawCsv(const RawSample &s, uint16_t sampleIndex) {
  Serial.printf("RAW,%lu,%u,%lu,%d,%d,%d,%d,%d,%d,%u,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f\\n",
    (unsigned long)packetSequence, sampleIndex, (unsigned long)s.sampleMillis,
    s.axRaw, s.ayRaw, s.azRaw, s.gxRaw, s.gyRaw, s.gzRaw, s.soilRaw,
    s.ax, s.ay, s.az, s.gx, s.gy, s.gz,
    s.gravX, s.gravY, s.gravZ, s.dynX, s.dynY, s.dynZ,
    s.accMagnitudeG, s.dynamicMagnitudeMS2, s.gyroMagnitudeDps, s.tiltRelativeDeg);
}

bool collectSample(RawSample &s) {
  if (!readMPURaw(s)) return false;
  s.sampleMillis = millis();
  s.soilRaw = analogRead(SOIL_PIN);

  s.ax = (s.axRaw / ACC_LSB_PER_G) * G0;
  s.ay = (s.ayRaw / ACC_LSB_PER_G) * G0;
  s.az = (s.azRaw / ACC_LSB_PER_G) * G0;
  s.gx = s.gxRaw / GYRO_LSB_PER_DPS - gyroBiasX;
  s.gy = s.gyRaw / GYRO_LSB_PER_DPS - gyroBiasY;
  s.gz = s.gzRaw / GYRO_LSB_PER_DPS - gyroBiasZ;

  // Causal EMA estimate of gravity; remove the estimated static component.
  if (!gravityInitialized) {
    gravityX = s.ax; gravityY = s.ay; gravityZ = s.az;
    gravityInitialized = true;
  } else {
    gravityX += GRAVITY_EMA_ALPHA * (s.ax - gravityX);
    gravityY += GRAVITY_EMA_ALPHA * (s.ay - gravityY);
    gravityZ += GRAVITY_EMA_ALPHA * (s.az - gravityZ);
  }
  s.gravX = gravityX; s.gravY = gravityY; s.gravZ = gravityZ;
  s.dynX = s.ax - gravityX;
  s.dynY = s.ay - gravityY;
  s.dynZ = s.az - gravityZ;
  s.accMagnitudeG = sqrtf(s.ax*s.ax + s.ay*s.ay + s.az*s.az) / G0;
  s.dynamicMagnitudeMS2 = sqrtf(s.dynX*s.dynX + s.dynY*s.dynY + s.dynZ*s.dynZ);
  s.gyroMagnitudeDps = sqrtf(s.gx*s.gx + s.gy*s.gy + s.gz*s.gz);
  float tiltNow = atan2f(gravityX, gravityZ) * 180.0f / PI;
  s.tiltRelativeDeg = tiltNow - initialTiltDeg;
  return true;
}

void transmitFeatureWindow() {
  if (windowIndex != WINDOW_SAMPLES) return;
  double accMagSum = 0, dynSqSum = 0, gyroSqSum = 0, dynSum = 0, dynSqForVar = 0;
  double tiltSum = 0, soilSum = 0;
  for (uint16_t i = 0; i < windowIndex; ++i) {
    const RawSample &s = windowBuf[i];
    accMagSum += s.accMagnitudeG;
    dynSqSum += (s.dynamicMagnitudeMS2 / G0) * (s.dynamicMagnitudeMS2 / G0);
    gyroSqSum += s.gyroMagnitudeDps * s.gyroMagnitudeDps;
    dynSum += s.dynamicMagnitudeMS2;
    dynSqForVar += s.dynamicMagnitudeMS2 * s.dynamicMagnitudeMS2;
    tiltSum += s.tiltRelativeDeg;
    soilSum += s.soilRaw;
  }
  const double n = (double)windowIndex;
  const double dynMean = dynSum / n;
  const double dynVariance = fmax(0.0, dynSqForVar / n - dynMean * dynMean); // ddof=0

  FeaturePackage p{};
  p.magic = PACKET_MAGIC;
  p.version = PACKET_VERSION;
  p.packetSeq = packetSequence++;
  p.windowStartMillis = windowStartMillis;
  p.windowEndMillis = millis();
  p.sampleCount = windowIndex;
  p.soilRawMean = (uint16_t)lround(soilSum / n);
  p.soilMoistureRelativePct = calibrateSoilMoistureRelative(p.soilRawMean);
  p.acc_magnitude_mean_g = (float)(accMagSum / n);
  p.dynamic_rms_g = (float)sqrt(dynSqSum / n);
  p.dynamic_variance_m_s4 = (float)dynVariance;
  p.gyro_rms_deg_s = (float)sqrt(gyroSqSum / n);
  p.tilt_reference_mean_deg = (float)(tiltSum / n);

  ResponseStatus rs = e32.sendMessage(&p, sizeof(p));
  Serial.printf("FEATURE,%lu,%lu,%u,%.5f,%.7f,%.7f,%.5f,%.5f,%.3f,%s\n",
    (unsigned long)p.packetSeq, (unsigned long)p.windowEndMillis, p.sampleCount,
    p.acc_magnitude_mean_g, p.dynamic_rms_g, p.dynamic_variance_m_s4,
    p.gyro_rms_deg_s, p.tilt_reference_mean_deg, p.soilMoistureRelativePct,
    rs.code == 1 ? "LORA_OK" : "LORA_ERROR");
  if (rs.code != 1) Serial.println(rs.getResponseDescription());
  windowIndex = 0;
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Wire.begin(21, 22);
  Wire.setClock(400000);
  analogReadResolution(12);
  analogSetPinAttenuation(SOIL_PIN, ADC_11db);

  Serial.println(F("ESP32 SENDER - MPU6050 + SOIL + LoRa E32"));
  Serial.println(F("SOIL_CALIBRATION,DRY_ADC=2377,SAT_ADC=1620,TYPE=RELATIVE"));
  if (!writeMPURegister(0x6B, 0x00)) {
    Serial.println(F("ERROR: MPU6050 not responding"));
    while (true) delay(1000);
  }
  writeMPURegister(0x1B, 0x00); // gyro +/-250 deg/s
  writeMPURegister(0x1C, 0x00); // accel +/-2g
  writeMPURegister(0x1A, 0x03); // MPU internal DLPF setting; host sampling remains 10 Hz
  writeMPURegister(0x19, 0x63); // internal sample divider (nominal 10 Hz with 1 kHz base)

  Serial2.begin(9600, SERIAL_8N1, 16, 17);
  if (!e32.begin()) Serial.println(F("ERROR: LoRa E32 init failed"));
  else Serial.println(F("LoRa E32 ready"));

  calibrateAtRest();
  #if ENABLE_RAW_CSV
  printRawCsvHeader();
  #endif
  windowStartMillis = millis();
  nextSampleUs = micros() + SAMPLE_INTERVAL_US;
  Serial.printf("CONFIG,fs_hz,%lu,window_sec,%u,samples_per_window,%u,calibration_sec,60,gravity_ema_alpha,%.3f,raw_csv,%d\n",
                (unsigned long)SAMPLE_RATE_HZ, WINDOW_SAMPLES / SAMPLE_RATE_HZ,
                WINDOW_SAMPLES, GRAVITY_EMA_ALPHA, ENABLE_RAW_CSV);
}

void loop() {
  const uint32_t nowUs = micros();
  if ((int32_t)(nowUs - nextSampleUs) < 0) return;
  nextSampleUs += SAMPLE_INTERVAL_US;
  // If the loop was delayed for multiple periods, do not fabricate catch-up samples.
  if ((int32_t)(micros() - nextSampleUs) >= (int32_t)SAMPLE_INTERVAL_US) {
    nextSampleUs = micros() + SAMPLE_INTERVAL_US;
  }

  RawSample s{};
  if (!collectSample(s)) {
    Serial.println(F("ERROR,MPU_READ_FAILED"));
    return;
  }
  if (windowIndex == 0) windowStartMillis = s.sampleMillis;
  windowBuf[windowIndex] = s;
  #if ENABLE_RAW_CSV
  printRawCsv(s, windowIndex);
  #endif
  windowIndex++;
  if (windowIndex >= WINDOW_SAMPLES) transmitFeatureWindow();
}
