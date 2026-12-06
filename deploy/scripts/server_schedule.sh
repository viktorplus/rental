#!/bin/bash
# Runs ON the server as root (deploy.sh: sudo bash -s APP_HOME): systemd timers run commands in the web container as the
# user who came over SSH. Safe to run again: the files are rewritten, the timers stay on.
# Log of a timer: journalctl -u <its name>, complete-bookings for example.
set -euo pipefail
APP="$1"

# timer NAME WHEN COMMAND DESCRIPTION: WHEN is an OnCalendar value (hourly, daily, *:0/10), COMMAND is a command of
# manage.py
timer() {
  # on a shared server the name may be taken by another project: its timer stays as it is
  if [ -f "/etc/systemd/system/$1.service" ] && ! grep -qxF "WorkingDirectory=$APP" "/etc/systemd/system/$1.service"; then
    echo "$1.service on the server belongs to another folder, it is not changed" >&2
    exit 1
  fi
  cat > "/etc/systemd/system/$1.service" <<EOF
[Unit]
Description=$4
After=docker.service

[Service]
Type=oneshot
User=$SUDO_USER
WorkingDirectory=$APP
ExecStart=/usr/bin/docker compose exec -T web python manage.py $3
EOF

  cat > "/etc/systemd/system/$1.timer" <<EOF
[Unit]
Description=Run $1 $2

[Timer]
OnCalendar=$2
# a run missed while the server was stopped happens right after the start
Persistent=true

[Install]
WantedBy=timers.target
EOF

  systemctl daemon-reload
  systemctl enable --now "$1.timer"
  echo "$1.timer ($2): $(systemctl is-active "$1.timer")"
}

# Past confirmed bookings become completed, unanswered requests past check-in become expired
timer complete-bookings hourly complete_bookings "Complete past bookings and expire stale requests"
# Addresses saved without coordinates get another try; with an empty NOMINATIM_USER_AGENT nothing is sent
timer geocode-addresses daily geocode_addresses "Look up the coordinates of addresses without them"
# New and changed listings get their translations; with an empty GEMINI_API_KEY nothing is sent
timer translate-listings hourly translate_listings "Translate new and changed listings"
# The AI rating of listings by their reviews; with an empty GEMINI_API_KEY nothing is sent
timer rate-listings daily rate_listings "Rate listings by their reviews"
# Every login and refresh leaves a row in the token tables: the expired ones are deleted
timer flush-expired-tokens daily flushexpiredtokens "Delete expired refresh tokens"
# Mails left in the queue by a stopped process or a mail server that was down; every ten minutes, while a link of a
# mail still works
timer send-mails "*:0/10" send_mails "Send the mails that wait in the queue"
