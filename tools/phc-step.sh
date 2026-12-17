#!/bin/bash
# Add phc2sys -S 0.001 (step PHC if >1 ms off) to aes67-phc-sync, same as bCM.
set -e
U=/etc/systemd/system/aes67-phc-sync.service
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
if grep -q -- '-S 0.001' $U; then echo "already applied"; else
  cp -a $U $U.pre-step
  sed -i 's|^ExecStart=/usr/sbin/phc2sys -s CLOCK_REALTIME -c eth1 -O 0 -R 16 -u 160|ExecStart=/usr/sbin/phc2sys -s CLOCK_REALTIME -c eth1 -O 0 -R 16 -S 0.001 -u 160|' $U
  sed -i 's|^# -u 160: log|# -S 0.001: step the PHC if it is >1 ms off (fast convergence after boot/power loss)\n# -u 160: log|' $U
fi
grep -E '^ExecStart=' $U
grep -q -- '-S 0.001' $U || { echo "EDIT FAILED - restoring"; cp -a $U.pre-step $U; exit 1; }
systemctl daemon-reload
systemctl restart aes67-phc-sync
sleep 12
systemctl is-active aes67-phc-sync
journalctl -u aes67-phc-sync -n 2 --no-pager -o cat
echo "DONE: phc-step applied (backup $U.pre-step)"
