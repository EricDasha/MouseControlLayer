cmake_minimum_required(VERSION 3.13)
include(pico_sdk_import.cmake)

project(mcl_hid C CXX ASM)
set(CMAKE_C_STANDARD 11)

pico_sdk_init()

add_executable(mcl_hid
    src/main.c
    src/usb_descriptors.c
)

target_include_directories(mcl_hid PRIVATE src)
target_link_libraries(mcl_hid
    pico_stdlib
    tinyusb_device
    tinyusb_board
)

pico_add_extra_outputs(mcl_hid)
