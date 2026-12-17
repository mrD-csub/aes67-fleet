#!/bin/bash
# Passive logger for AES67 audio glitch events: RTP buffer overrun/underrun,
# recv errors, unexpected SSRC (all mod.rtp-source, normal verbosity), and
# the driver-level "XRun!" event (pw.node, INFO level -- the actual mechanism
# behind the 2026-09-10 audible glitch on node B; distinct text from
# "overrun"/"underrun" so it needs its own match). Filters by process name
# not PID, so it survives daemon restarts.
#
# Rate-limited: a repeating identical message (e.g. a "recv error" storm
# like 2026-09-10's 159k-line event) logs once immediately, then a "still
# repeating" summary at most every 5s, not one line per occurrence.
set -u

LOG=/var/log/aes67-audio-glitches.log
touch "$LOG"

snapshot() {
  local load rx_drop eth1_line freq
  load=$(cut -d' ' -f1-3 /proc/loadavg)
  eth1_line=$(ip -s link show eth1 2>/dev/null | sed -n '4p')
  rx_drop=$(echo "$eth1_line" | awk '{print $4}')
  freq=$(cat /sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq 2>/dev/null)
  echo "    snapshot: load_avg=${load} eth1_rx_dropped=${rx_drop:-?} cpu1_freq=${freq:-?}" >> "$LOG"
}

last_msg=""
last_log_ts=0
repeat_count=0

flush_repeat() {
  if (( repeat_count > 1 )); then
    ts=$(date '+%Y-%m-%d %H:%M:%S.%3N')
    echo "[$ts] (^ repeated $repeat_count times total)" >> "$LOG"
  fi
  repeat_count=0
}

journalctl -f -o cat _COMM=pipewire-aes67 2>/dev/null | while IFS= read -r line; do
  case "$line" in
    *overrun*|*underrun*|*"recv error"*|*"unexpected SSRC"*|*"XRun!"*)
      now=$(date +%s)
      if [[ "$line" == "$last_msg" ]]; then
        repeat_count=$((repeat_count + 1))
        if (( now - last_log_ts >= 5 )); then
          ts=$(date '+%Y-%m-%d %H:%M:%S.%3N')
          echo "[$ts] (still repeating: $line) [x$repeat_count so far]" >> "$LOG"
          last_log_ts=$now
        fi
      else
        flush_repeat
        ts=$(date '+%Y-%m-%d %H:%M:%S.%3N')
        echo "[$ts] $line" >> "$LOG"
        snapshot
        last_msg="$line"
        last_log_ts=$now
      fi
      ;;
  esac
done
