#!/bin/bash
# Copy one day's llama-server log and GPU metrics into ~/llm/archive/<day>/, gzipped.
# Run by a30-archive-logs.timer just after midnight for the day that ended; `archive-logs.sh 2026-11-29`
# does a given day. Safe to re-run: metrics for the day are rewritten, the log copy continues where it stopped.
set -euo pipefail
DAY=${1:-$(date -d yesterday +%F)}
LOGS=$HOME/llm/logs ARCHIVE=$HOME/llm/archive DEST=$HOME/llm/archive/$DAY
mkdir -p "$DEST"

# Metrics: the live history keeps only 24 h, so keep this day's rows (first column is unix seconds).
START=$(date -d "$DAY 00:00:00" +%s) END=$(date -d "$DAY 00:00:00 +1 day" +%s)
{ echo "ts,util,mem_used,mem_total,temp,mem_temp,power,clock,clock_max,reasons_mask"
  awk -F, -v s="$START" -v e="$END" '$1 >= s && $1 < e' "$LOGS/gpu-history.csv"; } | gzip > "$DEST/gpu-history.csv.gz"

# Server log: llama-server.log is appended forever and has no wall-clock times, so copy whatever was
# written since the last run (byte offset in .llama-server.offset) and file it under this day.
SRC=$LOGS/llama-server.log STATE=$ARCHIVE/.llama-server.offset
SIZE=$(stat -c %s "$SRC") FROM=$(cat "$STATE" 2>/dev/null || echo 0)
[ "$FROM" -gt "$SIZE" ] && FROM=0   # the log was truncated or replaced
# head first: it stops at SIZE even while the server keeps writing, and nothing upstream gets a broken pipe.
head -c "$SIZE" "$SRC" | tail -c +"$((FROM + 1))" | gzip >> "$DEST/llama-server.log.gz"
echo "$SIZE" > "$STATE"

echo "$(date '+%F %T') archived $DAY: $(zcat "$DEST/gpu-history.csv.gz" | tail -n +2 | wc -l) metric rows, $((SIZE - FROM)) log bytes -> $DEST"
