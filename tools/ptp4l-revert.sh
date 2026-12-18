#!/bin/bash
# Undo ptp4l-changeover.sh: back to aes67-phc-sync (PHC follows CLOCK_REALTIME/NTP). Usage: revert.sh <backupdir>
set -euo pipefail
B=${1:?backup dir}; P=/sys/module/MergingRavennaALSA/parameters
echo 0 > $P/ptp_hw_ts
systemctl disable --now aes67-ptp4l || true
rm -f /etc/chrony/conf.d/aes67-ptp-refclock.conf /etc/systemd/system/aes67-ptp4l.service /etc/udev/rules.d/99-aes67-ptp-eth1.rules
cp -a $B/wait-timesync.conf /etc/systemd/system/aes67-daemon.service.d/wait-timesync.conf
systemctl daemon-reload; udevadm control --reload
systemctl restart chrony
systemctl enable --now aes67-phc-sync
sleep 20; echo 1 > $P/ptp_hw_ts
journalctl -u aes67-phc-sync -n 1 --no-pager -o cat
echo reverted
