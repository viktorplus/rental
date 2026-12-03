# One EC2 server with Docker: MySQL runs in a container next to the app, WhiteNoise serves static files,
# so neither RDS nor S3 is needed. Values come from terraform.tfvars, which deploy.sh writes.
# The provider version and its checksums are fixed in .terraform.lock.hcl next to this file (it is in git).

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# Credentials come from ~/.aws/credentials (aws configure), never from this folder
provider "aws" {
  region = var.region
}

resource "aws_security_group" "web" {
  name        = var.name
  description = "SSH from admin IP, HTTP from anywhere"
  vpc_id      = var.vpc_id

  ingress {
    description = "SSH only from the admin IP"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.ssh_allowed_cidr]
  }

  ingress {
    description = "HTTP from the internet"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # Only with SITE_DOMAIN in config.env: Caddy listens there
  dynamic "ingress" {
    for_each = var.https ? [443] : []
    content {
      description = "HTTPS from the internet"
      from_port   = 443
      to_port     = 443
      protocol    = "tcp"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = var.name }
}

data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
}

resource "aws_instance" "web" {
  ami                         = data.aws_ami.amazon_linux_2023.id
  instance_type               = var.instance_type
  key_name                    = var.name
  subnet_id                   = var.subnet_id
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.web.id]

  # Installs Docker, Compose and Buildx only; code and .env arrive later over SSH (user_data is visible in the console)
  user_data = templatefile("${path.module}/user_data.sh", { ssh_user = var.ssh_user, app_home = var.app_home })

  # IMDSv2 only
  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_size           = var.volume_size
    encrypted             = true
    delete_on_termination = true
  }

  # a newer AMI must not replace a running server (and its database) on the next deploy
  lifecycle {
    ignore_changes = [ami]
  }

  tags = { Name = var.name }
}

# Elastic IP: a fixed public address that survives stop/start. While the server runs it costs the same as
# the ordinary public IP; while the server is stopped it is billed on its own. deploy.sh passes ELASTIC_IP.
resource "aws_eip" "web" {
  count    = var.elastic_ip ? 1 : 0
  domain   = "vpc"
  instance = aws_instance.web.id
  tags     = { Name = var.name }
}

variable "elastic_ip" {
  type    = bool
  default = false
}

variable "https" {
  type    = bool
  default = false
}

variable "region" { type = string }
variable "name" { type = string }
variable "instance_type" { type = string }
variable "volume_size" { type = number }
variable "vpc_id" { type = string }
variable "subnet_id" { type = string }
variable "ssh_allowed_cidr" { type = string }

# SSH_USER and APP_HOME of config.env; the defaults are for a terraform.tfvars written before these two lines
variable "ssh_user" {
  type    = string
  default = "ec2-user"
}
variable "app_home" {
  type    = string
  default = "/home/ec2-user/app"
}

# Without Elastic IP this is the address at apply time; the scripts ask AWS for the current one
output "public_ip" {
  value = var.elastic_ip ? aws_eip.web[0].public_ip : aws_instance.web.public_ip
}

output "instance_id" {
  value = aws_instance.web.id
}
