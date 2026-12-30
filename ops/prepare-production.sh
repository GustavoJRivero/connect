#!/usr/bin/env bash
# Ejecutar una sola vez como root en una VM nueva, con Docker y Compose instalados.
set -euo pipefail

domain=${1:?Uso: prepare-production.sh dominio archivo-clave-publica}
pubkey=${2:?Falta el archivo .pub del deploy}
dest=/opt/connect

[[ $EUID == 0 ]] || { echo "Ejecutar como root." >&2; exit 1; }
[[ $domain =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*\.[a-zA-Z]{2,}$ ]] || {
  echo "Indicar el dominio sin protocolo, puerto ni ruta." >&2
  exit 1
}
if [[ -e $dest || -L $dest || -e /home/deploy || -L /home/deploy ]] || id deploy >/dev/null 2>&1; then
  echo "Ya existe $dest, /home/deploy o el usuario deploy. Revisar la instalación existente." >&2
  exit 1
fi
docker compose version
docker info >/dev/null
getent group docker >/dev/null
command -v openssl >/dev/null
key=$(tr -d '\r' < "$pubkey")
[[ $key == 'ssh-ed25519 '* && $key != *$'\n'* ]] || {
  echo "Se requiere una única clave pública Ed25519." >&2
  exit 1
}
ssh-keygen -lf "$pubkey"

umask 077
useradd -m -d /home/deploy -s /bin/bash -G docker deploy
install -d -m 700 /home/deploy/.ssh
printf 'restrict %s\n' "$key" > /home/deploy/.ssh/authorized_keys
chown -R deploy:deploy /home/deploy/.ssh

install -d -m 700 "$dest" "$dest/secrets"
db_password=$(openssl rand -hex 32)
secret=$(openssl rand -hex 32)
jwt_secret=$(openssl rand -hex 32)
bootstrap=$(openssl rand -hex 32)
cat > "$dest/.env" <<EOF
BACKEND_IMAGE=ghcr.io/gustavojrivero/connect-backend
FRONTEND_IMAGE=ghcr.io/gustavojrivero/connect-frontend
IMAGE_TAG=production
SITE_ADDRESS=$domain
PROXY_HTTP_PORT=80
PROXY_HTTPS_PORT=443
API_PUBLIC_URL=https://$domain
PORTAL_PUBLIC_URL=https://$domain
MYSQL_ROOT_PASSWORD=$db_password
FLASK_ENV=production
SECRET_KEY=$secret
JWT_SECRET_KEY=$jwt_secret
BOOTSTRAP_TOKEN=$bootstrap
AFIP_ENV=HOMOLOGACION
MIKROTIK_WRITES_DISABLED=true
SMARTOLT_WRITES_DISABLED=true
EOF
chown -R deploy:deploy "$dest"

echo "Servidor preparado, sin desplegar. Huellas SSH del servidor:"
for hostkey in /etc/ssh/ssh_host_*_key.pub; do
  ssh-keygen -lf "$hostkey"
done
