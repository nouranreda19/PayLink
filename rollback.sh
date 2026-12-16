
#!/usr/bin/env bash
set -euo pipefail

PREVIOUS_TAG="${1:?Usage: ./rollback.sh <previous-image-tag>}"
IMAGE="paylink-app:${PREVIOUS_TAG}"

echo "Checking image: ${IMAGE}"
docker image inspect "${IMAGE}" >/dev/null

echo "Rolling back PayLink application..."
export PAYLINK_IMAGE="${IMAGE}"
docker compose up -d --no-build --no-deps app

echo "Waiting for application health..."

for attempt in $(seq 1 30); do
    STATUS=$(docker inspect \
        --format='{{.State.Health.Status}}' paylink-app)

    if [ "${STATUS}" = "healthy" ]; then
        echo "Rollback successful: ${IMAGE}"
        exit 0
    fi

    if [ "${STATUS}" = "unhealthy" ]; then
        echo "Application is unhealthy."
        docker compose logs --tail=50 app
        exit 1
    fi

    sleep 5
done

echo "Timed out waiting for application health."
docker compose logs --tail=50 app
exit 1
