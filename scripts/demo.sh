#!/usr/bin/env bash
set -euo pipefail

API_URL="${API_URL:-http://127.0.0.1:8000}"

echo "==> Using API_URL=${API_URL}"
echo "==> Creating demo tickets"

TICKET1_JSON="$(curl -sS -X POST "${API_URL}/tickets" \
  -H 'content-type: application/json' \
  -d '{"title":"Suspicious admin login event 4672","description":"Windows event 4672 observed on DC01 shortly after unusual VPN auth. Need triage.","severity":"high","source":"siem"}')"
TICKET1_ID="$(python -c 'import json,sys; print(json.loads(sys.stdin.read())["id"])' <<< "${TICKET1_JSON}")"

curl -s -X POST "${API_URL}/tickets" \
  -H 'content-type: application/json' \
  -d '{"title":"Privileged logon detected on domain controller","description":"Alert about privileged logon on a domain controller. Might be related to lateral movement.","severity":"high","source":"siem"}' >/dev/null

curl -s -X POST "${API_URL}/tickets" \
  -H 'content-type: application/json' \
  -d '{"title":"Benign: user password reset","description":"User requested password reset via IT portal. No suspicious activity detected.","severity":"low","source":"manual"}' >/dev/null

echo
echo "==> Similar tickets for ticket ${TICKET1_ID}"
curl -sS "${API_URL}/tickets/${TICKET1_ID}/similar?top_k=5" | python -m json.tool || true

echo
echo "==> MITRE enrichment for ticket ${TICKET1_ID}"
curl -sS -X POST "${API_URL}/tickets/${TICKET1_ID}/enrich" | python -m json.tool || true

echo
echo "Tip: if you see 501, set Pinecone env vars in .env (see README)."

