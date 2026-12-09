#!/bin/bash
# Compatibility entry point; Makefile owns image selection and ordering.
set -euo pipefail
exec make -C "$(cd "$(dirname "$0")" && pwd)" build "$@"
