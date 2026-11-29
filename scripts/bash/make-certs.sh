#!/usr/bin/env bash
# Generate the self-signed TLS certificate nginx needs.
#
# Certificates and private keys are not in git -- a key in a repository is a
# key you have to treat as compromised. Run this once after cloning.
#
#   ./scripts/bash/make-certs.sh
set -euo pipefail

CERT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/infra/nginx/certs"
mkdir -p "$CERT_DIR"

if [[ -f "$CERT_DIR/obslab.crt" ]]; then
  echo "certificate already exists at $CERT_DIR/obslab.crt"
  openssl x509 -in "$CERT_DIR/obslab.crt" -noout -subject -enddate
  exit 0
fi

# A minimal config, written here rather than relying on the system openssl.cnf:
# on Windows/Git Bash OPENSSL_CONF often points at a file that does not exist,
# and openssl then fails with a confusing BIO_new_file error.
cat > "$CERT_DIR/openssl.cnf" <<'CNF'
[req]
distinguished_name = dn
[dn]
[v3]
subjectAltName = DNS:obslab.local,DNS:localhost,IP:127.0.0.1
basicConstraints = critical,CA:FALSE
keyUsage = digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
CNF

OPENSSL_CONF="$CERT_DIR/openssl.cnf" MSYS_NO_PATHCONV=1 openssl req -x509 -nodes \
  -newkey rsa:2048 -days 825 \
  -keyout "$CERT_DIR/obslab.key" \
  -out "$CERT_DIR/obslab.crt" \
  -subj "/C=IN/ST=Maharashtra/L=Pune/O=obs-lab/CN=obslab.local" \
  -extensions v3 -config "$CERT_DIR/openssl.cnf" 2>/dev/null

chmod 600 "$CERT_DIR/obslab.key" 2>/dev/null || true

echo "created $CERT_DIR/obslab.crt"
OPENSSL_CONF="$CERT_DIR/openssl.cnf" openssl x509 -in "$CERT_DIR/obslab.crt" \
  -noout -subject -enddate -ext subjectAltName
echo
echo "The certificate is self-signed, so curl needs -k and the browser will warn."
