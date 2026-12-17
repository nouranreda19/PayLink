#!/usr/bin/env bash
set -euo pipefail

PREVIOUS_TAG="${1:?Usage: ./rollback.sh <previous-image-tag>}"
IMAGE="paylink-app:${PREVIOUS_TAG}"

SERVICES=(
    app
    notifications-worker
    reconciliation-consumer
    reconciliation-scheduler
)

CONTAINERS=(
    paylink-app
    paylink-notifications-worker
    paylink-reconciliation-consumer
    paylink-reconciliation-scheduler
)

echo "Checking rollback image: ${IMAGE}"
docker image inspect "${IMAGE}" >/dev/null

export PAYLINK_IMAGE="${IMAGE}"

echo "Restoring all four PayLink services..."
docker compose up -d --no-build --no-deps "${SERVICES[@]}"

echo "Waiting for application health..."

HEALTHY=false

for attempt in $(seq 1 30); do
    STATUS=$(docker inspect \
        --format='{{.State.Health.Status}}' paylink-app 2>/dev/null || true)

    if [ "${STATUS}" = "healthy" ]; then
        HEALTHY=true
        break
    fi

    if [ "${STATUS}" = "unhealthy" ]; then
        break
    fi

    sleep 5
done

if [ "${HEALTHY}" != true ]; then
    echo "Application health verification failed."
    docker compose logs --tail=50 app
    exit 1
fi

echo "Checking all four services..."

for CONTAINER in "${CONTAINERS[@]}"; do
    STATE=$(docker inspect \
        --format='{{.State.Status}}' "${CONTAINER}")

    if [ "${STATE}" != "running" ]; then
        echo "ERROR: ${CONTAINER} is not running."
        exit 1
    fi
done

echo "Checking application and database health..."

HEALTH=$(curl -fsS --max-time 10 http://localhost:8000/health)

if ! echo "${HEALTH}" | grep -q '"status":"ok"' ||
   ! echo "${HEALTH}" | grep -q '"database":"connected"'; then
    echo "Application or database health verification failed."
    exit 1
fi

echo "======================================"
echo "PAYLINK ROLLBACK SUCCESSFUL"
echo "Restored image: ${IMAGE}"
echo "All four services are running."
echo "======================================"