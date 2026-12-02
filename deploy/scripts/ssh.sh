#!/usr/bin/env bash
# Opens an SSH session to the deployed server (project in ~/app).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
IP="$(server_ip)"
[ -n "$(server_id)" ] && [ -s "$KEY" ] || die "the server is not deployed - run deploy.cmd first"
[ -n "$IP" ] || die "the server is stopped - run start.cmd first"
echo "The project is in ~/app:  cd app && docker compose ps | logs web | exec web python manage.py ..."
exec ssh -i "$KEY" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$STATE/known_hosts" "ec2-user@$IP"
