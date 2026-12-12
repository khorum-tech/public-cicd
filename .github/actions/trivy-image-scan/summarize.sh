#!/usr/bin/env bash
# Reads a Trivy JSON report ($REPORT), writes a summary split into OS packages and libraries,
# and sets the outputs the action exposes. Never fails on findings: the action's last step does.
set -euo pipefail

: "${REPORT:?REPORT is required}"
IMAGE_REF="${IMAGE_REF:-image}"
FAIL_ON="${FAIL_ON:-}"
FAIL_ON_PKG_TYPES="${FAIL_ON_PKG_TYPES:-os,library}"
FAIL_ON_FIXABLE_ONLY="${FAIL_ON_FIXABLE_ONLY:-true}"
OUT="${GITHUB_OUTPUT:-/dev/stdout}"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/stdout}"

if [ ! -s "$REPORT" ]; then
  echo "::error::Trivy wrote no report to $REPORT"
  exit 1
fi

# One row per finding: class (os|library), severity, id, package, installed, fixed, target.
findings="$(jq -c '
  [ .Results[]?
    | (if .Class == "os-pkgs" then "os" else "library" end) as $class
    | .Target as $target
    | .Vulnerabilities[]?
    | { class: $class,
        severity: (.Severity // "UNKNOWN"),
        id: .VulnerabilityID,
        pkg: .PkgName,
        installed: (.InstalledVersion // ""),
        fixed: (.FixedVersion // ""),
        target: $target } ]' "$REPORT")"

count() { jq -r --arg c "$1" --arg s "$2" '[ .[] | select(.class == $c and .severity == $s) ] | length' <<<"$findings"; }
fixable() { jq -r --arg c "$1" '[ .[] | select(.class == $c and .fixed != "") ] | length' <<<"$findings"; }
total() { jq -r --arg c "$1" '[ .[] | select(.class == $c) ] | length' <<<"$findings"; }

os_total="$(total os)"
lib_total="$(total library)"
critical="$(jq -r '[ .[] | select(.severity == "CRITICAL") ] | length' <<<"$findings")"
high="$(jq -r '[ .[] | select(.severity == "HIGH") ] | length' <<<"$findings")"

blocking=0
if [ -n "${FAIL_ON//[[:space:]]/}" ]; then
  blocking="$(jq -r \
    --arg sev "$FAIL_ON" --arg types "$FAIL_ON_PKG_TYPES" --arg fixable "$FAIL_ON_FIXABLE_ONLY" '
    ($sev | ascii_upcase | split(",") | map(gsub("\\s"; ""))) as $sevs
    | ($types | ascii_downcase | split(",") | map(gsub("\\s"; ""))) as $classes
    | [ .[]
        | select(.severity as $s | $sevs | index($s))
        | select(.class as $c | $classes | index($c))
        | select($fixable != "true" or .fixed != "") ]
    | length' <<<"$findings")"
fi
gate_failed=false
[ "$blocking" -gt 0 ] && gate_failed=true

{
  echo "os-total=$os_total"
  echo "library-total=$lib_total"
  echo "critical=$critical"
  echo "high=$high"
  echo "blocking=$blocking"
  echo "gate-failed=$gate_failed"
} >> "$OUT"

{
  echo "### Image scan: \`$IMAGE_REF\`"
  echo
  echo "| Where | Critical | High | Medium | Low | Unknown | Total | Have a fix |"
  echo "|---|---|---|---|---|---|---|---|"
  echo "| OS packages (base image) | $(count os CRITICAL) | $(count os HIGH) | $(count os MEDIUM) | $(count os LOW) | $(count os UNKNOWN) | $os_total | $(fixable os) |"
  echo "| Libraries (app dependencies) | $(count library CRITICAL) | $(count library HIGH) | $(count library MEDIUM) | $(count library LOW) | $(count library UNKNOWN) | $lib_total | $(fixable library) |"
  echo
  if [ -n "${FAIL_ON//[[:space:]]/}" ]; then
    only=""; [ "$FAIL_ON_FIXABLE_ONLY" = "true" ] && only=" with a fix"
    echo "Fails on: \`$FAIL_ON\` in \`$FAIL_ON_PKG_TYPES\`$only. Matching findings: **$blocking**."
  else
    echo "Report only: no severity fails the job."
  fi
  top="$(jq -r '
    [ .[] | select(.severity == "CRITICAL" or .severity == "HIGH") ]
    | sort_by((if .severity == "CRITICAL" then 0 else 1 end), .class, .pkg)
    | (length) as $n
    | .[:25][]
    | "| \(.severity) | \(.class) | \(.id) | \(.pkg) | \(.installed) | \(if .fixed == "" then "none yet" else .fixed end) |"' <<<"$findings")"
  if [ -n "$top" ]; then
    echo
    echo "<details><summary>Critical and high findings (first 25 of $((critical + high)))</summary>"
    echo
    echo "| Severity | Where | ID | Package | Installed | Fixed in |"
    echo "|---|---|---|---|---|---|"
    echo "$top"
    echo
    echo "</details>"
  fi
} >> "$SUMMARY"
