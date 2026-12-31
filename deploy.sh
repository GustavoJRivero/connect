#!/usr/bin/env bash
# Deploy de SistemaConnect en staging o production.
#
# Lo ejecuta GitHub Actions vía SSH después de copiar
#   - docker-compose.prod.yml
#   - Caddyfile
#   - deploy.sh
# al directorio configurado en el secret DEPLOY_PATH (por ejemplo /opt/connect).
#
# El archivo `.env` con secretos del ambiente debe existir previamente
# en ese directorio y NO se versiona en git.
#
# Variables de entorno esperadas:
#   IMAGE_TAG         tag explícito del workflow o del operador (ej. staging-abc123def456)
#   BACKEND_IMAGE     repo de la imagen del backend en GHCR
#   FRONTEND_IMAGE    repo de la imagen del frontend en GHCR
#
# Uso manual desde el server:
#   IMAGE_TAG=production-abc123def456 ./deploy.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

COMPOSE_FILE="docker-compose.prod.yml"
ENV_FILE=".env"

if [[ ! -f "$COMPOSE_FILE" ]]; then
  echo "ERROR: no se encuentra $COMPOSE_FILE en $SCRIPT_DIR"
  exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: falta $ENV_FILE en $SCRIPT_DIR (copiar de .env.example y completar)."
  exit 1
fi

# Compose da prioridad a las variables del proceso sobre .env. Hacer `source`
# acá pisaría el tag del commit con el antiguo IMAGE_TAG=latest del servidor.
: "${IMAGE_TAG:?Indicar IMAGE_TAG del deploy o rollback}"
compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE")
"${compose[@]}" config --quiet

mkdir -p secrets

echo "==> Pull de imágenes (${IMAGE_TAG}) desde GHCR"
"${compose[@]}" pull

echo "==> Up con redeploy de servicios"
"${compose[@]}" up -d --remove-orphans

echo "==> Esperando la API después de las migraciones"
for attempt in {1..60}; do
  if "${compose[@]}" exec -T backend python -c \
    'from urllib.request import urlopen; urlopen("http://127.0.0.1:5001/api/health", timeout=3)' 2>/dev/null; then
    break
  fi
  if (( attempt == 60 )); then
    echo "ERROR: la API no respondió después del deploy de ${IMAGE_TAG}" >&2
    "${compose[@]}" ps
    exit 1
  fi
  sleep 2
done

echo "==> Limpiando imágenes viejas (dangling)"
docker image prune -f >/dev/null

echo "==> Estado final"
"${compose[@]}" ps

echo "==> Deploy OK (tag=${IMAGE_TAG})"
