### emfexplorer-ledanim v1.4
### Animated LEDs on Pi Pico based on signals from an EMF Explorer Badge
### Spectrum display and animated LEDs on Waveshare RP2350-LCD-0.96

### Tested on Pi Pico running CircuitPython 10.3.1
### Tested on Waveshare RP2350-LCD-0.96

### copy this file to Pico or Waveshare as code.py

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

### This program is intended for a Pi Pico attached to
### an EMF Explorer Badge (https://emfexplorer.space/)
### with LEDs, like Adafruit Sequins, on GPIO and the
### EMF Explorer's amplified output connected to
### analogue capable pins on Pi Pico
### A Waveshare RP2350-LCD-0.96 can be also be used

### See https://www.instructables.com/member/kevinjwalters for details on
### the extra components required and how to set this up


import array
import gc
import os
import time

try:
    import alarm   ### Only on Waveshare board from CP 11
except ImportError:
    pass
import analogbufio
import board
import digitalio
import microcontroller
import pwmio
import supervisor
import ulab
from ulab import numpy as np

from captouch_rp2_cp import TouchPad   ### requires adafruit_pioasm


### 40960 / 8192 is 10 for 50 cycles, 12 for 60 cycles
### 40960 / 4096 is 5 for 50 cycles, 6 for 60 cycles
AUDIO_RATE = 40960
SAMPLE_BUFLEN = 4096  ### Needs to be 2^N in size

FFT_LAST_IDX = SAMPLE_BUFLEN // 2
LEDTRIG_UPPER_FFT_IDX = 200

### Above audible range to reduce interference issues
PWM_FREQ = 25_000

CONTINUOUS_ADC=True

### TouchPad threshold - default is about 780 which is too sensitive
TP_VALUE = 3000

INSTRUCTION_BMP = "screen-instructions-mc.bmp"

debug = 0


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
    import displayio
    import bitmaptools
    main_group = displayio.Group()
    display.root_group = main_group
    display.brightness = 1
    display.auto_refresh = False
    bitmap = displayio.Bitmap(display.width, display.height, 16)
    palette = displayio.Palette(16)
    PLOT_WIDTH = 160
    PLOT_HEIGHT = 80
    PLOT_MERGE_BINS = 9
    BLACK = 0
    DIM_RED = 1
    RED = 4
    WHITE = 7
    BRI_RED = 8
    palette[0]  = 0x000000
    palette[1]  = 0x800000   ### dim red
    palette[2]  = 0x000080   ### dim blue
    palette[3]  = 0x800080   ### dim magenta
    palette[4]  = 0xc00000   ### red
    palette[5]  = 0x0000c0   ### blue
    palette[6]  = 0xc000c0   ### magenta
    palette[7]  = 0xc0c0c0   ### white
    palette[8]  = 0xff0000   ### bright red
    palette[9]  = 0x0000ff   ### bright blue
    palette[10] = 0xff00ff   ### bright magenta
    tile_grid = displayio.TileGrid(bitmap,
                                   pixel_shader=palette)
    main_group.append(tile_grid)
except AttributeError:
    pass   ### board without a display


board_led = None
try:
    board_led = digitalio.DigitalInOut(board.LED)
    board_led.direction = digitalio.Direction.OUTPUT
except AttributeError:
    pass   ### board without an LED

### This does sound like it makes any difference to the audible noise
### caused by the Pi Pico
## PICO_PS_PIN = board.SMPS_MODE
### RT6154 PS mode - default is low due to hardware pull down
### Low is pulse frequency modulation (PFM)
### High is pulse-width modulation (PWM)
##pico_ps_pwm_enable = digitalio.DigitalInOut(PICO_PS_PIN)
##pico_ps_pwm_enable.switch_to_output(True)


left_leds = tuple(pwmio.PWMOut(pin, frequency=PWM_FREQ) for pin in LEFT_LED_PINS)
right_leds = tuple(pwmio.PWMOut(pin, frequency=PWM_FREQ) for pin in RIGHT_LED_PINS)

RAMPUP = (0, 1_000, 2_000, 5000, 10_000, 15_000, 24_000, 36_000, 48_000, 65535)



def d_print(level, *args, **kwargs):
    """A simple conditional print for debugging based on global debug level."""
    if not isinstance(level, int):
        print(level, *args, **kwargs)
    elif debug >= level:
        print(*args, **kwargs)


def show_instructions(pause):
    instr_bitmap = displayio.OnDiskBitmap(INSTRUCTION_BMP)
    instr_tg = displayio.TileGrid(instr_bitmap,
                                  pixel_shader=instr_bitmap.pixel_shader)
    instr_group = displayio.Group()
    instr_group.append(instr_tg)
    restore_group = display.root_group
    display.root_group = instr_group
    display.refresh()
    if pause:
        time.sleep(pause)
    display.root_group = restore_group
    display.refresh()


def led_anim1(speed=1, brightness=1):
    ##la_start_ns = time.monotonic_ns()
    ##for delay_ns in [d // speed for d in (7_000_000, 5_000_000, 3_000_000)]:
    for delay_ns in [round(d / speed) for d in (10_000_000,)]:
        for l_led, r_led in zip(reversed(left_leds), reversed(right_leds)):
            for ramp in RAMPUP:
                start_ns = time.monotonic_ns()
                l_led.duty_cycle = ramp
                r_led.duty_cycle = ramp
                while time.monotonic_ns() < start_ns + delay_ns:
                    pass
            start_ns = time.monotonic_ns()
            while time.monotonic_ns() < start_ns + delay_ns * 6:
                pass
            for idx in range(len(RAMPUP) - 1, 0 - 1, -1):
                start_ns = time.monotonic_ns()
                ramp = RAMPUP[idx]
                l_led.duty_cycle = ramp
                r_led.duty_cycle = ramp
                while time.monotonic_ns() < start_ns + delay_ns:
                    pass
            start_ns = time.monotonic_ns()
            while time.monotonic_ns() < start_ns + delay_ns * 2:
                pass


def led_anim2(speed=1, brightness=1):
    for delay_ns in [round(d / speed) for d in (30_000_000, 23_000_000, 16_000_000)]:
        for ramp in RAMPUP:
            start_ns = time.monotonic_ns()
            for l_led, r_led in zip(left_leds, right_leds):
                l_led.duty_cycle = ramp
                r_led.duty_cycle = ramp
            while time.monotonic_ns() < start_ns + delay_ns:
                pass
        start_ns = time.monotonic_ns()
        while time.monotonic_ns() < start_ns + delay_ns * 4:
            pass
        for idx in range(len(RAMPUP) - 1, 0 - 1, -1):
            start_ns = time.monotonic_ns()
            ramp = RAMPUP[idx]
            for l_led, r_led in zip(left_leds, right_leds):
                l_led.duty_cycle = ramp
                r_led.duty_cycle = ramp
            while time.monotonic_ns() < start_ns + delay_ns:
                pass
        start_ns = time.monotonic_ns()
        while time.monotonic_ns() < start_ns + delay_ns * 8:
            pass


### TODO - could have different modes hereby
### would be nice to combine several buckets into one and perhaps use brightness to represent combination
### somehow
### and have decaying level markers at higher brightness?

def update_plot(left_spec_sig, right_spec_sig):
    bitmap.fill(0)

    mean_col_idx = RED
    peak_col_idx = BRI_RED
    for p_idx, st_freq in enumerate(range(1, PLOT_WIDTH * PLOT_MERGE_BINS + 1, PLOT_MERGE_BINS)):
        ### Get dB values
        db_vals = np.interp(left_spec_sig[st_freq:st_freq+PLOT_MERGE_BINS], sigtodb_interp_x, sigtodb_interp_y)
        ### TODO - ponder the dB range shown.
        ### getting some noise on battery power
        ### and not getting close to 0dB (max)
        clipped_levels = np.clip(db_vals + PLOT_HEIGHT - 1,
                                 -1.5,
                                 PLOT_HEIGHT - 0.51)
        mean_level = round(np.mean(clipped_levels))
        peak_level = round(np.max(clipped_levels))

        if mean_level >= 0:
            bitmaptools.draw_line(bitmap,
                                  p_idx, 0, p_idx, mean_level,
                                  mean_col_idx)
            if peak_level > mean_level:
                bitmaptools.draw_line(bitmap,
                                      p_idx, mean_level + 1, p_idx, peak_level,
                                      peak_col_idx)

    display.refresh()


def cls():
    bitmap.fill(BLACK)
    display.refresh()

def flash_leds(duration=1, deinit=False):
    all_leds = left_leds + right_leds

    for led in all_leds:
        led.duty_cycle = 65535

    time.sleep(duration)

    for led in all_leds:
        led.duty_cycle = 0
        if deinit:
            led.deinit()


def shutdown():
    """An attempt at quiescing the microcontroller to reduce interference."""

    if adcbufin:
        ### This might sometimes be failing to deinit() and getting stuck
        adcbufin.deinit()

    time.sleep(0.2)

    left_touch.deinit()
    right_touch.deinit()

    time.sleep(0.2)

    if display:
        cls()
        display.root_group = None
        display.refresh()

    supervisor.set_next_code_file("off.py")
    supervisor.reload()


def shutdown_alarm_based():
    """An attempt at quiescing the microcontroller to reduce interference."""
    long_time_s = 7 * 86400

    for led in left_leds + right_leds:
        led.duty_cycle = 65535

    time.sleep(5)

    for led in left_leds + right_leds:
        led.duty_cycle = 0
        ###led.deinit()  experiment on waveshare

    time.sleep(5)

    if adcbufin:
        adcbufin.deinit()

    time.sleep(5)

    ### No obvious difference for pull-down input
    ### trying harsher output 0V
    la = digitalio.DigitalInOut(LEFT_AUDIO_PIN)
    la.pull = digitalio.Pull.UP
    ra = digitalio.DigitalInOut(RIGHT_AUDIO_PIN)
    ra.pull = digitalio.Pull.UP

    time.sleep(5)

    la.switch_to_output(True)
    ra.switch_to_output(False)

    time.sleep(5)

    if display:
        ### Both 0 and 0.01 cause a lot of noise on the Waveshare board!!
        ### display backlight is at 50kHz PWM
        display.brightness = 0
        ##display.brightness = 0.01

    time.sleep(5)

    if display:
        cls()
        display.root_group = None
        display.refresh()

    time.sleep(5)

    gc.collect()
    try:
        time_alarm = alarm.time.TimeAlarm(monotonic_time=time.monotonic() + long_time_s)
        alarm.light_sleep_until_alarms(time_alarm)
        ### Deep sleep on the Waveshare frees up GP25 and an external pull up
        ### then lights up the display wasting battery power
        ##alarm.exit_and_deep_sleep_until_alarms(time_alarm)
    except NameError:
        time.sleep(long_time_s)


d_print(1, "A pause to allow for control-c before analogbufio use")
time.sleep(3)
if display:
    show_instructions(12)  ### extra 12s pause
else:
    time.sleep(12)


### This maps 0 to 16777216 (2^(12*2)) to -999999 (for -Inf) to 0
MAX_FFT_VALUE = 16777216
sigtodb_interp_y = np.array([-999999] + list(range(-100, 0 + 1)))
sigtodb_interp_x = np.array([MAX_FFT_VALUE * 10**(db / 20) for db in sigtodb_interp_y])


LED_ANIMS = (led_anim1, led_anim2)
led_anim_idx = 0
led_anim_fn = LED_ANIMS[led_anim_idx]

### CircuitPython can only sample one ADC pin at the moment with analogbufio
### https://forums.adafruit.com/viewtopic.php?t=225420
adcbufin = analogbufio.BufferedIn(LEFT_AUDIO_PIN, sample_rate=AUDIO_RATE)
##adc_buf = np.zeros(SAMPLE_BUFLEN, dtype=np.int16)  ### readinto doesn't like ulab
gc.collect()
adc_buf = array.array("H", [0]) * SAMPLE_BUFLEN
adc_npbuf = np.zeros(SAMPLE_BUFLEN, dtype=np.uint16)
if CONTINUOUS_ADC:
    adcbufin.readinto(adc_buf, loop=True)


while True:
    gc.collect()  ### TODO - put this into a wait loop with sleep
    if CONTINUOUS_ADC:
        ### Wait for a buffer load
        time.sleep(SAMPLE_BUFLEN / AUDIO_RATE)
    else:
        adcbufin.readinto(adc_buf)   ### this blocks
    adc_npbuf[:] = adc_buf   ### this should not allocate but it appears to

    ### For 8192 uint16 input this takes 567ms at 125 MHz on Pi Pic
    ### For 4096 uint16 input this takes 261ms at 125 MHz on Pi Pico
    ### For 4096 uint16 input this takes 9ms at default MHz on Waveshare RP2350
    start_spec_ns = time.monotonic_ns()
    fftmag = ulab.utils.spectrogram(adc_npbuf)
    end_spec_ns = time.monotonic_ns()
    ### Waveshare on batteries seems to have some noise at higher frequencies
    ### so only inspect the lower ones including mains hum
    lf_mean_val = np.sum(fftmag[1:LEDTRIG_UPPER_FFT_IDX]) / LEDTRIG_UPPER_FFT_IDX
    lf_max_val = np.max(fftmag[1:LEDTRIG_UPPER_FFT_IDX])
    if debug >= 3:
        d_print(3,
                (end_spec_ns - start_spec_ns) * 1e-6, lf_mean_val, lf_max_val, "|",
            [round(fftmag[idx]) for idx in range(0, 19)])
    if lf_max_val >= 9_000:
        anim_speed = lf_max_val / 7000
        led_anim_fn(speed=anim_speed)
    if display:
        update_plot(fftmag, None)
    del fftmag  ### Need the memory back from this large array

    d_print(2, f"LV={left_touch.last_value}  HI={left_touch.level_hi}  PT={left_touch.press_threshold}  LO={left_touch.level_lo}")
    if left_touch.was_pressed():
        flash_leds()
        led_anim_idx = (led_anim_idx + 1) % len(LED_ANIMS)
        led_anim_fn = LED_ANIMS[led_anim_idx]
        ### the pause from flash_leds() and this while loop is a workaround
        ### for lack of debounce in CapTouch - TODO improve this
        while left_touch.was_pressed():
            pass

    if right_touch.was_pressed():
        flash_leds()
        shutdown()
