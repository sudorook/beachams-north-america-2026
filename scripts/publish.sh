#!/usr/bin/env bash
# Publish the report site to the gh-pages branch for GitHub Pages.
#
# Rebuilds site/ from the database, then pushes it as a single commit that
# replaces whatever gh-pages held before. The branch only ever has that one
# commit: the site is generated, so its history is not worth keeping, and
# the photographs would otherwise add about 100 MB per publish.
#
# Nothing but site/ is published: no PDFs, no database.
#
# Usage: scripts/publish.sh [--dry-run] [--check-links] [REMOTE]
#
#   REMOTE         git remote name or URL (default: origin)
#   --dry-run      build and commit in a scratch directory, but do not push
#   --check-links  run scripts/check_links.py first and stop on a broken link
#
# The commit takes the current time unless GIT_AUTHOR_DATE and
# GIT_COMMITTER_DATE are set in the environment.

set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
branch="gh-pages"
remote="origin"
dry_run=0
check_links=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --check-links) check_links=1 ;;
    -h | --help)
      sed -n '2,/^$/s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    -*)
      echo "unknown option: $arg" >&2
      exit 2
      ;;
    *) remote="$arg" ;;
  esac
done

cd "$root"

if [[ ! -f data/beacham.sqlite ]]; then
  echo "data/beacham.sqlite is missing; run the pipeline first (see README.md)" >&2
  exit 1
fi

# Resolve a remote name to its URL; anything else is taken as a URL.
if url="$(git remote get-url "$remote" 2>/dev/null)"; then
  :
elif [[ "$remote" == *[:/]* ]]; then
  url="$remote"
elif ((dry_run)); then
  url=""
else
  echo "no git remote named '$remote'; add one or pass a URL" >&2
  exit 1
fi

python3 scripts/build_site.py
if ((check_links)); then
  python3 scripts/check_links.py
fi
if [[ ! -s site/index.html ]]; then
  echo "site/index.html was not built" >&2
  exit 1
fi

source_commit="$(git rev-parse --short HEAD)"
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  source_commit+=" (with uncommitted changes)"
fi

work="$(mktemp -d "${TMPDIR:-/tmp}/beachams-publish.XXXXXX")"
trap 'rm -rf "$work"' EXIT

cp -R site/. "$work/"
# Serve the files as they are; GitHub Pages otherwise runs them through Jekyll.
touch "$work/.nojekyll"

git -C "$work" init --quiet --initial-branch="$branch"
git -C "$work" config user.name "$(git config user.name)"
git -C "$work" config user.email "$(git config user.email)"
git -C "$work" add --all
git -C "$work" commit --quiet -m "Publish site built from $source_commit"

files="$(git -C "$work" ls-files | wc -l)"
size="$(du -sh --apparent-size site | cut -f1)"
echo "prepared $files files ($size) for $branch"

if ((dry_run)); then
  echo "dry run: nothing pushed"
  exit 0
fi

git -C "$work" push --force "$url" "$branch:$branch"
echo "published to $branch on $url"
