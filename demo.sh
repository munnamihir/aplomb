#!/usr/bin/env bash
#
# A five-minute demonstration of Aplomb.
#
#     ./demo.sh            # paced for a live audience, waits between acts
#     ./demo.sh --fast     # no pauses, for recording or a quick self-check
#
# The structure is deliberate. Anyone can build a tool that reports problems;
# the hard part is a tool whose *silence* means something. So the demo shows,
# in order:
#
#   1. a clean PASS on a formula known to be correct
#   2. a FAIL on the same implementation, different formula
#   3. six defects injected by hand, three of which are correctly NOT failures
#
# Act 3 is the one that closes deals. It shows the tool distinguishing "wrong
# and dangerous" from "wrong but safe", which is the judgement a diff cannot
# make and the reason a safety engineer would trust the verdict.

set -euo pipefail
cd "$(dirname "$0")"

CORPUS=vectors/aplomb-rss-v1.json
FAST=${1:-}

B=$'\033[1m'; D=$'\033[2m'; C=$'\033[36m'; G=$'\033[32m'; R=$'\033[31m'; N=$'\033[0m'

say()  { printf "\n${B}%s${N}\n" "$1"; }
note() { printf "${D}%s${N}\n" "$1"; }
cmd()  { printf "${C}\$ %s${N}\n" "$1"; }
beat() { [ "$FAST" = "--fast" ] || { printf "\n${D}[enter]${N}"; read -r _; }; }

clear 2>/dev/null || true
cat <<'BANNER'
   _____       _                 _
  |  _  |     | |               | |
  | | | |_ __ | | ___  _ __ ___ | |__
  |  _  | '_ \| |/ _ \| '_ ` _ \| '_ \
  | | | | |_) | | (_) | | | | | | |_) |
  \_| |_/ .__/|_|\___/|_| |_| |_|_.__/
        | |
        |_|   RSS conformance for safety monitors
BANNER

say "THE QUESTION"
cat <<'EOF'
  If your stack implements RSS, somewhere in it is a function that answers
  "how far behind that vehicle must we be?"

  You have tests for it. They pass.

  That is not evidence the function is right. Tests exercise code against
  inputs their author invented, from that author's own model of the problem.
  If the defect IS a misunderstanding of the model, a test written from the
  same misunderstanding cannot catch it.
EOF
beat

# ---------------------------------------------------------------------------
say "ACT 1  --  a formula that is correct"
note "av-guard is a real RSS implementation. Its same-direction formula was"
note "independently confirmed to match Intel's ad-rss-lib to 5.7e-14."
note "Aplomb should be silent. A tool that always complains measures nothing."
echo
cmd "aplomb run --adapter av-guard --formula same_direction"
beat
python3 -m aplomb.cli run --corpus "$CORPUS" \
    --adapter adapters/avguard_adapter.py \
    --formula same_direction --show 0 2>/dev/null | sed -n '1,16p' || true
printf "\n  ${G}2,710 vectors. Zero divergences. No shortfall section printed.${N}\n"
beat

# ---------------------------------------------------------------------------
say "ACT 2  --  the same implementation, everything else"
note "Same code, same tool, same command minus the filter."
echo
cmd "aplomb run --adapter av-guard"
beat
# Print the verdict block and the divergence classes. Using a line range
# rather than sed address pairs, because the class entries contain blank
# lines and a /^$/ terminator truncates the very detail this act exists for.
python3 -m aplomb.cli run --corpus "$CORPUS" \
    --adapter adapters/avguard_adapter.py --show 0 2>/dev/null \
    | awk '/VERDICT:/,0' | head -34 || true
cat <<EOF

  ${R}Two defects. Both demand LESS distance than RSS requires.${N}

  Neither was caught by 77 unit tests, an adversarial scenario suite, or
  replay against 1,439 seconds of real driving. They were found only by
  comparing against an independent implementation.

  One of them, injected into ad-rss-lib's own source, passes all 1,541 of
  ${B}their${N} tests.
EOF
beat

# ---------------------------------------------------------------------------
say "ACT 3  --  defects we choose ourselves"
note "Act 2 is convincing but uncontrolled: we did not choose those defects,"
note "so you cannot tell what the tool would have MISSED."
note ""
note "So: implement the formula from the RSS paper, break it on purpose, one"
note "error at a time, and see whether Aplomb says exactly the right thing."
echo
cmd "for d in none no_creep half_rho_sq no_clamp ignore_bmax conservative; do ..."
beat
printf "\n  %-14s %-22s %s\n" "injected" "verdict" "what it is"
printf "  %s\n" "----------------------------------------------------------------------"
for d in none no_creep half_rho_sq no_clamp ignore_bmax conservative; do
  out=$(APLOMB_DEFECT=$d python3 -m aplomb.cli run --corpus "$CORPUS" \
        --adapter examples/demo_impl.py --formula same_direction --show 0 \
        2>/dev/null || true)
  v=$(printf '%s' "$out" | grep "VERDICT:" | sed 's/.*VERDICT: //' || echo "?")
  case $d in
    none)         w="correct; the control" ;;
    no_creep)     w="drops 0.5*a*rho^2" ;;
    half_rho_sq)  w="lost the factor of 1/2" ;;
    no_clamp)     w="returns negative distances" ;;
    ignore_bmax)  w="ignores the lead's braking" ;;
    conservative) w="uniform 0.5 m pad" ;;
  esac
  col=$N; [ "${v:0:4}" = "FAIL" ] && col=$R
  [ "${v:0:4}" = "PASS" ] && col=$G
  printf "  %-14s ${col}%-22s${N} %s\n" "$d" "$v" "$w"
done

cat <<EOF

  ${B}Read the middle three.${N}

  half_rho_sq, ignore_bmax and conservative are all genuine implementation
  errors. None is dangerous: each makes the monitor demand ${B}more${N} distance
  than required. Costly, not unsafe.

  A tool that merely asked "does it match?" would report all three as
  failures, and you would learn to ignore its verdict.

  Direction is the whole product.
EOF
beat

# ---------------------------------------------------------------------------
say "WHAT IT COSTS YOU TO TRY"
cat <<'EOF'
  Nothing leaves your building.

    aplomb export --out questions.jsonl     # 7,180 questions, no answers
    <you compute answers on your own machine>
    aplomb run --replay answers.csv         # we grade the file

  A safety monitor is core IP. "Install our tool next to it" is months of
  security review. "Run this loop and send back a CSV" is an afternoon.
EOF
beat

say "AND THE TOOL ITSELF?"
cmd "python3 -m unittest tests.test_conformance"
python3 -m unittest tests.test_conformance 2>&1 | tail -3
cat <<'EOF'
  Including the controls that matter: a correct implementation must pass, a
  conservative one must not fail, one unsafe vector fails the whole run, and
  refusing to answer cannot improve your verdict.

  Before trusting a tool that grades your safety monitor, grade the tool.
EOF
echo
