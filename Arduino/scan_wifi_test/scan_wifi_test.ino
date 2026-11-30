/*
  Diagnostik WiFi ESP32 — tanpa MQTT, tanpa sensor.

  Upload sketsa ini SENDIRIAN (bukan bersama locker_firmware_mqtt), buka
  Serial Monitor 115200, lalu kirim 30 baris pertama outputnya.

  Yang dicari:
    - nama chip (ESP32 / ESP32-S3 / ESP32-C3 ...)
    - MAC address (kalau 00:00:00:00:00:00 -> radio bermasalah)
    - hasil scan: -2 = WIFI_SCAN_FAILED (radio gagal), 0 = benar-benar kosong
*/
#include <WiFi.h>

void cetakScan(const char *label, bool pasif) {
  int n = WiFi.scanNetworks(false, true, pasif, 300);
  Serial.print(label);
  Serial.print(" -> hasil=");
  Serial.print(n);
  if (n == WIFI_SCAN_FAILED) Serial.print(" (WIFI_SCAN_FAILED)");
  else if (n == 0) Serial.print(" (tidak ada jaringan)");
  Serial.println();

  for (int i = 0; i < n; i++) {
    Serial.printf("   \"%s\"  ch=%d  %d dBm  %s\n",
                  WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i),
                  WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? "terbuka" : "terkunci");
  }
  WiFi.scanDelete();
}

void setup() {
  Serial.begin(115200);
  delay(1500);

  Serial.println();
  Serial.println("=== DIAGNOSTIK WIFI ESP32 ===");
  Serial.print("Chip     : ");
  Serial.println(ESP.getChipModel());
  Serial.print("Revision : ");
  Serial.println(ESP.getChipRevision());
  Serial.print("Core     : ");
  Serial.println(ESP.getSdkVersion());
  Serial.print("Flash    : ");
  Serial.println(ESP.getFlashChipSize());

  WiFi.persistent(false);
  WiFi.mode(WIFI_OFF);
  delay(300);

  Serial.print("MAC sebelum STA: ");
  Serial.println(WiFi.macAddress());

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  delay(1000);

  Serial.print("Status WiFi  : ");
  Serial.println((int)WiFi.status());
  Serial.print("MAC STA      : ");
  Serial.println(WiFi.macAddress());
  Serial.print("Tx power     : ");
  Serial.println((int)WiFi.getTxPower());

  for (int i = 1; i <= 3; i++) {
    Serial.printf("\n--- Scan aktif %d ---\n", i);
    cetakScan("scan aktif", false);
    delay(2500);
  }

  Serial.println("\n--- Scan pasif (mendengar beacon) ---");
  cetakScan("scan pasif", true);

  Serial.println("\nSelesai. Kalau hasil selalu -2 atau 0, cek antena/power/board.");
}

void loop() {
  delay(1000);
}
