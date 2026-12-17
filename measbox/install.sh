#!/bin/bash
# Set up a CM4 (eth0 only) as an AES67 measurement box. Run with sudo from this directory.
set -e; cd "$(dirname "$0")"
dpkg -i debs/*.deb
install -m 644 aes67-slave.conf /etc/linuxptp/aes67-slave.conf
install -m 644 aes67-meas-ptp4l.service aes67-meas-phc2sys.service /etc/systemd/system/
systemctl disable --now systemd-timesyncd 2>/dev/null || true
systemctl mask ptp4l.service phc2sys.service 2>/dev/null || true
mkdir -p /opt/aes67-meas; install -m 755 lateness.sh mutecount.sh rtpptp.py lattail.py /opt/aes67-meas/
ln -sf /opt/aes67-meas/lateness.sh /usr/local/bin/aes67-lateness
setcap cap_net_raw,cap_net_admin+eip /usr/bin/tcpdump
install -D -m 644 journald-persistent.conf /etc/systemd/journald.conf.d/50-persistent.conf
systemd-tmpfiles --create --prefix /var/log/journal; systemctl restart systemd-journald; journalctl --flush
systemctl daemon-reload; systemctl enable --now aes67-meas-ptp4l aes67-meas-phc2sys
sleep 8; systemctl is-active aes67-meas-ptp4l aes67-meas-phc2sys
journalctl -u aes67-meas-ptp4l --no-pager -n 4
echo "measurement box ready: run  aes67-lateness 120"
