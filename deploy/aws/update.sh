#!/usr/bin/env bash
# Brings the server to the newest main: backup, pull, build, migrate, restart. Run it with sudo.
# The first run has no database yet, so the backup is skipped.
set -euo pipefail

main() { # a function, so that bash has read all of it before `git pull` changes this file
  cd "$(dirname "$0")/../.."
  local before port
  before="$(git rev-parse --short HEAD)"
  port="$(sed -n 's/^SLOT_PORT=//p' .env)"
  port="${port:-8443}"

  [[ -n "$(docker compose ps -q db)" ]] && bash deploy/aws/backup.sh
  git pull --ff-only
  sh deploy/tls-local.sh local-data/tls # the certificate only has to exist: Caddy talks to nginx on this machine
  docker compose build
  docker compose up -d --wait --remove-orphans

  for _ in $(seq 30); do
    if curl -fsSk --max-time 5 "https://127.0.0.1:$port/api/ready" > /dev/null 2>&1; then
      docker image prune -f > /dev/null
      echo "Updated from $before to $(git rev-parse --short HEAD)."
      return 0
    fi
    sleep 2
  done
  echo "The containers run, but /api/ready does not answer. Look at: docker compose logs --tail 50 api web" >&2
  echo "To go back: git reset --hard $before && sudo bash deploy/aws/update.sh" >&2
  return 1
}
main
exit
