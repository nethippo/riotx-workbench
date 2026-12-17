#!/bin/sh
# Unprivileged socket-only Redis for a single, immutable snapshot at a time.
set -eu
cd /exchange
while :; do
  for path in */ready; do
    [ -f "$path" ] || continue
    id=$(dirname "$path")
    case "$id" in *[!a-f0-9]*|'') continue ;; esac
    [ -d "$id" ] && [ ! -L "$id" ] || continue
    mv "$path" "$id/loading" || continue
    if ! timeout 180 redis-check-rdb "$id/dump.rdb" >/dev/null 2>&1; then
      touch "$id/invalid" || true
      continue
    fi
    redis-server --dir "/exchange/$id" --dbfilename dump.rdb --databases 65536 \
      --port 0 --unixsocket "/exchange/$id/redis.sock" --unixsocketperm 600 \
      --protected-mode yes --save "" --appendonly no --loglevel warning \
      --enable-module-command no --enable-debug-command no >/dev/null 2>&1 &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true; exit' INT TERM
    while kill -0 "$pid" 2>/dev/null && [ -f "$id/loading" ] && [ ! -e "$id/stop" ]; do
      if [ -z "$(find "$id/loading" -mmin -3 -print)" ]; then break; fi
      sleep 1
    done
    kill "$pid" 2>/dev/null || true
    wait "$pid" || true
    [ ! -d "$id" ] || touch "$id/done"
  done
  sleep 0.25
done
