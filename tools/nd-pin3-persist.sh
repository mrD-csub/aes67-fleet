#!/bin/bash
# Node D: make the CPU3 placement of aes67-daemon + local pollers permanent (systemd drop-ins).
# Already in effect at runtime, so nothing restarts. Rollback: sudo rm the three cpu3.conf files + daemon-reload.
set -e
for u in aes67-daemon aes67-sink-guard aes67-sink-sync; do
  sudo mkdir -p /etc/systemd/system/$u.service.d
  printf '[Service]\n# Keep localhost API traffic off CPU0, where eth1 RX runs (stops late-packet mutes)\nCPUAffinity=3\n' | sudo tee /etc/systemd/system/$u.service.d/cpu3.conf >/dev/null
done
sudo systemctl daemon-reload
for u in aes67-daemon aes67-sink-guard aes67-sink-sync; do echo "$u: $(systemctl show -p CPUAffinity --value $u)"; done
echo "persisted $(date +%T)"
