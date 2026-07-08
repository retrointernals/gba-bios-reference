#include <Arduino.h>
#include "gba_link.h"

// Inter-exchange gap, runtime-tunable (host `gap` command). 2 ms is the safe
// default; the worker's command loop tolerates far less, which matters for
// batch dumps (65536 execs).
uint32_t gba_word_gap_us = GBA_LINK_WORD_GAP_US;

void gba_link_init(void) {
    pinMode(PIN_SC, OUTPUT);
    pinMode(PIN_SI, OUTPUT);
    pinMode(PIN_SO, INPUT);
    digitalWrite(PIN_SC, HIGH);     // clock idles HIGH (GBA normal-mode convention)
    digitalWrite(PIN_SI, HIGH);
}

// Exchange one word of `nbits` bits, MSB first. GBA normal-mode convention: SC
// idles high, the slave shifts SO on the falling edge and samples SI on the
// rising edge, so we present SI, pulse SC low then high, and sample SO after the
// rising edge has settled.
uint32_t gba_xfer(uint32_t out, uint8_t nbits) {
    uint32_t in = 0;
    for (int i = (int)nbits - 1; i >= 0; --i) {
        digitalWrite(PIN_SC, LOW);                // falling edge: present data
        digitalWrite(PIN_SI, (out >> i) & 1u);
        delayMicroseconds(GBA_LINK_HALF_US);
        digitalWrite(PIN_SC, HIGH);               // rising edge: sample SO
        if (digitalRead(PIN_SO)) in |= (1u << i);
        delayMicroseconds(GBA_LINK_HALF_US);
    }
    digitalWrite(PIN_SI, HIGH);
    if (gba_word_gap_us) delayMicroseconds(gba_word_gap_us);  // let the slave catch up
    return in;
}
