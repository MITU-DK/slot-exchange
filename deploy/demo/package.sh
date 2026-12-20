#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
mkdir -p local-data
out=$(mktemp -d "$PWD/local-data/public-demo-XXXXXX")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$out/app" "$work/frontend" "$work/examples"
cp examples/round.json "$work/examples/"
cp frontend/index.html frontend/vite.config.ts frontend/tsconfig.json "$work/frontend/"
cp -R frontend/src "$work/frontend/"
cp deploy/demo/main.tsx "$work/frontend/src/main.tsx"
ln -s "$PWD/frontend/node_modules" "$work/frontend/node_modules"
(cd "$work/frontend" && ./node_modules/.bin/tsc --noEmit && ./node_modules/.bin/vite build >&2)
mv "$work/frontend/dist" "$out/"
cp deploy/demo/Dockerfile examples/round.json "$out/"
cp deploy/demo/server.py backend/app/planner.py backend/app/cycles.py backend/app/rounds.py "$out/app/"
grep -E '^(fastapi|pydantic|typing-extensions|uvicorn)[>=]' backend/requirements.txt > "$out/requirements.txt"
printf '%s\n' '---' 'title: Slot Exchange' 'sdk: docker' 'app_port: 7860' '---' > "$out/README.md"
printf '%s\n' "$out"
