#!/bin/bash
# Runs ON the server (SSH_USER of config.env), called by autoupdate.sh in two parts, with the project folder first:
#   APP_HOME key        - creates the deploy key of the server once, checks github.com, prints the public key;
#   APP_HOME clone REPO - turns APP_HOME into a clone of the deploy branch (.env and backups/ stay) and starts the
#                         update timer.
# The private key never leaves the server; GitHub gets only the public one, as a read-only deploy key.
set -euo pipefail
APP="$1"
# The last part of the path names the key, the timer and the files next to the folder: another project on the same
# server keeps its own
NAME="$(basename "$APP")"
KEY=~/.ssh/deploy_key_$NAME
HOSTS=~/.ssh/known_hosts_github
# The ED25519 host key fingerprint GitHub publishes ("GitHub's SSH key fingerprints" in the GitHub docs):
# a host that answers with another key is not GitHub, and the server does not talk to it.
GITHUB_ED25519=SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU
GIT_SSH="ssh -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=$HOSTS -o StrictHostKeyChecking=yes"
export GIT_SSH_COMMAND="$GIT_SSH"
# The last deploy commit whose containers came up (written after a successful build, read by the timer)
BUILT="$(dirname "$APP")/.$NAME-built"

# $APP.old goes away only when its .env is the same as the one in $APP. A run that stopped between the two mv below
# left the only .env in $APP.old; deploy.cmd after that makes a new $APP with new passwords, the database volume
# still knows the old ones - such $APP.old is kept, and the script stops.
drop_old() {
  [ -d "$APP.old" ] || return 0
  [ -d "$APP" ] || { echo "$APP is missing, $APP.old is kept: mv $APP.old $APP, then run autoupdate.cmd again" >&2; exit 1; }
  cmp -s "$APP.old/.env" "$APP/.env" || {
    echo "$APP.old/.env is not the same as $APP/.env (or one of them is missing), $APP.old is kept." >&2
    # cp only when $APP/.env is missing: an existing one may hold a newer edit
    if [ -f "$APP/.env" ]; then
      echo "The database keeps the passwords of the first .env, usually $APP.old/.env: compare the two files" >&2
      echo "(diff $APP.old/.env $APP/.env) and keep in $APP/.env the passwords the database knows," >&2
    else
      echo "The database keeps the passwords of $APP.old/.env: cp $APP.old/.env $APP/.env," >&2
    fi
    echo "then rm -rf $APP.old and run autoupdate.cmd again" >&2
    exit 1
  }
  rm -rf "$APP.old"
}

case "${2:-}" in
key)
  # Amazon Linux has dnf, Ubuntu and Debian have apt-get
  command -v git >/dev/null || sudo dnf install -y -q git >/dev/null 2>&1 || sudo apt-get install -y -qq git >/dev/null
  mkdir -p ~/.ssh && chmod 700 ~/.ssh
  [ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "deploy-key@$(hostname)" -f "$KEY"
  ssh-keyscan -t ed25519 github.com 2>/dev/null > "$HOSTS.new"
  fingerprint="$(ssh-keygen -lf "$HOSTS.new" | awk '{print $2}')"
  if [ "$fingerprint" != "$GITHUB_ED25519" ]; then
    rm -f "$HOSTS.new"
    echo "github.com answered with the key $fingerprint, not with the published one - stopped" >&2
    exit 1
  fi
  mv "$HOSTS.new" "$HOSTS"
  cat "$KEY.pub"
  ;;
clone)
  REPO="$3"
  heads="$(git ls-remote --heads "$REPO" deploy)" \
    || { echo "GitHub does not let the server in: is the deploy key added to $REPO?" >&2; exit 1; }
  [ -n "$heads" ] || { echo "$REPO has no deploy branch yet: push to main and wait for green checks" >&2; exit 1; }

  # On a shared server the name may be taken by another project: its auto-update stays as it is. The unit is written
  # before the program, so a program without the unit is not from here either.
  program="/usr/local/bin/$NAME-autoupdate" unit="/etc/systemd/system/$NAME-autoupdate.service"
  if [ -e "$program" ] || [ -e "$unit" ]; then
    grep -qsxF "ExecStart=$program $APP" "$unit" \
      || { echo "$program on the server belongs to another folder, it is not changed" >&2; exit 1; }
  fi
  # $APP.new of an earlier run that broke off has the key of this project in its settings; another folder stays
  if [ -e "$APP.new" ]; then
    [ "$(git config --file "$APP.new/.git/config" core.sshCommand)" = "$GIT_SSH" ] \
      || { echo "$APP.new was not made by this script and is kept: rename it and run autoupdate.cmd again" >&2; exit 1; }
    rm -rf "$APP.new"
  fi

  # The timer of an earlier run must not start a second build while $APP is swapped: it is stopped here (with a run
  # that has already started) and started again when the script ends, on an error as well
  if systemctl is-active -q "$NAME-autoupdate.timer"; then
    # the trap comes first: a stop that fails half-way leaves the timer stopped otherwise
    trap 'sudo systemctl start $NAME-autoupdate.timer' EXIT
    sudo systemctl stop "$NAME-autoupdate.timer" "$NAME-autoupdate.service"
  fi
  drop_old
  git clone -q -c core.sshCommand="$GIT_SSH" --branch deploy --single-branch "$REPO" "$APP.new"
  cp -p "$APP/.env" "$APP.new/.env"
  # copies of the database (backup_mysql.sh) are not in git: they move to the clone with .env
  if [ -d "$APP/backups" ]; then cp -rp "$APP/backups" "$APP.new/backups"; fi
  # The folder name stays: Compose names the containers and volumes (the database) after it
  mv "$APP" "$APP.old" && mv "$APP.new" "$APP"
  (cd "$APP" && docker compose up -d --build 2>&1 | tail -4)
  git -C "$APP" rev-parse HEAD > "$BUILT"
  drop_old

  sudo tee "$unit" >/dev/null <<EOF
[Unit]
Description=Update $APP from the deploy branch
After=docker.service

[Service]
Type=oneshot
User=$(id -un)
ExecStart=$program $APP
EOF

  sudo tee "$program" >/dev/null <<'EOF'
#!/bin/bash
# Started by the autoupdate timer every minute with APP_HOME: a new commit in the deploy branch -> code -> containers.
set -euo pipefail
APP="$1"
NAME="$(basename "$APP")"
# Compared with the last built commit, not with HEAD: a failed build leaves the mark as it was,
# so the next minute tries the same commit again
BUILT="$(dirname "$APP")/.$NAME-built"
cd "$APP"
git fetch -q origin deploy
target="$(git rev-parse origin/deploy)"
[ -f "$BUILT" ] && [ "$(cat "$BUILT")" = "$target" ] && exit 0
# .env and backups/ are not tracked by git: reset leaves them as they are
git reset -q --hard "$target"
echo "updating to $(git log -1 --format='%h %s')"
docker compose up -d --build
# only the old images of this project, not of others on the server; Compose writes its name in lower case, without dots
project="$(tr '[:upper:]' '[:lower:]' <<< "$NAME" | tr -cd 'a-z0-9_-' | sed 's/^[_-]*//')"
docker image prune -f --filter "label=com.docker.compose.project=$project" >/dev/null
echo "$target" > "$BUILT"
echo "updated"
EOF
  sudo chmod 755 "$program"

  sudo tee "/etc/systemd/system/$NAME-autoupdate.timer" >/dev/null <<'EOF'
[Unit]
Description=Check the deploy branch every minute

[Timer]
OnCalendar=minutely
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

  sudo systemctl daemon-reload
  sudo systemctl enable --now "$NAME-autoupdate.timer"
  echo "$NAME-autoupdate.timer: $(systemctl is-active "$NAME-autoupdate.timer"); code: $(git -C "$APP" log -1 --format='%h %s')"
  ;;
*)
  echo "usage: server_autoupdate.sh APP_HOME key | APP_HOME clone REPO" >&2
  exit 1
  ;;
esac
