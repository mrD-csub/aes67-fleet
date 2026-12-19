# Media clock sketch: CS2600 fed by a PTP-timed GPIO pulse

Status: design sketch, 2026-12-19. Nothing built or tested. Figures marked
"datasheet" come from Cirrus DS1346F1 (CS2600); everything else is reasoning to
be proven on a bench node.

## Why

The DAC (PCM5122 board, no crystal) runs from the Pi's I2S clocks, so every
node's audio clock drifts against PTP by -4 to -18 ppm and `aes67-bridge`
resamples to keep up. A hardware media
clock would lock the DAC to PTP and retire the resampler. The planned route
(i210 SDP pin at 8 kHz into a PLL) is blocked: no M.2 I210 card brings the SDP
pins out.

This design gets a PTP-locked reference without any timing pin: a real-time
thread on the node toggles an ordinary GPIO on a grid of PTP time, and the
CS2600's very narrow loop filters out the thread's timing jitter.

## Signal chain

```
 PTP grandmaster
      |  (eth1, hardware timestamps)
 ptp4l: i210 PHC locked to GM
      |  chrony refclock PHC (system clock within ~36 ns RMS of PTP, Node A 12-19)
 CLOCK_REALTIME
      |  RT thread: clock_nanosleep(ABSTIME) to each 1 ms boundary, short pulse
 GPIO17 (header pin 11), 1 kHz, a few us of wakeup jitter
      |
 CS2600 CLK_IN  --> digital FLL, bandwidth ~1 Hz (rejects jitter above it)
      |              analog fractional-N PLL, clocked by a crystal
      |
 CLK_OUT 24.576 MHz --> PCM5122 MCK
 BCLK_OUT 3.072 MHz --> PCM5122 BCK  and  Pi GPIO18 (PCM_CLK, Pi as clock consumer)
 FSYNC_OUT 48 kHz   --> PCM5122 WSEL and  Pi GPIO19 (PCM_FS)
                        Pi GPIO21 (PCM_DOUT) --> PCM5122 DIN (unchanged)
```

All three audio clocks come from the CS2600, so the DAC and the Pi's I2S both
follow PTP. The DAC can stay in its hardware mode (no I2C to the DAC needed):
it is a clock consumer and accepts MCK, BCK and WSEL as inputs.

## Choices

**Pulse rate: 1 kHz.**
- CLK_IN range is 150 Hz to 30 MHz (datasheet).
- 24.576 MHz / 1 kHz = 24 576, an exact integer. That is above the ~4096 limit
  of the high-resolution 12.20 ratio format, so it needs the 20.12 format. Its
  244 ppm resolution does not matter for an exact integer.
- 1 kHz means one wakeup per millisecond: cheap on an isolated core. (8 kHz
  would fit 12.20 at ratio 3072 but costs 8000 wakeups/s for no gain.)
- The 1 ms grid is aligned to PTP time (edges at whole milliseconds of
  CLOCK_REALTIME), so every node's pulses line up, and so should their clocks.

**Jitter budget (estimate).** Wakeup jitter on the isolated cores was at most
41 us (cyclictest, 12-10), typically a few us. With a 1 Hz loop the CS2600
effectively averages about 1000 edges, so random wakeup jitter of 5 us RMS
leaves roughly 5 / sqrt(1000) = 0.16 us of slow wander. That is below 1 Hz
(not audible jitter), and under 1% of one audio frame (20.8 us), which the
bridge's buffer absorbs. One 41 us outlier moves the output by about 0.04 us.
Audible jitter is then set by the crystal and the analog PLL: datasheet 18 ps RMS
period jitter, 21 ps RMS (70 max) baseband TIE per AES-12id, at 24.576 MHz with
an external 12 MHz reference.

**Reference: a real crystal, not the internal oscillator.** The internal
oscillator is about 3x worse (datasheet: 170 vs 21 ps RMS baseband TIE). A
12.288 or 24.576 MHz crystal is within the 8-50 MHz crystal range.

**Mode: Smart Multiplier Mode.** The CS2600 starts in Synthesizer Mode from the
crystal, so there is a clock at boot before the pulse thread runs, then makes a
glitchless switch to Multiplier Mode when CLK_IN appears. If the pulses stop,
holdover keeps the output running (datasheet 4.3.3, 4.4.2).

**GPIO: GPIO17, header pin 11.** Free on Node A (input, pull-down). Not used by
I2S (18, 19, 21) or I2C (2, 3).

**CPU: CPU1, SCHED_FIFO 80.** Shares the isolated core with the bridge
(FIFO 70); the pulse thread runs for a couple of us per ms, above the bridge.

**Configuration: I2C at boot.** CS2600 on the i2c_arm bus (GPIO2/3, header pins
3/5), written by a oneshot unit before the audio stack starts. Its I2C uses
16-bit register addresses and 16-bit data (datasheet). Hardware Control Mode
(config pins) or its OTP memory could replace this later; the register map
still needs reading for the exact fields (PLL_MODE_SEL, S/M_RATIO_SEL,
RATIO_CFG, RATIOn, FLL bandwidth, BCLK/FSYNC dividers).

## The pulse thread (sketch, untested)

```c
// cs2600-pulse: 1 kHz pulse on GPIO17 at whole milliseconds of CLOCK_REALTIME.
// Run on CPU1 at SCHED_FIFO 80, memory locked.
#include <fcntl.h>
#include <sched.h>
#include <stdint.h>
#include <sys/mman.h>
#include <time.h>

#define GPIO 17
#define GPFSEL1 (0x04 / 4)
#define GPSET0  (0x1c / 4)
#define GPCLR0  (0x28 / 4)

int main(void) {
    int fd = open("/dev/gpiomem", O_RDWR | O_SYNC);
    volatile uint32_t *g = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    g[GPFSEL1] = (g[GPFSEL1] & ~(7u << 21)) | (1u << 21);   // GPIO17 = output
    mlockall(MCL_CURRENT | MCL_FUTURE);
    struct sched_param sp = {.sched_priority = 80};
    sched_setscheduler(0, SCHED_FIFO, &sp);

    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_nsec = (t.tv_nsec / 1000000 + 1) * 1000000;        // next whole ms
    for (;;) {
        if (t.tv_nsec >= 1000000000) { t.tv_sec++; t.tv_nsec -= 1000000000; }
        clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &t, 0);
        g[GPSET0] = 1u << GPIO;                              // rising edge = the timestamp
        struct timespec a, b;                                // hold ~2 us (CS2600 needs >= 2 SYSCLK periods)
        clock_gettime(CLOCK_MONOTONIC, &a);
        do clock_gettime(CLOCK_MONOTONIC, &b);
        while ((b.tv_sec - a.tv_sec) * 1000000000L + (b.tv_nsec - a.tv_nsec) < 2000);
        g[GPCLR0] = 1u << GPIO;
        t.tv_nsec += 1000000;
    }
}
```

To add before real use: log the wakeup lateness (now minus target) as a
histogram, skip rather than burst after a long stall, and handle a leap second
(CLOCK_TAI if chrony provides the TAI offset).

## Pi side

The Pi's I2S must take its bit and frame clocks from outside. That needs a
device-tree overlay with a simple-audio-card where the codec side is the bit
and frame clock master (the stock `hifiberry-dac` overlay makes the Pi the
master). The ALSA card name may change, which touches the bridge's `-P` device
and `provision.sh`.

`aes67-bridge` can stay as it is at first: with both ends paced by PTP, its
resample ratio should settle near 0 ppm instead of -4 to -18 ppm. That reading
is the first proof the clock is locked. Later the resampler can be bypassed.

## Bench plan (one node)

1. **Thread alone, no CS2600:** run cs2600-pulse, record wakeup lateness for
   an hour under normal load. Expect a few us typical, tens of us worst case.
2. **CS2600 on the crystal (Synthesizer Mode):** check 24.576 MHz on a scope or
   counter, and the BCLK/FSYNC ratios.
3. **Lock to the pulses (Multiplier Mode, FLL ~1 Hz):** confirm lock, then pull
   the GPIO wire and confirm holdover with no glitch.
4. **Pi as I2S clock consumer:** new overlay, bridge playing. Pass: bridge
   ratio within about +-0.1 ppm of 0, DAC fill steady over hours, 0 xruns.
5. **Two nodes:** both locked; record both outputs with the ULN-2 and check
   they hold a fixed offset (no drift) over 10 min.
6. **Audio jitter:** play a J-test tone, record, and compare the FFT skirts and
   spurs against a crystal-clocked node.

## Open questions

- Does Multiplier Mode keep long-term phase lock to CLK_IN, or only frequency
  lock? The datasheet's +-0.5 UI CLK_IN-to-FSYNC phase alignment suggests
  phase lock. Step 4 settles it (any slow drift shows as a creeping DAC fill).
- Lowest FLL bandwidth and how it is set (the datasheet's figures show 1 Hz and
  2048 Hz examples). Register map not read yet.
- Does the FLL cope with us-level jitter on a 1 kHz input as cleanly as the
  datasheet's "noisy clock reference" wording suggests? Steps 3-4 and 6.
- Eval hardware: Cirrus's CDB-CLOCKING kit supports the CS2600 but costs about
  $700 (motherboard plus daughter card). Decided 12-19: our own breakout, see
  `cs2600-clock-board-bom.md`.
- Where the CS2600, crystal and short clock wires sit relative to the DAC board.
