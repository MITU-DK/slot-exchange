#!/usr/bin/env bash
# Run the release checks in a disposable project without loading the local .env.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
project="slot-check-$(openssl rand -hex 8)"
scratch=$(mktemp -d)
unset COMPOSE_PROFILES WEBHOOK_URL WEBHOOK_SECRET WEBHOOK_ORG
export SLOT_TLS_DIR="$scratch/tls" SLOT_PORT=0 AUTH_MODE=auto GOOGLE_CLIENT_ID="" ORGANIZER_SUBJECTS=club
POSTGRES_PASSWORD=$(openssl rand -hex 32)
SESSION_SECRET=$(openssl rand -hex 32)
export POSTGRES_PASSWORD SESSION_SECRET
stack() {
    docker compose --env-file /dev/null -f compose.yaml -p "$project" "$@"
}
started=0
cleanup() {
    if [[ $started == 1 ]]; then
        stack down --volumes --remove-orphans
    fi
    rm -rf -- "$scratch"
}
trap cleanup EXIT
stack --profile test config -q
if [[ ${1:-} == --config-only ]]; then
    echo "Isolated Compose configuration valid"
    exit 0
fi
docker info --format '{{.ServerVersion}}' >/dev/null
sh deploy/tls-local.sh "$SLOT_TLS_DIR"
started=1
stack up --build --wait --wait-timeout 180
origin="https://$(stack port web 443)"
[[ $origin =~ ^https://127\.0\.0\.1:[0-9]+$ ]]
curl --cacert "$SLOT_TLS_DIR/localhost.crt" -fsS --retry 10 --retry-connrefused --retry-delay 1 "$origin/api/ready"
stack exec -T worker python -m backend.app.expiry --once
stack --profile test run --build --rm --no-deps integration
sessions=$(stack exec -T api python - <<'PYTHON'
import json
from backend.app.auth import signer

sessions = {name: signer().dumps(name) for name in ("club", "A", "B", "C", "D", "E", "F")}
sessions["student"] = signer().dumps({"sub": "student", "email": "student@campus.example"})
print(json.dumps(sessions))
PYTHON
)
env -u POSTGRES_PASSWORD -u SESSION_SECRET SLOT_TEST_SESSIONS="$sessions" SLOT_TEST_URL="$origin" npm run e2e --prefix frontend
stack exec -T db pg_dump -U slots -Fc slots > "$scratch/slots.dump"
stack exec -T db createdb -U slots restored
stack exec -T db pg_restore -U slots --exit-on-error -d restored < "$scratch/slots.dump"
for db in slots restored; do
    stack exec -T db psql -X -v ON_ERROR_STOP=1 -U slots -d "$db" --csv -tc \
        "SELECT round_id, owner, slot FROM assignments ORDER BY round_id, owner" > "$scratch/$db.rows"
    stack exec -T db psql -X -v ON_ERROR_STOP=1 -U slots -d "$db" --csv -tc \
        "SELECT id, round_id, state FROM proposals ORDER BY id" > "$scratch/$db.proposals"
    stack exec -T db psql -X -v ON_ERROR_STOP=1 -U slots -d "$db" --csv -tc \
        "SELECT proposal_id, owner, decision, voted_at FROM votes ORDER BY proposal_id, owner" > "$scratch/$db.votes"
    stack exec -T db psql -X -v ON_ERROR_STOP=1 -U slots -d "$db" --csv -tc \
        "SELECT id, scope, revoked_at IS NOT NULL FROM integration_keys ORDER BY id" > "$scratch/$db.keys"
done
test -s "$scratch/slots.votes"
test -s "$scratch/slots.keys"
cmp "$scratch/slots.votes" "$scratch/restored.votes"
cmp "$scratch/slots.keys" "$scratch/restored.keys"
test -s "$scratch/slots.rows"
cmp "$scratch/slots.rows" "$scratch/restored.rows"
cmp "$scratch/slots.proposals" "$scratch/restored.proposals"
grep -q ',confirmed$' "$scratch/restored.proposals"
grep -q ',declined$' "$scratch/restored.proposals"
echo "Release checks passed"
