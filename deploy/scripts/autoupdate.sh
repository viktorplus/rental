#!/usr/bin/env bash
# Turns on auto-update once: the server pulls the deploy branch from GitHub with its own read-only key and rebuilds
# the containers when a new commit arrives. After this, a git push to main replaces deploy.cmd.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
check_tools
APP="$(cd "$HERE/$APP_DIR" 2>/dev/null && pwd)" || die "no project folder APP_DIR=$APP_DIR (config.env)"
url="$(git -C "$APP" remote get-url origin 2>/dev/null)" \
  || die "the project has no remote origin: create a repository on GitHub and push main first"
case "$url" in
  https://github.com/*) path="${url#https://github.com/}" ;;
  git@github.com:*) path="${url#git@github.com:}" ;;
  *) die "origin is not on GitHub: $url" ;;
esac
# The server reads over SSH with its deploy key, so the address is the SSH one even if origin is https
REPO="git@github.com:${path%.git}.git"

[ -n "$(server_id)" ] && [ -s "$KEY" ] || die "the server is not deployed - run deploy.cmd first"
IP="$(server_ip)"
[ -n "$IP" ] || die "the server is stopped - run start.cmd first"
echo "server: $IP, repository: $REPO"

say "Deploy key of the server (github.com is checked against its published key)"
pub="$(ssh_srv "bash -s key" < "$HERE/scripts/server_autoupdate.sh")"
cat <<EOF

$pub

Add this line on GitHub: the repository -> Settings -> Deploy keys -> Add deploy key.
Title - any (for example, server); "Allow write access" stays OFF: the server only reads.
EOF
confirm "Is the key added?"

say "~/app becomes a clone of the deploy branch (.env and backups/ stay), timer every minute"
ssh_srv "bash -s clone $REPO" < "$HERE/scripts/server_autoupdate.sh"

say "Done"
echo "Now: commit -> git push -> green checks on GitHub -> in 1-2 minutes the server runs the new code."
echo "Server log: ssh.cmd, then journalctl -u app-autoupdate"
