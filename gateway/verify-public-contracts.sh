#!/usr/bin/env bash
set -euo pipefail

release="${1:?Supply the resolved release JSON}"
destination="${2:?Supply the output directory}"
map_revision="$(git rev-parse HEAD)"
auth_revision="$(jq -er '.authCommit' "$release")"

if jq -e 'has("serviceRevisions")' "$release" > /dev/null; then
  revisions="$(mktemp)"
  trap 'rm -f -- "$revisions"' EXIT
  jq -ce --arg auth "$auth_revision" '.serviceRevisions | select(type == "object" and .auth == $auth)' \
    "$release" > "$revisions"
  python3 ../operations/openapi_contract.py download-release \
    --revisions "$revisions" --directory "$destination" --map-revision "$map_revision" \
    --environment "${TARGET_ENVIRONMENT:?Supply the Gateway environment}"
else
  python3 ../operations/openapi_contract.py download --component auth --revision "$auth_revision" \
    --directory "$destination/auth" --map-revision "$map_revision"
fi
