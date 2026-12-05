#!/usr/bin/env bash
# Real ansible-playbook runs with the callback enabled, against a fake PushWard API.
set -eu

cd "$(dirname "$0")"
exec "${ANSIBLE_TEST_PYTHON_INTERPRETER:-python}" runner.py
