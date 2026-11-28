// Salin file ini menjadi config.h lalu sesuaikan.
// config.h TIDAK boleh di-commit (berisi password WiFi).
#pragma once

// ---------- WiFi ----------
#define WIFI_SSID "NamaWiFi"
#define WIFI_PASSWORD "PasswordWiFi"

// ---------- Broker MQTT ----------
// Broker online lewat Cloudflare: hanya port WebSocket yang terbuka, jadi
// firmware memakai MQTT-over-WebSocket (ws://host:8080/mqtt).
// Kosongkan MQTT_WS_PATH untuk broker TCP langsung (mis. Mosquitto lokal
// port 1883). Untuk TLS 8883, ubah skema di jagaMqtt() menjadi mqtts.
#define MQTT_HOST "mqtt.walker880.my.id"
#define MQTT_PORT 8080
#define MQTT_WS_PATH "/mqtt"
// Isi kalau broker online mewajibkan autentikasi (jangan biarkan kosong).
#define MQTT_USERNAME ""
#define MQTT_PASSWORD ""

// ---------- Identitas perangkat ----------
// Harus sama dengan MQTT_DEVICE_ID di .env backend.
#define MQTT_DEVICE_ID "locker01"
#define MQTT_TOPIC_PREFIX "E41241494/smartlocker"
