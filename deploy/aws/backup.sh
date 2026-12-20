#!/usr/bin/env bash
# Writes one checked dump of the database and keeps the newest 14.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."

dir="${BACKUP_DIR:-/var/backups/slot-exchange}"
mkdir -p "$dir"
file="$dir/slots-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$file.part"' EXIT

docker compose exec -T db pg_dump -U slots -d slots -Fc > "$file.part"
docker compose exec -T db pg_restore --list < "$file.part" > /dev/null # a dump that was cut off does not count
mv "$file.part" "$file"
find "$dir" -maxdepth 1 -name 'slots-*.dump' | sort -r | tail -n +15 | xargs -r rm --
echo "$(date -u +%FT%TZ) $file ($(du -h "$file" | cut -f1))"
