#!/usr/bin/env bash
# Make the local HTTPS certificates the UI's dev server can use (vite.config.js,
# VITE_ENABLE_HTTPS=true). Everything it writes is ignored by git: this repo is
# public, and a private key, even a throwaway one, never goes in.
#
#   ssl/make-dev-certs.sh [HOSTNAME]      default: $(hostname)
#
# Writes, next to this script: ca/rootCA.key and ca/rootCA.crt (a local CA you
# can trust on your own machines), privkey.pem and fullchain.pem (the server
# key and chain for HOSTNAME and localhost).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
host=${1:-$(hostname)}
mkdir -p "$here/ca"

if [ ! -f "$here/ca/rootCA.key" ]; then
  openssl req -x509 -newkey rsa:3072 -sha256 -days 825 -nodes \
    -keyout "$here/ca/rootCA.key" -out "$here/ca/rootCA.crt" \
    -subj "/CN=net_test_toy dev CA/O=net_test_toy/OU=dev" >/dev/null 2>&1
  echo "wrote $here/ca/rootCA.crt (trust it on your machines; it is yours alone)"
fi

ext=$(mktemp)
printf 'subjectAltName=DNS:%s,DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' "$host" >"$ext"
openssl req -newkey rsa:2048 -sha256 -nodes -keyout "$here/privkey.pem" \
  -out "$here/server.csr" -subj "/CN=$host/O=net_test_toy/OU=dev" >/dev/null 2>&1
openssl x509 -req -sha256 -days 398 -in "$here/server.csr" \
  -CA "$here/ca/rootCA.crt" -CAkey "$here/ca/rootCA.key" -CAcreateserial \
  -extfile "$ext" -out "$here/server.crt" >/dev/null 2>&1
cat "$here/server.crt" "$here/ca/rootCA.crt" >"$here/fullchain.pem"
rm -f "$here/server.csr" "$ext"
echo "wrote $here/privkey.pem and fullchain.pem for $host"
