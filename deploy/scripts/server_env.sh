#!/bin/bash
# Runs ON the server (SSH_USER of config.env): creates APP_HOME/.env once, with secrets generated here; on every run sets
# the address, the domain (may be empty) and the network of the shared Caddy (may be empty).
# Prints NEW_ENV when .env was created now (deploy.sh then fills the database). Values are never printed.
set -euo pipefail
APP="$1" IP="$2" DOMAIN="$3" NETWORK="$4"
cd "$APP"
setv() { if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi; }
gen() { openssl rand -hex "$1"; }

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  setv SECRET_KEY "$(gen 32)"
  setv DEBUG False
  setv MYSQL True
  setv DB_PASSWORD "$(gen 16)"
  setv DB_ROOT_PASSWORD "$(gen 16)"
  setv SEED_USER_PASSWORD "$(gen 8)"
  setv WEB_PORT 80
  # web listens on every address of the server, not only on its own 127.0.0.1
  setv WEB_BIND 0.0.0.0
  echo "NEW_ENV: .env created"
else
  echo ".env exists - passwords and the database stay"
fi
# a .env from before WEB_BIND: without the line web listens on 127.0.0.1 only; a WEB_BIND line stays as it is
grep -q "^WEB_BIND=" .env || echo "WEB_BIND=0.0.0.0" >> .env
# localhost: the container health check calls the app by this name
setv ALLOWED_HOSTS "$IP,localhost"
# settings.py reads the domain; docker compose reads COMPOSE_FILE, so every command here, the timers and the
# auto-update take the same files
setv SITE_DOMAIN "$DOMAIN"
setv PROXY_NETWORK "$NETWORK"
if [ -n "$NETWORK" ]; then setv COMPOSE_FILE docker-compose.yml:docker-compose.proxy.yml
elif [ -n "$DOMAIN" ]; then setv COMPOSE_FILE docker-compose.yml:docker-compose.caddy.yml
else setv COMPOSE_FILE docker-compose.yml; fi
