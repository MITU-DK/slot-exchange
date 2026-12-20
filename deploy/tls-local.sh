#!/bin/sh
set -eu
umask 077
mkdir -p "$1"
cd "$1"
if [ ! -e localhost.crt ] && [ ! -e localhost.key ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=localhost' \
        -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
        -keyout localhost.key -out localhost.crt
fi
openssl verify -CAfile localhost.crt -verify_hostname localhost localhost.crt
openssl verify -CAfile localhost.crt -verify_ip 127.0.0.1 localhost.crt
cert_key=$(openssl x509 -in localhost.crt -pubkey -noout)
private_key=$(openssl pkey -in localhost.key -pubout)
if [ "$cert_key" != "$private_key" ]; then
    echo "Local TLS certificate and key do not match." >&2
    exit 1
fi
