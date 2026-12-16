#!/usr/bin/env python3
"""Reapply aes67-daemon sinks that are stuck in rtp_ssrc_error, and keep a timeline of sink flags and PTP state.
A source that restarts (CL1 power-cycled, tio re-patched) comes back with a new RTP SSRC; the daemon then drops the whole stream until the sink
is PUT again (seen on Node B 2026-10-27: capture silent while the wire carried signal). This watches /api/sink/status/<id> from ONE long-lived
process (no process launches), and PUTs the sink back unchanged after the flag has been set for (NEED-1) x INTERVAL seconds.
Logging (journal, tag aes67-sink-guard): every sink flag change with the PTP state at that moment, PTP status/grandmaster changes, jitter excursions
above JIT_MAX, and a jitter summary every 15 min. After anything abnormal it polls every FAST seconds for HOLD seconds, so a source boot is captured
at a few seconds' resolution instead of 15.
Safety: per-sink cooldown, at most MAX_PER_HOUR reapplies per sink, then it logs and stops touching that sink until the hour rolls over.
Not for Node A (RT kernel: steady polling there caused receive stalls)."""
import argparse, collections, json, syslog, time, urllib.request
ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://127.0.0.1:8080/api")
ap.add_argument("--interval", type=float, default=15)     # seconds between polls when everything is normal
ap.add_argument("--fast", type=float, default=3)          # seconds between polls while something is abnormal
ap.add_argument("--hold", type=float, default=60)         # keep polling fast this long after the last abnormal reading
ap.add_argument("--need", type=int, default=3)            # rtp_ssrc_error must persist (need-1) x interval seconds before acting (30 s)
ap.add_argument("--cooldown", type=float, default=120)    # minimum seconds between reapplies of one sink
ap.add_argument("--max-per-hour", type=int, default=6)
ap.add_argument("--list-every", type=float, default=300)  # how often to refresh the sink list
ap.add_argument("--jitter-max", type=int, default=200)    # PTP jitter above this is logged as an excursion
ap.add_argument("--summary-every", type=float, default=900)
ap.add_argument("--tag", default="aes67-sink-guard")
ap.add_argument("--reload-request", default="/run/aes67-stack-reload.request")  # written after a reapply; "" disables
a = ap.parse_args()
syslog.openlog(a.tag)
log = lambda m: syslog.syslog(m)
def get(p): return json.load(urllib.request.urlopen(a.api + p, timeout=4))
def put(i, body):
    r = urllib.request.Request("%s/sink/%d" % (a.api, i), data=json.dumps(body).encode(), method="PUT", headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(r, timeout=10).status
KEYS = ("name", "io", "delay", "use_sdp", "source", "sdp", "ignore_refclk_gmid", "map")
first_ssrc = {}; last = {}; hist = collections.defaultdict(collections.deque); capped = set()
prev_flags = {}; prev_ptp = None; high = False; jit = []; summary_at = time.time() + a.summary_every; fast_until = 0.0
sinks = []; listed = 0
ptp_txt = "ptp ?"
def flagset(f):
    s = {k for k, v in f.items() if v and k != "receiving_rtp_packet"}
    if not f.get("receiving_rtp_packet"): s.add("!receiving_rtp_packet")
    return frozenset(s)
log("sink guard started (poll %.0f s, %.0f s for %.0f s after anything abnormal; reapply after rtp_ssrc_error for %.0f s; cooldown %.0f s, max %d/h per sink; logs flag changes + PTP)" % (
    a.interval, a.fast, a.hold, (a.need - 1) * a.interval, a.cooldown, a.max_per_hour))
while True:
    now = time.time(); abnormal = False
    try:
        try:
            p = get("/ptp/status"); st = p.get("status"); gm = p.get("gmid"); j = int(p.get("jitter", 0))
            ptp_txt = "ptp %s jitter %d" % (st, j)
            if prev_ptp is None:
                log("ptp: %s gmid %s jitter %d" % (st, gm, j))
            elif (st, gm) != prev_ptp:
                log("ptp: %s -> %s, gmid %s -> %s, jitter %d" % (prev_ptp[0], st, prev_ptp[1], gm, j))
            prev_ptp = (st, gm)
            if st == "locked": jit.append(j)
            over = st != "locked" or j > a.jitter_max
            if over and not high: log("ptp: %s jitter %d (> %d)" % (st, j, a.jitter_max))
            elif high and not over: log("ptp: back to normal, jitter %d" % j)
            high = over; abnormal |= over
        except Exception as e:
            ptp_txt = "ptp unreadable"; log("ptp poll failed: %s" % e)
        if now >= summary_at:
            summary_at = now + a.summary_every
            if jit: log("ptp jitter over the last %.0f min: min/mean/max %d/%d/%d (%d polls)" % (a.summary_every / 60, min(jit), sum(jit) // len(jit), max(jit), len(jit)))
            jit = []
        if not sinks or now - listed > a.list_every:
            sinks = get("/sinks")["sinks"]; listed = now
        for s in sinks:
            i = s["id"]
            f = get("/sink/status/%d" % i)["sink_flags"]
            cur_flags = flagset(f)
            old = prev_flags.get(i)
            if old is None:
                log("sink %d (%s): flags %s | %s" % (i, s["name"], sorted(cur_flags) or "clean", ptp_txt))
            elif cur_flags != old:
                log("sink %d (%s): %s -> now %s | %s" % (i, s["name"],
                    " ".join(["+" + x for x in sorted(cur_flags - old)] + ["-" + x for x in sorted(old - cur_flags)]), sorted(cur_flags) or "clean", ptp_txt))
            prev_flags[i] = cur_flags
            abnormal |= bool(cur_flags)
            if f.get("rtp_ssrc_error"): first_ssrc.setdefault(i, now)
            else: first_ssrc.pop(i, None)
            if i not in first_ssrc or now - first_ssrc[i] < (a.need - 1) * a.interval - 1: continue
            while hist[i] and now - hist[i][0] > 3600: hist[i].popleft()
            if now - last.get(i, 0) < a.cooldown: continue
            if len(hist[i]) >= a.max_per_hour:
                if i not in capped: log("sink %d (%s): %d reapplies in the last hour did not clear rtp_ssrc_error, giving up until it rolls over" % (i, s["name"], len(hist[i]))); capped.add(i)
                continue
            capped.discard(i)
            cur = [x for x in get("/sinks")["sinks"] if x["id"] == i][0]       # current config, in case it was edited since the list was read
            held = now - first_ssrc[i]
            code = put(i, {k: cur[k] for k in KEYS if k in cur})
            last[i] = time.time(); hist[i].append(last[i]); first_ssrc.pop(i, None)
            log("sink %d (%s): rtp_ssrc_error for %.0f s, reapplied sink (delay %s, map %s) -> HTTP %d | %s" % (i, cur["name"], held, cur["delay"], cur["map"], code, ptp_txt))
            listed = 0; abnormal = True
            if a.reload_request:                                              # ask aes67-stack-reload.path for a clean driver/stack reload
                try:
                    open(a.reload_request, "w").write("%.0f sink %d\n" % (time.time(), i)); log("requested stack reload (%s)" % a.reload_request)
                except Exception as e: log("reload request failed: %s" % e)
    except Exception as e:
        log("poll failed: %s" % e)
    if abnormal: fast_until = now + a.hold
    time.sleep(a.fast if now < fast_until else a.interval)
