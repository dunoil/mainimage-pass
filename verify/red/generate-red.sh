#!/bin/bash
# Regenerate the 8 red-test outputs for the Suppression Rescue Audit
# property checker (verify/check.cjs).
#
# Each red test seeds ONE defect in a throwaway copy of the current
# code, runs the checker against it, and saves the output. The checker
# must FAIL with a FAIL line at column 0 naming the defect: that proves
# the check is real, not a tautology. The defect-named file is the raw
# output; the id-named copy is what verify/ledger.tsv points at.
#
# Usage: bash verify/red/generate-red.sh   (run from the repo root)
# The seeds are applied to copies in /tmp, never to the working tree.

set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RED="$ROOT/verify/red"
WORK="/tmp/sra-red"

seed_and_run() {
  local name="$1" id="$2" seed_file="$3" seed_sed="$4"
  local dir="$WORK/$name"
  rm -rf "$dir"
  mkdir -p "$dir/static/audit" "$dir/verify"
  cp "$ROOT/static/audit/rules.js" "$ROOT/static/audit/engine.js" \
     "$ROOT/static/audit/measure.js" "$ROOT/static/audit/ocr.js" \
     "$dir/static/audit/"
  cp "$ROOT/verify/check.cjs" "$dir/verify/"
  sed -i "$seed_sed" "$dir/$seed_file"
  (cd "$dir" && node verify/check.cjs > "$RED/$name.txt" 2>&1 || true)
  cp "$RED/$name.txt" "$RED/$id.txt"
  if grep -q "^FAIL " "$RED/$name.txt"; then
    echo "$name -> $id: FAIL as designed ($(grep -c '^FAIL ' "$RED/$name.txt") FAIL lines)"
  else
    echo "$name -> $id: PROBLEM, no FAIL line at column 0" >&2
    exit 1
  fi
}

# P1 no-false-verdict: the format allowlist always passes, so a CMYK
# JPEG passes with false RGB evidence.
seed_and_run cmyk-false-pass no-false-verdict \
  static/audit/engine.js \
  '408s/if (mode === "RGB" || mode === "UNKNOWN") {/if (true) {/'

# P2 compliant-passes: the title limit is 50, so the compliant 53-char
# title fails and no fully compliant input passes overall.
seed_and_run title-limit-50 compliant-passes \
  static/audit/engine.js \
  '26s/var MAX_TITLE = 75;/var MAX_TITLE = 50;/'

# P3 score-is-count: the score is one more than the PASS count.
seed_and_run score-off-by-one score-is-count \
  static/audit/engine.js \
  '556s/score: passed.length,/score: passed.length + 1,/'

# P4 overall-rule: overall ignores UNMEASURED, so an audit that could
# not check a rule still says PASS.
seed_and_run overall-ignores-unmeasured overall-rule \
  static/audit/engine.js \
  '567s/blockers.length === 0 && unmeasured.length === 0 ? "PASS" : "FAIL",/blockers.length === 0 ? "PASS" : "FAIL",/'

# P5 verdict-names-rule: the engine blanks every verdict's fix, so the
# verdict no longer names its fix.
seed_and_run fix-blanked verdict-names-rule \
  static/audit/engine.js \
  's/fix: r ? r.fix : "",/fix: "",/'

# P6 version-stamped: the engine blanks the rules version stamp.
seed_and_run stamp-blanked version-stamped \
  static/audit/engine.js \
  's/rulesVersion: RULES.version,/rulesVersion: "",/'

# P7 run-terminates: analyzeTitle loses its null guard, so a null or
# missing title throws instead of returning a verdict.
seed_and_run null-title-throws run-terminates \
  static/audit/engine.js \
  '79s/    title = title || "";/    title = title;/'

# P8 pixels-match-answers: the saturation threshold is 300, above any
# real saturation, so the overlay scan finds nothing.
seed_and_run sat-diff-300 pixels-match-answers \
  static/audit/measure.js \
  '23s/var SAT_DIFF = 80;/var SAT_DIFF = 300;/'

echo "All 8 red tests regenerated."
