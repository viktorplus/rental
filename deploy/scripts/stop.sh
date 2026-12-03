#!/usr/bin/env bash
# Stops the server: EC2 hours stop; the disk (and the Elastic IP, if on) are still billed. Data stays.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
aws_only
check_tools
ID="$(server_id)"
[ -n "$ID" ] || die "the server is not created - nothing to stop"

st="$(server_state "$ID")"
case "$st" in
  stopped) echo "server $ID is already stopped" ;;
  running|pending|stopping)
    say "Stopping server $ID"
    [ "$st" = stopping ] || aws ec2 stop-instances --instance-ids "$ID" >/dev/null
    aws ec2 wait instance-stopped --instance-ids "$ID"
    echo "stopped" ;;
  *) die "server $ID is $st" ;;
esac

echo "Server $ID is stopped (start.cmd - start it)" > "$STATE/info.txt"
cat <<EOM

Stopped. The database and .env stay on the disk; start - start.cmd, delete for good - destroy.cmd.
While it is stopped, AWS charges only for:
  - the disk, $VOLUME_SIZE GB (gp3, about \$0.10 per GB a month in Frankfurt);
EOM
if [ "$EIP" = true ]; then
  echo "  - the Elastic IP (about \$0.005 an hour, ~\$3.6 a month) - the address is kept."
else
  echo "Without an Elastic IP the server gets a NEW IP after start.cmd."
fi
