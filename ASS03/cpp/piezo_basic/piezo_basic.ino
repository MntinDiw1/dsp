// Stripped-down Firmata sketch for Arduino Nano Every (ATmega4809).
// Polls A0 on a fixed microsecond grid (default 1 kHz) using the 1.5 V
// internal ADC reference and streams standard 3-byte Firmata analog packets.
//
// Python (pyFirmata2) control:
//   Start polling: board.analog[0].enable_reporting()
//   Stop polling:  board.analog[0].disable_reporting()  (or board.exit())
//   Set rate:      board.samplingOn(interval_ms)        (default: 1 ms / 1 kHz)

#include <Firmata.h>

const unsigned long BAUD_RATE = 115200UL;
const unsigned int MIN_SAMPLING_INTERVAL_MS = 1;
const unsigned long DEFAULT_SAMPLING_INTERVAL_US = 1000UL; // 1 kHz default

unsigned long samplingIntervalUs = DEFAULT_SAMPLING_INTERVAL_US;
unsigned long previousMicros = 0;
bool reportA0 = false; // stays idle until Python enables reporting on A0

// Start / stop polling A0 via Firmata REPORT_ANALOG (enable_reporting / disable_reporting)
void reportAnalogCallback(byte analogPin, int value) {
  if (analogPin != 0) {
    return;
  }

  if (value == 0) {
    reportA0 = false;
  } else {
    if (!reportA0) {
      previousMicros = micros(); // anchor the timing grid when starting fresh
    }
    reportA0 = true;
  }
}

// Allow Python's board.samplingOn(ms) to adjust the sampling period (min 1 ms)
void sysexCallback(byte command, byte argc, byte *argv) {
  if (command == SAMPLING_INTERVAL && argc >= 2) {
    unsigned int intervalMs = (argv[0] & 0x7F) | ((unsigned int)(argv[1] & 0x7F) << 7);
    if (intervalMs < MIN_SAMPLING_INTERVAL_MS) {
      intervalMs = MIN_SAMPLING_INTERVAL_MS;
    }
    samplingIntervalUs = (unsigned long)intervalMs * 1000UL;
    previousMicros = micros();
  }
}

// Stop polling and restore defaults on disconnect / board.exit() (SYSTEM_RESET)
void systemResetCallback() {
  reportA0 = false;
  samplingIntervalUs = DEFAULT_SAMPLING_INTERVAL_US;
  previousMicros = micros();
}

void setup() {
  // 1.5 V internal reference gives ~1.47 mV/LSB (piezo signal is biased around 0.7 V)
  analogReference(INTERNAL1V5);
  delayMicroseconds(100);
  analogRead(A0); // discard first conversion while VREF settles

  Firmata.setFirmwareVersion(FIRMATA_FIRMWARE_MAJOR_VERSION,
                             FIRMATA_FIRMWARE_MINOR_VERSION);
  Firmata.attach(REPORT_ANALOG, reportAnalogCallback);
  Firmata.attach(START_SYSEX, sysexCallback);
  Firmata.attach(SYSTEM_RESET, systemResetCallback);
  Firmata.begin(BAUD_RATE);

  previousMicros = micros();
}

void loop() {
  // Check the sampling timer first so incoming serial traffic does not jitter the ADC read
  if (reportA0) {
    unsigned long now = micros();
    unsigned long elapsed = now - previousMicros;

    if (elapsed >= samplingIntervalUs) {
      // Advance on a fixed grid to avoid drift, but resync if we fell >1 tick behind
      if (elapsed >= 2UL * samplingIntervalUs) {
        previousMicros = now;
      } else {
        previousMicros += samplingIntervalUs;
      }

      Firmata.sendAnalog(0, analogRead(A0));
    }
  }

  // Process at most one incoming byte per loop so bursts cannot delay the next sample
  if (Firmata.available()) {
    Firmata.processInput();
  }
}
