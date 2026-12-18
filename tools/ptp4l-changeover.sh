#!/bin/bash
# Live switch of a running node from aes67-phc-sync (PHC follows NTP) to aes67-ptp4l (PHC locked to
# the PTP grandmaster, chrony follows the PHC), without a reboot or audio restart.
# Run as root on the node from a copy of the fleet repo: sudo tools/ptp4l-changeover.sh
# provision.sh installs the same files; on a running node it only switches at the next boot.
# Revert: sudo tools/ptp4l-revert.sh <backupdir>
set -euo pipefail
cd "$(dirname "$0")/../provision/files"
P=/sys/module/MergingRavennaALSA/parameters
B=/root/pre-ptp4l-$(date +%Y%m%d-%H%M%S); mkdir -p $B
cp -a /etc/chrony/conf.d $B/ ; cp -a /etc/systemd/system/aes67-daemon.service.d/wait-timesync.conf $B/
systemctl is-enabled aes67-phc-sync > $B/phc-sync.enabled || true
echo "backup: $B"
say(){ echo "[$(date +%T)] $*"; }
say "1 driver -> software timestamps during the changeover"; echo 0 > $P/ptp_hw_ts
say "2 udev link /dev/ptp-eth1"; install -m644 etc/udev/rules.d/99-aes67-ptp-eth1.rules /etc/udev/rules.d/
udevadm control --reload; udevadm trigger --subsystem-match=ptp; udevadm settle; ls -l /dev/ptp-eth1
say "3 stop aes67-phc-sync, start aes67-ptp4l"
systemctl disable --now aes67-phc-sync
install -m644 etc/linuxptp/aes67-ptp4l.conf /etc/linuxptp/; install -m644 etc/systemd/system/aes67-ptp4l.service /etc/systemd/system/
systemctl daemon-reload; systemctl enable --now aes67-ptp4l
for i in $(seq 60); do
  o=$(pmc -u -b 0 'GET TIME_STATUS_NP' 2>/dev/null | awk '/master_offset/{print $2}')
  gm=$(pmc -u -b 0 'GET TIME_STATUS_NP' 2>/dev/null | awk '/gmPresent/{print $2}')
  [ -n "$o" ] && [ "$gm" = true ] && [ "${o#-}" -lt 1000 ] && break; sleep 1; done
say "  ptp4l offset ${o:-?} ns, gmPresent ${gm:-?}"
say "4 chrony refclock PHC, restart chrony (steps the system clock once)"
install -m644 etc/chrony/conf.d/aes67-ptp-refclock.conf /etc/chrony/conf.d/; systemctl restart chrony
for i in $(seq 120); do
  ref=$(chronyc -n tracking | awk -F': ' '/Reference ID/{print $2}')
  st=$(chronyc -n tracking | awk '/System time/{print $4}')
  [[ "$ref" == *PTP* ]] && awk -v s="$st" 'BEGIN{exit !(s<0.00001)}' && break; sleep 1; done
say "  chrony ref: $ref, system time off ${st:-?} s"
say "  PHC vs CLOCK_REALTIME:"; phc_ctl /dev/ptp-eth1 cmp || true
say "5 driver -> hardware timestamps"; echo 1 > $P/ptp_hw_ts
a="$(cat $P/ptp_hw_ts_used) $(cat $P/ptp_hw_ts_rejected)"; sleep 10; b="$(cat $P/ptp_hw_ts_used) $(cat $P/ptp_hw_ts_rejected)"
say "  hw used/rejected before: $a  after 10 s: $b"
say "6 aes67-daemon boot wait: chrony within 10 us (next boot)"
install -m644 etc/systemd/system/aes67-daemon.service.d/wait-timesync.conf /etc/systemd/system/aes67-daemon.service.d/; systemctl daemon-reload
say "done. revert: sudo $(cd ../.. && pwd)/tools/ptp4l-revert.sh $B"
