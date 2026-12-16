#!/bin/bash
# mutecount.sh HOST SECONDS OUTFILE : poll HOST's sink status once a second, log muted polls
h=$1; n=$2; out=$3; m=0; : > $out
for i in $(seq $n); do
  t=$(date +%T); s=$(curl -s -m 0.8 http://$h:8080/api/sink/status/0)
  case "$s" in *'"all_muted": true'*) m=$((m+1)); echo "$t muted" >> $out;; "") echo "$t no-reply" >> $out;; esac
  sleep 1
done
echo "TOTAL $m/$n" >> $out
