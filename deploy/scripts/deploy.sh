#!/usr/bin/env bash
# One-click deploy: server (TARGET=aws - Terraform creates it, TARGET=ssh - yours) -> code over SSH -> .env on the
# server -> docker compose up.
# Run again to ship a new commit: the server is reused, .env and the database stay.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

say "Programs and access"
check_tools
APP="$(cd "$HERE/$APP_DIR" 2>/dev/null && pwd)" || die "no project folder APP_DIR=$APP_DIR (config.env)"
git -C "$APP" rev-parse HEAD >/dev/null 2>&1 || die "$APP is not a git repository with commits"
for f in Dockerfile docker-compose.yml .env.example; do
  git -C "$APP" cat-file -e "HEAD:$f" 2>/dev/null || die "the last commit of $APP has no $f"
done
echo "project: $APP @ $(git -C "$APP" log -1 --format='%h %s')"
[ -z "$(git -C "$APP" status --porcelain)" ] || echo "NOTE: there are uncommitted changes - only the commit goes to the server"

if [ "$TARGET" = ssh ]; then
  say "Server $SSH_TARGET"
  find_server
  ssh_srv "bash -s '$APP_HOME' '$PROXY_NETWORK'" < "$HERE/scripts/server_check.sh" \
    || die "$SSH_TARGET is not ready, nothing was changed there (see above)"
else
  echo "account: $(aws sts get-caller-identity --query Arn --output text | sed -E 's/[0-9]{12}/<account>/')"
  ID="$(server_id)"
  if [ -n "$ID" ]; then
    st="$(server_state "$ID")"
    case "$st" in
      running) echo "server $ID exists - updating the code" ;;
      stopped) die "server $ID is stopped - run start.cmd first" ;;
      *) die "server $ID is $st - wait a minute and run again" ;;
    esac
  else
    echo
    echo "A PAID server $INSTANCE_TYPE ($NAME) will be created in $REGION, Elastic IP: $EIP."
    echo "Stop it - stop.cmd, delete it - destroy.cmd"
    confirm "Create the server?"

    say "Key pair $NAME"
    if [ ! -s "$KEY" ]; then
      if aws ec2 describe-key-pairs --key-names "$NAME" >/dev/null 2>&1; then
        die "AWS already has a key pair $NAME, but there is no file $KEY. Delete the pair (destroy.cmd) or change NAME"
      fi
      aws ec2 create-key-pair --key-name "$NAME" --key-type ed25519 \
        --query KeyMaterial --output text | tr -d '\r' | sed -e '$a\' > "$KEY"
      chmod 600 "$KEY"
    fi
    ssh-keygen -y -f "$KEY" >/dev/null || die "the key file $KEY cannot be read"
    echo "key: $KEY"

    say "Network: default VPC, your IP"
    VPC="$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)"
    [ "$VPC" != "None" ] && [ -n "$VPC" ] || die "$REGION has no default VPC"
    ZONES="$(aws ec2 describe-instance-type-offerings --location-type availability-zone \
      --filters Name=instance-type,Values="$INSTANCE_TYPE" --query 'InstanceTypeOfferings[].Location' --output text)"
    SUBNET=""
    for z in $ZONES; do
      SUBNET="$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$VPC" Name=default-for-az,Values=true \
        Name=availability-zone,Values="$z" --query 'Subnets[0].SubnetId' --output text)"
      [ "$SUBNET" != "None" ] && [ -n "$SUBNET" ] && break
    done
    [ "$SUBNET" != "None" ] && [ -n "$SUBNET" ] || die "no public subnet for $INSTANCE_TYPE"
    MYIP="$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')"
    echo "VPC $VPC, subnet $SUBNET, SSH only from $MYIP"

    cat > "$TF/terraform.tfvars" <<EOF
region           = "$REGION"
name             = "$NAME"
instance_type    = "$INSTANCE_TYPE"
volume_size      = $VOLUME_SIZE
vpc_id           = "$VPC"
subnet_id        = "$SUBNET"
ssh_allowed_cidr = "$MYIP/32"
ssh_user         = "$SSH_USER"
app_home         = "$APP_HOME"
EOF
  fi

  # ELASTIC_IP and the HTTPS port are passed on every run: switching ELASTIC_IP or SITE_DOMAIN in config.env adds or
  # releases them on the next deploy
  say "Terraform: server (Elastic IP: $EIP)"
  tf init
  tf apply -auto-approve -var "elastic_ip=$EIP" -var "https=$([ -n "$SITE_DOMAIN" ] && echo true || echo false)"
  grep -E '^Apply complete' "$STATE/terraform.log" | tail -n 1
  IP="$(server_ip)"
  [ -n "$IP" ] || die "AWS returned no IP of the server"
  echo "IP: $IP"

  wait_ssh
fi

# APP_HOME is emptied below: a folder that holds anything but this project is never touched (.env and backups/ alone
# are left by an upload that broke off)
ssh_srv "cd '$APP_HOME' 2>/dev/null || exit 0
  test -d apps/bookings || test -z \"\$(ls -A | grep -vxF -e .env -e backups)\"" \
  || die "$APP_HOME on the server holds something else: set APP_HOME in config.env to a folder of this project only"

if ssh_srv "test -d '$APP_HOME/.git'"; then
  # autoupdate.cmd made APP_HOME a clone of the deploy branch: an archive would mix a commit into that clone
  say "Code: auto-update is on - git push to main, the server pulls the deploy branch itself"
else
  say "Code: the last commit of the project -> $APP_HOME"
  # APP_HOME is replaced by the commit except .env and backups/ (copies of the database, backup_mysql.sh):
  # files deleted from the repo disappear from the server too.
  # The database and logs live in Docker volumes, not in APP_HOME. The deploy folder stays out of the archive
  # (export-ignore in .gitattributes of the project).
  git -C "$APP" -c core.autocrlf=false archive --format=tar HEAD \
    | ssh_srv "mkdir -p '$APP_HOME' && cd '$APP_HOME' \
      && find . -mindepth 1 -maxdepth 1 ! -name .env ! -name backups -exec rm -rf {} + && tar -x"
fi

env_and_up

if [ -n "$SEED_COMMAND" ]; then
  # the database is asked, not .env: a deploy that broke off leaves .env and an empty database
  count="from apps.users.models import User; print(User.objects.count())"
  users="$(ssh_srv "cd '$APP_HOME' && docker compose exec -T web python manage.py shell -v 0 -c '$count'")" \
    || die "the database does not answer"
  if [ "$users" = 0 ]; then
    say "Filling the empty database: $SEED_COMMAND"
    srv_run 8 "cd '$APP_HOME' && docker compose exec -T web $SEED_COMMAND"
  fi
fi

say "Schedule: the timers of the project (systemd)"
ssh_srv "sudo bash -s '$APP_HOME'" < "$HERE/scripts/server_schedule.sh"

check_and_info
