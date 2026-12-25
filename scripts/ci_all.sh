#!/usr/bin/env bash
# Run every suite against its own freshly-seeded server instance.
#
# Two reasons this wrapper exists:
#  1. service.rate_limit() caps borrower logins at 10 per 5 minutes per borrower, so
#     several suites sharing one database make the LAST suite in the batch fail with
#     HTTP 429 for reasons unrelated to the code under test.
#  2. security_test.py reads the database FILE (ROOT/data/eskor.db), so it must run
#     against the default data directory rather than an ESKOR_DATA_DIR.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY=/home/user/venv-eskor/bin/python
export HOME=/home/user
cd "$REPO" || exit 1

FAILED=""

run_suite() {          # $1 = script basename without .py
  local name="$1" port=$2 dir="/tmp/eskor-ci-$1"
  if [ "$name" = "security_test" ]; then
    dir=""
    rm -rf data
    unset ESKOR_DATA_DIR
  else
    rm -rf "$dir"; mkdir -p "$dir"
    export ESKOR_DATA_DIR="$dir"
  fi

  nohup "$PY" -m uvicorn backend.server:app \
      --host 127.0.0.1 --port "$port" --log-level warning </dev/null >/tmp/eskor-ci-$name.log 2>&1 &
  local pid=$!
  local ready=0
  for _ in $(seq 1 45); do
    if curl -sf -m 2 "http://127.0.0.1:$port/api/meta" >/dev/null; then ready=1; break; fi
    sleep 1
  done
  if [ "$ready" != 1 ]; then
    printf "  %-22s %s\n" "$name" "SERVER DID NOT START (see /tmp/eskor-ci-$name.log)"
    FAILED="$FAILED $name"; kill "$pid" 2>/dev/null; return 1
  fi

  local out
  out=$(ESKOR_BASE="http://127.0.0.1:$port" timeout 420 "$PY" "scripts/$name.py" 2>&1 | grep -E "passed, [0-9]+ failed|ALL .*PASSED|RAIL API OK|CHECKS PASSED|AssertionError|Error" | tail -2)
  printf "  %-22s %s\n" "$name" "$(echo "$out" | tr '\n' ' ' | sed 's/  */ /g' | cut -c1-118)"
  kill "$pid" 2>/dev/null
  wait "$pid" 2>/dev/null
  [ -n "$dir" ] && rm -rf "$dir"
  case "$out" in
    *"0 failed"*|*"ALL RAIL UI CHECKS PASSED"*|*"CHECKS PASSED"*|*"TESTS PASSED"*) return 0 ;;
    *) FAILED="$FAILED $name"; return 1 ;;
  esac
}

echo "ESKOR rail — full verification matrix"
echo "repo: $REPO"
echo "python: $($PY -V 2>&1)"
echo

# rail            in-process invariants (uses its own throwaway ESKOR_DATA_DIR)
# rail_api_test   61 assertions over live HTTP
# security_test   v1 crypto suite, unmodified
# ui_*            four browser suites + the new rail page suite
# rail_test is in-process; it honours ESKOR_DATA_DIR and needs no server
run_suite rail_test 8021
run_suite rail_api_test 8022
run_suite security_test 8023
run_suite ui_test 8024
run_suite ui_test_features 8025
run_suite ui_test_insurance 8026
run_suite ui_test_responsive 8027
run_suite ui_test_rail 8028

rm -rf data
echo
if [ -z "$FAILED" ]; then
  echo "RESULT: all 8 suites green"
  exit 0
fi
echo "RESULT: failed:$FAILED"
exit 1
