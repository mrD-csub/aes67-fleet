#!/bin/bash
# lateness.sh [SECONDS] [GROUP] : capture the AES67 stream + PTP on eth0 and report how late packets arrive vs their RTP timestamp.
# Default 120 s on 239.1.10.236. Needs tcpdump capabilities (set by install.sh) - no sudo.
s=${1:-120}; g=${2:-239.1.10.236}; d=$(dirname "$(readlink -f "$0")"); f=/tmp/lateness-$(date +%Y%m%d-%H%M%S).pcap
echo "capturing $s s of $g:5004 + PTP on eth0 -> $f"
timeout $s tcpdump -i eth0 -n -s 200 --time-stamp-precision=nano -w $f "(udp and dst host $g and dst port 5004) or (udp and (port 319 or port 320))" 2>/dev/null
python3 -I $d/rtpptp.py $f; python3 -I $d/lattail.py $f
