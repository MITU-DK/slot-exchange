#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
if [ ! -e .env ]; then
    {
        printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)"
        printf 'SESSION_SECRET=%s\n' "$(openssl rand -hex 32)"
        printf "%s\n" AUTH_MODE=auto GOOGLE_CLIENT_ID= ORGANIZER_SUBJECTS=
    } > .env
fi
sh deploy/tls-local.sh local-data/tls
