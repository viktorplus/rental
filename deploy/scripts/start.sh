#!/usr/bin/env bash
# Starts a stopped server, points ALLOWED_HOSTS at its (possibly new) IP and checks the app.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
aws_only
check_tools
ID="$(server_id)"
[ -n "$ID" ] || die "the server is not created - run deploy.cmd first"

st="$(server_state "$ID")"
case "$st" in
  running) echo "server $ID is already running" ;;
  stopped|stopping)
    if [ "$st" = stopping ]; then
      say "The server is still stopping - waiting"
      aws ec2 wait instance-stopped --instance-ids "$ID"
    fi
    say "Starting server $ID"
    aws ec2 start-instances --instance-ids "$ID" >/dev/null
    aws ec2 wait instance-running --instance-ids "$ID"
    echo "started" ;;
  pending)
    aws ec2 wait instance-running --instance-ids "$ID" ;;
  *) die "server $ID is $st" ;;
esac

IP="$(server_ip)"
[ -n "$IP" ] || die "AWS returned no IP of the server"
echo "IP: $IP"
wait_ssh
# containers start by themselves (restart: unless-stopped); env_and_up re-creates web with the new ALLOWED_HOSTS
env_and_up
check_and_info
