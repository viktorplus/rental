#!/bin/bash
# Runs ON the server as root (deploy.sh: sudo bash -s): systemd timers run commands in the web container.
# complete-bookings, every hour: past confirmed bookings become completed, unanswered requests past check-in become
# expired. geocode-addresses, once a day: addresses that got no coordinates when they were saved (no network, not
# found) get another try; with an empty NOMINATIM_USER_AGENT in .env the command sends nothing.
# Safe to run again: the files are rewritten, the timers stay on.
# Log: journalctl -u complete-bookings, journalctl -u geocode-addresses
set -euo pipefail

cat > /etc/systemd/system/complete-bookings.service <<'EOF'
[Unit]
Description=Complete past bookings and expire stale requests
After=docker.service

[Service]
Type=oneshot
User=ec2-user
WorkingDirectory=/home/ec2-user/app
ExecStart=/usr/bin/docker compose exec -T web python manage.py complete_bookings
EOF

cat > /etc/systemd/system/complete-bookings.timer <<'EOF'
[Unit]
Description=Run complete-bookings every hour

[Timer]
OnCalendar=hourly
# a run missed while the server was stopped happens right after the start
Persistent=true

[Install]
WantedBy=timers.target
EOF

cat > /etc/systemd/system/geocode-addresses.service <<'EOF'
[Unit]
Description=Look up the coordinates of addresses without them
After=docker.service

[Service]
Type=oneshot
User=ec2-user
WorkingDirectory=/home/ec2-user/app
ExecStart=/usr/bin/docker compose exec -T web python manage.py geocode_addresses
EOF

cat > /etc/systemd/system/geocode-addresses.timer <<'EOF'
[Unit]
Description=Run geocode-addresses once a day

[Timer]
OnCalendar=daily
# a run missed while the server was stopped happens right after the start
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now complete-bookings.timer geocode-addresses.timer
echo "complete-bookings.timer: $(systemctl is-active complete-bookings.timer)"
echo "geocode-addresses.timer: $(systemctl is-active geocode-addresses.timer)"
