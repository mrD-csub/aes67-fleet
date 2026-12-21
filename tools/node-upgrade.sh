#!/bin/bash
# Fleet node apt upgrade: back up running RT kernel, full-upgrade, verify RAVENNA DKMS module
# for the newest RT kernel. Does NOT reboot. Prints REBOOT-NEEDED if the newest RT kernel != running.
set -euo pipefail
R=$(uname -r)
B=/root/rollback-$R
echo "== Backup to $B"
mkdir -p "$B"
cp -a /boot/firmware/kernel8_rt.img /boot/firmware/initramfs8_rt /boot/firmware/config.txt "$B/"
export DEBIAN_FRONTEND=noninteractive
echo "== apt update / full-upgrade"
AO=(); [ "${APT_DIRECT:-0}" = 1 ] && AO=(-o Acquire::http::Proxy=DIRECT) && echo "(bypassing apt proxy)"
find /var/lib/apt/lists/partial -type f -delete 2>/dev/null || true
apt-get "${AO[@]}" update -q
apt-get "${AO[@]}" -y -q -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef full-upgrade 2>&1 | tee /root/upgrade-$(date +%F).log
echo "== Verify"
K=$(ls /lib/modules | grep -E "rpi-v8-rt$" | sort -V | tail -1)
echo "Running: $R  Newest RT kernel: $K"
/usr/sbin/dkms status | grep -E "rt" || true
if [ -f /lib/modules/$K/updates/dkms/MergingRavennaALSA.ko.xz ] && /usr/sbin/dkms status | grep -q "2.4.p4, $K.*installed"; then
  echo "RESULT: OK - RAVENNA 2.4.p4 built for $K."
else
  echo "RESULT: FAIL - no RAVENNA module for $K. DO NOT REBOOT."; exit 2
fi
diff -q "$B/config.txt" /boot/firmware/config.txt && echo "config.txt unchanged"
[ "$K" != "$R" ] && echo "REBOOT-NEEDED (new kernel $K)" || echo "No kernel change"
echo "Rollback: cp $B/kernel8_rt.img $B/initramfs8_rt /boot/firmware/"
