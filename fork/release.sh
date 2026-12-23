#!/bin/bash
# Usage: fork/release.sh [--dry-run]
# Env for test packages: VERSION=<version> SIDESTORE_IPA=<path> (both need --dry-run)
set -euo pipefail

repo=seiry/LiveContainer
root=$(cd "$(dirname "$0")/.." && pwd)
dry_run=no
[ "${1:-}" = --dry-run ] && dry_run=yes
cd "$root"

if [ "$dry_run" = no ]; then
    [ -z "${VERSION:-}${SIDESTORE_IPA:-}" ] || { echo "VERSION and SIDESTORE_IPA need --dry-run" >&2; exit 1; }
    [ -z "$(git status --porcelain)" ] || { echo "Commit or stash your changes first" >&2; exit 1; }
    remote_head=$(gh api "repos/$repo/commits/main" -q .sha)
    [ "$(git rev-parse HEAD)" = "$remote_head" ] || { echo "HEAD is not $repo main" >&2; exit 1; }
fi

base=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' LiveContainer/Info.plist)
last=$(gh release list -R "$repo" -L 100 --json tagName -q '.[].tagName' | sed -nE 's/^v.*-nightly\.([0-9]+)$/\1/p' | sort -n | tail -1)
# 3.8.16-nightly.1 sorts below 3.8.16, so our builds on top of it are 3.8.17 pre-releases.
next_patch="${base%.*}.$(( ${base##*.} + 1 ))"
version=${VERSION:-$next_patch-nightly.$(( ${last:-5} + 1 ))}
out="$root/fork/build/$version"
[ ! -e "$out" ] || { echo "$out exists already" >&2; exit 1; }
mkdir -p "$out"
echo "Building $version"

xcodebuild archive -archivePath "$out/archive" -derivedDataPath "$root/fork/build/dd" \
    -scheme LiveContainer -project LiveContainer.xcodeproj \
    -sdk iphoneos -arch arm64 -configuration Release > "$out/xcodebuild.log" 2>&1 \
    || { grep 'error:' "$out/xcodebuild.log" >&2; exit 1; }

app="$out/archive.xcarchive/Products/Applications/LiveContainer.app"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $version" "$app/Info.plist"

cp -R .github "$out/.github"
if [ -n "${SIDESTORE_IPA:-}" ]; then
    cp "$SIDESTORE_IPA" "$out/local-sidestore.ipa"
    sed -i '' 's#^wget .*/SideStore.ipa$#cp ../local-sidestore.ipa SideStore.ipa#' "$out/.github/build_github.sh"
fi
(cd "$out" && archive_path=archive scheme=LiveContainer sh .github/build_github.sh > package.log 2>&1) \
    || { tail -20 "$out/package.log" >&2; exit 1; }

ipa="$out/LiveContainer+SideStore.ipa"
python3 fork/make_feed.py .github/apps_ss_lc.json "$ipa" "$version" "$base" "$(git log -1 --format=%h)" "$out/apps_ss_lc.json"
shasum -a 256 "$ipa"

if [ "$dry_run" = yes ]; then
    echo "Dry run, not published: $ipa"
    exit 0
fi

previous=$(gh release view -R "$repo" --json tagName -q .tagName)
gh release create "v$version" "$ipa" "$out/apps_ss_lc.json" -R "$repo" --target "$remote_head" --latest \
    --title "$version" --generate-notes --notes-start-tag "$previous"
