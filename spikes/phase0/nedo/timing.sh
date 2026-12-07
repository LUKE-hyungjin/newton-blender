#!/bin/sh
# Quiet timing pass: K=20, 60 steps after 10 warm-up steps; alternates variants and thread counts, 3 rounds.
cd "$(dirname "$0")"
for round in 1 2 3; do
  for v in a b; do
    for t in 6 1; do
      .venv/bin/python spike.py timing --variant $v --iters 20 --threads $t 2>/dev/null | grep '^{'
    done
  done
done
