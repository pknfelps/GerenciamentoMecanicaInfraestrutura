#!/usr/bin/env bash
set -euo pipefail

case "${TARGET_ENVIRONMENT:-}" in
  hom|prd) ;;
  *) echo 'Use hom ou prd para resolver o deploy do Gateway.' >&2; exit 1 ;;
esac

prefix="/mecanica/$TARGET_ENVIRONMENT"
function_arn="arn:aws:lambda:us-east-1:121754142617:function:mecanica-$TARGET_ENVIRONMENT-auth"
authorizer_arn="arn:aws:lambda:us-east-1:121754142617:function:mecanica-$TARGET_ENVIRONMENT-jwt-authorizer:live"

names=(
  "$prefix/base/v2/vpc-id"
  "$prefix/auth/v2/openapi-key" "$prefix/auth/v2/function-version"
  "$prefix/auth/v2/invocation-arn" "$prefix/auth/v2/api-sync-version" "$prefix/auth/v2/authorizer-arn"
)
revisions=null
if [ -z "${GATEWAY_COMPONENT_REVISIONS:-}" ]; then
  names+=("$prefix/api/v2/deployment")
else
  revisions="$(printf '%s\n' "$GATEWAY_COMPONENT_REVISIONS" |
    jq -cse --arg env "$TARGET_ENVIRONMENT" --slurpfile map ../config/public-routes.json '
    def sha: type == "string" and test("^[0-9a-f]{40}$");
    ($map[0] | with_entries(select(.value.homPilot == true)) | keys) as $pilot |
    select(length == 1) | .[0] | select(type == "object" and
      (keys == ($map[0] | keys) or ($env == "hom" and keys == $pilot)) and all(.[]; sha))')" || {
    echo '::error::Informe um SHA completo por componente do mapa ou, em Hom, os SHAs de auth, os e compositor.' >&2
    exit 1
  }
fi

if ! metadata="$(aws ssm get-parameters --no-with-decryption --names "${names[@]}" --output json)" ||
   ! release="$(jq -cer --arg environment "$TARGET_ENVIRONMENT" --arg function_arn "$function_arn" \
     --arg authorizer_arn "$authorizer_arn" --argjson revisions "$revisions" --argjson count "${#names[@]}" '
     def sha: type == "string" and test("^[0-9a-f]{40}$");
     select(.InvalidParameters == [] and (.Parameters | length == $count and all(.[]; .Type == "String"))) |
     (.Parameters | map({key: (.Name | split("/") | last), value: .Value}) | from_entries) as $meta |
     ($meta["openapi-key"] | capture("^contracts/auth/(?<commit>[0-9a-f]{40})/openapi\\.json$").commit) as $auth |
     select(($meta["vpc-id"] | test("^vpc-[0-9a-f]+$")) and
       ($meta["function-version"] | test("^[1-9][0-9]*$")) and
       $meta["api-sync-version"] == ("1:" + $meta["function-version"]) and
       $meta["invocation-arn"] == ($function_arn + ":" + $meta["function-version"]) and
       $meta["authorizer-arn"] == $authorizer_arn) |
     {vpc: $meta["vpc-id"], authCommit: $auth, authInvocationArn: $meta["invocation-arn"], authorizerArn: $meta["authorizer-arn"]} |
     if $revisions != null then
       select($revisions.auth == $auth) | . + {serviceRevisions: $revisions}
     else
       ($meta.deployment | fromjson) as $api |
       select($api.environment == $environment and $api.vpc == .vpc and ($api.commit | sha) and
         ($api.imageDigest | test("^sha256:[0-9a-f]{64}$"))) |
       . + {apiCommit: $api.commit, apiDigest: $api.imageDigest}
     end
   ' <<< "$metadata" 2>/dev/null)"; then
  echo '::error::Confirme a AuthFunction implantada e as revisoes selecionadas para o ambiente.' >&2
  exit 1
fi

printf '%s\n' "$release"
