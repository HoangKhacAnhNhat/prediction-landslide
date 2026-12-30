#include <WiFi.h>
#include <WiFiClient.h>
#include <HTTPClient.h>
#include <time.h>
#include <math.h>
#include <string.h>
#include "LoRa_E32.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#define LED 2

#define HTTP_CONNECT_TIMEOUT 8000
#define HTTP_READ_TIMEOUT 15000
#define RETRY_COUNT 3
#define QUEUE_LENGTH 20

#define GMT_OFFSET_SEC 25200
#define DAYLIGHT_OFFSET_SEC 0

// Tên và mật khẩu WiFi nằm trong secrets.h (không đưa lên git).
// Lần đầu: chép secrets.example.h thành secrets.h trong cùng thư mục rồi điền.
#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Thieu sketch_feb5a/secrets.h: chep secrets.example.h thanh secrets.h va dien WIFI_SSID, WIFI_PASSWORD"
#endif
String serverUrl = "http://192.168.1.108:5000/api/sensor";

LoRa_E32 e32(&Serial2, 255, 32, 33);

// Phải giữ cấu trúc này giống hệt ESP32 Transmitter.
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

static_assert(sizeof(FeaturePackage) == 44,
              "FeaturePackage layout mismatch");

struct QueuedPacket {
  FeaturePackage data;
  char measurementTime[25];
};

QueueHandle_t packetQueue = nullptr;

uint32_t droppedQueuePackets = 0;
uint32_t lastReceivedSeq = 0;
bool haveReceivedSeq = false;

// --------------------------------------------------
// TIME
// --------------------------------------------------
String getVietnamTimeNonBlocking() {
  time_t now = time(nullptr);

  if (now < 1700000000) {
    return "TIME_ERROR";
  }

  struct tm timeinfo;
  localtime_r(&now, &timeinfo);

  char buffer[25];
  strftime(buffer, sizeof(buffer), "%Y-%m-%d %H:%M:%S", &timeinfo);

  return String(buffer);
}

// --------------------------------------------------
// WIFI
// --------------------------------------------------
bool ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) {
    return true;
  }

  Serial.printf("WIFI_NOT_CONNECTED,status=%d\n",
                (int)WiFi.status());

  // Không disconnect thủ công. Ưu tiên yêu cầu driver reconnect.
  WiFi.reconnect();

  const uint32_t start = millis();

  while (WiFi.status() != WL_CONNECTED &&
         millis() - start < 10000) {
    vTaskDelay(pdMS_TO_TICKS(250));
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WIFI_RECONNECTED,IP=%s,RSSI=%d\n",
                  WiFi.localIP().toString().c_str(),
                  WiFi.RSSI());
    return true;
  }

  Serial.printf("WIFI_RECONNECT_FAILED,status=%d\n",
                (int)WiFi.status());

  return false;
}

// --------------------------------------------------
// HTTP POST
// --------------------------------------------------
bool sendHTTPRequest(const QueuedPacket &packet) {
  if (!ensureWiFi()) {
    Serial.printf("HTTP_SKIP_WIFI,seq,%lu\n",
                  (unsigned long)packet.data.packetSeq);
    return false;
  }

  const FeaturePackage &d = packet.data;

  // Tạo JSON trước khi mở kết nối TCP.
  String json;
  json.reserve(420);

  json = "{";
  json += "\"schema\":\"mpu6050_m4a2_v1\",";
  json += "\"packetSeq\":" + String(d.packetSeq) + ",";
  json += "\"windowStartMillis\":" + String(d.windowStartMillis) + ",";
  json += "\"windowEndMillis\":" + String(d.windowEndMillis) + ",";
  json += "\"sampleCount\":" + String(d.sampleCount) + ",";
  json += "\"measurementTime\":\"" + String(packet.measurementTime) + "\",";
  json += "\"soilRawMean\":" + String(d.soilRawMean) + ",";
  json += "\"soilMoistureRelativePct\":" +
          String(d.soilMoistureRelativePct, 4) + ",";
  json += "\"acc_magnitude_mean_g\":" +
          String(d.acc_magnitude_mean_g, 7) + ",";
  json += "\"dynamic_rms_g\":" +
          String(d.dynamic_rms_g, 7) + ",";
  json += "\"dynamic_variance_m_s4\":" +
          String(d.dynamic_variance_m_s4, 7) + ",";
  json += "\"gyro_rms_deg_s\":" +
          String(d.gyro_rms_deg_s, 6) + ",";
  json += "\"tilt_reference_mean_deg\":" +
          String(d.tilt_reference_mean_deg, 6);
  json += "}";

  Serial.printf(
    "HTTP_START,seq,%lu,wifi,%d,ip,%s,rssi,%d,json_bytes,%u\n",
    (unsigned long)d.packetSeq,
    (int)WiFi.status(),
    WiFi.localIP().toString().c_str(),
    WiFi.RSSI(),
    (unsigned int)json.length()
  );

  WiFiClient client;
  client.setTimeout(HTTP_READ_TIMEOUT);

  HTTPClient http;
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT);
  http.setTimeout(HTTP_READ_TIMEOUT);
  http.setReuse(false);

  if (!http.begin(client, serverUrl)) {
    Serial.printf("HTTP_BEGIN_FAILED,seq,%lu\n",
                  (unsigned long)d.packetSeq);
    http.end();
    client.stop();
    return false;
  }

  http.addHeader("Content-Type", "application/json");
  http.addHeader("Connection", "close");

  int code = http.POST((uint8_t*)json.c_str(), json.length());

  if (code >= 200 && code < 300) {
    Serial.printf("HTTP_OK,seq,%lu,code,%d\n",
                  (unsigned long)d.packetSeq, code);

    http.end();
    client.stop();
    return true;
  }

  Serial.printf(
    "HTTP_ERROR,seq,%lu,code,%d,wifi,%d,rssi,%d\n",
    (unsigned long)d.packetSeq,
    code,
    (int)WiFi.status(),
    WiFi.RSSI()
  );

  if (code < 0) {
    Serial.printf("HTTP_ERROR_TEXT,%s\n",
                  http.errorToString(code).c_str());
  } else {
    String response = http.getString();
    Serial.printf("HTTP_RESPONSE,%s\n", response.c_str());
  }

  // Luôn giải phóng tài nguyên dù POST thành công hay thất bại.
  http.end();
  client.stop();

  return false;
}

// --------------------------------------------------
// HTTP WORKER TASK
// --------------------------------------------------
void httpWorkerTask(void *parameter) {
  QueuedPacket packet;

  for (;;) {
    if (xQueueReceive(packetQueue, &packet, portMAX_DELAY) == pdTRUE) {
      bool sent = false;

      for (int attempt = 0;
           attempt < RETRY_COUNT && !sent;
           ++attempt) {

        Serial.printf(
          "HTTP_ATTEMPT,seq,%lu,attempt,%d/%d\n",
          (unsigned long)packet.data.packetSeq,
          attempt + 1,
          RETRY_COUNT
        );

        sent = sendHTTPRequest(packet);

        if (!sent && attempt + 1 < RETRY_COUNT) {
          // Backoff 1 giây, sau đó 2 giây.
          vTaskDelay(pdMS_TO_TICKS(1000 * (attempt + 1)));
        }
      }

      if (!sent) {
        Serial.printf("PACKET_NOT_POSTED,seq,%lu\n",
                      (unsigned long)packet.data.packetSeq);
      }
    }
  }
}

// --------------------------------------------------
// SETUP
// --------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(500);

  pinMode(LED, OUTPUT);

  Serial.println();
  Serial.println(F("ESP32 RECEIVER - LoRa FEATURE -> HTTP"));

  Serial.printf("FeaturePacket size: %u bytes\n",
                (unsigned int)sizeof(FeaturePackage));

  // LoRa E32
  Serial2.begin(9600, SERIAL_8N1, 16, 17);
  delay(300);

  if (!e32.begin()) {
    Serial.println(F("ERROR: LoRa E32 init failed"));
  } else {
    Serial.println(F("LoRa E32 ready"));
  }

  Serial.println(
    F("LORA_CONFIG,UART=9600,RX=GPIO16,TX=GPIO17,"
      "M0=GPIO32,M1=GPIO33,AUX=NOT_CONNECTED")
  );

  // Wi-Fi
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.print(F("Connecting WiFi"));

  const uint32_t start = millis();

  while (WiFi.status() != WL_CONNECTED &&
         millis() - start < 15000) {
    delay(250);
    Serial.print('.');
  }

  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WiFi IP: %s\n",
                  WiFi.localIP().toString().c_str());
    Serial.printf("WiFi RSSI: %d dBm\n", WiFi.RSSI());

    configTime(
      GMT_OFFSET_SEC,
      DAYLIGHT_OFFSET_SEC,
      "pool.ntp.org",
      "time.nist.gov"
    );
  } else {
    Serial.println(F("WiFi not connected; worker will retry"));
  }

  // Queue
  packetQueue = xQueueCreate(
    QUEUE_LENGTH,
    sizeof(QueuedPacket)
  );

  if (packetQueue == nullptr) {
    Serial.println(F("FATAL: cannot create packet queue"));

    while (true) {
      delay(1000);
    }
  }

  // HTTP worker
  BaseType_t taskResult = xTaskCreatePinnedToCore(
    httpWorkerTask,
    "httpWorker",
    8192,
    nullptr,
    1,
    nullptr,
    0
  );

  Serial.printf("HTTP_TASK_CREATE_RESULT=%d\n",
                (int)taskResult);

  if (taskResult != pdPASS) {
    Serial.println(F("FATAL: cannot create HTTP worker task"));

    while (true) {
      delay(1000);
    }
  }

  Serial.println(F("Receiver ready - waiting for LoRa FEATURE packets"));
  Serial.printf("HTTP_ENDPOINT,%s\n", serverUrl.c_str());
}

// --------------------------------------------------
// MAIN LOOP: RECEIVE LORA PACKETS
// --------------------------------------------------
void loop() {
  int availableBytes = e32.available();

  if (availableBytes <= 1) {
    delay(2);
    return;
  }

  ResponseStructContainer rsc =
    e32.receiveMessage(sizeof(FeaturePackage));

  if (rsc.status.code != 1 || rsc.data == nullptr) {
    Serial.print(F("LORA_RX_ERROR,"));
    Serial.println(rsc.status.getResponseDescription());
    rsc.close();
    return;
  }

  FeaturePackage received;

  memcpy(
    &received,
    rsc.data,
    sizeof(FeaturePackage)
  );

  rsc.close();

  // Kiểm tra dữ liệu nhận được.
  if (received.magic != PACKET_MAGIC ||
      received.version != PACKET_VERSION ||
      received.sampleCount != 100 ||
      !isfinite(received.soilMoistureRelativePct) ||
      !isfinite(received.acc_magnitude_mean_g) ||
      !isfinite(received.dynamic_rms_g) ||
      !isfinite(received.dynamic_variance_m_s4) ||
      !isfinite(received.gyro_rms_deg_s) ||
      !isfinite(received.tilt_reference_mean_deg)) {

    Serial.printf(
      "INVALID_PACKET,magic,0x%04X,version,%u,samples,%u\n",
      received.magic,
      received.version,
      received.sampleCount
    );

    return;
  }

  QueuedPacket packet{};
  packet.data = received;

  String timeString = getVietnamTimeNonBlocking();

  timeString.toCharArray(
    packet.measurementTime,
    sizeof(packet.measurementTime)
  );

  // Kiểm tra số thứ tự gói tin.
  if (haveReceivedSeq &&
      received.packetSeq != lastReceivedSeq + 1) {

    Serial.printf(
      "SEQUENCE_GAP,previous,%lu,current,%lu,expected,%lu\n",
      (unsigned long)lastReceivedSeq,
      (unsigned long)received.packetSeq,
      (unsigned long)(lastReceivedSeq + 1)
    );
  }

  lastReceivedSeq = received.packetSeq;
  haveReceivedSeq = true;

  digitalWrite(LED, !digitalRead(LED));

  Serial.printf(
    "FEATURE_RX,seq,%lu,n,%u,acc_mean_g,%.6f,"
    "dynamic_rms_g,%.7f,variance_m_s4,%.7f,"
    "gyro_rms_dps,%.6f,tilt_deg,%.5f,"
    "soil_raw,%u,soil_rel_pct,%.3f\n",
    (unsigned long)received.packetSeq,
    received.sampleCount,
    received.acc_magnitude_mean_g,
    received.dynamic_rms_g,
    received.dynamic_variance_m_s4,
    received.gyro_rms_deg_s,
    received.tilt_reference_mean_deg,
    received.soilRawMean,
    received.soilMoistureRelativePct
  );

  // Đảm bảo queue hợp lệ trước khi gửi.
  if (packetQueue == nullptr) {
    Serial.println(F("ERROR: packetQueue is NULL"));
    return;
  }

  BaseType_t queueResult = xQueueSend(
    packetQueue,
    &packet,
    0
  );

  if (queueResult != pdTRUE) {
    ++droppedQueuePackets;

    Serial.printf(
      "QUEUE_FULL,seq,%lu,dropped,%lu\n",
      (unsigned long)received.packetSeq,
      (unsigned long)droppedQueuePackets
    );
  }
}
