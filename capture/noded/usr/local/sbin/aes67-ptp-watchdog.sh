#!/bin/bash
# Watches AES67 PTP sync health (ptp4l master_offset + phc2sys CLOCK_REALTIME
# offset) and alerts (journal + wall) if either stays out of tolerance too
# long. Does NOT auto-restart anything -- that stays a manual/operator call.
#
# Also writes portState and gmIdentity to the status file (added 2026-09-24
# for pw-tui's PTP pane) -- ptp4l's own management socket is root-only, so
# an unprivileged tool can't query pmc directly; this already-root-owned
# service does the privileged query and publishes the result to a
# world-readable file instead. See pw-tui's README for the consumer side.
#
# Also counts ptp4l instances per interface (added 2026-09-28). Two ptp4l on
# one NIC fight over the same clock and share one management socket, so pmc
# may be reading the wrong one -- found on D and b-pi5 the same day, both
# invisible to the offset checks. Written as ptp4l_instances (the highest
# count on any one interface) and alerted on.
set -u

# This node's PTP unit names, for the phc2sys journal query and alert text.
# Nodes that differ (b-pi5: ptp4l-aes67/phc2sys-aes67) override them in
# /etc/default/aes67-ptp-watchdog instead of patching this script, so a
# fleet-wide update can't silently undo a node's settings.
PTP4L_UNIT=ptp4l-aes67-slave.service
PHC2SYS_UNIT=phc2sys.service
[ -r /etc/default/aes67-ptp-watchdog ] && . /etc/default/aes67-ptp-watchdog

POLL_INTERVAL=5      # seconds between checks
WARN_NS=250000        # 250us -> elevated, worth knowing about
WARN_SUSTAIN=15       # seconds sustained before warning
CRIT_NS=10000000      # 10ms -> broken in a way that matches the historical
                      # "servo railed and will never converge" failure mode
CRIT_SUSTAIN=30       # seconds sustained before critical alert
CRIT_REPEAT=300       # re-alert every 5 min while still critical

STATE_DIR=/run/aes67-ptp-watchdog
mkdir -p "$STATE_DIR"
STATUS_FILE="$STATE_DIR/status"

log() { logger -t aes67-ptp-watchdog -p "daemon.$1" "$2"; }
alert() {
  local level="$1" msg="$2"
  log "$level" "$msg"
  wall -n "aes67-ptp-watchdog: $msg" 2>/dev/null || true
}

get_time_status() {
  # One pmc call covers both master_offset and gmIdentity/gmPresent --
  # avoid a second subprocess for fields already in this response.
  pmc -u -b 0 'GET TIME_STATUS_NP' 2>/dev/null
}

get_phc2sys_offset() {
  journalctl -u "$PHC2SYS_UNIT" -n 1 --no-pager -o cat 2>/dev/null \
    | grep -oP 'phc offset\s+\K-?\d+' | tail -1
}

get_port_state() {
  pmc -u -b 0 'GET PORT_DATA_SET' 2>/dev/null \
    | awk '/portState/{print $2; exit}'
}

check_ptp4l_instances() {
  # Sets ptp4l_n (highest instance count on one interface) and, when it's
  # above 1, dup_iface and dup_detail ("pid (unit)" for each). Relies on the
  # interface being given with -i, as every fleet unit does.
  local procs busiest pid unit
  ptp4l_n=0; dup_iface=""; dup_detail=""
  procs=$(pgrep -a -x ptp4l)
  busiest=$(grep -oP '(?<=-i )\S+' <<<"$procs" | sort | uniq -c | sort -rn | head -1)
  [ -n "$busiest" ] || return 0
  read -r ptp4l_n dup_iface <<<"$busiest"
  (( ptp4l_n > 1 )) || { dup_iface=""; return 0; }
  for pid in $(grep -E -- "-i ${dup_iface}( |\$)" <<<"$procs" | cut -d' ' -f1); do
    unit=$(ps -o unit= -p "$pid" 2>/dev/null)
    dup_detail+="${dup_detail:+, }$pid (${unit:-?})"
  done
}

warn_since=0
crit_since=0
last_dup_alert=0
warned=0
last_crit_alert=0
prev_state="ok"

while true; do
  ts_output=$(get_time_status)
  mo=$(echo "$ts_output" | awk '/master_offset/{print $2; exit}')
  gm=$(echo "$ts_output" | awk '/gmIdentity/{print $2; exit}')
  gm_present=$(echo "$ts_output" | awk '/gmPresent/{print $2; exit}')
  po=$(get_phc2sys_offset)
  ps=$(get_port_state)
  check_ptp4l_instances

  [[ "$mo" =~ ^-?[0-9]+$ ]] || mo=""
  [[ "$po" =~ ^-?[0-9]+$ ]] || po=""

  amo=${mo#-}; apo=${po#-}
  amo=${amo:-0}; apo=${apo:-0}
  worst=$(( amo > apo ? amo : apo ))
  now=$(date +%s)

  if [[ -z "$mo" && -z "$po" ]]; then
    state="unknown"
  elif (( worst >= CRIT_NS )); then
    state="crit"
  elif (( worst >= WARN_NS )); then
    state="warn"
  else
    state="ok"
  fi

  case "$state" in
    crit)
      (( crit_since == 0 )) && crit_since=$now
      warn_since=0; warned=0
      elapsed=$(( now - crit_since ))
      if (( elapsed >= CRIT_SUSTAIN )) && (( now - last_crit_alert >= CRIT_REPEAT )); then
        alert err "CRITICAL: PTP offset out of tolerance for ${elapsed}s (master_offset=${mo:-n/a}ns phc2sys_offset=${po:-n/a}ns, threshold ${CRIT_NS}ns). Sync may be railed -- consider: sudo systemctl restart ${PTP4L_UNIT} ${PHC2SYS_UNIT}"
        last_crit_alert=$now
      fi
      ;;
    warn)
      (( warn_since == 0 )) && warn_since=$now
      crit_since=0
      elapsed=$(( now - warn_since ))
      if (( elapsed >= WARN_SUSTAIN )) && (( warned == 0 )); then
        alert warning "PTP offset elevated for ${elapsed}s (master_offset=${mo:-n/a}ns phc2sys_offset=${po:-n/a}ns, threshold ${WARN_NS}ns)"
        warned=1
      fi
      ;;
    unknown)
      warn_since=0; crit_since=0; warned=0
      if [[ "$prev_state" != "unknown" ]]; then
        alert warning "Cannot read PTP status (pmc/journalctl query failed) -- check ${PTP4L_UNIT} and ${PHC2SYS_UNIT} are running"
      fi
      ;;
    ok)
      if [[ "$prev_state" == "warn" || "$prev_state" == "crit" ]]; then
        alert info "PTP offset back to normal (master_offset=${mo:-n/a}ns phc2sys_offset=${po:-n/a}ns)"
      fi
      warn_since=0; crit_since=0; warned=0
      ;;
  esac
  prev_state="$state"

  # Independent of the offset state above: a duplicate can sit behind
  # perfectly good-looking offsets (pmc may be answering from either one).
  if (( ptp4l_n > 1 )); then
    if (( now - last_dup_alert >= CRIT_REPEAT )); then
      alert err "CRITICAL: ${ptp4l_n} ptp4l instances on ${dup_iface}: ${dup_detail}. They fight over the same clock and management socket -- keep ${PTP4L_UNIT}, then stop and mask the other(s)."
      last_dup_alert=$now
    fi
  elif (( last_dup_alert > 0 )); then
    alert info "Duplicate ptp4l resolved -- one instance per interface again"
    last_dup_alert=0
  fi

  {
    echo "timestamp=$now"
    echo "state=$state"
    echo "master_offset_ns=${mo:-}"
    echo "phc2sys_offset_ns=${po:-}"
    echo "port_state=${ps:-}"
    echo "gm_identity=${gm:-}"
    echo "gm_present=${gm_present:-}"
    echo "ptp4l_instances=${ptp4l_n}"
  } > "$STATUS_FILE"

  sleep "$POLL_INTERVAL"
done
