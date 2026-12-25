/*
  Smart Parcel Locker - Firmware ESP32 (MQTT)

  Menggantikan jalur USB serial dengan MQTT. Backend Flask berperan sebagai
  client MQTT; ESP32 publish event sensor dan subscribe perintah.

  Broker  : Mosquitto di laptop (port 1883)
  Library : esp-mqtt (bawaan core ESP32), ArduinoJson 7, MFRC522
  Board   : ESP32 Dev Module

  Topik (MQTT_TOPIC_PREFIX/MQTT_DEVICE_ID/...):
    cmd     <- {"cmd":"unlock","ms":2000} | lock | light | lcd | status | cal | ping
    event   -> {"type":"door","state":"closed"}
    status  -> snapshot retained
    ack     -> {"type":"ok","for":"cal","baseline":25.0} | pong | err
    online  -> {"online":true} retained + LWT {"online":false}

  Salin config.example.h menjadi config.h lalu isi WiFi, IP broker, dan
  device id. config.h tidak boleh di-commit (sudah ada di .gitignore).

  Pengaman tetap sama dengan firmware serial:
    - solenoid maksimal 3000 ms
    - pintu boleh terbuka 3 detik setelah unlock tanpa dianggap dipaksa
    - lampu mati otomatis setelah 2 menit
*/

#include <SPI.h>
#include <WiFi.h>
#include <mqtt_client.h>
#include <ArduinoJson.h>
#include <MFRC522.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <esp_wifi.h>

#include "config.h"

// ===================== PIN =====================
const uint8_t PIN_SOLENOID = 26;  // gate MOSFET (lewat resistor 220 ohm)
const uint8_t PIN_REED = 27;      // DO modul reed switch
const uint8_t PIN_LOCK = 32;      // kabel putih solenoid (hijau ke GND)
const uint8_t PIN_TRIG = 25;      // HC-SR04 Trig
const uint8_t PIN_ECHO = 33;      // HC-SR04 Echo (lewat pembagi tegangan)
const uint8_t PIN_RFID_SS = 5;
const uint8_t PIN_RFID_RST = 22;
const uint8_t PIN_SCK = 18;
const uint8_t PIN_MISO = 19;
const uint8_t PIN_MOSI = 23;
const uint8_t PIN_LIGHT = 14;  // gate MOSFET kedua untuk lampu LED
const uint8_t PIN_BUTTON =   4;  // tombol "Titip Paket" ke GND
// LCD 16x2 I2C: VCC 5V, GND, SDA 21, SCL 13 (22 dipakai RFID RST)
const uint8_t PIN_LCD_SDA = 21;
const uint8_t PIN_LCD_SCL = 13;
const uint8_t LCD_I2C_ADDR = 0x27;  // coba 0x3F kalau layar kosong

// ===================== KONFIGURASI =====================
const int REED_CLOSED_LEVEL = LOW;  // sesuaikan hasil tes
const int LOCK_LOCKED_LEVEL = LOW;  // sesuaikan hasil tes

const unsigned long SOLENOID_DEFAULT_MS = 2000;
const unsigned long SOLENOID_MIN_MS = 500;
const unsigned long SOLENOID_MAX_MS = 3000;  // batas aman, jangan dinaikkan
const unsigned long DOOR_GRACE_MS = 3000;

const unsigned long DEBOUNCE_MS = 50;
const unsigned long DIST_INTERVAL_MS = 500;
const float DIST_REPORT_DELTA_CM = 2.0;
const float OBJECT_MARGIN_CM = 1.0;
const unsigned long RFID_REPEAT_MS = 1500;
const unsigned long BUTTON_REPEAT_MS = 1000;
const unsigned long LIGHT_MAX_MS = 120000;
const unsigned long LCD_SHOW_MS = 15000;
const unsigned long WIFI_RETRY_MS = 10000;
const unsigned long MQTT_RETRY_MS = 3000;

// ===================== DEBOUNCE =====================
struct Debounced {
  uint8_t pin;
  int stable;
  int lastRaw;
  unsigned long t;

  void begin(uint8_t p, uint8_t mode) {
    pin = p;
    pinMode(p, mode);
    lastRaw = digitalRead(p);
    stable = lastRaw;
    t = millis();
  }
  bool update() {
    int raw = digitalRead(pin);
    if (raw != lastRaw) {
      lastRaw = raw;
      t = millis();
    }
    if (raw != stable && millis() - t >= DEBOUNCE_MS) {
      stable = raw;
      return true;
    }
    return false;
  }
};

Debounced reed;
Debounced lockSense;
Debounced tombol;

// ===================== STATE =====================
MFRC522 rfid(PIN_RFID_SS, PIN_RFID_RST);
LiquidCrystal_I2C lcd(LCD_I2C_ADDR, 16, 2);
esp_mqtt_client_handle_t mqttKlien = nullptr;
volatile bool mqttSiap = false;

bool solenoidOn = false;
unsigned long solenoidOffAt = 0;
unsigned long lastUnlockEnd = 0;
bool everUnlocked = false;

float lastDist = -1;
float lastReportedDist = -1;
float baselineCm = -1;
bool objectPresent = false;
unsigned long lastDistAt = 0;

String lastUid = "";
unsigned long lastUidAt = 0;

unsigned long lastButtonAt = 0;

bool lightOn = false;
unsigned long lightOffAt = 0;

bool lcdOn = false;
unsigned long lcdTampilAt = 0;
portMUX_TYPE lcdMux = portMUX_INITIALIZER_UNLOCKED;
volatile bool lcdPesanBaru = false;
char lcdPesanBaris1[17] = "";
char lcdPesanBaris2[17] = "";

unsigned long lastWifiAt = 0;
unsigned long lastMqttAt = 0;
int percobaanWifi = 0;
bool wifiPernahLapor = false;

// Prototipe (dipakai kirimStatus sebelum definisinya).
bool doorClosed();
bool lockLocked();

// ===================== TOPIK & PUBLISH =====================
String topik(const char *akhiran) {
  return String(MQTT_TOPIC_PREFIX) + "/" + String(MQTT_DEVICE_ID) + "/" + akhiran;
}

void terbitkan(const char *akhiran, JsonDocument &doc, bool retained = false) {
  if (!mqttSiap || mqttKlien == nullptr) return;
  char buf[512];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  esp_mqtt_client_publish(mqttKlien, topik(akhiran).c_str(), buf, n, 0, retained);
}

void kirimEvent(const char *tipe, const char *state) {
  JsonDocument doc;
  doc["type"] = tipe;
  doc["state"] = state;
  doc["uptime_ms"] = millis();
  terbitkan("event", doc);
}

void kirimAck(const char *tipe, const char *untuk = nullptr) {
  JsonDocument doc;
  doc["type"] = tipe;
  if (untuk) doc["for"] = untuk;
  terbitkan("ack", doc);
}

void kirimErr(const char *pesan) {
  JsonDocument doc;
  doc["type"] = "err";
  doc["msg"] = pesan;
  terbitkan("ack", doc);
}

void kirimStatus() {
  JsonDocument doc;
  doc["door"] = doorClosed() ? "closed" : "open";
  doc["lock"] = lockLocked() ? "locked" : "released";
  doc["solenoid"] = solenoidOn ? "on" : "off";
  if (lastDist > 0) doc["dist"] = lastDist;
  else doc["dist"] = nullptr;
  if (baselineCm > 0) doc["baseline"] = baselineCm;
  else doc["baseline"] = nullptr;
  doc["object"] = objectPresent ? "present" : "empty";
  doc["light"] = lightOn ? "on" : "off";
  terbitkan("status", doc, true);  // retained: backend langsung tahu kondisi
}

// ===================== HELPER =====================
bool doorClosed() {
  return reed.stable == REED_CLOSED_LEVEL;
}
bool lockLocked() {
  return lockSense.stable == LOCK_LOCKED_LEVEL;
}

void tampilLcdTeks(const char *baris1, const char *baris2) {
  char b1[17];
  char b2[17];
  snprintf(b1, sizeof(b1), "%.16s", baris1 ? baris1 : "");
  snprintf(b2, sizeof(b2), "%.16s", baris2 ? baris2 : "");
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(b1);
  lcd.setCursor(0, 1);
  lcd.print(b2);
  lcd.backlight();
  lcdOn = true;
  lcdTampilAt = millis();
}

// Ringkasan status di LCD; backlight menyala saat tombol ditekan atau status berubah.
void tampilLcd() {
  const char *b1;
  const char *b2;
  if (objectPresent) {
    b1 = "Loker: ADA PAKET";
    if (WiFi.status() != WL_CONNECTED) b2 = "WiFi terputus";
    else if (!mqttSiap) b2 = "MQTT terputus";
    else if (!doorClosed()) b2 = "Pintu: BUKA";
    else b2 = "Ambil: RFID/OTP";
  } else {
    b1 = doorClosed() ? "Loker: KOSONG" : "Pintu: BUKA";
    if (WiFi.status() != WL_CONNECTED) b2 = "WiFi terputus";
    else if (!mqttSiap) b2 = "MQTT terputus";
    else b2 = lockLocked() ? "Kait : TERKUNCI" : "Kait : LEPAS";
  }
  tampilLcdTeks(b1, b2);
}

void solenoidOpen(unsigned long ms) {
  if (ms < SOLENOID_MIN_MS) ms = SOLENOID_MIN_MS;
  if (ms > SOLENOID_MAX_MS) ms = SOLENOID_MAX_MS;
  digitalWrite(PIN_SOLENOID, HIGH);
  solenoidOn = true;
  solenoidOffAt = millis() + ms;
  everUnlocked = true;
  JsonDocument doc;
  doc["type"] = "solenoid";
  doc["state"] = "on";
  doc["ms"] = ms;
  terbitkan("event", doc);
}

void solenoidClose() {
  digitalWrite(PIN_SOLENOID, LOW);
  if (solenoidOn) {
    solenoidOn = false;
    lastUnlockEnd = millis();
    kirimEvent("solenoid", "off");
  }
}

void lightSet(bool on) {
  digitalWrite(PIN_LIGHT, on ? HIGH : LOW);
  if (on) lightOffAt = millis() + LIGHT_MAX_MS;
  if (on != lightOn) {
    lightOn = on;
    kirimEvent("light", on ? "on" : "off");
  }
}

// ===================== ULTRASONIC =====================
float readDistanceOnce() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(2);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);
  unsigned long d = pulseIn(PIN_ECHO, HIGH, 25000);
  if (d == 0) return -1;
  return d * 0.0343f / 2.0f;
}

float readDistance() {
  float v[3];
  int n = 0;
  for (int i = 0; i < 3; i++) {
    float d = readDistanceOnce();
    if (d > 0) v[n++] = d;
    delay(20);
  }
  if (n == 0) return -1;
  for (int i = 0; i < n - 1; i++)
    for (int j = i + 1; j < n; j++)
      if (v[j] < v[i]) {
        float t = v[i];
        v[i] = v[j];
        v[j] = t;
      }
  return v[n / 2];
}

void updateObjectState(float d) {
  if (baselineCm < 0 || d < 0) return;
  bool now = objectPresent;
  if (!objectPresent && d < baselineCm - OBJECT_MARGIN_CM) now = true;
  else if (objectPresent && d > baselineCm - OBJECT_MARGIN_CM / 2) now = false;
  if (now != objectPresent) {
    objectPresent = now;
    kirimEvent("object", objectPresent ? "present" : "empty");
    tampilLcd();
  }
}

void handleDistance() {
  if (millis() - lastDistAt < DIST_INTERVAL_MS) return;
  lastDistAt = millis();
  float d = readDistance();
  lastDist = d;
  updateObjectState(d);
  if (d > 0) {
    Serial.printf("ULTRASONIK %.1f cm | baseline %.1f | objek %s\n",
                  d, baselineCm, objectPresent ? "ada" : "kosong");
  } else {
    Serial.println("ULTRASONIK tidak ada pantulan (cek TRIG=25, ECHO=33)");
  }
  if (d > 0 && (lastReportedDist < 0 || fabs(d - lastReportedDist) >= DIST_REPORT_DELTA_CM)) {
    lastReportedDist = d;
    JsonDocument doc;
    doc["type"] = "dist";
    doc["cm"] = d;
    terbitkan("event", doc);
  }
}

// ===================== RFID =====================
void handleRFID() {
  if (!rfid.PICC_IsNewCardPresent()) return;
  if (!rfid.PICC_ReadCardSerial()) return;

  String uid = "";
  for (byte i = 0; i < rfid.uid.size; i++) {
    if (rfid.uid.uidByte[i] < 0x10) uid += "0";
    uid += String(rfid.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();

  if (uid != lastUid || millis() - lastUidAt > RFID_REPEAT_MS) {
    JsonDocument doc;
    doc["type"] = "rfid";
    doc["uid"] = uid;
    doc["uptime_ms"] = millis();
    terbitkan("event", doc);
  }
  lastUid = uid;
  lastUidAt = millis();

  rfid.PICC_HaltA();
  rfid.PCD_StopCrypto1();
}

// ===================== PERINTAH MQTT =====================
void handleCommand(JsonDocument &doc) {
  const char *cmd = doc["cmd"] | "";

  if (strcmp(cmd, "unlock") == 0) {
    unsigned long ms = doc["ms"] | SOLENOID_DEFAULT_MS;
    if (!lockLocked()) Serial.println("INFO kait tidak terdeteksi, solenoid tetap diaktifkan");
    solenoidOpen(ms);
  } else if (strcmp(cmd, "lock") == 0) {
    solenoidClose();
  } else if (strcmp(cmd, "status") == 0) {
    kirimStatus();
  } else if (strcmp(cmd, "cal") == 0) {
    float d = readDistance();
    if (d > 0) {
      baselineCm = d;
      objectPresent = false;
      Serial.printf("CAL ok baseline=%.1f cm\n", baselineCm);
      JsonDocument ack;
      ack["type"] = "ok";
      ack["for"] = "cal";
      ack["baseline"] = baselineCm;
      terbitkan("ack", ack);
      kirimStatus();
    } else {
      Serial.println("CAL gagal: tidak ada pantulan ultrasonik (cek kabel TRIG=25 ECHO=33 & 5V)");
      kirimErr("CAL tidak ada pantulan");
    }
  } else if (strcmp(cmd, "light") == 0) {
    const char *state = doc["state"] | "on";
    lightSet(strcmp(state, "off") != 0);
  } else if (strcmp(cmd, "lcd") == 0) {
    const char *l1 = doc["line1"] | "";
    const char *l2 = doc["line2"] | "";
    portENTER_CRITICAL(&lcdMux);
    snprintf(lcdPesanBaris1, sizeof(lcdPesanBaris1), "%.16s", l1);
    snprintf(lcdPesanBaris2, sizeof(lcdPesanBaris2), "%.16s", l2);
    lcdPesanBaru = true;
    portEXIT_CRITICAL(&lcdMux);
  } else if (strcmp(cmd, "ping") == 0) {
    kirimAck("pong");
  } else {
    kirimErr("perintah tidak dikenal");
  }
}

void saatPesan(char *topic, byte *payload, unsigned int len) {
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, payload, len);
  if (err) {
    kirimErr("payload bukan JSON");
    return;
  }
  handleCommand(doc);
}

// ===================== KONEKSI =====================
const char *namaStatusWifi(wl_status_t s) {
  switch (s) {
    case WL_IDLE_STATUS:     return "IDLE";
    case WL_NO_SSID_AVAIL:   return "SSID tidak ditemukan (channel/band?)";
    case WL_SCAN_COMPLETED:  return "scan selesai";
    case WL_CONNECTED:       return "terhubung";
    case WL_CONNECT_FAILED:  return "gagal (password salah?)";
    case WL_CONNECTION_LOST: return "koneksi hilang";
    case WL_DISCONNECTED:    return "terputus";
    default:                 return "status tak dikenal";
  }
}

void pindaiWifi() {
  int n = WiFi.scanNetworks(false, true, false, 300);
  Serial.print("Scan WiFi di sekitar -> hasil=");
  Serial.print(n);
  if (n == WIFI_SCAN_FAILED) {
    Serial.println(" (WIFI_SCAN_FAILED, radio sibuk saat mencoba connect)");
    return;
  }
  Serial.println();
  for (int i = 0; i < n; i++) {
    Serial.printf("  %2d. \"%s\" %4d dBm  ch=%d  %s\n",
                  i + 1, WiFi.SSID(i).c_str(), WiFi.RSSI(i),
                  WiFi.channel(i), WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? "terbuka" : "terkunci");
  }
  WiFi.scanDelete();
}

void jagaWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiPernahLapor) {
      wifiPernahLapor = true;
      percobaanWifi = 0;
      Serial.print("WiFi terhubung. IP ESP32: ");
      Serial.println(WiFi.localIP());
    }
    return;
  }

  wifiPernahLapor = false;
  if (millis() - lastWifiAt < WIFI_RETRY_MS) return;
  lastWifiAt = millis();
  percobaanWifi++;

  Serial.print("WiFi gagal (");
  Serial.print(namaStatusWifi(WiFi.status()));
  Serial.print("), percobaan ");
  Serial.println(percobaanWifi);

  // Tiap 3 percobaan, tampilkan SSID yang benar-benar terlihat oleh ESP32.
  // Kalau BISKUIT tidak muncul di daftar, masalahnya band/channel/SSID,
  // bukan password.
  WiFi.disconnect(false);       // hentikan percobaan connect, radio tetap hidup
  delay(100);
  if (percobaanWifi % 3 == 0) pindaiWifi();

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

// Dipanggil esp-mqtt dari task-nya sendiri, bukan dari loop().
void saatEventMqtt(void *arg, esp_event_base_t basis, int32_t id, void *data) {
  esp_mqtt_event_handle_t ev = (esp_mqtt_event_handle_t)data;

  if (id == MQTT_EVENT_CONNECTED) {
    mqttSiap = true;
    Serial.println("MQTT terhubung");
    esp_mqtt_client_subscribe(mqttKlien, topik("cmd").c_str(), 0);
    JsonDocument doc;
    doc["online"] = true;
    terbitkan("online", doc, true);
    kirimStatus();
  } else if (id == MQTT_EVENT_DISCONNECTED) {
    mqttSiap = false;
    Serial.println("MQTT terputus, menyambung ulang otomatis");
  } else if (id == MQTT_EVENT_DATA) {
    char topikBuf[128];
    int n = ev->topic_len < (int)sizeof(topikBuf) - 1
                ? ev->topic_len : (int)sizeof(topikBuf) - 1;
    memcpy(topikBuf, ev->topic, n);
    topikBuf[n] = '\0';
    saatPesan(topikBuf, (byte *)ev->data, ev->data_len);
  } else if (id == MQTT_EVENT_ERROR) {
    Serial.print("MQTT error, tipe=");
    Serial.println(ev->error_handle ? (int)ev->error_handle->error_type : -1);
  }
}

void jagaMqtt() {
  if (WiFi.status() != WL_CONNECTED || mqttKlien != nullptr) return;
  if (millis() - lastMqttAt < MQTT_RETRY_MS) return;
  lastMqttAt = millis();

  // Buffer statis: esp-mqtt membaca string konfigurasi ini dari task-nya
  // sendiri, jadi tidak boleh menunjuk ke String lokal.
  static char uriMqtt[128];
  static char idMqtt[64];
  static char topikOnlineMqtt[160];
  const char *will = "{\"online\":false}";

  if (strlen(MQTT_WS_PATH) > 0) {
    snprintf(uriMqtt, sizeof(uriMqtt), "ws://%s:%d%s",
             MQTT_HOST, MQTT_PORT, MQTT_WS_PATH);
  } else {
    snprintf(uriMqtt, sizeof(uriMqtt), "mqtt://%s:%d",
             MQTT_HOST, MQTT_PORT);
  }
  snprintf(idMqtt, sizeof(idMqtt), "%s-esp32", MQTT_DEVICE_ID);
  snprintf(topikOnlineMqtt, sizeof(topikOnlineMqtt), "%s",
           topik("online").c_str());

  Serial.print("Menyambung MQTT ke ");
  Serial.println(uriMqtt);

  esp_mqtt_client_config_t konf = {};
  konf.broker.address.uri = uriMqtt;
  konf.credentials.client_id = idMqtt;
  if (strlen(MQTT_USERNAME) > 0) {
    konf.credentials.username = MQTT_USERNAME;
    konf.credentials.authentication.password = MQTT_PASSWORD;
  }
  konf.session.keepalive = 30;
  konf.session.last_will.topic = topikOnlineMqtt;
  konf.session.last_will.msg = will;
  konf.session.last_will.msg_len = strlen(will);
  konf.session.last_will.qos = 1;
  konf.session.last_will.retain = true;
  konf.buffer.size = 1024;
  konf.network.reconnect_timeout_ms = MQTT_RETRY_MS;

  mqttKlien = esp_mqtt_client_init(&konf);
  if (mqttKlien == nullptr) {
    Serial.println("MQTT init gagal");
    return;
  }
  esp_mqtt_client_register_event(mqttKlien, MQTT_EVENT_ANY,
                                 saatEventMqtt, nullptr);
  if (esp_mqtt_client_start(mqttKlien) != ESP_OK) {
    Serial.println("MQTT start gagal");
    esp_mqtt_client_destroy(mqttKlien);
    mqttKlien = nullptr;
    return;
  }
  Serial.println("MQTT mulai, menunggu broker");
}

// ===================== SENSOR DISKRIT =====================
void handleDiscreteSensors() {
  if (reed.update()) {
    kirimEvent("door", doorClosed() ? "closed" : "open");
    if (objectPresent) tampilLcd();
    if (!doorClosed() && !solenoidOn && (!everUnlocked || millis() - lastUnlockEnd > DOOR_GRACE_MS)) {
      JsonDocument doc;
      doc["type"] = "alert";
      doc["kind"] = "DOOR_FORCED";
      terbitkan("event", doc);
    }
  }
  if (lockSense.update()) {
    kirimEvent("lock", lockLocked() ? "locked" : "released");
    if (!lockLocked() && !solenoidOn && (!everUnlocked || millis() - lastUnlockEnd > DOOR_GRACE_MS)) {
      JsonDocument doc;
      doc["type"] = "alert";
      doc["kind"] = "LOCK_FORCED";
      terbitkan("event", doc);
    }
  }
}

void handleButton() {
  if (!tombol.update() || tombol.stable != LOW) return;
  if (millis() - lastButtonAt < BUTTON_REPEAT_MS) return;
  lastButtonAt = millis();
  JsonDocument doc;
  doc["type"] = "button";
  doc["state"] = "press";
  doc["uptime_ms"] = millis();
  terbitkan("event", doc);
  tampilLcd();
}

// ===================== SETUP & LOOP =====================
void setup() {
  Serial.begin(115200);

  Wire.begin(PIN_LCD_SDA, PIN_LCD_SCL);
  lcd.init();
  lcd.noBacklight();

  pinMode(PIN_SOLENOID, OUTPUT);
  digitalWrite(PIN_SOLENOID, LOW);

  pinMode(PIN_LIGHT, OUTPUT);
  digitalWrite(PIN_LIGHT, LOW);

  pinMode(PIN_TRIG, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);
  pinMode(PIN_ECHO, INPUT);

  reed.begin(PIN_REED, INPUT);
  lockSense.begin(PIN_LOCK, INPUT_PULLUP);
  tombol.begin(PIN_BUTTON, INPUT_PULLUP);

  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_RFID_SS);
  rfid.PCD_Init();
  delay(50);
  byte ver = rfid.PCD_ReadRegister(MFRC522::VersionReg);
  Serial.print("RFID versi: 0x");
  Serial.println(ver, HEX);
  if (ver == 0x00 || ver == 0xFF) {
    Serial.println("PERINGATAN: RC522 tidak terdeteksi, cek kabel SPI dan daya 3V3");
  }

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  // Indonesia mengizinkan channel 1-13. Tanpa ini ESP32 bisa menolak
  // jaringan di channel 12/13 (BISKUIT sekarang di channel 12).
  esp_wifi_set_country_code("ID", true);

  Serial.print("WiFi target: '");
  Serial.print(WIFI_SSID);
  Serial.println("'");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiAt = millis();

  Serial.println("Locker MQTT siap");
  tampilLcd();
}

void loop() {
  jagaWifi();
  jagaMqtt();

  if (solenoidOn && (long)(millis() - solenoidOffAt) >= 0) {
    solenoidClose();
  }
  if (lightOn && (long)(millis() - lightOffAt) >= 0) {
    lightSet(false);
  }
  if (lcdPesanBaru) {
    char b1[17];
    char b2[17];
    portENTER_CRITICAL(&lcdMux);
    memcpy(b1, lcdPesanBaris1, sizeof(b1));
    memcpy(b2, lcdPesanBaris2, sizeof(b2));
    lcdPesanBaru = false;
    portEXIT_CRITICAL(&lcdMux);
    tampilLcdTeks(b1, b2);
  }
  if (lcdOn && millis() - lcdTampilAt >= LCD_SHOW_MS) {
    lcdOn = false;
    lcd.noBacklight();
  }

  handleDiscreteSensors();
  handleButton();
  handleRFID();
  handleDistance();
}
