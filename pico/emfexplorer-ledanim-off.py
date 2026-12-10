### emfexplorer-ledanim-off v1.4
### Partner program for emfexplorer-ledanim which executes to quiesce Pi Pico / Waveshare RP2350-LCD-0.96

### Tested on Pi Pico running CircuitPython 10.3.1
### Tested on Waveshare RP2350-LCD-0.96

### copy this file to Pico or Waveshare as off.py

### MIT License

### Copyright (c) 2026 Kevin J. Walters

### Permission is hereby granted, free of charge, to any person obtaining a copy
### of this software and associated documentation files (the "Software"), to deal
### in the Software without restriction, including without limitation the rights
### to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
### copies of the Software, and to permit persons to whom the Software is
### furnished to do so, subject to the following conditions:

### The above copyright notice and this permission notice shall be included in all
### copies or substantial portions of the Software.

### THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
### IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
### FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
### AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
### LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
### OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
### SOFTWARE.

### SPDX-FileCopyrightText: 2026 Kevin J. Walters

### See https://www.instructables.com/member/kevinjwalters for details on
### the extra components required and how to set this up


import os
import time

import board
import digitalio
import microcontroller
##import pwmio
import supervisor

from captouch_rp2_cp import TouchPad   ### requires adafruit_pioasm


### TouchPad threshold - default is about 780 which is too sensitive
TP_VALUE = 3000


machine = os.uname().machine
if (machine.find("Raspberry Pi Pico") >= 0
    or machine.find("Waveshare RP2350-LCD-0.96") >=0
    or machine.find("Cytron EDU PICO") >= 0):
    LEFT_LED_PINS = (board.GP7, board.GP13, board.GP14)
    RIGHT_LED_PINS = (board.GP26, board.GP18, board.GP17)
    LEFT_AUDIO_PIN = board.GP27
    RIGHT_AUDIO_PIN = board.GP28
    LEFT_TOUCH_PIN = board.GP15
    RIGHT_TOUCH_PIN = board.GP16
    PS_PIN = board.SMPS_MODE
else:
    raise ValueError("Unsupported board...")

if os.uname().sysname.upper() == "RP2040":
    microcontroller.cpu.frequency = 150_000_000

### PWM mode create less interference/noise on Waveshare
ps_pwm_enable = digitalio.DigitalInOut(PS_PIN)
ps_pwm_enable.switch_to_output(True)

left_touch = TouchPad(LEFT_TOUCH_PIN,
                      press_threshold=TP_VALUE)
right_touch = TouchPad(RIGHT_TOUCH_PIN,
                       press_threshold=TP_VALUE)


### Turn off the console (REPL output to display)
display = None
try:
    display = board.DISPLAY
    display.root_group = None
    ##display.brightness = 0
    ### A non 1.0 value including 0 causes a lot of noise on Waveshare for some reason
    ### PWM PS mode doesn't get rid of this
    ##time.sleep(3)
    ##for step in (0.75, 0.66, 0.25, 0):
    ##    display.brightness = step
    ##    time.sleep(2)
except AttributeError:
    pass

supervisor.set_next_code_file("code.py")

while True:
    if right_touch.was_pressed():

        left_touch.deinit()
        right_touch.deinit()

        supervisor.reload()
