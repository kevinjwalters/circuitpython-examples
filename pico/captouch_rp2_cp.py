# SPDX-FileCopyrightText: 2021,2025,2026 James Brown, Kevin J. Walters
#
# SPDX-License-Identifier: MIT

# This is https://github.com/AncientJames/jtouch/blob/main/jtouch.py
# with a few tweaks and asyncio Pushbutton compatibility
# And then converted to CircuitPython
# See https://github.com/gurgleapps/Gurgle-Apps-Word-Clock/issues/11


import array
##import time     ### for debugging TODO REMOVE

##import board
##import digitalio
import rp2pio

from adafruit_pioasm import Program


_U32MAX = const((1 << 32) - 1)


### CircuitPython and MicroPython needs + to concatenate more than one f string
### https://github.com/micropython/micropython/issues/7786
### https://docs.micropython.org/en/latest/genrst/core_language.html#f-strings-don-t-support-concatenation-with-adjacent-literals-if-the-adjacent-literals-contain-braces
capsense = """
.program capsense
    ; set y to the sample period count
    ; 1048576 8.4ns at 125MHz (and 7.0ns at 150MHz)
    ; 19 * 2^15 = 622592 repeats at about 2 cycles at 125MHz = 9.96ms
    mov isr null
    set y CAP_LOOP_MANTISSA
    in y 5
    in null CAP_LOOP_EXPONENT
    mov y isr

    ; clear the counter
    mov x ~ null

resample:
    ; set pin to input...
    set pindirs 0

busy:
    ; ...and wait for it to pull high
    jmp pin high
    jmp y--  busy
    jmp done

high:
    ; set pin to output and pull low
    set pindirs 1
    set pins 0

    ; while that's going on, count the time spent outside of the busy loop
    jmp y-- dec1
    jmp done
dec1:
    jmp y-- dec2
    jmp done
dec2:
    jmp y-- dec3
    jmp done
dec3:
    jmp y-- dec4
    jmp done
dec4:
    jmp y-- dec5
    jmp done
dec5:

    ; count this cycle and repeat
    jmp x-- resample

done:
    ; time's up - push the count
    mov isr x
    push noblock
"""

class TouchPad:
    """A PIO-based capacitive touch object with boolean and continuous values.

    :param Pin pin: The GPIO pin from board.
    :param int sm_num: Optional PIO state machine number.
    :param bool calibrate_now: Perform an immediate pad calibration. Touch pad must not be used during calibration. Default True.
    :param int noise_threshold: The minimum noise threshold. Default 100.
    :param int press_threshold: The count value which indicates a touch or None for 3% of untouched value. Default None.
    :param int press_range: A fixed count range for the continuous scale or None for auto-ranging. Default None.
    :param int warmup: the number of update calls to use to calibrate the touch pad before it's ready for use. Default 20.
    """

    FIFO_LEN = 4 * 2  # RX FIFO is joined with TX FIFO to enlarge it
    NOISE_MULTIPLIER = 5
    CAP_LOOP_MANTISSA = 19
    CAP_LOOP_EXPONENT = 15

    pio_program = {}
    next_sm = 0

    def __init__(self, pin, sm_num=None, calibrate_now=True,
                 *,
                 frequency=125_000_000,
                 levels=None,
                 noise_threshold=100,
                 press_threshold=None,
                 press_range=None,
                 duration=CAP_LOOP_MANTISSA,
                 warmup=20):
        self.warmup = warmup
        self.noise_threshold = noise_threshold
        self.frequency = frequency  # Does not have to divide into cpu clock
        self.pin = pin

        self._program = self.pio_program.get(duration)
        if self._program is None:
            self._program = Program(capsense.replace("CAP_LOOP_MANTISSA", str(duration)).replace("CAP_LOOP_EXPONENT", str(self.CAP_LOOP_EXPONENT)))
            self.pio_program[duration] = self._program
        self.cap_loop_count = duration * 2**self.CAP_LOOP_EXPONENT
        self.est_s = self.cap_loop_count * 2 / self.frequency
        # Bare Pi Pico ratio is 22.9:1, Pi Pico 2 W with 6cm wire 26.5
        self.est_hi = round(self.cap_loop_count) // 24
        # 3% of 24000 count is 800
        self.press_threshold = round(0.03 * self.est_hi) if press_threshold is None else press_threshold
        self.press_range = press_range
        self._was_pressed = False

        self.level = 0.0
        self.last_value = 0
        if levels is None:
            self.level_lo = _U32MAX
            self.level_hi = 0
        else:
            self.level_lo, self.level_hi = levels

        self.warmup_values = [0] * self.warmup
        self.warmup_level_lo = _U32MAX
        self.warmup_level_hi = 0

        self.sm_num = sm_num
        if self.sm_num is None:
            self.sm_num = self.next_sm
            self.next_sm += 1

        ### CircuitPython auto joins FIFOs if one isn't in use
        ### pull_in_pin_up silently does nothing without first_in_pin set
        ### in_shift_right=False is needed to move data into LSB
        ### of ISR - MicroPython appears to have this as the default
        ### CircuitPython doesn't like an pin with initial output and pullup/pulldown
        ### "ValueError: pull masks conflict with direction masks"
        ### initial_set_pin_direction=0b0 deals with this
        self.state_machine = rp2pio.StateMachine(self._program.assembled,
                                                 frequency=self.frequency,
                                                 jmp_pin=pin,
                                                 first_set_pin=pin,
                                                 initial_set_pin_state=0b0,
                                                 initial_set_pin_direction=0b0,
                                                 first_in_pin=pin,
                                                 pull_in_pin_up=0b1,
                                                 in_shift_right=False,
                                                 **self._program.pio_kwargs)
        if calibrate_now:
            while self.warmup > 0:
                ##t1 = time.monotonic_ns()
                self.update(True)
                ##t2 = time.monotonic_ns()
                ##print("UPDATE", (t2-t1)/1e9)


    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.state_machine.deinit()

    def _smgetlast(self):
        """This is an approximation as it is unclear how to do a
           simple blocking read in CircuitPython."""
        while (fifo_cnt := self.state_machine.in_waiting) == 0:
            pass

        words = array.array("L", [999_999] * fifo_cnt)
        ##t1 = time.monotonic_ns()
        rv = self.state_machine.readinto(words)
        #rv = self.state_machine.background_read(once=one_word)   ### not in 9.1.4
        ##t2 = time.monotonic_ns()
        self.state_machine.clear_rxfifo()  ### minor race condition here
        ##print("READINTO", rv, words, (t2 - t1) / 1e9)
        return words[-1]

    def _smget(self):
        """This is an approximation as it is unclear how to do a
           simple blocking read in CircuitPython."""
        while (fifo_cnt := self.state_machine.in_waiting) == 0:
            pass

        words = array.array("L", [999_999] * 1)
        ##t1 = time.monotonic_ns()
        rv = self.state_machine.readinto(words)
        #rv = self.state_machine.background_read(once=one_word)   ### not in 9.1.4
        ##t2 = time.monotonic_ns()
        ##self.state_machine.clear_rxfifo()  ### minor race condition here
        ##print("READINTO", rv, words, (t2 - t1) / 1e9)
        return words[0]

    def _set_levels(self, new_raw_value):
        press_range = self.press_range
        if self.warmup > 0:
            self.warmup -= 1
            self.warmup_values[self.warmup] = new_raw_value
            ##self.warmup_level_lo = min(new_raw_value, self.warmup_level_lo)
            ##self.warmup_level_hi = max(new_raw_value, self.warmup_level_hi)
            if self.warmup == 0:
                self.warmup_values.sort()
                self.warmup_level_lo = self.warmup_values[len(self.warmup_values) // 10]
                self.warmup_level_hi = self.warmup_values[-1 - len(self.warmup_values) // 10]
                self.noise_threshold = max(self.noise_threshold,
                                           self.NOISE_MULTIPLIER * (self.warmup_level_hi - self.warmup_level_lo))
                self.level_hi = self.warmup_level_hi
                if press_range is None:
                    self.level_lo = min(self.warmup_level_lo, self.warmup_level_hi - self.press_threshold)
                else:
                    self.level_lo = self.warmup_level_hi - press_range
        else:
            decrease = self.level_hi - new_raw_value
            level_range = self.level_hi - self.level_lo
            if decrease > self.press_threshold:
                # If range tracking is enabled then slowly follow any outliers
                if press_range is None and new_raw_value < self.level_hi - level_range * 0.80:
                    self.level_lo = (7 * self.level_lo + new_raw_value) / 8.0
            else:
                # Very slowly follow any drift in untouched
                # or lightly touched values hoping the latter is rare
                self.level_hi = (511 * self.level_hi + new_raw_value) / 512.0
                if press_range is not None:
                    self.level_lo = self.level_hi - press_range

            self.level = min(1.0,
                             max(0.0,
                                 decrease / level_range)) if decrease > self.noise_threshold else 0.0

    def active(self, active):
        if active:
            self.state_machine.restart()
        else:
            self.state_machine.stop()

    def deinit(self):
        self.state_machine.deinit()

    def update(self, wait=False):
        fifo_cnt = self.state_machine.in_waiting
        ##print("FC", fifo_cnt)
        if fifo_cnt > 0 or wait:
            values_to_read = fifo_cnt
            if fifo_cnt == 0 or values_to_read == self.FIFO_LEN:
                values_to_read += 1

            for _ in range(values_to_read):
                raw_value = _U32MAX - self._smget()
                self._set_levels(raw_value)
                self._was_pressed = self._was_pressed or raw_value < self.level_hi - self.press_threshold
                self.last_value = raw_value

    def is_pressed(self):
        self.update()
        return self.last_value < self.level_hi - self.press_threshold

    def was_pressed(self):
        self.update()
        pressed_recently = self._was_pressed
        self._was_pressed = False   ### reset value
        return pressed_recently

    def __call__(self):
        """This is intended for use with the asyncio primitive Pushbutton."""
        self.update(True)
        return self.last_value < self.level_hi - self.press_threshold
