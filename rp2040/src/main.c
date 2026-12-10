// MCL HID Mouse for RP2040 - TinyUSB
// USB CDC receives ASCII commands, HID mouse reports them.
// Commands (newline-terminated): C R U V M N x<dx> y<dy> s<ms>
// NOTE: [unverified] on real hardware - Pico SDK + board required to build/flash.

#include <stdlib.h>
#include <string.h>

#include "pico/stdlib.h"
#include "tusb.h"

static int8_t mouse_x = 0;
static int8_t mouse_y = 0;
static uint8_t mouse_buttons = 0;
static bool dirty = false;

static int8_t clamp127(int v) {
    if (v < -127) return -127;
    if (v > 127) return 127;
    return (int8_t) v;
}

static void process_command(const char *cmd) {
    if (!cmd || !cmd[0]) return;

    switch (cmd[0]) {
        case 'C': case 'c':
            mouse_buttons |= 0x01;
            dirty = true;
            break;
        case 'R': case 'r':
            mouse_buttons &= ~0x01;
            dirty = true;
            break;
        case 'U': case 'u':
            mouse_buttons |= 0x02;
            dirty = true;
            break;
        case 'V': case 'v':
            mouse_buttons &= ~0x02;
            dirty = true;
            break;
        case 'M': case 'm':
            mouse_buttons |= 0x04;
            dirty = true;
            break;
        case 'N': case 'n':
            mouse_buttons &= ~0x04;
            dirty = true;
            break;
        case 'X': case 'x':
            // Accumulate deltas: multiple commands can arrive before one HID report.
            mouse_x = clamp127((int) mouse_x + (cmd[1] ? atoi(cmd + 1) : 0));
            dirty = true;
            break;
        case 'Y': case 'y':
            mouse_y = clamp127((int) mouse_y + (cmd[1] ? atoi(cmd + 1) : 0));
            dirty = true;
            break;
        case 'S': case 's': {
            int ms = cmd[1] ? atoi(cmd + 1) : 0;
            if (ms > 0 && ms < 10000) sleep_ms((uint32_t) ms);
            break;
        }
        default:
            break;
    }
}

static void cdc_reader_task(void) {
    static char buf[64];
    static uint32_t pos = 0;

    if (!tud_cdc_connected()) {
        pos = 0;
        // Never leave a button stuck down if the host disappears mid-press.
        if (mouse_buttons != 0) {
            mouse_buttons = 0;
            dirty = true;
        }
        return;
    }
    while (tud_cdc_available()) {
        uint8_t ch;
        if (tud_cdc_read(&ch, 1) != 1) break;
        if (ch == '\n' || ch == '\r') {
            if (pos > 0) {
                buf[pos] = '\0';
                process_command(buf);
                pos = 0;
            }
        } else if (pos < sizeof(buf) - 1) {
            buf[pos++] = (char) ch;
        } else {
            pos = 0; // overflow: drop the line
        }
    }
}

static void hid_report_task(void) {
    if (!tud_hid_ready() || !dirty) return;
    dirty = false;

    int8_t report[4] = { (int8_t) mouse_buttons, mouse_x, mouse_y, 0 };
    tud_hid_report(1, report, sizeof(report));

    mouse_x = 0;
    mouse_y = 0;
}

int main(void) {
    tusb_init();
    while (1) {
        tud_task();
        cdc_reader_task();
        hid_report_task();
    }
    return 0;
}

void tud_hid_report_complete_cb(uint8_t instance, uint8_t const *report, uint16_t len) {
    (void) instance;
    (void) report;
    (void) len;
}
