#!/bin/bash
# Bring an AES67 node to the Node D / bCM fleet setup. Run as root from the staging dir.
set -e
cd "$(dirname "$0")"
K=$(uname -r); B=/root/pre-fleet-$(date +%Y%m%d-%H%M%S); mkdir -p $B
echo "backup dir $B"
# --- backups
cp -a /boot/firmware/config.txt /etc/daemon.conf /etc/status.json $B/
cp -a /etc/systemd/system $B/systemd-system
cp -a /usr/local/bin $B/usr-local-bin; cp -a /usr/local/sbin $B/usr-local-sbin
cp -a /lib/modules/$K/updates/dkms/MergingRavennaALSA.ko.xz $B/
# --- driver (patched build, same kernel as Node D)
install -m 644 mod/MergingRavennaALSA.ko.xz /lib/modules/$K/updates/dkms/
depmod -a $K
# --- binaries and scripts
install -m 755 bin/* /usr/local/bin/
install -m 755 sbin/aes67-stack-reload /usr/local/sbin/
install -m 755 sbin/hwstamp_ctl sbin/phc2sys /usr/sbin/
# --- units
install -m 644 units/*.service units/*.path /etc/systemd/system/
for u in aes67-daemon aes67-sink-guard aes67-sink-sync; do
  mkdir -p /etc/systemd/system/$u.service.d; install -m 644 units/cpu3.conf /etc/systemd/system/$u.service.d/cpu3.conf
done
rm -f /etc/systemd/system/aes67-bridge.service.d/override.conf
rmdir /etc/systemd/system/aes67-bridge.service.d 2>/dev/null || true
systemctl disable --now aes67-bridge-daily-restart.timer 2>/dev/null || true
# --- daemon config: 32-frame TIC like the fleet, current IP
ip=$(ip -4 -o addr show eth1 | awk '{print $4}' | cut -d/ -f1)
sed -i "s/\"tic_frame_size_at_1fs\": [0-9]*/\"tic_frame_size_at_1fs\": 32/; s/\"ip_addr\": \"[0-9.]*\"/\"ip_addr\": \"$ip\"/" /etc/daemon.conf
grep -E "tic_frame|ip_addr" /etc/daemon.conf
# --- boot config: DAC overlay, Wi-Fi and Bluetooth off (as bCM)
grep -q "^dtoverlay=hifiberry-dac" /boot/firmware/config.txt || printf '\n[all]\n# AES67 fleet: PCM5122 DAC, radios off\ndtparam=audio=on\ndtoverlay=hifiberry-dac\ndtoverlay=disable-wifi\ndtoverlay=disable-bt\n' >> /boot/firmware/config.txt
tail -6 /boot/firmware/config.txt
# --- keep the system log across reboots (Pi OS defaults to RAM only)
install -D -m 644 units/journald-persistent.conf /etc/systemd/journald.conf.d/50-persistent.conf
systemd-tmpfiles --create --prefix /var/log/journal; systemctl restart systemd-journald; journalctl --flush
# --- boot clock: step the RTC's sub-second error at boot and start the AES67 stack only once synced
#     (otherwise chrony slews it for minutes and a node can play ~80 ms late after a reboot)
install -D -m 644 units/chrony-aes67-boot-step.conf /etc/chrony/conf.d/aes67-boot-step.conf
install -D -m 644 units/daemon-wait-timesync.conf /etc/systemd/system/aes67-daemon.service.d/wait-timesync.conf
# --- enable
systemctl daemon-reload
systemctl enable aes67-bridge aes67-sink-sync aes67-stack-reload.path aes67-ksoftirqd-rt aes67-phc-sync i210-no-offload aes67-bridge-guard aes67-sink-guard
systemctl disable bluetooth 2>/dev/null || true
echo "install done; reboot to load the DAC overlay and new driver"
