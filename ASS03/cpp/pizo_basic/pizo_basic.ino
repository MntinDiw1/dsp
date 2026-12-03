#include <Firmata.h>

const unsigned int MIN_SAMPLING_INTERVAL = 1; // 1 ms = 1000 Hz max
unsigned long samplingIntervalUs = 19000UL;   // Default interval (us)
unsigned long previousMicros = 0;
uint16_t analogInputsToReport = 0;            // Bitmask of enabled analog pins
uint16_t outputPins = 0;                      // Bitmask of digital outputs (7-segment displays)

void reportAnalogCallback(byte analogPin, int value) {
  if (analogPin < TOTAL_ANALOG_PINS) {
    if (value == 0) {
      analogInputsToReport &= ~(1U << analogPin);
    } else {
      analogInputsToReport |= (1U << analogPin);
    }
  }
}

// pyFirmata2: board.get_pin('d:<pin>:o')
void setPinModeCallback(byte pin, int mode) {
  if (mode == OUTPUT && pin < 16) {
    pinMode(pin, OUTPUT);
    outputPins |= (1U << pin);
  }
}

// pyFirmata2: pin.write(), sent as the 8 pin states of one port
void digitalWriteCallback(byte port, int value) {
  for (byte i = 0; i < 8; i++) {
    byte pin = port * 8 + i;
    if (pin < 16 && (outputPins & (1U << pin))) { // only touch outputs, never the analogue input
      digitalWrite(pin, (value >> i) & 1);
    }
  }
}

void sysexCallback(byte command, byte argc, byte *argv) {
  if (command == SAMPLING_INTERVAL && argc > 1) {
    unsigned int interval = argv[0] + (argv[1] << 7);
    if (interval < MIN_SAMPLING_INTERVAL) {
      interval = MIN_SAMPLING_INTERVAL;
    }
    samplingIntervalUs = (unsigned long)interval * 1000UL;
    previousMicros = micros();
  }
}

void systemResetCallback() {
  analogInputsToReport = 0;
  outputPins = 0;
  samplingIntervalUs = 19000UL;
  previousMicros = micros();
}

void setup() {
  // Nano Every (ATmega4809): 1.5 V internal reference, 1.5 mV per ADC step (4.9 mV with 5 V).
  // Signal is biased at ~0.7 V. Keep VREF = 1.5 in record.py.
  analogReference(INTERNAL1V5);
  analogRead(A0); // discard first conversion after switching reference
  Firmata.setFirmwareVersion(FIRMATA_FIRMWARE_MAJOR_VERSION,
                             FIRMATA_FIRMWARE_MINOR_VERSION);
  Firmata.attach(REPORT_ANALOG, reportAnalogCallback);
  Firmata.attach(START_SYSEX, sysexCallback);
  Firmata.attach(SET_PIN_MODE, setPinModeCallback);
  Firmata.attach(DIGITAL_MESSAGE, digitalWriteCallback);
  Firmata.attach(SYSTEM_RESET, systemResetCallback);
  Firmata.begin(115200); // must match BAUD_RATE in the Python scripts (pyFirmata2 default is 57600). 1 kHz x 3 bytes uses ~26%
  previousMicros = micros();
}

void loop() {
  while (Firmata.available()) {
    Firmata.processInput();
  }

  unsigned long currentMicros = micros();
  if (currentMicros - previousMicros >= samplingIntervalUs) {
    previousMicros += samplingIntervalUs; // fixed grid: a late sample is caught up, never skipped
    for (byte pin = 0; pin < TOTAL_ANALOG_PINS; pin++) {
      if (analogInputsToReport & (1U << pin)) {
        Firmata.sendAnalog(pin, analogRead(pin));
      }
    }
  }
}