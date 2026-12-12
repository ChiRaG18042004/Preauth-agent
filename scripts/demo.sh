#!/usr/bin/env bash
# Run every synthetic case against a running server and print the decision + answer.
# Usage: ./scripts/demo.sh [http://localhost:8000]
set -euo pipefail
BASE=${1:-http://localhost:8000}
python3 - "$BASE" <<'PY'
import json, sys, urllib.request
base = sys.argv[1]
cases = json.load(urllib.request.urlopen(f"{base}/api/cases"))
for c in cases:
    req = urllib.request.Request(f"{base}/api/preauth", data=json.dumps(c["request"]).encode(), headers={"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req))
    ok = "OK " if r["decision"] == c["expected_decision"] else "XX "
    print(f"{ok}{c['id']} {c['title']}\n    -> {r['decision']}: {r['answer']}\n    cites: {[x['rule_id'] for x in r['citations']]}\n")
PY
