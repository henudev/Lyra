#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANAGER_PORT="18080"
USER_ID="smoke_user_$(date +%s)"

cd "$ROOT_DIR"

echo "[1/6] Checking docker availability..."
docker version --format '{{.Server.Version}}' >/dev/null

echo "[2/6] Pulling official image alpine/openclaw:main ..."
docker pull alpine/openclaw:main >/dev/null

echo "[3/6] Image inspect ..."
docker image inspect alpine/openclaw:main --format 'ID={{.Id}} Size={{.Size}}' || true

echo "[4/6] Running image smoke command ..."
docker run --rm --entrypoint sh alpine/openclaw:main -lc 'echo image_ok && ls -la /home/node >/dev/null'

echo "[5/6] Starting local manager service on port ${MANAGER_PORT} ..."
LYRA_PORT="$MANAGER_PORT" python3 -m app.server >/tmp/lyra-manager.log 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" >/dev/null 2>&1 || true' EXIT
sleep 2

echo "[6/6] Exercising manager APIs ..."
curl -sS "http://127.0.0.1:${MANAGER_PORT}/api/health" | tee /tmp/lyra-health.json >/dev/null

CREATE_RESP="$(curl -sS -X POST "http://127.0.0.1:${MANAGER_PORT}/api/instances" \
  -H 'Content-Type: application/json' \
  -d "{\"userId\":\"${USER_ID}\",\"configVersion\":\"v1\"}")"

echo "$CREATE_RESP" > /tmp/lyra-create.json

if echo "$CREATE_RESP" | rg -q '"id"'; then
  INSTANCE_ID="$(echo "$CREATE_RESP" | python3 -c 'import json,sys;print(json.loads(sys.stdin.read())["id"])')"
  HOST_PORT="$(echo "$CREATE_RESP" | python3 -c 'import json,sys;print(json.loads(sys.stdin.read())["host_port"])')"
  echo "instance created: $INSTANCE_ID"

  READY=0
  READY_CODE="unreachable"
  if command -v nc >/dev/null 2>&1; then
    for _ in $(seq 1 20); do
      if nc -z 127.0.0.1 "${HOST_PORT}" >/dev/null 2>&1; then
        READY=1
        READY_CODE="tcp-open"
        break
      fi
      sleep 1
    done
  else
    for _ in $(seq 1 20); do
      CODE="$(curl -sS -m 2 -o /tmp/lyra-openclaw-http.txt -w '%{http_code}' "http://127.0.0.1:${HOST_PORT}" 2>/dev/null || true)"
      if [ "$CODE" != "000" ]; then
        READY=1
        READY_CODE="$CODE"
        break
      fi
      sleep 1
    done
  fi

  if [ "$READY" -eq 1 ]; then
    echo "openclaw endpoint reachable: http://127.0.0.1:${HOST_PORT} (${READY_CODE})"
  else
    echo "warning: openclaw endpoint not reachable within 20s: http://127.0.0.1:${HOST_PORT}"
  fi

  curl -sS -X POST "http://127.0.0.1:${MANAGER_PORT}/api/instances/${INSTANCE_ID}/stop" >/dev/null || true
  curl -sS -X DELETE "http://127.0.0.1:${MANAGER_PORT}/api/instances/${INSTANCE_ID}" >/dev/null || true
  rm -rf "${ROOT_DIR}/runtime/users/${USER_ID}"
else
  echo "create instance failed (likely onboarding/runtime config issue), response:"
  cat /tmp/lyra-create.json
fi

echo "Done. Manager log: /tmp/lyra-manager.log"
