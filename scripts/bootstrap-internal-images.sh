#!/usr/bin/env sh
set -eu

# Build the two reusable internal bases before `docker compose up --build`.
# Everything after this point executes inside containers; no host Node,
# Python, R, or medical-analysis skill runtime is consulted.
if ! docker image inspect medstatforge/ubuntu-noble:24.04 >/dev/null 2>&1; then
  docker build --tag medstatforge/ubuntu-noble:24.04 docker/ubuntu-noble
fi

if ! docker image inspect medstatforge/node:22.14.0 >/dev/null 2>&1; then
  docker build --tag medstatforge/node:22.14.0 docker/node
fi
