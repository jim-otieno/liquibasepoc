#!/usr/bin/env bash
# Run the two app instances + nginx with plain `docker run` (no Docker Compose),
# e.g. on the Jenkins EC2 host, against the database in $APP_DB_URL.
#
#   scripts/docker-apps.sh build             # build the app image (zdm-app)
#   scripts/docker-apps.sh up   OLD_ONLY     # start app-a, app-b, then nginx on :$LB_PORT
#   scripts/docker-apps.sh roll DUAL_WRITE_READ_OLD   # rolling restart into a new mode
#   scripts/docker-apps.sh down              # remove everything
#
# Needs APP_DB_URL, APP_DB_USER, APP_DB_PASSWORD (scripts/rds-env.sh exports them).
# The apps get fixed IPs on their own network, so nginx keeps reaching them
# across rolling restarts. The RDS hostname is pinned to the address the host
# resolves (its private VPC address), because containers may otherwise resolve
# the public one.
#
# A roll drains each instance before stopping it: nginx is reloaded with that
# instance marked `down`, so new requests go to the other one, in-flight
# requests get DRAIN_S seconds (default 3) to finish, and only then does the
# instance stop. After it is healthy again it goes back into nginx. The config
# is generated from infra/nginx.conf into .run/nginx/ and copied into the
# container with `docker cp`, then nginx reloads it gracefully.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMG="${APP_IMAGE:-zdm-app:latest}"
NET="zdm-net"
SUBNET="172.28.0.0/24"
LB_PORT="${LB_PORT:-8090}"           # Jenkins itself listens on 8080
NGINX_IMAGE="nginx:1.27-alpine"
DRAIN_S="${DRAIN_S:-3}"
CONF_DIR="$ROOT/.run/nginx"

declare -A IP=([app-a]=172.28.0.11 [app-b]=172.28.0.12)
declare -A PORT=([app-a]=8081 [app-b]=8082)

need_db() { : "${APP_DB_URL:?APP_DB_URL not set: eval \"\$(scripts/rds-env.sh <db>)\" first}"; }

db_host() { echo "$APP_DB_URL" | sed -E 's#^jdbc:postgresql://([^:/]+).*#\1#'; }

add_host_flag() {
  local host ip
  host="$(db_host)"
  ip="$(getent hosts "$host" 2>/dev/null | awk '{print $1; exit}')" || true
  if [ -n "$ip" ]; then echo "--add-host=$host:$ip"; fi
}

wait_healthy() {  # $1 = host port
  for _ in $(seq 1 120); do
    if curl -fsS "http://localhost:$1/actuator/health" 2>/dev/null | grep -q '"UP"'; then return 0; fi
    sleep 1
  done
  echo "instance on port $1 did not become healthy; last logs:" >&2
  docker logs --tail 40 "$([ "$1" = 8081 ] && echo app-a || echo app-b)" >&2 || true
  return 1
}

# Write the nginx config from infra/nginx.conf, with fixed IPs instead of names
# (a stopped container's name no longer resolves, which would fail a reload),
# and the instance named in $1, if any, marked down.
write_conf() {
  local down="${1:-}" a="" b=""
  [ "$down" = app-a ] && a=" down"
  [ "$down" = app-b ] && b=" down"
  mkdir -p "$CONF_DIR"
  sed -E \
    -e "s#server app-a:8080([^;]*);#server ${IP[app-a]}:8080\1${a};#" \
    -e "s#server app-b:8080([^;]*);#server ${IP[app-b]}:8080\1${b};#" \
    "$ROOT/infra/nginx.conf" > "$CONF_DIR/nginx.conf.tmp"
  mv "$CONF_DIR/nginx.conf.tmp" "$CONF_DIR/nginx.conf"
}

lb_running() { [ "$(docker inspect -f '{{.State.Running}}' zdm-lb 2>/dev/null)" = true ]; }

push_conf() {  # copy the generated config into the nginx container (created or running)
  docker cp "$CONF_DIR/nginx.conf" zdm-lb:/etc/nginx/nginx.conf
}

reload_lb() {
  push_conf
  docker exec zdm-lb nginx -q -t
  docker exec zdm-lb nginx -s reload
}

drain() {  # $1 = name: stop sending it new requests, let in-flight ones finish
  lb_running || return 0
  write_conf "$1"; reload_lb
  sleep "$DRAIN_S"
  echo "   $1 drained from nginx (${DRAIN_S} s)"
}

undrain() {
  lb_running || return 0
  write_conf; reload_lb
}

run_app() {  # $1 = name, $2 = mode
  local name="$1" mode="$2"
  if docker container inspect "$name" >/dev/null 2>&1; then
    docker stop -t 20 "$name" >/dev/null || true   # graceful: in-flight requests finish
    docker rm "$name" >/dev/null
  fi
  # Credentials are passed by name (-e VAR), so they never appear on a command line.
  DB_URL="$APP_DB_URL" DB_USER="$APP_DB_USER" DB_PASSWORD="$APP_DB_PASSWORD" APP_SCHEMA_MODE="$mode" \
  docker run -d --name "$name" --hostname "$name" \
    --network "$NET" --ip "${IP[$name]}" -p "${PORT[$name]}:8080" \
    $(add_host_flag) \
    --memory 700m -e JAVA_TOOL_OPTIONS="-Xmx400m" \
    -e DB_URL -e DB_USER -e DB_PASSWORD -e APP_SCHEMA_MODE \
    "$IMG" >/dev/null
  wait_healthy "${PORT[$name]}"
  echo "   $name serving $mode"
}

case "${1:-}" in
  build)
    docker build -q -t "$IMG" "$ROOT/app" >/dev/null
    echo "built $IMG"
    ;;
  up)
    need_db
    MODE="${2:?mode}"
    docker network inspect "$NET" >/dev/null 2>&1 || docker network create --subnet "$SUBNET" "$NET" >/dev/null
    run_app app-a "$MODE"
    run_app app-b "$MODE"
    docker rm -f zdm-lb >/dev/null 2>&1 || true
    write_conf
    docker create --name zdm-lb --network "$NET" -p "$LB_PORT:8080" "$NGINX_IMAGE" >/dev/null
    push_conf
    docker start zdm-lb >/dev/null
    ok=0
    for i in $(seq 1 30); do
      if curl -fsS "http://localhost:$LB_PORT/customers/_mode" >/dev/null 2>&1; then ok=1; break; fi
      sleep 1
    done
    if [ $ok -ne 1 ]; then
      echo "nginx on :$LB_PORT did not answer /customers/_mode within 30 s" >&2
      echo "--- docker ps" >&2; docker ps --format '{{.Names}}  {{.Status}}  {{.Ports}}' >&2
      echo "--- nginx logs" >&2; docker logs --tail 30 zdm-lb >&2 || true
      echo "--- direct to app-a" >&2; curl -sS "http://localhost:8081/customers/_mode" >&2 || true
      echo "--- through nginx" >&2; curl -sS -i "http://localhost:$LB_PORT/customers/_mode" >&2 || true
      exit 1
    fi
    echo "== apps up in $MODE behind nginx on :$LB_PORT (answered after ${i} s)"
    ;;
  roll)
    need_db
    MODE="${2:?mode}"
    echo "== rolling app-a, then app-b, into $MODE (draining each first)"
    for name in app-a app-b; do
      drain "$name"
      run_app "$name" "$MODE"
      undrain
    done
    ;;
  down)
    docker rm -f app-a app-b zdm-lb >/dev/null 2>&1 || true
    docker network rm "$NET" >/dev/null 2>&1 || true
    echo "== apps removed"
    ;;
  *)
    sed -n '2,8p' "$0"; exit 2 ;;
esac
