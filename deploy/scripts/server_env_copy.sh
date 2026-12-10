#!/bin/bash
# Runs ON the server: KEY=VALUE lines come on stdin (from ENV_FROM of config.env) and go into APP_HOME/.env.
# Prints only the names of the keys: set (was empty or missing), replaced (had another value) or the same.
set -euo pipefail
umask 077
cd "$1"
while IFS= read -r line; do
  key="${line%%=*}"
  old="$(grep -m1 "^$key=" .env || true)"
  if [ "$old" = "$line" ]; then echo "$key: the same"; continue; fi
  # awk, not sed: a value may hold | & / or \
  LINE="$line" awk -v key="$key=" 'index($0, key) == 1 { if (!done) print ENVIRON["LINE"]; done = 1; next }
    { print } END { if (!done) print ENVIRON["LINE"] }' .env > .env.new
  cat .env.new > .env && rm .env.new
  if [ -z "${old#*=}" ]; then echo "$key: set"; else echo "$key: replaced"; fi
done
