#!/bin/sh
# Releases Poseidon: tags the current develop commit with the next version and merges that tag into main.
#
# Part of the poseidon CI, run by the manual `release` job of a develop pipeline.
# Reads RELEASE_VERSION (major, minor, patch or an explicit X.Y.Z) and RELEASE_TOKEN, a project
# access token allowed to push to the protected main branch. Pushes the annotated tag, which starts
# the tag pipeline that builds poseidon:<version>, then pushes main with the merge commit of the tag.
set -eu

release_version_request="${RELEASE_VERSION:-patch}"
remote_url="https://oauth2:${RELEASE_TOKEN}@${CI_SERVER_HOST}/${CI_PROJECT_PATH}.git"

git fetch --quiet "$remote_url" "+refs/tags/*:refs/tags/*"
latest_version=$(git tag --list | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -t . -k 1,1n -k 2,2n -k 3,3n | tail -n 1 || true)
latest_version="${latest_version:-0.0.0}"
latest_major=$(echo "$latest_version" | cut -d . -f 1)
latest_minor=$(echo "$latest_version" | cut -d . -f 2)
latest_patch=$(echo "$latest_version" | cut -d . -f 3)

case "$release_version_request" in
  major) release_version="$((latest_major + 1)).0.0" ;;
  minor) release_version="${latest_major}.$((latest_minor + 1)).0" ;;
  patch) release_version="${latest_major}.${latest_minor}.$((latest_patch + 1))" ;;
  *)
    if ! echo "$release_version_request" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
      echo "release: RELEASE_VERSION must be major, minor, patch or X.Y.Z, got '$release_version_request'" >&2
      exit 1
    fi
    release_version="$release_version_request"
    ;;
esac

if git rev-parse --quiet --verify "refs/tags/$release_version" >/dev/null; then
  echo "release: tag $release_version already exists" >&2
  exit 1
fi

echo "release: $latest_version -> $release_version on commit $CI_COMMIT_SHA"

git config user.name "${GITLAB_USER_NAME:-Poseidon release}"
git config user.email "${GITLAB_USER_EMAIL:-release@poseidon.invalid}"

git tag --annotate "$release_version" --message "Poseidon $release_version" "$CI_COMMIT_SHA"
git fetch --quiet "$remote_url" "+refs/heads/main:refs/remotes/release/main"
git checkout --quiet -B main refs/remotes/release/main
git merge --no-ff --no-edit --message "Merge tag '$release_version' into main" "refs/tags/$release_version"

git push --quiet "$remote_url" "refs/tags/$release_version"
git push --quiet --push-option ci.skip "$remote_url" main:main

echo "release: tag $release_version pushed, main merged; the tag pipeline builds poseidon:$release_version"
