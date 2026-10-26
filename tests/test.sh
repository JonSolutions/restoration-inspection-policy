#!/bin/sh
set -eu
mkdir -p /logs/verifier /app
chmod 700 /tests
chmod 700 /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/result.json /logs/verifier/ctrf.json
python3 /tests/verify.py || true
# verify.py always writes reward; do not let shell status replace the benchmark reward.
test -s /logs/verifier/reward.txt
