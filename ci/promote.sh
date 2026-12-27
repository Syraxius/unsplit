#!/bin/bash
# Only the owner's manual promotion workflow can publish. Do not rebuild here.
set -euo pipefail
export LC_ALL=C
[[ "$GITHUB_REPOSITORY" == Syraxius/unsplit && "$GITHUB_REF" == refs/heads/main ]]
[[ "$GITHUB_ACTOR_ID" == 8336849 && "$GITHUB_EVENT_NAME" == workflow_dispatch ]]
for field in "$BUILD_RUN" "$OWNER_RESULT" "$INDEPENDENT_RESULT" "$LAB_RESULT"; do
    [[ "$field" =~ ^[1-9][0-9]{0,18}$ ]] || exit 1
done
api="repos/$GITHUB_REPOSITORY"
tag="v$(python3 -B -c 'import release; print(release.VERSION)')"
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.0-alpha\.[0-9]+$ ]]
review=$(mktemp -d)
trap 'rm -rf -- "$review"' EXIT
gh api "$api/actions/runs/$BUILD_RUN" >"$review/run.json"
gh api "$api/issues/comments/$OWNER_RESULT" >"$review/owner.json"
gh api "$api/issues/comments/$INDEPENDENT_RESULT" >"$review/independent.json"
gh api "$api/issues/comments/$LAB_RESULT" >"$review/lab.json"
gh run download "$BUILD_RUN" -R "$GITHUB_REPOSITORY" -n qualification-only -D "$review/assets"
python3 -IB ci/gate.py "$review/assets" "$GITHUB_SHA" --review "$review"
for f in "$review"/assets/*; do
    gh attestation verify "$f" --repo "$GITHUB_REPOSITORY" --source-digest "$GITHUB_SHA" \
        --source-ref refs/heads/main --signer-workflow "$GITHUB_REPOSITORY/.github/workflows/check.yml" \
        --deny-self-hosted-runners
done
# Do not attach to, replace, or move a pre-existing tag or release.
[[ "$(gh api "$api/commits/main" --jq .sha)" == "$GITHUB_SHA" ]]
gh api "$api/git/matching-refs/tags/$tag" >"$review/refs"
jq -e 'length == 0' "$review/refs" >/dev/null
gh api "$api/releases" --paginate --slurp >"$review/releases"
jq -e --arg tag "$tag" 'all(.[][]; .tag_name != $tag)' "$review/releases" >/dev/null
base="https://github.com/$GITHUB_REPOSITORY/blob/$GITHUB_SHA"
sed -E -e "s@]\\(([^./:)][^/:)]+[.]md[^)]*)\\)@]($base/docs/\\1)@g" \
    -e "s@]\\(\\.\\./([^:)]+)\\)@]($base/\\1)@g" docs/ALPHA.md >"$review/notes"
printf '\nSource commit `%s`\n\nInstaller SHA-256 `%s`\n' "$GITHUB_SHA" \
    "$(sha256sum "$review/assets/Unsplit-Setup.exe" | cut -d' ' -f1)" >>"$review/notes"
for role in owner independent lab; do
    jq -r '"- [" + .user.login + " qualification report](" + .html_url + ")"' "$review/$role.json" >>"$review/notes"
done
gh release create "$tag" -R "$GITHUB_REPOSITORY" --draft --prerelease --target "$GITHUB_SHA" \
    --title "Unsplit $tag" --notes-file "$review/notes" "$review"/assets/*
id=$(gh api "$api/releases" --jq ".[] | select(.tag_name==\"$tag\" and .draft) | .id")
[[ "$id" =~ ^[1-9][0-9]*$ ]]
verify_downloads() {
    local state=$1
    gh api "$api/releases/$id" >"$review/release.json" || return 1
    jq -e --argjson draft "$state" --arg tag "$tag" --arg sha "$GITHUB_SHA" \
        '.draft == $draft and .prerelease and .tag_name == $tag and .target_commitish == $sha' \
        "$review/release.json" >/dev/null || return 1
    diff <(cd "$review/assets" && ls -1) <(jq -r '.assets[].name' "$review/release.json" | sort) || return 1
    for f in "$review"/assets/*; do
        local asset
        asset=$(jq -re --arg file "$(basename "$f")" '.assets[] | select(.name == $file) | .id' "$review/release.json") || return 1
        gh api -H 'Accept: application/octet-stream' "$api/releases/assets/$asset" >"$review/download" || return 1
        cmp "$f" "$review/download" || return 1
    done
}
verify_downloads true
[[ "$(gh api "$api/commits/main" --jq .sha)" == "$GITHUB_SHA" ]]
gh api -X PATCH "$api/releases/$id" -F draft=false -F prerelease=true -f make_latest=false --silent
if ! verify_downloads false || [[ "$(gh api "$api/commits/$tag" --jq .sha)" != "$GITHUB_SHA" ]]; then
    echo 'Published files failed verification. Withdrawing this pre-release.' >&2
    gh api -X PATCH "$api/releases/$id" -F draft=true --silent
    exit 1
fi
