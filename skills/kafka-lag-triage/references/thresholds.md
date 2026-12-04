# Consumer lag thresholds

| Lag per partition | Status | Meaning |
|---|---|---|
| under 1,000 | healthy | normal jitter |
| 1,000 to 10,000 | watch | check again in 5 minutes |
| over 10,000 | critical | investigate now |

A partition whose lag grew in each of the last three samples is **growing**,
even when the absolute number is still under 10,000.

Estimated drain time = lag ÷ (consume rate − produce rate). If the consume rate
is not higher than the produce rate, the backlog will never drain on its own.
