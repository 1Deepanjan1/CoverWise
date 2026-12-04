#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 22.04/24.04 VM for CoverWise, then the first deploy.
#
#   sudo bash scripts/deploy/bootstrap-vm.sh --domain coverwise.example.com [--email you@example.com] [--no-tls]
#   sudo bash scripts/deploy/bootstrap-vm.sh --domain 203.0.113.10 --no-tls            # bare IP, HTTP only
#   add --with-ai to also start the optional AI services (pgvector knowledge base, fake provider; needs ~2 GB more RAM)
#
# Run from the release directory that push-to-vm.ps1 unpacked (default /opt/coverwise/app). Idempotent: safe to
# re-run after a VM reset. Installs only free software: Docker Engine + Compose plugin, Nginx, Certbot, UFW.
# It does not create cloud resources and makes no paid API calls.
set -euo pipefail
cd "$(dirname "$0")/../.."

DOMAIN=""
EMAIL=""
TLS=1
ENV_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="$2"; shift 2 ;;
    --email) EMAIL="$2"; shift 2 ;;
    --no-tls) TLS=0; shift ;;
    --with-ai) ENV_ARGS+=(--with-ai); shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$DOMAIN" ]] || { echo "usage: sudo $0 --domain <host name or IP> [--email <for Let's Encrypt>] [--no-tls]" >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
[[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "invalid --domain" >&2; exit 2; }
APP_USER="${SUDO_USER:-root}"
say() { printf '\n== %s\n' "$*"; }

say "System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq ca-certificates curl gnupg nginx ufw openssl unattended-upgrades

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  say "Docker Engine + Compose plugin (official Docker apt repository)"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
[[ "$APP_USER" != "root" ]] && usermod -aG docker "$APP_USER"
docker compose version

say "Docker log rotation"
if [[ ! -f /etc/docker/daemon.json ]]; then
  echo '{"log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}}' > /etc/docker/daemon.json
  systemctl restart docker
fi

say "Firewall: SSH, HTTP, HTTPS only"
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null
ufw status | sed -n '1,10p'

say "Nginx"
sed "s/__SERVER_NAME__/$DOMAIN/" scripts/deploy/nginx-coverwise.conf.template > /etc/nginx/sites-available/coverwise
ln -sf /etc/nginx/sites-available/coverwise /etc/nginx/sites-enabled/coverwise
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

say "Secrets (.env)"
sudo -u "$APP_USER" bash scripts/deploy/generate-env.sh --domain "$DOMAIN" "${ENV_ARGS[@]}"

say "First deploy"
SKIP_BACKUP=1 bash scripts/deploy/deploy.sh

if [[ $TLS -eq 1 ]]; then
  if [[ "$DOMAIN" =~ ^[0-9.]+$ ]]; then
    echo "Skipping TLS: Let's Encrypt needs a DNS name, not an IP address."
  elif [[ -z "$EMAIL" ]]; then
    echo "Skipping TLS: pass --email to request a Let's Encrypt certificate."
  else
    say "TLS certificate (Let's Encrypt, free)"
    apt-get install -yq certbot python3-certbot-nginx
    certbot --nginx --non-interactive --agree-tos --redirect -m "$EMAIL" -d "$DOMAIN"
  fi
fi

say "Daily backup at 02:30 UTC (keeps 7)"
cat > /etc/cron.d/coverwise-backup <<CRON
30 2 * * * root cd $(pwd) && bash scripts/deploy/backup.sh >> /var/log/coverwise-backup.log 2>&1
CRON

say "Done"
echo "CoverWise is running behind Nginx for $DOMAIN."
echo "Admin/demo passwords:  grep -E '^(ADMIN|DEMO)_PASSWORD' $(pwd)/.env"
