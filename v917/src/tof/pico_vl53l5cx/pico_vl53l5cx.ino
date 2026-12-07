// SafeStep forward ToF sensor, Raspberry Pi Pico H (RP2040) + SparkFun Qwiic ToF Imager VL53L5CX (SEN-18642).
// COMPILED (2026-11-12, again 2026-11-13 for v7.6 DEV) but NEVER RUN: hardware not delivered, nothing flashed.
// Build with the Arduino-Pico core (earlephilhower, board "Raspberry Pi Pico") and the SparkFun VL53L5CX Arduino
// Library (v1.0.3, ST ULD 1.1.1). Protocol unchanged; the Jetson side (tof/tof_receiver.py) is tested only
// against a SIMULATED Pico.
//
// Why Arduino and not Pimoroni MicroPython: Pimoroni's breakout_vl53l5cx get_data() returns only distance and
// reflectance per zone, not ST's per-zone target_status / nb_target_detected, so a failed zone could not be
// told apart from a measured one. This sketch sends ST's status codes so the Jetson keeps them UNKNOWN.
//
// Wiring (Qwiic cable to Pico H header): red 3V3 -> pin 36 (3V3 OUT), black GND -> pin 38,
// blue SDA -> pin 6 (GP4), yellow SCL -> pin 7 (GP5). INT not used: data-ready is polled.
//
// Output over USB serial (one line each, ASCII, ends with *XX = XOR checksum of everything before '*'):
//   #SSTOF,boot,proto=1,res=64,hz=15                      once at start-up
//   #SSTOF,error,<text>                                    sensor init/read problems (repeated every 2 s)
//   F,<seq>,<t_ready_us>,<t_read_us>,<n>,<d0>:<s0>:<k0>,...,<d63>:<s63>:<k63>*XX
//       t_ready_us = Pico micros() when data-ready was first seen (polled about every 1 ms)
//       t_read_us  = micros() after the results were read over I2C
//       d = distance_mm, s = ST target_status, k = nb_target_detected   (raw, nothing filtered here)
//   H,<seq>,<t_us>*XX                                      heartbeat every 1 s
//   Q,<id>,<t_us>*XX                                       reply to a clock ping "P,<id>" from the Jetson
#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>

SparkFun_VL53L5CX imager;
VL53L5CX_ResultsData results;
static const uint8_t ZONES = 64;      // 8x8
static const uint8_t HZ = 15;         // max for 8x8
uint32_t seq = 0, lastBeat = 0, lastErr = 0;
bool sensorOk = false;
char line[1100];
String inbuf;

static uint8_t xorsum(const char *s) { uint8_t c = 0; while (*s) c ^= (uint8_t)*s++; return c; }

static void sendLine(char *payload) {
  char tail[6];
  snprintf(tail, sizeof(tail), "*%02X", xorsum(payload));
  Serial.print(payload); Serial.println(tail);
}

static void handleInput() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (inbuf.startsWith("P,")) {
        char out[48];
        snprintf(out, sizeof(out), "Q,%s,%lu", inbuf.substring(2).c_str(), (unsigned long)micros());
        sendLine(out);
      }
      inbuf = "";
    } else if (inbuf.length() < 40) {
      inbuf += c;
    }
  }
}

void setup() {
  Serial.begin(115200);                       // USB CDC; the baud value is ignored
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) {}
  Wire.setSDA(4);
  Wire.setSCL(5);
  Wire.begin();
  Wire.setClock(400000);                      // 400 kHz: within the sensor's Fast-mode table (DS13754 Table 8)
  Serial.println("#SSTOF,boot,proto=1,res=64,hz=15");
  sensorOk = imager.begin();                  // uploads ~86 KB sensor firmware into the sensor's RAM
  if (sensorOk) sensorOk = imager.setResolution(ZONES);
  if (sensorOk) sensorOk = imager.setRangingFrequency(HZ);
  if (sensorOk) sensorOk = imager.startRanging();
  if (!sensorOk) Serial.println("#SSTOF,error,init failed (check wiring/power; readings UNKNOWN)");
}

void loop() {
  handleInput();
  uint32_t now = micros();
  if (now - lastBeat >= 1000000UL) {
    lastBeat = now;
    char hb[48];
    snprintf(hb, sizeof(hb), "H,%lu,%lu", (unsigned long)seq, (unsigned long)now);
    sendLine(hb);
  }
  if (!sensorOk) {
    if (millis() - lastErr > 2000) { lastErr = millis(); Serial.println("#SSTOF,error,no sensor; readings UNKNOWN"); }
    delay(1);
    return;
  }
  if (!imager.isDataReady()) { delay(1); return; }
  uint32_t tReady = micros();
  if (!imager.getRangingData(&results)) {
    if (millis() - lastErr > 2000) { lastErr = millis(); Serial.println("#SSTOF,error,read failed; frame skipped"); }
    return;
  }
  uint32_t tRead = micros();
  seq++;
  int n = snprintf(line, sizeof(line), "F,%lu,%lu,%lu,%u", (unsigned long)seq, (unsigned long)tReady,
                   (unsigned long)tRead, ZONES);
  for (uint8_t i = 0; i < ZONES && n < (int)sizeof(line) - 16; i++) {
    n += snprintf(line + n, sizeof(line) - n, ",%d:%u:%u", (int)results.distance_mm[i],
                  (unsigned)results.target_status[i], (unsigned)results.nb_target_detected[i]);
  }
  sendLine(line);
}
