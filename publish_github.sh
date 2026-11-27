#!/usr/bin/env bash
# Push this folder to GitHub (needs an SSH key added to your GitHub account).
#
#   bash publish_github.sh                       # default remote below
#   REMOTE=git@github.com:you/other.git bash publish_github.sh
#
# Create the repository on GitHub first (empty, or with a README/LICENSE: both work).
set -euo pipefail
cd "$(dirname "$0")"

REMOTE="${REMOTE:-git@github.com:Thewilf/ethercat_pdo_mapping.git}"
REPO_SLUG="$(echo "$REMOTE" | sed -E 's#^(git@github.com:|https://github.com/)##; s#\.git$##')"
DESC="ESI -> PDO mapping -> ready-to-build IgH EtherCAT master C project (Tk GUI + CLI)"
TOPICS="ethercat,igh-ethercat-master,etherlab,pdo,esi,code-generator,real-time,linux,tkinter,cia402"

command -v git >/dev/null || { echo "Install git first: sudo apt install git"; exit 1; }
if [ -z "$(git config user.email || true)" ]; then
    echo "git user is not configured. Run:"
    echo "  git config --global user.name  \"Your Name\""
    echo "  git config --global user.email \"you@example.com\""
    exit 1
fi

# Generated/test leftovers stay out of the repo (also covered by .gitignore)
find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
rm -rf .pytest_cache

# The GitHub Actions workflow is shipped as ci/github-actions-ci.yml; move it into place.
if [ -f ci/github-actions-ci.yml ] && [ ! -f .github/workflows/ci.yml ]; then
    mkdir -p .github/workflows
    mv ci/github-actions-ci.yml .github/workflows/ci.yml
    rmdir ci 2>/dev/null || true
    echo "• installed .github/workflows/ci.yml"
fi

if [ ! -d .git ]; then
    git init -q -b main
    echo "• initialised git repository (branch main)"
fi
git checkout -q -B main

git add -A
git update-index --chmod=+x esi_pdo_mapper.py ecat_codegen.py scripts/build_igh_userlib.sh publish_github.sh
if git diff --cached --quiet; then
    echo "• nothing new to commit"
else
    git commit -q -F - <<'MSG'
EtherCAT PDO mapping tools: ESI -> JSON -> IgH master C project

- esi_pdo_mapper.py: Tk GUI + CLI, parses ESI (namespaces, #x numbers,
  multiple devices, Fixed/Exclude rules, padding), writes the mapping JSON
- ecat_codegen.py: Tk GUI + CLI, generates CMake project for the IgH master:
  sync managers grouped per SM, valid C identifiers, BIT/REAL support,
  several slave copies, distributed clocks, RT thread, link-loss handling
- tests: unit, CLI, -Werror builds against libethercat, runtime tests on a
  fake master with simulated cable unplug, GUI smoke tests; GitHub Actions CI

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01ULpNdqeiki21adAHbTpceT
MSG
    echo "• committed: $(git log -1 --format='%h %s')"
fi

if git remote get-url origin >/dev/null 2>&1; then
    git remote set-url origin "$REMOTE"
else
    git remote add origin "$REMOTE"
fi

# If the GitHub repo already has commits (README/LICENSE created on the website), merge them in,
# keeping the local version of any file that exists on both sides.
if git ls-remote --exit-code --heads origin main >/dev/null 2>&1; then
    git fetch -q origin main
    if ! git merge-base --is-ancestor origin/main HEAD; then
        echo "• GitHub already has commits: merging them (local files win on conflicts)"
        git merge -q origin/main --allow-unrelated-histories -X ours -m "Merge initial GitHub commit" \
            || { echo "merge failed, see 'git status'"; exit 1; }
    fi
fi

git push -u origin main
echo "✓ pushed to $REMOTE"

if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
    gh repo edit "$REPO_SLUG" --description "$DESC" --add-topic "$TOPICS" >/dev/null \
        && echo "✓ description and topics set"
else
    echo
    echo "• GitHub CLI (gh) is not logged in, so description/topics were not set."
    echo "  Either: sudo apt install gh && gh auth login, then run this script again,"
    echo "  or set them on the repository page (gear icon next to 'About'):"
    echo "    Description: $DESC"
    echo "    Topics:      $TOPICS"
fi
