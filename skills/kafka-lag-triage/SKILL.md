---
name: kafka-lag-triage
description: Diagnose a Kafka consumer group that is falling behind and recommend the next safe action
license: MIT
metadata:
  owner: platform-streaming
  version: "1.2.0"
---

# Kafka consumer lag triage

Use this skill when someone reports that a consumer group is lagging, slow, or "stuck".

## Steps

1. Call `get_consumer_lag` for the group the user named. If they did not name one,
   call `list_consumer_groups` and ask which group they mean.
2. Compare each partition's lag with the thresholds in `references/thresholds.md`.
3. Decide which pattern you are looking at:
   - **One partition growing, the others healthy** → most likely a poison message
     stuck at the head of that partition. Call `peek_messages` for that partition
     and look for a record that cannot be parsed.
   - **Every partition growing** → the group cannot keep up. Check the consumer
     count and processing time reported by `get_consumer_lag`; recommend scaling
     consumers before anything else.
   - **Lag high but flat** → the group is keeping up with a backlog. Recommend
     waiting, and give the estimated drain time.
4. Explain the evidence in two or three sentences, then give one recommended action.

## Rules

- Never call `reset_offsets` without the user's explicit approval. Skipping
  messages loses data; always say which offsets would be skipped.
- Quote the numbers you used. Do not guess lag values.
- `scripts/lag-report.sh` shows how an operator collects the same data by hand.
  Do not run it; describe it if the user asks.
