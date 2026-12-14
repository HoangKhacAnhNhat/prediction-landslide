/*
 * ESP32 RECEIVER: LoRa E32 FEATURE packets -> WiFi HTTP API
 * Packet layout must match esp32_sender_mpu6050_features_raw.ino exactly.
 * Receives one feature packet per 10-second, 100-sample window.
 * RAW MPU6050 samples are NOT transmitted over LoRa; they are CSV on sender USB.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <time.h>
#include "LoRa_E32.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#define LED 2
#define HTTP_TIMEOUT 5000
#define RETRY_COUNT 2
#define QUEUE_LENGTH 20
#define GMT_OFFSET_SEC 25200
#define DAYLIGHT_OFFSET_SEC 0

// Fill in your own network credentials and API endpoint.
const char* WIFI_SSID = "BM_KHMT";
const char* WIFI_PASSWORD = "123456789";
// Replace XXX with the IPv4 address of the PC running server.js.
String serverUrl = "http://192.168.1.117:5000/api/sensor";

LoRa_E32 e32(&Serial2, 255, 32, 33);

// EXACT SAME PACKED STRUCTURE AS THE SENDER.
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

static const uint16_t PACKET_MAGIC = 0x4C53;
static const uint8_t PACKET_VERSION = 1;
static_assert(sizeof(FeaturePackage) == 44, "FeaturePackage layout mismatch");

struct QueuedPacket {
  FeaturePackage data;
  char measurementTime[25];
};

QueueHandle_t packetQueue = nullptr;
uint32_t droppedQueuePackets = 0;
uint32_t lastReceivedSeq = 0;
bool haveReceivedSeq = false;

String getVietnamTimeNonBlocking() {
  time_t now = time(nullptr);
  if (now < 1700000000) return "TIME_ERROR";
  struct tm timeinfo;
  localtime_r(&now, &timeinfo);
  char buffer[25];
  strftime(buffer, sizeof(buffer), "%Y-%m-%d %H:%M:%S", &timeinfo);
  return String(buffer);
}

bool ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 6000) {
    vTaskDelay(pdMS_TO_TICKS(150));
  }
  return WiFi.status() == WL_CONNECTED;
}

bool sendHTTPRequest(const QueuedPacket &packet) {
  if (!ensureWiFi()) {
    Serial.println(F("WiFi unavailable; HTTP post skipped"));
    return false;
  }
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT);
  http.setConnectTimeout(HTTP_TIMEOUT);
  if (!http.begin(serverUrl)) return false;
  http.addHeader("Content-Type", "application/json");

  const FeaturePackage &d = packet.data;
  String json = "{";
  json += "\"schema\":\"mpu6050_m4a2_v1\",";
  json += "\"packetSeq\":" + String(d.packetSeq) + ",";
  json += "\"windowStartMillis\":" + String(d.windowStartMillis) + ",";
  json += "\"windowEndMillis\":" + String(d.windowEndMillis) + ",";
  json += "\"sampleCount\":" + String(d.sampleCount) + ",";
  json += "\"measurementTime\":\"" + String(packet.measurementTime) + "\",";
  json += "\"soilRawMean\":" + String(d.soilRawMean) + ",";
  json += "\"soilMoistureRelativePct\":" + String(d.soilMoistureRelativePct, 4) + ",";
  json += "\"acc_magnitude_mean_g\":" + String(d.acc_magnitude_mean_g, 7) + ",";
  json += "\"dynamic_rms_g\":" + String(d.dynamic_rms_g, 7) + ",";
  json += "\"dynamic_variance_m_s4\":" + String(d.dynamic_variance_m_s4, 7) + ",";
  json += "\"gyro_rms_deg_s\":" + String(d.gyro_rms_deg_s, 6) + ",";
  json += "\"tilt_reference_mean_deg\":" + String(d.tilt_reference_mean_deg, 6);
  json += "}";

  int code = http.POST(json);
  if (code == 200 || code == 201 || code == 202) {
    Serial.printf("HTTP_OK,seq,%lu,code,%d\n", (unsigned long)d.packetSeq, code);
    http.end();
    return true;
  }
  Serial.printf("HTTP_ERROR,seq,%lu,code,%d\n", (unsigned long)d.packetSeq, code);
  if (code < 0) Serial.println(http.errorToString(code));
  else Serial.println(http.getString());
  http.end();
  return false;
}

void httpWorkerTask(void *parameter) {
  QueuedPacket packet;
  for (;;) {
    if (xQueueReceive(packetQueue, &packet, portMAX_DELAY) == pdTRUE) {
      bool sent = false;
      for (int attempt = 0; attempt < RETRY_COUNT && !sent; ++attempt) {
        sent = sendHTTPRequest(packet);
        if (!sent && attempt + 1 < RETRY_COUNT) vTaskDelay(pdMS_TO_TICKS(500));
      }
      if (!sent) Serial.printf("PACKET_NOT_POSTED,seq,%lu\n", (unsigned long)packet.data.packetSeq);
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(500);
  pinMode(LED, OUTPUT);
  Serial.println(F("ESP32 RECEIVER - LoRa FEATURE -> HTTP"));
  Serial.printf("FeaturePacket size: %u bytes\n", (unsigned int)sizeof(FeaturePackage));

  Serial2.begin(9600, SERIAL_8N1, 16, 17);
  delay(300);
  if (!e32.begin()) {
    Serial.println(F("ERROR: LoRa E32 init failed"));
  } else {
    Serial.println(F("LoRa E32 ready"));
  }
  Serial.println(F("LORA_CONFIG,UART=9600,RX=GPIO16,TX=GPIO17,M0=GPIO32,M1=GPIO33,AUX=NOT_CONNECTED"));

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print(F("Connecting WiFi"));
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
    delay(250);
    Serial.print('.');
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print(F("WiFi IP: "));
    Serial.println(WiFi.localIP());
    configTime(GMT_OFFSET_SEC, DAYLIGHT_OFFSET_SEC, "pool.ntp.org", "time.nist.gov");
  } else {
    Serial.println(F("WiFi not connected; will retry in worker"));
  }

  packetQueue = xQueueCreate(QUEUE_LENGTH, sizeof(QueuedPacket));
  if (!packetQueue) {
    Serial.println(F("FATAL: cannot create packet queue"));
    while (true) delay(1000);
  }
  xTaskCreatePinnedToCore(httpWorkerTask, "httpWorker", 8192, nullptr, 1, nullptr, 0);
  Serial.println(F("Receiver ready - waiting for LoRa FEATURE packets"));
  Serial.printf("HTTP_ENDPOINT,%s\n", serverUrl.c_str());
}

void loop() {
  int availableBytes = e32.available();
  if (availableBytes <= 1) {
    delay(2);
    return;
  }
  Serial.printf("LORA_BYTES_AVAILABLE,%d\n", availableBytes);
  ResponseStructContainer rsc = e32.receiveMessage(sizeof(FeaturePackage));
  if (rsc.status.code != 1 || rsc.data == nullptr) {
    Serial.print(F("LORA_RX_ERROR,"));
    Serial.println(rsc.status.getResponseDescription());
    rsc.close();
    return;
  }

  FeaturePackage received;
  memcpy(&received, rsc.data, sizeof(FeaturePackage));
  rsc.close();

  if (received.magic != PACKET_MAGIC || received.version != PACKET_VERSION ||
      received.sampleCount != 100 ||
      !isfinite(received.soilMoistureRelativePct) ||
      !isfinite(received.acc_magnitude_mean_g) ||
      !isfinite(received.dynamic_rms_g) ||
      !isfinite(received.dynamic_variance_m_s4) ||
      !isfinite(received.gyro_rms_deg_s) ||
      !isfinite(received.tilt_reference_mean_deg)) {
    Serial.printf("INVALID_PACKET,magic,0x%04X,version,%u,samples,%u\n",
                  received.magic, received.version, received.sampleCount);
    return;
  }

  QueuedPacket packet{};
  packet.data = received;
  String timeString = getVietnamTimeNonBlocking();
  timeString.toCharArray(packet.measurementTime, sizeof(packet.measurementTime));

  if (haveReceivedSeq && received.packetSeq != lastReceivedSeq + 1) {
    Serial.printf("SEQUENCE_GAP,previous,%lu,current,%lu,expected,%lu\n",
      (unsigned long)lastReceivedSeq, (unsigned long)received.packetSeq,
      (unsigned long)(lastReceivedSeq + 1));
  }
  lastReceivedSeq = received.packetSeq;
  haveReceivedSeq = true;
  digitalWrite(LED, !digitalRead(LED));

  Serial.printf("FEATURE_RX,seq,%lu,n,%u,acc_mean_g,%.6f,dynamic_rms_g,%.7f,variance_m_s4,%.7f,gyro_rms_dps,%.6f,tilt_deg,%.5f,soil_raw,%u,soil_rel_pct,%.3f\n",
    (unsigned long)received.packetSeq, received.sampleCount,
    received.acc_magnitude_mean_g, received.dynamic_rms_g,
    received.dynamic_variance_m_s4, received.gyro_rms_deg_s,
    received.tilt_reference_mean_deg, received.soilRawMean,
    received.soilMoistureRelativePct);

  if (xQueueSend(packetQueue, &packet, 0) != pdTRUE) {
    ++droppedQueuePackets;
    Serial.printf("QUEUE_FULL,seq,%lu,dropped,%lu\n",
      (unsigned long)received.packetSeq, (unsigned long)droppedQueuePackets);
  }
}
