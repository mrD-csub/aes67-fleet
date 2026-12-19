// aes67-bridge: fixed-latency RAVENNA (AES67) capture -> I2S DAC playback bridge.
//
// One realtime thread wakes on every RAVENNA TIC (32 frames), reads the new
// frames and runs them through a polyphase windowed-sinc resampler. It writes
// the output to the DAC as soon as the filter has enough lookahead.
// A PI loop nudges the resample ratio (a few ppm) so that
//
//     latency = hw capture position - input position of the frame at the DAC
//
// stays at a fixed number of frames. That latency is set at start-up and does
// not depend on restart timing, so every node running the same settings plays
// with the same delay behind the RAVENNA sink.

#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <errno.h>
#include <getopt.h>
#include <math.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

#define RATE 48000
#define RING 8192 /* input ring, frames, power of two */
#define NPH 512   /* resampler phases */
#define MAXT 64

static const char *cap_dev = "hw:RAVENNA";
static const char *play_dev = "hw:sndrpihifiberry";
static int cap_ch = 2, ch_l = 0, ch_r = 1;
static int target = 80;      /* total latency, frames */
static int taps = 32;
static double gain_db = 0.0;
static int rt_prio = 0, cpu = -1;
static int stats_sec = 10;
/* RAVENNA delivers capture in 32-frame TICs, but at 48 kHz it only accepts
 * periods of 48..192 and alsa-lib raises avail_min to the period, so blocking
 * on capture wakes every other TIC. Instead we wake on our own timer every
 * poll_us and check the hardware pointer. Keep the capture ring a whole number
 * of TICs so the driver wraps cleanly. */
static int cap_period = 64, play_period = 32, play_buffer = 512;
static int poll_us = 167;
#define FIFO_ROOM 48 /* frames written beyond the prefill before start (DMA FIFO gulp is ~40) */
static double tau_lock = 1.0, tau_run = 4.0; /* PI time constants, s */

static volatile sig_atomic_t stop;
static void on_sig(int s) { (void)s; stop = 1; }

static double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

/* ---------------- resampler ---------------- */
static float *htab; /* (NPH+1) * taps */
static float ring[RING][2];

static double bessel_i0(double x) {
    double s = 1, t = 1;
    for (int k = 1; k < 50; k++) {
        t *= (x / (2 * k)) * (x / (2 * k));
        s += t;
        if (t < 1e-12 * s) break;
    }
    return s;
}

static void build_table(void) {
    const double beta = getenv("BR_BETA") ? atof(getenv("BR_BETA")) : 8.0, fc = getenv("BR_FC") ? atof(getenv("BR_FC")) : 0.97; /* cutoff as a fraction of Nyquist */
    int half = taps / 2;
    htab = calloc((size_t)(NPH + 1) * taps, sizeof(float));
    for (int p = 0; p <= NPH; p++) {
        double f = (double)p / NPH, sum = 0, h[MAXT];
        for (int k = 0; k < taps; k++) {
            double t = k - (half - 1) - f; /* distance from output point */
            double u = t / half;
            double w = (fabs(u) <= 1) ? bessel_i0(beta * sqrt(1 - u * u)) / bessel_i0(beta) : 0;
            double s = (t == 0) ? 1 : sin(M_PI * fc * t) / (M_PI * fc * t);
            h[k] = s * w;
            sum += h[k];
        }
        for (int k = 0; k < taps; k++) htab[p * taps + k] = (float)(h[k] / sum);
    }
}

/* Interpolate the ring at absolute input position x (needs x-(half-1) .. x+half). */
static inline void interp(double x, float *l, float *r) {
    int64_t i = (int64_t)floor(x);
    double fr = (x - i) * NPH;
    int p = (int)fr;
    float a = (float)(fr - p);
    const float *h0 = htab + p * taps, *h1 = h0 + taps;
    int64_t base = i - (taps / 2 - 1);
    float sl = 0, sr = 0;
    for (int k = 0; k < taps; k++) {
        float c = h0[k] + a * (h1[k] - h0[k]);
        const float *s = ring[(base + k) & (RING - 1)];
        sl += c * s[0];
        sr += c * s[1];
    }
    *l = sl;
    *r = sr;
}

static int resampler_selftest(void) {
    build_table();
    const double freqs[] = {100, 1000, 5000, 10000, 15000, 18000, 20000};
    const double ratios[] = {1.0, 1.0001, 0.9999, 1.0005};
    printf("resampler self-test, %d taps: error vs ideal sine, dB re full scale\n", taps);
    printf("%8s", "Hz");
    for (unsigned q = 0; q < 4; q++) printf("  ratio %.4f", ratios[q]);
    printf("\n");
    for (unsigned fi = 0; fi < sizeof freqs / sizeof *freqs; fi++) {
        printf("%8.0f", freqs[fi]);
        for (unsigned q = 0; q < 4; q++) {
            double w = 2 * M_PI * freqs[fi] / RATE;
            for (int n = 0; n < RING; n++) ring[n][0] = ring[n][1] = (float)(0.5 * sin(w * n));
            double x = 1000.3, err = 0;
            int cnt = 0;
            while (x + taps < RING - 10) {
                float l, r;
                interp(x, &l, &r);
                double e = l - 0.5 * sin(w * x);
                err += e * e;
                cnt++;
                x += ratios[q];
            }
            printf("  %12.1f", 10 * log10(err / cnt / 0.125 + 1e-30) + 20 * log10(0.5));
        }
        printf("\n");
    }
    return 0;
}

/* ---------------- ALSA ---------------- */
static snd_pcm_t *cap, *play;
static int32_t *cbuf, *pbuf;

static int set_hw(snd_pcm_t *h, snd_pcm_access_t acc, int ch, int *period, int *buffer) {
    snd_pcm_hw_params_t *hw;
    snd_pcm_hw_params_alloca(&hw);
    int e;
    unsigned rate = RATE;
    snd_pcm_uframes_t per = *period, buf = *buffer;
    if ((e = snd_pcm_hw_params_any(h, hw)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_access(h, hw, acc)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_format(h, hw, SND_PCM_FORMAT_S32_LE)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_channels(h, hw, ch)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_rate(h, hw, rate, 0)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_period_size_near(h, hw, &per, 0)) < 0) return e;
    if ((e = snd_pcm_hw_params_set_buffer_size_near(h, hw, &buf)) < 0) return e;
    if ((e = snd_pcm_hw_params(h, hw)) < 0) return e;
    *period = per;
    *buffer = buf;
    return 0;
}

static int set_sw(snd_pcm_t *h, int avail_min, int buffer) {
    snd_pcm_sw_params_t *sw;
    snd_pcm_sw_params_alloca(&sw);
    snd_pcm_sw_params_current(h, sw);
    snd_pcm_sw_params_set_avail_min(h, sw, avail_min);
    snd_pcm_uframes_t boundary;
    snd_pcm_sw_params_get_boundary(sw, &boundary);
    snd_pcm_sw_params_set_start_threshold(h, sw, boundary); /* manual start */
    snd_pcm_sw_params_set_stop_threshold(h, sw, buffer);
    return snd_pcm_sw_params(h, sw);
}

static int open_devices(void) {
    int e, cb = 1024;
    if (getenv("BR_CAP_PERIOD")) cap_period = atoi(getenv("BR_CAP_PERIOD"));
    if ((e = snd_pcm_open(&cap, cap_dev, SND_PCM_STREAM_CAPTURE, 0)) < 0) {
        fprintf(stderr, "capture open %s: %s\n", cap_dev, snd_strerror(e));
        return e;
    }
    if ((e = snd_pcm_open(&play, play_dev, SND_PCM_STREAM_PLAYBACK, 0)) < 0) {
        fprintf(stderr, "playback open %s: %s\n", play_dev, snd_strerror(e));
        return e;
    }
    if ((e = set_hw(cap, SND_PCM_ACCESS_MMAP_INTERLEAVED, cap_ch, &cap_period, &cb)) < 0) {
        fprintf(stderr, "capture hw params: %s\n", snd_strerror(e));
        return e;
    }
    if ((e = set_hw(play, SND_PCM_ACCESS_RW_INTERLEAVED, 2, &play_period, &play_buffer)) < 0) {
        fprintf(stderr, "playback hw params: %s\n", snd_strerror(e));
        return e;
    }
    if ((e = set_sw(cap, cap_period, cb)) < 0 || (e = set_sw(play, play_period, play_buffer)) < 0) {
        fprintf(stderr, "sw params: %s\n", snd_strerror(e));
        return e;
    }
    cbuf = calloc((size_t)cb * cap_ch, sizeof(int32_t));
    pbuf = calloc((size_t)play_buffer * 2, sizeof(int32_t));
    printf("capture %s: %d ch, period %d, buffer %d | playback %s: period %d, buffer %d\n", cap_dev,
           cap_ch, cap_period, cb, play_dev, play_period, play_buffer);
    return 0;
}

/* ---------------- bridge state ---------------- */
static int64_t C;      /* frames read from capture (absolute) */
static double x;       /* input position of the next output frame */
static double ratio;   /* input frames per output frame */
static double integ, ef;
static double t_start;
static int debug_left;
static int fifo_frames; /* DMA prefetch measured at the last start */

static struct timespec next_tick;
static void tick_reset(void) { clock_gettime(CLOCK_MONOTONIC, &next_tick); }
static void tick_wait(void) {
    struct timespec now;
    next_tick.tv_nsec += poll_us * 1000L;
    while (next_tick.tv_nsec >= 1000000000L) { next_tick.tv_nsec -= 1000000000L; next_tick.tv_sec++; }
    clock_gettime(CLOCK_MONOTONIC, &now);
    double late = (now.tv_sec - next_tick.tv_sec) + (now.tv_nsec - next_tick.tv_nsec) * 1e-9;
    if (late > 2e-6 * poll_us) { next_tick = now; return; } /* fell behind: resync, no sleep */
    clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next_tick, NULL);
}

static int read_capture(void) {
    for (;;) {
        snd_pcm_sframes_t av = snd_pcm_avail(cap); /* hwsync: fresh TIC position */
        if (av < 0) return (int)av;
        if (av == 0) return 0;
        snd_pcm_sframes_t n = snd_pcm_mmap_readi(cap, cbuf, av > 1024 ? 1024 : av);
        if (n < 0) return (int)n;
        for (snd_pcm_sframes_t k = 0; k < n; k++) {
            float *d = ring[(C + k) & (RING - 1)];
            d[0] = cbuf[k * cap_ch + ch_l] * (1.0f / 2147483648.0f);
            d[1] = cbuf[k * cap_ch + ch_r] * (1.0f / 2147483648.0f);
        }
        C += n;
    }
}

/* (Re)start both streams and anchor the latency at the target. */
static int start_streams(void) {
    int e;
    snd_pcm_drop(play);
    snd_pcm_drop(cap);
    if ((e = snd_pcm_prepare(cap)) < 0 || (e = snd_pcm_prepare(play)) < 0) return e;
    if ((e = snd_pcm_start(cap)) < 0) return e;
    int64_t c0 = C;
    double t0 = now_s();
    tick_reset();
    while (C - c0 < taps + 64) { /* let the ring hold a full filter's worth */
        if (stop || now_s() - t0 > 0.5) return -EIO;
        tick_wait();
        if ((e = read_capture()) < 0) return e;
    }
    int half = taps / 2;
    x = (double)(C - 1 - half);   /* newest position with full lookahead */
    int prefill = target - 1 - half; /* silence that stands in for the latency */
    /* The I2S DMA pulls ~40 frames into its FIFO at start; those no longer count
     * in the ALSA delay. Write the prefill plus room for that gulp BEFORE starting,
     * so a small prefill (small -D) is not drained to an underrun before we can top
     * up; then trim (rewind) or top up so the counted fill matches the prefill. */
    int extra = FIFO_ROOM;
    if (prefill + extra > play_buffer - play_period) extra = play_buffer - play_period - prefill;
    if (extra < 0) extra = 0;
    memset(pbuf, 0, (size_t)(prefill + extra) * 2 * sizeof(int32_t));
    if ((e = snd_pcm_writei(play, pbuf, prefill + extra)) < 0) return e;
    if ((e = snd_pcm_start(play)) < 0) return e;
    {
        struct timespec ts = {0, 300000};
        nanosleep(&ts, NULL);
        snd_pcm_sframes_t d = 0;
        if ((e = snd_pcm_delay(play, &d)) < 0) return e;
        fifo_frames = prefill + extra - (int)d;     /* frames the DMA took */
        int top = prefill - (int)d;
        if (top > 0) {
            memset(pbuf, 0, (size_t)top * 2 * sizeof(int32_t));
            if ((e = snd_pcm_writei(play, pbuf, top)) < 0) return e;
        } else if (top < 0) {
            snd_pcm_sframes_t rw = snd_pcm_rewindable(play);
            if (rw > -top) rw = -top;
            if (rw > 0 && (rw = snd_pcm_rewind(play, rw)) < 0) return (int)rw;
        }
    }
    ef = 0;
    t_start = now_s();
    if (getenv("BR_DEBUG")) {
        snd_pcm_sframes_t dd = -1;
        snd_pcm_delay(play, &dd);
        fprintf(stderr, "dbg start: prefill %d, dac delay right after start %ld\n", prefill, (long)dd);
        debug_left = 12;
    }
    return 0;
}

static void set_rt(void) {
    mlockall(MCL_CURRENT | MCL_FUTURE);
    if (cpu >= 0) {
        cpu_set_t s;
        CPU_ZERO(&s);
        CPU_SET(cpu, &s);
        if (sched_setaffinity(0, sizeof s, &s)) perror("sched_setaffinity");
    }
    if (rt_prio > 0) {
        struct sched_param sp = {.sched_priority = rt_prio};
        if (sched_setscheduler(0, SCHED_FIFO, &sp)) perror("sched_setscheduler");
    }
}

static void usage(void) {
    printf("usage: aes67-bridge [options]\n"
           "  -C dev     capture device (hw:RAVENNA)\n"
           "  -P dev     playback device (hw:sndrpihifiberry)\n"
           "  -n N       capture channels to open (2)\n"
           "  -L i -R i  capture channel for left/right (0/1)\n"
           "  -D frames  total latency target, capture -> DAC (80)\n"
           "  -t taps    resampler taps, even, <= %d (32)\n"
           "  -g dB      gain (0)\n"
           "  -p prio    SCHED_FIFO priority (none: leave to systemd)\n"
           "  -c cpu     pin to this CPU\n"
           "  -s sec     stats interval (10)\n"
           "  -B frames  playback buffer (512)\n"
           "  -w usec    capture poll interval (167 = 8 frames)\n"
           "  -T         resampler self-test and exit\n",
           MAXT);
}

int main(int argc, char **argv) {
    int o, selftest = 0;
    while ((o = getopt(argc, argv, "C:P:n:L:R:D:t:g:p:c:s:B:w:Th")) != -1) {
        switch (o) {
        case 'C': cap_dev = optarg; break;
        case 'P': play_dev = optarg; break;
        case 'n': cap_ch = atoi(optarg); break;
        case 'L': ch_l = atoi(optarg); break;
        case 'R': ch_r = atoi(optarg); break;
        case 'D': target = atoi(optarg); break;
        case 't': taps = atoi(optarg); break;
        case 'g': gain_db = atof(optarg); break;
        case 'p': rt_prio = atoi(optarg); break;
        case 'c': cpu = atoi(optarg); break;
        case 's': stats_sec = atoi(optarg); break;
        case 'B': play_buffer = atoi(optarg); break;
        case 'w': poll_us = atoi(optarg); break;
        case 'T': selftest = 1; break;
        default: usage(); return o == 'h' ? 0 : 2;
        }
    }
    if (taps < 4 || taps > MAXT || taps % 2) { fprintf(stderr, "bad -t\n"); return 2; }
    if (selftest) return resampler_selftest();
    if (ch_l >= cap_ch || ch_r >= cap_ch) { fprintf(stderr, "-L/-R must be < -n\n"); return 2; }
    if (target - 1 - taps / 2 < 8) { fprintf(stderr, "-D too small for %d taps\n", taps); return 2; }

    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    build_table();
    if (open_devices() < 0) return 1;
    if (target - 1 - taps / 2 > play_buffer - 64) { fprintf(stderr, "-D too large for buffer\n"); return 2; }
    set_rt();
    const float g = (float)pow(10, gain_db / 20);
    printf("target %d frames (%.3f ms), %d taps (%.3f ms filter delay), gain %.1f dB\n", target,
           target * 1000.0 / RATE, taps, (taps / 2 - 1) * 1000.0 / RATE, gain_db);

    ratio = 1.0;
    integ = 0;
    long xruns = 0;
    const char *where = "";
    int e;
    while (!stop && (e = start_streams()) < 0) {
        fprintf(stderr, "start: %s, retrying\n", snd_strerror(e));
        sleep(1);
    }

    /* stats */
    double st_t = now_s(), lat_sum = 0, lat_min = 1e9, lat_max = -1e9, gap_max = 0, last_wake = now_s();
    long st_n = 0, fill_min = 1 << 30;
    double t_prev = now_s(), prev_data = now_s();
    tick_reset();

    while (!stop) {
        tick_wait();
        int64_t c_before = C;
        if ((e = read_capture()) < 0) { where = "capture read"; goto recover; }
        double tw = now_s();
        if (C == c_before) { /* no new TIC yet */
            if (tw - last_wake > 0.1) { e = -EIO; where = "capture stalled (no data for 100 ms)"; goto recover; }
            continue;
        }
        if (tw - last_wake > gap_max) gap_max = tw - last_wake;
        last_wake = tw;
        if (debug_left > 0) {
            snd_pcm_sframes_t dd = -1;
            snd_pcm_delay(play, &dd);
            fprintf(stderr, "dbg t=%.3fms got %lld cap frames, dac delay before write %ld, state %d\n",
                    (tw - t_start) * 1000, (long long)(C - c_before), (long)dd, snd_pcm_state(play));
            debug_left--;
        }

        /* produce every output frame whose filter lookahead is available */
        int half = taps / 2, n = 0;
        while ((int64_t)floor(x) + half <= C - 1 && n < play_buffer) {
            float l, r;
            interp(x, &l, &r);
            l *= g;
            r *= g;
            l = l > 0.99999994f ? 0.99999994f : (l < -1.0f ? -1.0f : l);
            r = r > 0.99999994f ? 0.99999994f : (r < -1.0f ? -1.0f : r);
            pbuf[2 * n] = (int32_t)lrintf(l * 2147483520.0f);
            pbuf[2 * n + 1] = (int32_t)lrintf(r * 2147483520.0f);
            n++;
            x += ratio;
        }
        if (n > 0) {
            snd_pcm_sframes_t w = snd_pcm_writei(play, pbuf, n);
            if (w < 0) { e = (int)w; where = "playback write"; goto recover; }
        }

        /* measure latency: hw capture position - input position at the DAC */
        snd_pcm_sframes_t pav, pdel, cav;
        if ((e = snd_pcm_avail_delay(play, &pav, &pdel)) < 0) { where = "playback delay"; goto recover; }
        cav = snd_pcm_avail(cap);
        if (cav < 0) { e = (int)cav; where = "capture avail"; goto recover; }
        double lat = (double)(C + cav) - (x - pdel * ratio);

        /* PI loop on the resample ratio */
        double t = now_s(), dt = t - t_prev;
        t_prev = t;
        if (dt > 0.05) dt = 0.05;
        double err = lat - target;
        ef += (1 - exp(-dt / 0.2)) * (err - ef);
        double tc = (t - t_start < 10) ? tau_lock : tau_run;
        double kp = 1.0 / (RATE * tc), ki = kp / (4 * tc);
        integ += ki * ef * dt;
        if (integ > 1e-3) integ = 1e-3;
        if (integ < -1e-3) integ = -1e-3;
        ratio = 1.0 + kp * ef + integ;
        if (ratio > 1.002) ratio = 1.002;
        if (ratio < 0.998) ratio = 0.998;

        if (getenv("BR_DIPS") && lat < target - 12)
            fprintf(stderr, "dip t=%.3f s lat %.1f pdel %ld cav %ld data gap %.3f ms\n", t - t_start, lat,
                    (long)pdel, (long)cav, (tw - prev_data) * 1000);
        prev_data = tw;
        lat_sum += lat;
        st_n++;
        if (lat < lat_min) lat_min = lat;
        if (lat > lat_max) lat_max = lat;
        if (pdel < fill_min) fill_min = pdel;
        if (t - st_t >= stats_sec) {
            printf("lat avg %.2f min %.1f max %.1f frames (%.3f ms) | dac fill min %ld | ratio %+.2f ppm "
                   "(int %+.2f) | data gap max %.2f ms | fifo %d | xruns %ld\n",
                   lat_sum / st_n, lat_min, lat_max, lat_sum / st_n * 1000 / RATE, fill_min,
                   (ratio - 1) * 1e6, integ * 1e6, gap_max * 1000, fifo_frames, xruns);
            st_t = t;
            lat_sum = 0;
            st_n = 0;
            lat_min = 1e9;
            lat_max = -1e9;
            gap_max = 0;
            fill_min = 1 << 30;
        }
        continue;

    recover:
        if (stop) break;
        xruns++;
        /* "underrun"/"overrun" wording matches what alsaloop logged, so existing
         * journal watchers (e.g. Node D's bridge guard) keep counting storms. */
        fprintf(stderr, "%s in %s (%s): restarting streams, keeping ratio %+.2f ppm\n",
                strstr(where, "playback") ? "underrun" : "overrun/error", where,
                snd_strerror(e), (ratio - 1) * 1e6);
        while (!stop && (e = start_streams()) < 0) {
            fprintf(stderr, "start: %s, retrying\n", snd_strerror(e));
            sleep(1);
        }
        t_prev = last_wake = now_s();
        tick_reset();
    }
    snd_pcm_drop(play);
    snd_pcm_drop(cap);
    snd_pcm_close(play);
    snd_pcm_close(cap);
    printf("stopped, xruns %ld\n", xruns);
    return 0;
}
