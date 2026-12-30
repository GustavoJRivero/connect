# Deployment Guide (CI/CD)

Cada push (incluido un merge) a `staging` despliega sólo a staging. Cada push a
`production` despliega sólo a producción. No hay promoción automática entre las
ramas, botón manual ni deploy desde `main`, otras ramas, tags o pull requests.
GitHub Actions construye las imágenes, las publica en GHCR y actualiza el VPS por SSH.

**Transición:** primero integrar el nuevo workflow en `main` para retirar el
trigger anterior. Configurar los ambientes y servidores **antes** de publicar
las ramas `staging` y `production`: el primer push ya dispara el deploy. Ambas
ramas deben incluir esta versión del workflow. Para promover una versión probada,
integrar los cambios de `staging` en `production`.

## Archivos del repo

- `.github/workflows/deploy.yml` — workflow de build + deploy.
- `docker-compose.prod.yml` — compose de producción con `image:` (no `build:`).
- `Caddyfile` — reverse proxy: `/api/*` → backend, resto → frontend.
- `deploy.sh` — actualiza los servicios y espera a que responda `/api/health`.
- `ops/prepare-production.sh` — preparación inicial opcional de una VM nueva.

## Configuración de los ambientes en GitHub

En **Settings → Environments**, un administrador debe crear `staging` y
`production`, limitar cada ambiente a la rama homónima (no tags) y dejar
desactivados los revisores obligatorios. Proteger las ramas contra pushes no
autorizados. El usuario de deploy con acceso a Docker tiene privilegios equivalentes a root.

- Staging mantiene `SSH_HOST`, `SSH_PORT`, `SSH_USER`, `SSH_PRIVATE_KEY` y
  `DEPLOY_PATH`. `SSH_FINGERPRINT` (Ed25519) es opcional para compatibilidad. Los secrets
  actuales del repo siguen funcionando; migrarlos al ambiente `staging` y quitar
  los globales una vez verificado el cambio.
- En el ambiente `production` (no en el repositorio), cargar en **Environment variables**
  `PRODUCTION_SSH_HOST`, `PRODUCTION_SSH_PORT` (puerto externo),
  `PRODUCTION_SSH_USER` (`deploy`) y `PRODUCTION_DEPLOY_PATH` (`/opt/connect`).
- En **Environment secrets** de `production`, cargar `PRODUCTION_SSH_PRIVATE_KEY`
  (clave OpenSSH exclusiva de este VPS) y `PRODUCTION_SSH_FINGERPRINT` (sólo el
  campo `SHA256:...` que devuelve `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
  en la consola del VPS). Si falta un dato o no coincide la huella, el workflow
  se detiene antes de copiar archivos.

## Variables de GitHub (no secretos)

`Settings → Secrets and variables → Actions → Variables`:

Dejar sin definir `REACT_APP_API_BASE_URL` (staging) y
`PRODUCTION_REACT_APP_API_BASE_URL` (producción) para servir `/api` con Caddy
en el mismo origen. Si se usa otro dominio, definir la URL de cada API a nivel
de repositorio: el build corre antes del job asociado al ambiente.

El nombre del repo se toma de `${{ github.repository }}` y se convierte a minúsculas para GHCR. Para `GustavoJRivero/connect` queda:

- `ghcr.io/gustavojrivero/connect-backend`
- `ghcr.io/gustavojrivero/connect-frontend`

Cada imagen lleva el alias de la rama y el tag `<rama>-<sha de 12 caracteres>`.
El deploy usa este último incluso si el `.env` antiguo define `IMAGE_TAG=latest`.
Las cachés también están separadas por rama.

## Setup en el VPS (Debian 12, una sola vez)

Como root o con sudo:

```bash
# 1. Docker oficial
apt-get update
apt-get install -y ca-certificates curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/debian $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Para una **VM nueva de producción** con Docker y OpenSSL, copiar al servidor
`ops/prepare-production.sh` y la clave **pública** de deploy. Desde su consola:

```bash
bash prepare-production.sh app.ejemplo.com connect_production_deploy.pub
```

El script crea `deploy`, autoriza esa clave y genera `/opt/connect/.env` con
secretos nuevos. Se detiene si ya existe el usuario o el directorio. No despliega.
El proxy publica `80` y `443` en la VM. Con NAT `8088 → 80` y `443 → 443`,
usar `https://app.ejemplo.com` y asegurar que el dominio apunte a la IP pública
y que el puerto 443 llegue a Caddy para TLS-ALPN-01. El HTTP externo usa `:8088`.
No hace falta editar el Caddyfile. Abrir SSH sólo en el puerto que corresponda
en la VM (p. ej. `22` para NAT `22000 → 22`).

Después del primer arranque, usar `BOOTSTRAP_TOKEN` del `.env` para crear el
administrador y quitar el token al terminar. Validar las integraciones antes de
habilitar escrituras en MikroTik y SmartOLT o facturación real.

### Alternativa manual (no ejecutar si se usó el script)

```bash
# 2. Usuario deploy con acceso a Docker
adduser --disabled-password --gecos "" deploy
usermod -aG docker deploy

# 3. SSH key del workflow (pegar la pública en authorized_keys)
mkdir -p /home/deploy/.ssh
chmod 700 /home/deploy/.ssh
# nano /home/deploy/.ssh/authorized_keys   # pegar la clave pública del par usado en SSH_PRIVATE_KEY
chmod 600 /home/deploy/.ssh/authorized_keys
chown -R deploy:deploy /home/deploy/.ssh

# 4. Carpeta del proyecto
mkdir -p /opt/connect/secrets
chown -R deploy:deploy /opt/connect

# 5. Firewall: abrir el puerto que use Caddy
#    (si usás ufw)
# Autorizar el puerto SSH interno antes de activar el firewall.
ufw allow 80/tcp
ufw allow 443/tcp
```

Generar el par de claves (en tu máquina), si todavía no existe:

```bash
ssh-keygen -t ed25519 -C "github-actions-connect-production" -f ~/.ssh/connect_production_deploy
# - clave privada → secret PRODUCTION_SSH_PRIVATE_KEY del ambiente
# - archivo .pub → /home/deploy/.ssh/authorized_keys
```

## Archivo `.env` en el VPS

En el setup manual, crear `/opt/connect/.env` (no se versiona). Usar contraseñas
y claves independientes por ambiente, por ejemplo `openssl rand -hex 32` para
cada secreto. Reemplazar los valores de ejemplo antes del primer arranque:

```env
# Imágenes (las publica GitHub Actions; conviene fijarlas en .env también)
BACKEND_IMAGE=ghcr.io/gustavojrivero/connect-backend
FRONTEND_IMAGE=ghcr.io/gustavojrivero/connect-frontend
IMAGE_TAG=production

# Puertos publicados por el reverse proxy (host:contenedor)
SITE_ADDRESS=app.ejemplo.com
PROXY_HTTP_PORT=80
PROXY_HTTPS_PORT=443

# MySQL
MYSQL_DATABASE=sistemaconnect
MYSQL_USER=root
MYSQL_ROOT_PASSWORD=cambiar-esto

# Backend
FLASK_ENV=production
SECRET_KEY=cambiar-clave-larga-1
JWT_SECRET_KEY=cambiar-clave-larga-2
BOOTSTRAP_TOKEN=cambiar-token-inicial

# AFIP (opcional)
AFIP_ENV=HOMOLOGACION
AFIP_CUIT=
AFIP_CERT_PATH=/app/secrets/cert.pem
AFIP_KEY_PATH=/app/secrets/key.pem

# Mikrotik (opcional)
MIKROTIK_HOST=
MIKROTIK_PORT=8728
MIKROTIK_USER=
MIKROTIK_PASS=
MIKROTIK_WRITES_DISABLED=true
SMARTOLT_WRITES_DISABLED=true
```

Permisos:

```bash
chmod 600 /opt/connect/.env
chown deploy:deploy /opt/connect/.env
```

Si el repo de GHCR está **privado**, hay que loguear el host una vez:

```bash
echo "<PAT_con_read:packages>" | docker login ghcr.io -u <tu-usuario-github> --password-stdin
```

## Verificación tras el primer push a cada rama

```bash
sudo -iu deploy
cd /opt/connect
docker compose -f docker-compose.prod.yml ps
curl -fsS https://app.ejemplo.com/api/health
```

Verificar que frontend y backend usen el tag de la rama y commit correctos.

## Rollback

Para volver a las imágenes anteriores, usar su tag exacto en el servidor correspondiente:

```bash
# desde /opt/connect en el server
IMAGE_TAG=production-abc123def456 ./deploy.sh
```

Esto no revierte migraciones de MySQL. Verificar compatibilidad y contar con
un backup antes de desplegar cambios de esquema.

## Notas de seguridad

- No subir `.env` ni claves privadas al repo (revisar `.gitignore`).
- El backend ya no se expone directo al exterior (no tiene `ports:` en `docker-compose.prod.yml`); todo entra por Caddy.
- MySQL queda solo en la red interna del compose; no publica el `3306` ni el `3307`.
- Si compartiste contraseñas reales en chat o issues, rotarlas.
