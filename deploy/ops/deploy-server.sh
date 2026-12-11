#!/usr/bin/env bash
# Deploy the operations console on the Docker host that runs the application.
#
#   cp .env.example .env
#   # edit OPS_DATABASE_URL, OPS_DB_SCHEMA, OPS_MYSQL_*, DEER_FLOW_NETWORK
#   bash deploy-server.sh
#
# The script joins the application network (docker-compose.ops.appnet.yaml), so
# OPS_DATABASE_URL should use the Postgres container name, not a host IP.
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -f .env ]]; then
    echo "missing .env; copy .env.example and fill it first" >&2
    exit 1
fi

# shellcheck disable=SC1091
set -a
source .env
set +a

if [[ -z "${OPS_DATABASE_URL:-}" ]]; then
    echo "OPS_DATABASE_URL is empty" >&2
    exit 1
fi
if [[ -z "${DEER_FLOW_NETWORK:-}" ]]; then
    echo "DEER_FLOW_NETWORK is empty; set it to the application network" >&2
    exit 1
fi
if [[ -z "${OPS_USERNAME:-}" || -z "${OPS_SESSION_SECRET:-}" ]]; then
    echo "OPS_USERNAME and OPS_SESSION_SECRET are required for the login page" >&2
    exit 1
fi
if [[ -z "${OPS_PASSWORD_HASH:-}" && -z "${OPS_PASSWORD:-}" ]]; then
    echo "set OPS_PASSWORD_HASH (preferred) or OPS_PASSWORD" >&2
    exit 1
fi
case "${OPS_PASSWORD_HASH:-}" in
    pbkdf2_sha256\$*) ;;
    "") ;;
    *) echo "OPS_PASSWORD_HASH does not look like pbkdf2_sha256\$...; quote it in .env" >&2; exit 1 ;;
esac

docker compose -f docker-compose.ops.yaml -f docker-compose.ops.appnet.yaml --env-file .env up -d --build
sleep 2
docker compose -f docker-compose.ops.yaml ps
curl -fsS "http://${OPS_BIND_HOST:-127.0.0.1}:${OPS_PORT:-17179}/healthz" && echo