#!/usr/bin/env bash
# Manual equivalent of get_consumer_lag, for operators with CLI access.
# Shipped as reference material only: Skillet hosts never execute skill scripts.
set -euo pipefail
GROUP="${1:?usage: lag-report.sh <consumer-group>}"
kafka-consumer-groups --bootstrap-server "${KAFKA_BOOTSTRAP:-localhost:9092}" \
  --describe --group "$GROUP"
