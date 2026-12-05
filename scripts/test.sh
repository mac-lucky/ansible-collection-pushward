#!/usr/bin/env bash
# Run ansible-test against this checkout.
#
#   scripts/test.sh [sanity|units|integration|all]
#
# ansible-test only works from inside .../ansible_collections/<namespace>/<name>/, so the repo is
# copied (without what .gitignore lists) into a temp tree with that layout and the tests run there.
# ansible-test comes from uvx and makes its own venvs, so nothing is installed globally.
#
#   ANSIBLE_CORE='ansible-core==2.22.*' package spec for uvx, e.g. 'ansible-core==2.16.*'
#   ANSIBLE_TEST_PYTHON=3.13            Python for ansible-test and the venvs it makes
#   KEEP=1                              keep the temp tree after a passing run
#
# The default series matches tests/sanity/ignore-2.22.txt. Moving to a newer ansible-core means
# copying that file to the new version's name too.
set -euo pipefail

what=${1:-all}
case "$what" in
  sanity | units | integration | all) ;;
  *)
    echo "usage: $0 [sanity|units|integration|all]" >&2
    exit 64
    ;;
esac

repo=$(cd "$(dirname "$0")/.." && pwd)
core=${ANSIBLE_CORE:-ansible-core==2.22.*}
python=${ANSIBLE_TEST_PYTHON:-3.13}

work=$(mktemp -d "${TMPDIR:-/tmp}/maclucky-pushward.XXXXXX")
dest=$work/ansible_collections/maclucky/pushward
mkdir -p "$dest"
rsync -a --delete --exclude .git --filter=':- .gitignore' "$repo/" "$dest/"

# Silences the cryptography deprecation noise some ansible-core versions print on start.
export PYTHONWARNINGS=${PYTHONWARNINGS:-ignore::DeprecationWarning}

# ansible-test runs through its own CLI stub: uv's wrapper for the bin/ansible-test script of older
# ansible-core releases moves its __future__ import off the first line, which Python rejects.
stub='import os, runpy, sys, ansible_test
sys.argv[0] = os.path.join(os.path.dirname(ansible_test.__file__), "_util", "target", "cli", "ansible_test_cli_stub.py")
runpy.run_path(sys.argv[0], run_name="__main__")'

ansible_test() {
  (cd "$dest" && uvx --python "$python" --from "$core" python -c "$stub" "$@" --venv --python "$python" --color no)
}

status=0
run() {
  echo "== $*"
  if ! "$@"; then
    status=1
  fi
}

if [ "$what" = sanity ] || [ "$what" = all ]; then
  run ansible_test sanity
fi
if [ "$what" = units ] || [ "$what" = all ]; then
  run ansible_test units
fi
if [ "$what" = integration ] || [ "$what" = all ]; then
  run ansible_test integration
fi

if [ "$status" -ne 0 ]; then
  echo "FAILED. Logs and results: $dest/tests/output" >&2
  exit 1
fi
if [ "${KEEP:-}" = 1 ]; then
  echo "ok ($what). Results kept in $dest/tests/output"
else
  rm -rf "$work"
  echo "ok ($what)"
fi
