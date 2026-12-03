#!/usr/bin/env bash
# Shared settings and helpers for deploy.sh, start.sh, stop.sh, destroy.sh, ssh.sh.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../config.env
source "$HERE/config.env"
TF="$HERE/terraform"
STATE="$HERE/.state"
KEY="$STATE/$NAME.pem"
mkdir -p "$STATE"
export AWS_REGION="$REGION" AWS_PAGER=""
case "${ELASTIC_IP:-no}" in yes|true|1) EIP=true ;; *) EIP=false ;; esac

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "program $1 not found - $2"; }

check_tools() {
  need aws "install AWS CLI v2 and run aws configure"
  need terraform "install Terraform (winget install Hashicorp.Terraform)"
  need ssh "Git for Windows (Git Bash) is needed"
  need git "Git for Windows is needed"
  need curl "Git for Windows is needed"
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

ssh_srv() {
  ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new \
      -o UserKnownHostsFile="$STATE/known_hosts" -o LogLevel=ERROR "ec2-user@$IP" "$@"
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

# .env on the server (created once; ALLOWED_HOSTS = current IP every time), then compose up and wait for health.
# Sets NEW_ENV=1 when .env was created now.
env_and_up() {
  say ".env on the server (passwords are generated there and never come here)"
  local out st=""
  out="$(ssh_srv "bash -s $IP" < "$HERE/scripts/server_env.sh")"
  echo "$out"
  NEW_ENV=0
  case "$out" in *NEW_ENV*) NEW_ENV=1 ;; esac

  say "docker compose up -d --build (the first time takes a few minutes)"
  srv_run 4 'cd ~/app && docker compose up -d --build'
  for _ in $(seq 1 40); do
    st="$(ssh_srv 'cd ~/app && docker compose ps --format "{{.Service}}={{.Health}}"' | tr '\n' ' ')"
    case "$st" in *starting*|*unhealthy*|"") printf '.'; sleep 10 ;; *) break ;; esac
  done
  echo; echo "containers: $st"
}

# Checks CHECK_PATH from the internet and writes the addresses to .state/info.txt
check_and_info() {
  say "Check from the internet"
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://$IP$CHECK_PATH")"
  echo "GET http://$IP$CHECK_PATH -> $code"
  [ "$code" = "200" ] || die "the server answered $code; logs: ssh.cmd, then cd app && docker compose logs web"
  local kind="changes after stop and start"
  [ "$EIP" = true ] && kind="fixed (Elastic IP)"
  cat > "$STATE/info.txt" <<EOF
IP:       $IP  ($kind)
Site:     http://$IP/  (the React client)
Swagger:  http://$IP/api/v1/docs/
ReDoc:    http://$IP/api/v1/schema/redoc/
base_url: http://$IP/api/v1  (Postman)
Admin:    http://$IP/admin/
SSH:      ssh.cmd  (or ssh -i "$KEY" ec2-user@$IP)
EOF
  say "Done"
  cat "$STATE/info.txt"
  echo "The server costs money while it runs: stop it - stop.cmd, delete it for good - destroy.cmd"
  [ "${NO_BROWSER:-}" = "1" ] || explorer.exe "http://$IP/api/v1/docs/" 2>/dev/null || true
}
