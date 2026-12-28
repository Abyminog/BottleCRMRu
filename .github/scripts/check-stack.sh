#!/usr/bin/env bash
set -euo pipefail

cd docker/production
export BOTTLECRM_VERSION=ci
./create-env.sh app.localhost api.localhost
override="$RUNNER_TEMP/compose-ci.yml"
cat > "$override" <<'COMPOSE'
services:
  caddy:
    ports: !override
      - "127.0.0.1::443"
COMPOSE
compose=(docker compose -f docker-compose.yml -f "$override")
"${compose[@]}" up -d --wait --wait-timeout 420 || { "${compose[@]}" logs --tail 60; exit 1; }
"${compose[@]}" exec -T backend python manage.py manage_rls --verify-user
endpoint="$("${compose[@]}" port caddy 443)"
[[ "$endpoint" =~ ^127\.0\.0\.1:([1-9][0-9]{0,4})$ ]]
port="${BASH_REMATCH[1]}"
curl -fsSk --noproxy '*' --connect-to "app.localhost:443:127.0.0.1:$port" https://app.localhost/login -o /dev/null
curl -fsSk --noproxy '*' --connect-to "api.localhost:443:127.0.0.1:$port" https://api.localhost/healthz/ -o /dev/null
