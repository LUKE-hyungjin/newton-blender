#!/bin/sh
# Rollouts and converged references for every variant, in parallel, one torch thread each.
cd "$(dirname "$0")"
mkdir -p out/logs
for v in b a c01 c5; do
  .venv/bin/python spike.py ref --variant $v --threads 1 > out/logs/ref_$v.log 2>&1 &
  for k in 5 20; do
    .venv/bin/python spike.py nedo --variant $v --iters $k --threads 1 > out/logs/nedo_${v}_k$k.log 2>&1 &
  done
done
wait
