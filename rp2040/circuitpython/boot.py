# boot.py - MCL HID Mouse, Waveshare RP2040-Zero
# Runs at boot, before code.py. Forces USB to HID mouse + CDC serial.
# Copy to CIRCUITPY drive root. Board auto-reboots into this identity.
import usb_hid
import usb_cdc
import supervisor

supervisor.set_usb_identification(
    manufacturer="MCL",
    product="MCL HID Mouse",
    vid=0xC0DE,
    pid=0x1234,
)

usb_hid.enable(
    (usb_hid.Device.MOUSE,),
)
usb_cdc.enable(console=True, data=False)
