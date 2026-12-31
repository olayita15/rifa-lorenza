#!/usr/bin/env bash
set -euo pipefail

# Las imágenes se identifican por commit; los datos persisten en volúmenes Docker.
directory=$1
prefix=$2
revision=$3
stage="$directory/.deploy-$revision"
cd "$directory"
unset FRONTEND_IMAGE BACKEND_IMAGE
test -f .env || { echo 'Falta el archivo .env de producción.' >&2; exit 1; }
test -f "$stage/compose.prod.yaml" && test -f "$stage/Caddyfile"

# Antes de sustituir la configuración comprueba que se pueden descargar ambas imágenes.
cat > .images.next.env <<END
FRONTEND_IMAGE=$prefix-frontend:$revision
BACKEND_IMAGE=$prefix-backend:$revision
END
docker compose --project-directory "$directory" --env-file .env --env-file .images.next.env -f "$stage/compose.prod.yaml" pull frontend backend
cp "$stage/compose.prod.yaml" compose.prod.yaml
cp "$stage/Caddyfile" Caddyfile
compose=(docker compose --env-file .env --env-file .images.next.env -f compose.prod.yaml)
"${compose[@]}" up -d --no-build --force-recreate --wait --wait-timeout 120

# Django puede tardar unos segundos en terminar las migraciones.
ready=false
for attempt in {1..30}; do
  if "${compose[@]}" exec -T backend python -c 'import os, urllib.request; req=urllib.request.Request("http://127.0.0.1:8000/api/boletas/", headers={"Host": os.environ["DJANGO_ALLOWED_HOSTS"], "X-Forwarded-Proto": "https"}); urllib.request.urlopen(req, timeout=3).close()' 2>/dev/null; then
    ready=true
    break
  fi
  sleep 2
done
if [ "$ready" != true ]; then
  echo 'El backend no respondió después del despliegue; revisa los registros de Docker.' >&2
  exit 1
fi
mv -f .images.next.env .images.env
rm -rf -- "$stage"
echo "Despliegue completado: $revision"
