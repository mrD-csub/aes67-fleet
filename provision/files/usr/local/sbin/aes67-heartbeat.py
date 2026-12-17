#!/usr/bin/env python3
"""Disk-backed 1 Hz heartbeat / power logger for the AES67 nodes (first installed on Node A, 2026-11-04).

One line per second, flushed every line and fdatasync'ed every 5 s, so after a
hard power loss the log ends within ~5 s of the real death. A clean shutdown
writes a STOP line; a missing STOP line before the next START means the node
died hard (power loss / hang / watchdog).

Reads sysfs only: no child processes are launched in the loop.
Fields: t=wall clock (stale until NTP steps it), up=seconds since boot,
uv=rpi_volt under-voltage alarm (1 = under-voltage right now), load=1 min load,
temp=SoC C, late=how late this wake-up was in ms (system stall indicator).

usage: aes67-heartbeat.py [dir] [max_bytes] [keep]
"""
import glob
import os
import signal
import sys
import time

DIR = sys.argv[1] if len(sys.argv) > 1 else "/var/log/aes67-heartbeat"
MAXB = int(sys.argv[2]) if len(sys.argv) > 2 else 8 * 1024 * 1024
KEEP = int(sys.argv[3]) if len(sys.argv) > 3 else 4
LOG = os.path.join(DIR, "hb.log")
SYNC_EVERY = 5.0


def rd(path, default="?"):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def find_hwmon(name):
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        if rd(h + "/name") == name:
            return h
    return None


def last_line(path):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4096))
            lines = f.read().decode("utf-8", "replace").strip().splitlines()
            return lines[-1] if lines else ""
    except OSError:
        return ""


def stamp():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)


def rotate():
    for i in range(KEEP - 1, 0, -1):
        src = "%s.%d" % (LOG, i)
        if os.path.exists(src):
            os.replace(src, "%s.%d" % (LOG, i + 1))
    os.replace(LOG, LOG + ".1")
    old = LOG + ".%d" % (KEEP + 1)
    if os.path.exists(old):
        os.remove(old)


def main():
    os.makedirs(DIR, exist_ok=True)
    prev = last_line(LOG)
    f = open(LOG, "a", buffering=1)
    state = {"stop": False}

    def on_term(sig, frm):
        state["stop"] = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    volt = find_hwmon("rpi_volt")
    therm = find_hwmon("cpu_thermal")
    uv_path = volt + "/in0_lcrit_alarm" if volt else None
    t_path = therm + "/temp1_input" if therm else "/sys/class/thermal/thermal_zone0/temp"
    boot_id = rd("/proc/sys/kernel/random/boot_id")

    clean = "STOP" in prev
    f.write("%s START boot=%s up=%s uv_sensor=%s prev_end_clean=%s prev_last=[%s]\n"
            % (stamp(), boot_id[:8], rd("/proc/uptime").split()[0], "yes" if uv_path else "NO",
               "yes" if clean else "NO(hard death?)", prev))
    f.flush()
    os.fsync(f.fileno())

    last_sync = time.monotonic()
    nxt = time.monotonic() + 1.0
    last_uv = None
    while not state["stop"]:
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        late = (time.monotonic() - nxt) * 1000.0
        up_s = float(rd("/proc/uptime", "0 0").split()[0])
        nxt += 1.0
        if nxt < time.monotonic():  # fell far behind: resync, don't burst
            nxt = time.monotonic() + 1.0
        if uv_path is None and int(up_s) % 5 == 0:  # rpi_volt registers after this service starts at boot: keep looking
            volt = find_hwmon("rpi_volt")
            if volt:
                uv_path = volt + "/in0_lcrit_alarm"
                f.write("%s uv_sensor appeared (%s)\n" % (stamp(), volt))
        uv = rd(uv_path) if uv_path else "?"
        try:
            temp = "%.1f" % (int(rd(t_path, "0")) / 1000.0)
        except ValueError:
            temp = "?"
        load = rd("/proc/loadavg").split()[0]
        up = rd("/proc/uptime").split()[0]
        mark = "" if uv == last_uv else " UVCHANGE"
        last_uv = uv
        f.write("%s up=%s uv=%s load=%s temp=%s late=%.1f%s\n" % (stamp(), up, uv, load, temp, late, mark))
        now = time.monotonic()
        if now - last_sync >= SYNC_EVERY or mark.strip() and uv == "1":
            try:
                os.fdatasync(f.fileno())
            except OSError:
                pass
            last_sync = now
        try:
            if os.fstat(f.fileno()).st_size > MAXB:
                f.close()
                rotate()
                f = open(LOG, "a", buffering=1)
        except OSError:
            pass
    f.write("%s STOP up=%s clean=yes\n" % (stamp(), rd("/proc/uptime").split()[0]))
    f.flush()
    try:
        os.fsync(f.fileno())
    except OSError:
        pass


if __name__ == "__main__":
    main()
