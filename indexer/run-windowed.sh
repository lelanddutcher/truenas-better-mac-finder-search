#!/bin/sh
# Gated first crawl for heavy pools, then live updates.
#  - waits until WINDOW_START_UTC (hour) or until the file $GO exists
#  - runs one crawl, niced, and stops it at WINDOW_END_UTC (it resumes the next night: known paths are skipped)
#  - after a complete crawl, runs the daemon (fanotify live updates) without a second start-up crawl
# Start/end lines go to $LOG for the CI owner.
set -u
CFG=/etc/fs2es-indexer/config.yml
RUNCFG=/run/fs2es-daemon.yml
GO=${GO:-/state/go}
DONE=${DONE:-/state/first-crawl-done}
LOG=${LOG:-/state/crawl.log}
START=${WINDOW_START_UTC:-2}; END=${WINDOW_END_UTC:-7}
IDX="nice -n 19 ionice -c3 python /opt/fs2es-indexer/fs2es-indexer --config"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
in_window() { h=$(date -u +%H | sed 's/^0//'); [ "$h" -ge "$START" ] && [ "$h" -lt "$END" ]; }
secs_to_end() { now=$(date -u +%s); e=$(date -u -d "today ${END}:00" +%s); [ "$e" -le "$now" ] && e=$((e+86400)); echo $((e-now)); }

while [ ! -f "$DONE" ]; do
  if [ -f "$GO" ] || in_window; then
    limit=$(secs_to_end)
    log "crawl START (limit ${limit}s, go-file=$([ -f "$GO" ] && echo yes || echo no))"
    if timeout "$limit" $IDX "$CFG" index; then
      log "crawl END complete"; touch "$DONE"
    else
      log "crawl END stopped at window end (rc=$?), resumes next window"; rm -f "$GO"; sleep 600
    fi
  else
    sleep 60
  fi
done
sed 's/^daemon_initial_index:.*//' "$CFG" > "$RUNCFG"; echo "daemon_initial_index: False" >> "$RUNCFG"
log "daemon START (live updates)"
exec $IDX "$RUNCFG" daemon
