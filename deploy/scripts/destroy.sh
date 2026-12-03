#!/usr/bin/env bash
# Deletes everything deploy.sh created in AWS (server, security group, Elastic IP, key pair) and the local state.
# Works for a running or a stopped server. terraform/.terraform.lock.hcl stays: it is part of the project (git).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
aws_only
check_tools

echo "The server $NAME (running or stopped, with its database), the security group,"
echo "the Elastic IP (if any) and the key pair $NAME in $REGION will be deleted."
confirm "Delete?"

if [ -f "$TF/terraform.tfstate" ]; then
  say "terraform destroy"
  tf init
  tf destroy -auto-approve
  grep -E '^Destroy complete' "$STATE/terraform.log" | tail -n 1
fi

say "Key pair $NAME"
if aws ec2 describe-key-pairs --key-names "$NAME" >/dev/null 2>&1; then
  aws ec2 delete-key-pair --key-name "$NAME" >/dev/null && echo "deleted"
else
  echo "AWS does not have it"
fi

say "Check: what is left in AWS with the name $NAME"
left="$(aws ec2 describe-instances --filters Name=tag:Name,Values="$NAME" \
  Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].InstanceId' --output text)"
sg="$(aws ec2 describe-security-groups --filters Name=group-name,Values="$NAME" \
  --query 'SecurityGroups[].GroupId' --output text)"
eip="$(aws ec2 describe-addresses --filters Name=tag:Name,Values="$NAME" --query 'Addresses[].PublicIp' --output text)"
echo "servers: ${left:-none}; security groups: ${sg:-none}; Elastic IP: ${eip:-none}"
[ -z "$left$sg$eip" ] || die "something is left in AWS - check the EC2 console"

rm -rf "$STATE" "$TF/.terraform"
rm -f "$TF/terraform.tfvars" "$TF/terraform.tfstate" "$TF/terraform.tfstate.backup"
say "Deleted. No paid resources are left"
