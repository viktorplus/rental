#!/bin/bash
# Runs ON your own server (TARGET=ssh) before anything is changed there: bash -s APP_HOME PROXY_NETWORK.
# Only reads. Stops when a program is missing or a name this project takes already belongs to another site.
set -euo pipefail
APP="$1" NETWORK="$2"
NAME="$(basename "$APP")"
stop() { echo "$*" >&2; exit 1; }

for program in docker sudo openssl; do
  command -v "$program" >/dev/null || stop "the server has no $program"
done
docker compose version >/dev/null || stop "the server has no Docker Compose, or this user may not run docker"

# Compose names the containers and the database volume after the folder: on the first deploy the name must be free
if [ ! -d "$APP/apps/bookings" ]; then
  project="label=com.docker.compose.project=$NAME"
  [ -z "$(docker ps -aq --filter "$project"; docker volume ls -q --filter "$project")" ] \
    || stop "the server already has a Compose project $NAME: take another last part of APP_HOME in config.env"
fi

if [ -n "$NETWORK" ]; then
  docker network inspect "$NETWORK" >/dev/null || stop "the server has no Docker network $NETWORK"
  # In the shared network web answers to rental-web and, as Compose always adds the name of the service, to web.
  # A site that already has one of these names there would get half of its visitors sent to this project.
  for id in $(docker network inspect "$NETWORK" --format '{{range $id, $c := .Containers}}{{$id}} {{end}}'); do
    [ "$(docker inspect "$id" --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')" = "$APP" ] \
      && continue
    names=" $(docker inspect "$id" --format "{{range (index .NetworkSettings.Networks \"$NETWORK\").DNSNames}}{{.}} {{end}}")"
    case "$names" in
      *" web "*|*" rental-web "*)
        stop "a container in $NETWORK already answers to web or rental-web:$names
Make a network only for Caddy and this site (docker network create rental-proxy, then docker network connect
rental-proxy and the name of the Caddy container) and set PROXY_NETWORK=rental-proxy in config.env" ;;
    esac
  done
fi
echo "ready: Docker, the name $NAME${NETWORK:+, the network $NETWORK}"
