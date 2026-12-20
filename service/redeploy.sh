#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${REPO_DIR:-/home/marcus/web/spree-routes}"
COMPOSE_FILE="${COMPOSE_FILE:-/home/marcus/proj/valine/stacks/spree-routes/compose.yaml}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:18083/healthz}"

echo "Pulling latest main in ${REPO_DIR}..."
git -C "$REPO_DIR" pull --ff-only

SHA="$(git -C "$REPO_DIR" rev-parse --short HEAD)"
IMAGE="valine/spree-routes:${SHA}"

echo "Building ${IMAGE}..."
docker build -t "$IMAGE" "${REPO_DIR}/service"

echo "Updating image tag in ${COMPOSE_FILE}..."
sed -i -E "s|image: valine/spree-routes:[^[:space:]]+|image: ${IMAGE}|" "$COMPOSE_FILE"

echo "Restarting container..."
sudo docker compose -f "$COMPOSE_FILE" up -d

echo "Waiting for health check at ${HEALTH_URL}..."
for i in $(seq 1 15); do
  if curl -sf "$HEALTH_URL" >/dev/null; then
    echo "Healthy (${IMAGE})."
    exit 0
  fi
  sleep 1
done

echo "ERROR: ${HEALTH_URL} did not become healthy within 15s" >&2
exit 1
