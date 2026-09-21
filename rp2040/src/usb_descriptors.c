#include "tusb.h"
#include "usb_descriptors.h"

tusb_desc_device_t const desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = 0x0200,
    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor           = 0xC0DE,
    .idProduct          = 0x1234,
    .bcdDevice          = 0x0100,
    .iManufacturer      = 1,
    .iProduct           = 2,
    .iSerialNumber      = 3,
    .bNumConfigurations = 1,
};

uint8_t const * tud_descriptor_device_cb(void) {
    return (uint8_t const *) &desc_device;
}

uint8_t const desc_configuration[] = {
    TUD_CONFIG_DESCRIPTOR(1, 2, 0, 200, 0x00, 100),

    TUD_HID_DESCRIPTOR(0, 0, HID_ITF_PROTOCOL_NONE,
                       sizeof(hid_report_desc), 0x81, 16, 10),
    TUD_CDC_DESCRIPTOR(1, 2, 0x82, 64, 0x02, 64, 16),
};

uint8_t const * tud_descriptor_configuration_cb(uint8_t index) {
    (void) index;
    return desc_configuration;
}

uint8_t const hid_report_desc[] = {
    TUD_HID_REPORT_DESC_MOUSE(HID_REPORT_ID(1))
};

uint8_t const * tud_hid_descriptor_report_cb(uint8_t instance) {
    (void) instance;
    return hid_report_desc;
}

static uint16_t _desc_str[32];

uint16_t const * tud_descriptor_string_cb(uint8_t index, uint16_t langid) {
    (void) langid;
    uint8_t chr_count = 0;
    static const char *texts[] = { "", "MCL-HID", "MCL HID Mouse", "RP2040-HID" };
    if (index == 0) {
        _desc_str[1] = 0x0409;
        chr_count = 1;
    } else if (index >= 1 && index <= 3) {
        const char *text = texts[index];
        for (chr_count = 0; text[chr_count] && chr_count < 31; chr_count++) {
            _desc_str[1 + chr_count] = (uint16_t)(unsigned char) text[chr_count];
        }
    } else {
        return NULL;
    }
    _desc_str[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2 * chr_count + 2));
    return _desc_str;
}
