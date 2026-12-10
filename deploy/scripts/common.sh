#!/usr/bin/env bash
# Shared settings and helpers for deploy.sh, start.sh, stop.sh, destroy.sh, ssh.sh.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../config.env
source "$HERE/config.env"
# Settings kept outside git (your own server) go on top of config.env: DEPLOY_CONFIG=<file> bash deploy/scripts/deploy.sh
if [ -n "${DEPLOY_CONFIG:-}" ]; then
  [ -f "$DEPLOY_CONFIG" ] || { echo "ERROR: DEPLOY_CONFIG=$DEPLOY_CONFIG is not a file" >&2; exit 1; }
  # shellcheck source=/dev/null
  source "$DEPLOY_CONFIG"
  echo "settings: config.env, then $DEPLOY_CONFIG"
fi
TF="$HERE/terraform"
STATE="$HERE/.state"
KEY="$STATE/$NAME.pem"
mkdir -p "$STATE"
export AWS_REGION="$REGION" AWS_PAGER=""
case "${ELASTIC_IP:-no}" in yes|true|1) EIP=true ;; *) EIP=false ;; esac

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "program $1 not found - $2"; }

case "$TARGET" in
  # the settings of the other mode do not count
  aws) SSH_TARGET="" PROXY_NETWORK="" ;;
  ssh)
    [ -n "$SSH_TARGET" ] || die "TARGET=ssh needs SSH_TARGET in config.env: user@address of the server"
    [ -z "$PROXY_NETWORK" ] || [ -n "$SITE_DOMAIN" ] \
      || die "PROXY_NETWORK needs SITE_DOMAIN: the shared Caddy tells its sites apart by the domain" ;;
  *) die "TARGET in config.env is aws or ssh, not $TARGET" ;;
esac

# start.sh, stop.sh and destroy.sh: they act on the whole server, so only on the one deploy.sh created
aws_only() {
  [ "$TARGET" = aws ] || die "TARGET=ssh: $SSH_TARGET is your own server, this script does not touch it"
}

check_tools() {
  need ssh "Git for Windows (Git Bash) is needed"
  need git "Git for Windows is needed"
  need curl "Git for Windows is needed"
  [ "$TARGET" = aws ] || return 0
  need aws "install AWS CLI v2 and run aws configure"
  need terraform "install Terraform (winget install Hashicorp.Terraform)"
  aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1 \
    || die "AWS CLI does not see your keys: run aws configure"
}

# Runs terraform with its whole output in .state/terraform.log; on failure prints the end of the log and stops.
tf() {
  printf '\n== terraform %s (%s)\n' "$1" "$(date '+%F %T')" >> "$STATE/terraform.log"
  if ! terraform -chdir="$TF" "$@" -input=false -no-color >> "$STATE/terraform.log" 2>&1; then
    tail -n 25 "$STATE/terraform.log" >&2
    die "terraform $1 failed; the whole output is in $STATE/terraform.log"
  fi
}

# Instance id from the terraform state (empty if nothing is deployed)
server_id() { terraform -chdir="$TF" output -raw instance_id 2>/dev/null || true; }

# pending | running | stopping | stopped | terminated ... (asks AWS, not the terraform state)
server_state() {
  aws ec2 describe-instances --instance-ids "$1" \
    --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null || echo unknown
}

# Current public IP from AWS: without Elastic IP it changes after every stop/start; empty when stopped
server_ip() {
  local id ip
  id="$(server_id)"
  [ -n "$id" ] || return 0
  ip="$(aws ec2 describe-instances --instance-ids "$id" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' --output text 2>/dev/null || true)"
  [ "$ip" = "None" ] && ip=""
  echo "$ip"
}

# Sets IP of the server that already runs
find_server() {
  if [ "$TARGET" = ssh ]; then
    IP="$(ssh -G "$SSH_TARGET" | awk '$1 == "hostname" {print $2}')"
    return
  fi
  [ -n "$(server_id)" ] && [ -s "$KEY" ] || die "the server is not deployed - run deploy.cmd first"
  IP="$(server_ip)"
  [ -n "$IP" ] || die "the server is stopped - run start.cmd first"
}

ssh_srv() {
  if [ "$TARGET" = ssh ]; then
    # your own key and known_hosts; a server ssh has never seen is refused: enter it once by hand
    ssh -o BatchMode=yes -o ConnectTimeout=10 -o LogLevel=ERROR "$SSH_TARGET" "$@"
    return
  fi
  ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new \
      -o UserKnownHostsFile="$STATE/known_hosts" -o LogLevel=ERROR "$SSH_USER@$IP" "$@"
}

# Runs a command on the server and prints the last $1 lines of its output; on failure prints the end of the output
# and stops: an exit code is never lost in a pipe, so a failed build does not end with "Done" on the old code.
srv_run() {
  local lines="$1" out
  shift
  if ! out="$(ssh_srv "$@" 2>&1)"; then
    printf '%s\n' "$out" | tail -n 25 >&2
    die "failed on the server: $*"
  fi
  printf '%s\n' "$out" | tail -n "$lines"
}

confirm() {
  [ "${YES:-}" = "1" ] && return 0
  read -r -p "$1 [y/N] " a || a=""
  a="${a%$'\r'}"   # input from a cmd window can end with CR
  case "$a" in y|Y|yes) ;; *) echo "Cancelled."; exit 0;; esac
}

# Waits until the server answers over SSH and Docker from user_data is installed
wait_ssh() {
  say "Waiting for the server ($IP): after creation Docker installs in 2-4 minutes, after a start in under a minute"
  for _ in $(seq 1 60); do
    ssh_srv 'test -f /var/lib/cloud/instance/boot-finished && docker compose version' >/dev/null 2>&1 && { echo; return 0; }
    printf '.'; sleep 10
  done
  echo
  die "the server does not answer over SSH or has no Docker: ssh.cmd, then sudo tail /var/log/user-data.log"
}

# ENV_FROM of config.env: the keys of ENV_KEYS come from there into .env on the server, before the containers start.
# ENV_FROM is a file on this computer or <ssh host>:<file> on another server. The values pass in a pipe to ssh: never
# printed, never written anywhere else.
copy_env() {
  [ -n "${ENV_FROM:-}" ] || return 0
  local keys="^($(echo $ENV_KEYS | tr ' ' '|'))=."
  say "Settings from $ENV_FROM: $ENV_KEYS"
  ssh_srv "cat > /tmp/rental-env-copy.sh" < "$HERE/scripts/server_env_copy.sh"
  if [ -f "$ENV_FROM" ]; then
    grep -E "$keys" "$ENV_FROM" | tr -d '\r'
  else
    ssh -o BatchMode=yes -o ConnectTimeout=10 -o LogLevel=ERROR "${ENV_FROM%%:*}" "grep -E '$keys' '${ENV_FROM#*:}'"
  fi | ssh_srv "bash /tmp/rental-env-copy.sh '$APP_HOME'; s=\$?; rm -f /tmp/rental-env-copy.sh; exit \$s" \
    || die "the settings could not be read from $ENV_FROM or written on the server"
}

# .env on the server (created once; the address, the domain and the proxy every time), then compose up and wait until
# web is healthy; when it does not become so, prints the end of its log and stops.
env_and_up() {
  # Let's Encrypt gives a certificate only to the server the domain points to
  if [ -n "$SITE_DOMAIN" ] && [ -z "$PROXY_NETWORK" ]; then
    ssh_srv "getent ahostsv4 '$SITE_DOMAIN'" | grep -qwF "$IP" \
      || die "$SITE_DOMAIN does not point to $IP: add the DNS record A, wait a few minutes and run again"
  fi

  say ".env on the server (passwords are generated there and never come here)"
  local st=""
  ssh_srv "bash -s '$APP_HOME' '$IP' '$SITE_DOMAIN' '$PROXY_NETWORK'" < "$HERE/scripts/server_env.sh"
  copy_env

  say "docker compose up -d --build (the first time takes a few minutes)"
  srv_run 4 "cd '$APP_HOME' && docker compose up -d --build --remove-orphans"
  for _ in $(seq 1 40); do
    st="$(ssh_srv "cd '$APP_HOME' && docker compose ps --format '{{.Service}}={{.Health}}'" | tr '\n' ' ')"
    case "$st" in *web=healthy*) echo; echo "containers: $st"; return ;; esac
    printf '.'; sleep 10
  done
  echo
  ssh_srv "cd '$APP_HOME' && docker compose logs --tail 40 web" >&2 || true
  die "web is not healthy (containers: $st); the end of its log is above"
}

# The shared Caddy belongs to all sites of the server: its Caddyfile is changed by hand, this only prints what to do.
# The block is added to the file in place (>>): a file replaced by a new one stays the old one inside the container.
proxy_help() {
  cat <<EOF

The containers run; the shared Caddy does not know the site yet. On the server (CADDYFILE - its file on the server,
CADDY - its container; docker inspect CADDY shows where the file is mounted), connect the Caddy to the network
$PROXY_NETWORK - its other networks stay; skip the first line if docker network inspect $PROXY_NETWORK lists it:

  docker network connect $PROXY_NETWORK CADDY
  cp -p CADDYFILE CADDYFILE.before-$SITE_DOMAIN
  cat >> CADDYFILE <<'SITE'

$SITE_DOMAIN {
	reverse_proxy rental-web:8000
}
SITE
  docker exec CADDY caddy validate --config /etc/caddy/Caddyfile
  docker exec CADDY caddy reload --config /etc/caddy/Caddyfile

validate failed - put the copy back (cat CADDYFILE.before-$SITE_DOMAIN > CADDYFILE) and do not reload. No restart of
the container is needed. The DNS record A of $SITE_DOMAIN points to $IP. Then: curl -I https://$SITE_DOMAIN$CHECK_PATH
EOF
}

# Checks CHECK_PATH from the internet and writes the addresses to .state/info.txt
check_and_info() {
  say "Check from the internet"
  local url="http://$IP" code
  [ -z "$SITE_DOMAIN" ] || url="https://$SITE_DOMAIN"
  # a new certificate takes Caddy up to a minute
  for _ in $(seq 1 12); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$url$CHECK_PATH" || true)"
    [ "$code" != "200" ] && [ -n "$SITE_DOMAIN" ] && [ -z "$PROXY_NETWORK" ] || break
    printf '.'; sleep 5
  done
  echo "GET $url$CHECK_PATH -> $code"
  if [ "$code" != "200" ] && [ -n "$PROXY_NETWORK" ]; then
    proxy_help
    return
  fi
  [ "$code" = "200" ] || die "the server answered $code; logs: ssh.cmd, then cd $APP_HOME && docker compose logs web"
  local kind="changes after stop and start" login="ssh -i \"$KEY\" $SSH_USER@$IP"
  [ "$EIP" = true ] && kind="fixed (Elastic IP)"
  [ "$TARGET" = ssh ] && kind="your own server" login="ssh $SSH_TARGET"
  cat > "$STATE/info.txt" <<EOF
IP:       $IP  ($kind)
Site:     $url/
Swagger:  $url/api/v1/docs/
ReDoc:    $url/api/v1/schema/redoc/
base_url: $url/api/v1  (Postman)
Admin:    $url/admin/
SSH:      ssh.cmd  (or $login)
EOF
  say "Done"
  cat "$STATE/info.txt"
  [ "$TARGET" = ssh ] || echo "The server costs money while it runs: stop it - stop.cmd, delete it for good - destroy.cmd"
  [ "${NO_BROWSER:-}" = "1" ] || explorer.exe "$url/api/v1/docs/" 2>/dev/null || true
}
