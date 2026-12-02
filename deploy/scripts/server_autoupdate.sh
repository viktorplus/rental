#!/bin/bash
# Runs ON the server (ec2-user), called by autoupdate.sh in two parts:
#   key        - creates the deploy key of the server once, checks github.com, prints the public key;
#   clone REPO - turns ~/app into a clone of the deploy branch (.env and backups/ stay) and starts the update timer.
# The private key never leaves the server; GitHub gets only the public one, as a read-only deploy key.
set -euo pipefail
KEY=~/.ssh/deploy_key
HOSTS=~/.ssh/known_hosts_github
# The ED25519 host key fingerprint GitHub publishes ("GitHub's SSH key fingerprints" in the GitHub docs):
# a host that answers with another key is not GitHub, and the server does not talk to it.
GITHUB_ED25519=SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU
GIT_SSH="ssh -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=$HOSTS -o StrictHostKeyChecking=yes"
export GIT_SSH_COMMAND="$GIT_SSH"
# The last deploy commit whose containers came up (written after a successful build, read by the timer)
BUILT=~/.app-built

# ~/app.old goes away only when its .env is the same as the one in ~/app. A run that stopped between the two mv below
# left the only .env in ~/app.old; deploy.cmd after that makes a new ~/app with new passwords, the database volume
# still knows the old ones - such ~/app.old is kept, and the script stops.
drop_old() {
  [ -d ~/app.old ] || return 0
  [ -d ~/app ] || { echo "~/app is missing, ~/app.old is kept: mv ~/app.old ~/app, then run autoupdate.cmd again" >&2; exit 1; }
  cmp -s ~/app.old/.env ~/app/.env || {
    echo "~/app.old/.env is not the same as ~/app/.env (or one of them is missing), ~/app.old is kept." >&2
    # cp only when ~/app/.env is missing: an existing one may hold a newer edit
    if [ -f ~/app/.env ]; then
      echo "The database keeps the passwords of the first .env, usually ~/app.old/.env: compare the two files" >&2
      echo "(diff ~/app.old/.env ~/app/.env) and keep in ~/app/.env the passwords the database knows," >&2
    else
      echo "The database keeps the passwords of ~/app.old/.env: cp ~/app.old/.env ~/app/.env," >&2
    fi
    echo "then rm -rf ~/app.old and run autoupdate.cmd again" >&2
    exit 1
  }
  rm -rf ~/app.old
}

case "${1:-}" in
key)
  command -v git >/dev/null || sudo dnf install -y -q git >/dev/null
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
  REPO="$2"
  heads="$(git ls-remote --heads "$REPO" deploy)" \
    || { echo "GitHub does not let the server in: is the deploy key added to $REPO?" >&2; exit 1; }
  [ -n "$heads" ] || { echo "$REPO has no deploy branch yet: push to main and wait for green checks" >&2; exit 1; }

  # The timer of an earlier run must not start a second build while ~/app is swapped: it is stopped here (with a run
  # that has already started) and started again when the script ends, on an error as well
  if systemctl is-active -q app-autoupdate.timer; then
    # the trap comes first: a stop that fails half-way leaves the timer stopped otherwise
    trap 'sudo systemctl start app-autoupdate.timer' EXIT
    sudo systemctl stop app-autoupdate.timer app-autoupdate.service
  fi
  drop_old
  rm -rf ~/app.new
  git clone -q --branch deploy --single-branch "$REPO" ~/app.new
  git -C ~/app.new config core.sshCommand "$GIT_SSH"
  cp -p ~/app/.env ~/app.new/.env
  # copies of the database (backup_mysql.sh) are not in git: they move to the clone with .env
  if [ -d ~/app/backups ]; then cp -rp ~/app/backups ~/app.new/backups; fi
  # The folder name stays app: Compose names the containers and volumes (the database) after it
  mv ~/app ~/app.old && mv ~/app.new ~/app
  (cd ~/app && docker compose up -d --build 2>&1 | tail -4)
  git -C ~/app rev-parse HEAD > "$BUILT"
  drop_old

  sudo tee /usr/local/bin/app-autoupdate >/dev/null <<'EOF'
#!/bin/bash
# Started by app-autoupdate.timer every minute: a new commit in the deploy branch -> code -> containers.
set -euo pipefail
APP=/home/ec2-user/app
# Compared with the last built commit, not with HEAD: a failed build leaves the mark as it was,
# so the next minute tries the same commit again
BUILT=/home/ec2-user/.app-built
cd "$APP"
git fetch -q origin deploy
target="$(git rev-parse origin/deploy)"
[ -f "$BUILT" ] && [ "$(cat "$BUILT")" = "$target" ] && exit 0
# .env and backups/ are not tracked by git: reset leaves them as they are
git reset -q --hard "$target"
echo "updating to $(git log -1 --format='%h %s')"
docker compose up -d --build
docker image prune -f >/dev/null
echo "$target" > "$BUILT"
echo "updated"
EOF
  sudo chmod 755 /usr/local/bin/app-autoupdate

  sudo tee /etc/systemd/system/app-autoupdate.service >/dev/null <<'EOF'
[Unit]
Description=Update the app from the deploy branch
After=docker.service

[Service]
Type=oneshot
User=ec2-user
ExecStart=/usr/local/bin/app-autoupdate
EOF

  sudo tee /etc/systemd/system/app-autoupdate.timer >/dev/null <<'EOF'
[Unit]
Description=Check the deploy branch every minute

[Timer]
OnCalendar=minutely
AccuracySec=10s

[Install]
WantedBy=timers.target
EOF

  sudo systemctl daemon-reload
  sudo systemctl enable --now app-autoupdate.timer
  echo "app-autoupdate.timer: $(systemctl is-active app-autoupdate.timer); code: $(git -C ~/app log -1 --format='%h %s')"
  ;;
*)
  echo "usage: server_autoupdate.sh key | clone REPO" >&2
  exit 1
  ;;
esac
