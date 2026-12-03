#!/usr/bin/env bash
# Opens an SSH session to the deployed server (project in APP_HOME).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
find_server
echo "The project is in $APP_HOME:  cd $APP_HOME && docker compose ps | logs web | exec web python manage.py ..."
[ "$TARGET" = aws ] || exec ssh "$SSH_TARGET"
exec ssh -i "$KEY" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$STATE/known_hosts" "$SSH_USER@$IP"
