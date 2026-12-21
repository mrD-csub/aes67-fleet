#!/usr/bin/env python3
"""aes67-mute-log: log every sink mute from the RAVENNA driver's exact counters (driver patch 0004, 2.4.p4+).

The daemon's sink status flags are sticky and cleared by whoever reads them first, so pollers of
/api/sink/status miss mutes. The driver's sink_mute_events / sink_muted_blocks / sink_mute_max_run
module parameters only count up. This polls them every 0.1 s and writes one journal line per mute:
  mute: 1 event, 3 blocks (1.00 ms), total 57 events / 312 blocks
Count with: journalctl -u aes67-mute-log --since ... | grep -c '^mute:'   (sum the event counts for exactness)
"""
import json, os, sys, time
P = "/sys/module/MergingRavennaALSA/parameters/"
POLL = 0.1

def tic():
    try: return int(json.load(open("/etc/daemon.conf")).get("tic_frame_size_at_1fs", 16))
    except Exception: return 16

def read():
    try: return tuple(int(open(P + n).read()) for n in ("sink_mute_events", "sink_muted_blocks", "sink_mute_max_run"))
    except Exception: return None

def out(s): print(s, flush=True)

t = tic(); ms = t * 1000.0 / 48000
while read() is None:
    out("waiting for driver counters (MergingRavennaALSA 2.4.p4+ with patch 0004)"); time.sleep(30)
ev, bl, mx = read()
out("start: TIC %d (%.3f ms/block); driver counters so far %d events / %d blocks, longest run %d blocks" % (t, ms, ev, bl, mx))
pend_ev = pend_bl = 0; idle = 0
while True:
    time.sleep(POLL)
    r = read()
    if r is None: out("driver counters gone (module unloaded?)"); time.sleep(5); continue
    e, b, m = r
    if e < ev or b < bl:          # module reloaded: counters restarted
        out("counters reset (driver reloaded): now %d events / %d blocks" % (e, b)); t = tic(); ms = t * 1000.0 / 48000
        ev, bl, mx = e, b, m; pend_ev = pend_bl = 0; continue
    de, db = e - ev, b - bl
    ev, bl = e, b
    if de or db:
        pend_ev += de; pend_bl += db; idle = 0
        continue
    if pend_bl:                   # the mute (or burst of mutes) has ended: one line for it
        out("mute: %d event%s, %d blocks (%.2f ms), total %d events / %d blocks" % (
            pend_ev, "" if pend_ev == 1 else "s", pend_bl, pend_bl * ms, ev, bl))
        pend_ev = pend_bl = 0
