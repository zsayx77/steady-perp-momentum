#!/bin/sh
# Restart the live bot after a crash; state (order counter, peak equity)
# persists outside the repo so mf1.<commit8>.<n> tags stay monotonic.
cd "$(dirname "$0")" || exit 1
while true; do
  MF_COMMIT8="${MF_COMMIT8:?set MF_COMMIT8 to the submitted commit8}" python3 bot.py
  echo "bot exited $(date -u +%FT%TZ), restarting in 30s"
  sleep 30
done
