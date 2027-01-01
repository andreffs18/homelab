#!/bin/sh
# Loop of the full-map sidecar: waits for Paper to start, renders the map (fullmap.py), then again every
# INTERVAL_HOURS. The map is only rebuilt when the region files changed, so a quiet server costs nothing.
# `sleep` runs in the background and `wait` returns on SIGTERM, otherwise the container ignores it as PID 1
# and the pod takes the whole grace period to stop.
trap 'exit 0' TERM INT

log=${FULLMAP_ROOT:-/eaglerX-1.8-server}/server-1.8/logs/latest.log
waited=0
until grep -q 'Done (' "$log" 2>/dev/null || [ "$waited" -ge 120 ]; do
  sleep 5 &
  wait $!
  waited=$((waited + 1))
done
sleep 60 &  # let the server settle before using the CPU
wait $!

while true; do
  nice -n 19 python3 /scripts/fullmap.py || echo "full-map run failed, trying again at the next interval"
  sleep "$((${INTERVAL_HOURS:-6} * 3600))" &
  wait $!
done
