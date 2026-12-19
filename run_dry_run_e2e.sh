#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
# Zero-spend, zero-network end-to-end validation of the public release. Exit non-zero on any failure.
set -u
cd "$(dirname "$0")"
rm -rf out && mkdir -p out
python3 -m unittest discover -s tests -t . 2>&1 | tee out/unittest_full.txt | tail -4 | tee out/unittest.txt
grep -q '^OK' out/unittest.txt || { echo "TESTS FAILED"; exit 1; }
mkdir -p fixtures/contracts
python3 c2a_loop.py export-contracts --out fixtures/contracts || exit 1
for f in fixtures/contracts/*.json; do python3 c2a_loop.py validate-contract "$f" >/dev/null || exit 1; done
python3 c2a_loop.py run --out out/run | tee out/run_stdout.txt || exit 1
python3 c2a_loop.py run --mode live > out/live_refused.txt 2>&1; rc=$?; echo "live mode exit=$rc (5 = refused: dry-run only)"
[ "$rc" -eq 5 ] || { echo "LIVE MODE NOT REFUSED"; exit 1; }
echo "report: out/run/report.md  out/run/report.json  fixtures/contracts/"
