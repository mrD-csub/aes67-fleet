#!/usr/bin/env python3
"""snaplat.py - measure latency between two recorded channels using transients
(finger snaps, claps, taps).

Typical use (latency test, ULN-2 in1 = mic reference, in2 = node DAC output):

    snaplat.py take.wav                    # one 2-channel file: ch1 ref, ch2 test
    snaplat.py ref.wav test.wav            # two mono files (Logic per-track export)
    snaplat.py a.wav b.wav --min-ms -5 --max-ms 5   # node-vs-node skew

For every transient found in the reference, the matching transient in the test
channel is located by normalized cross-correlation over the lag range
[--min-ms, --max-ms], refined to sub-sample with parabolic interpolation.
Positive lag = test arrives after reference.

Pure stdlib (no numpy). Reads RIFF WAV: PCM 16/24/32-bit int, 32/64-bit float,
WAVE_FORMAT_EXTENSIBLE.
"""
import argparse
import math
import operator
import statistics
import struct
import sys


def read_wav(path):
    """Return (rate, [channel lists of floats in -1..1])."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] not in (b"RIFF", b"RF64") or data[8:12] != b"WAVE":
        sys.exit(f"{path}: not a RIFF WAV file (export WAV, not AIFF/CAF)")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = body
        elif cid == b"bext" and len(body) >= 346:
            date = body[320:330].decode("ascii", "replace").strip("\0 ")
            tm = body[330:338].decode("ascii", "replace").strip("\0 ")
            tref = struct.unpack("<Q", body[338:346])[0]
            print(f"{path}: BWF origination {date} {tm}, time reference {tref} samples")
        elif cid == b"data":
            if size == 0xFFFFFFFF:  # RF64 / unknown size: take the rest
                body = data[pos + 8:]
            raw = body
            break
        pos += 8 + size + (size & 1)
    if fmt is None or raw is None:
        sys.exit(f"{path}: missing fmt or data chunk")
    tag, nch, rate = struct.unpack("<HHI", fmt[:8])
    bits = struct.unpack("<H", fmt[14:16])[0]
    if tag == 0xFFFE:  # extensible: real format in sub-format GUID
        tag = struct.unpack("<H", fmt[24:26])[0]
    bps = bits // 8
    frame = bps * nch
    n = len(raw) // frame
    raw = raw[:n * frame]
    if tag == 3 and bits == 32:
        vals = struct.unpack(f"<{n * nch}f", raw)
    elif tag == 3 and bits == 64:
        vals = struct.unpack(f"<{n * nch}d", raw)
    elif tag == 1 and bits == 16:
        vals = [v / 32768.0 for v in struct.unpack(f"<{n * nch}h", raw)]
    elif tag == 1 and bits == 32:
        vals = [v / 2147483648.0 for v in struct.unpack(f"<{n * nch}i", raw)]
    elif tag == 1 and bits == 24:
        vals = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8388608.0
                for i in range(0, len(raw), 3)]
    else:
        sys.exit(f"{path}: unsupported WAV format tag={tag} bits={bits}")
    chans = [list(vals[c::nch]) for c in range(nch)]
    return rate, chans


def find_onsets(x, rate, holdoff_s, thr_db):
    """Onsets = first sample above threshold, then ignore holdoff_s."""
    peak = max(map(abs, x)) or 1.0
    # noise floor: median absolute value over a sparse sample of the file
    step = max(1, len(x) // 20000)
    noise = statistics.median(abs(v) for v in x[::step]) or 1e-9
    thr = max(noise * 10.0, peak * 10 ** (thr_db / 20.0))
    hold = int(holdoff_s * rate)
    out, i = [], 0
    while i < len(x):
        if abs(x[i]) >= thr:
            out.append(i)
            i += hold
        else:
            i += 1
    return out, thr, peak


def best_lag(ref, test, n, pre, win, lo, hi):
    """Normalized xcorr of ref[n-pre : n-pre+win] against test at lags lo..hi."""
    a0 = n - pre
    if a0 < 0 or a0 + win > len(ref):
        return None
    seg = ref[a0:a0 + win]
    er = math.fsum(v * v for v in seg)
    if er <= 0:
        return None
    b_lo, b_hi = a0 + lo, a0 + hi + win
    if b_lo < 0 or b_hi > len(test):
        return None
    sq = [0.0]
    for v in test[b_lo:b_hi]:
        sq.append(sq[-1] + v * v)
    cors = []
    for k in range(lo, hi + 1):
        s = a0 + k
        et = sq[s - b_lo + win] - sq[s - b_lo]
        c = sum(map(operator.mul, seg, test[s:s + win]))
        cors.append(c / math.sqrt(er * et) if et > 0 else 0.0)
    i = max(range(len(cors)), key=lambda j: abs(cors[j]))
    frac = 0.0
    if 0 < i < len(cors) - 1:  # parabolic refinement on |corr|
        y0, y1, y2 = abs(cors[i - 1]), abs(cors[i]), abs(cors[i + 1])
        d = y0 - 2 * y1 + y2
        if d != 0:
            frac = 0.5 * (y0 - y2) / d
    return lo + i + frac, cors[i]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="one multichannel WAV, or ref.wav test.wav")
    ap.add_argument("--ref-ch", type=int, default=1, help="ref channel (1-based) in a single file")
    ap.add_argument("--test-ch", type=int, default=2, help="test channel (1-based) in a single file")
    ap.add_argument("--min-ms", type=float, default=-5.0, help="lowest lag searched")
    ap.add_argument("--max-ms", type=float, default=30.0, help="highest lag searched")
    ap.add_argument("--win-ms", type=float, default=10.0, help="correlation window after onset")
    ap.add_argument("--holdoff", type=float, default=0.5, help="seconds between snaps")
    ap.add_argument("--thr-db", type=float, default=-20.0, help="onset threshold re peak")
    ap.add_argument("--min-corr", type=float, default=0.5, help="drop matches below this |corr|")
    ap.add_argument("--csv", help="write per-snap results here")
    a = ap.parse_args()

    if len(a.files) == 1:
        rate, ch = read_wav(a.files[0])
        if len(ch) < max(a.ref_ch, a.test_ch):
            sys.exit(f"{a.files[0]} has {len(ch)} channel(s); give two files or pick channels")
        ref, test = ch[a.ref_ch - 1], ch[a.test_ch - 1]
    elif len(a.files) == 2:
        rate, r = read_wav(a.files[0])
        rate2, t = read_wav(a.files[1])
        if rate != rate2:
            sys.exit(f"sample rates differ: {rate} vs {rate2}")
        ref, test = r[0], t[0]
    else:
        sys.exit("give one 2-channel WAV or two mono WAVs")

    ms = rate / 1000.0
    onsets, thr, peak = find_onsets(ref, rate, a.holdoff, a.thr_db)
    tpeak = max(map(abs, test)) or 0.0
    print(f"rate {rate} Hz, {len(ref) / rate:.1f} s, ref peak {20 * math.log10(peak):.1f} dBFS, "
          f"test peak {20 * math.log10(tpeak) if tpeak else float('-inf'):.1f} dBFS, "
          f"{len(onsets)} transients in ref")
    if peak >= 0.999 or tpeak >= 0.999:
        print("warning: a channel reaches full scale (clipping) - still usable, but lower gain if you can")

    pre, win = int(1 * ms), int(a.win_ms * ms)
    lo, hi = int(math.floor(a.min_ms * ms)), int(math.ceil(a.max_ms * ms))
    rows = []
    print(f"{'#':>3} {'t(s)':>8} {'lag(smp)':>9} {'lag(ms)':>8} {'corr':>6}")
    for k, n in enumerate(onsets, 1):
        r = best_lag(ref, test, n, pre, win, lo, hi)
        if r is None:
            print(f"{k:>3} {n / rate:8.2f}   (too close to file edge, skipped)")
            continue
        lag, c = r
        ok = abs(c) >= a.min_corr
        edge = abs(lag - lo) < 1 or abs(lag - hi) < 1
        note = "" if ok and not edge else ("  <- at search edge, widen range" if edge else "  <- weak match, excluded")
        print(f"{k:>3} {n / rate:8.2f} {lag:9.2f} {lag / ms:8.3f} {c:6.2f}{note}")
        rows.append((n / rate, lag, c, ok and not edge))

    if a.csv:
        with open(a.csv, "w") as f:
            f.write("t_s,lag_samples,lag_ms,corr,used\n")
            for t, lag, c, used in rows:
                f.write(f"{t:.4f},{lag:.3f},{lag / ms:.4f},{c:.4f},{int(used)}\n")

    good = [(t, lag, c) for t, lag, c, used in rows if used]
    if not good:
        print("no usable matches")
        return 1
    lags = [g[1] for g in good]
    print()
    print(f"used {len(good)}/{len(rows)} transients")
    print(f"latency  median {statistics.median(lags) / ms:.3f} ms ({statistics.median(lags):.1f} smp)  "
          f"mean {statistics.fmean(lags) / ms:.3f} ms")
    print(f"         min {min(lags) / ms:.3f}  max {max(lags) / ms:.3f}  "
          f"spread {(max(lags) - min(lags)):.2f} smp"
          + (f"  stdev {statistics.stdev(lags):.2f} smp" if len(lags) > 1 else ""))
    neg = sum(1 for g in good if g[2] < 0)
    print(f"polarity {'INVERTED' if neg > len(good) / 2 else 'normal'} ({neg}/{len(good)} negative)")
    if len(good) >= 3 and good[-1][0] - good[0][0] >= 30:
        ts = [g[0] for g in good]
        slope = statistics.linear_regression(ts, lags).slope  # samples per second
        print(f"drift    {slope / ms * 1000 * 60:+.2f} us/min ({slope / rate * 1e6:+.2f} ppm) "
              f"over {ts[-1] - ts[0]:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
