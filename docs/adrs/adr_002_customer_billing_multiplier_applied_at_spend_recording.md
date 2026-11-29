# ADR 002: The customer billing multiplier is applied where a list cost becomes a charge

Status: Accepted

## Context

A channel group has a price ratio and an organization can have a discount, so a key is charged list cost times the group's ratio times its org's discount. List cost is produced in many places. `completion_cost`, `Logging`, cost finalization, stream partials, failed-attempt carry, the search free tier and pass-through handlers all write `response_cost`, and some of them re-run and rebuild the payload from an earlier amount. Prometheus, Langfuse and `cost_breakdown` read that same number and are meant to stay at the provider cost basis

`cost_discount_config` and `cost_margin_config` adjust cost inside `completion_cost`, but they are keyed per provider or model for the whole proxy and only run on the token path

## Decision

Auth works out the multiplier once per request (`UserAPIKeyAuth.billing_multiplier`) and stamps it into proxy-owned metadata as `user_api_key_billing_multiplier`, next to `user_api_key_channel_group`. Client metadata keys starting with `user_api_key_` are stripped before that, in both metadata buckets and after JSON-string metadata is parsed

The multiplier is applied in exactly two functions in `proxy_track_cost_callback.py`, the success callback and `_write_failure_spend_rows`, each of which turns one list cost into one spend row. Everything upstream deals only in list cost and everything downstream (spend logs `spend`, key, user, team, org, tag and daily tables, spend counters, reservation reconcile, `update_cache`) receives the billed amount and never multiplies again. Budget reservation scales its estimate by the same multiplier so it reserves what will be charged

A missing or invalid multiplier bills at list price (x1.0)

## Alternatives Considered

**Multiply inside `Logging` or cost finalization**. `response_cost` has more than thirty writers there and some paths rebuild it from a finalized amount, so a multiplier would be missed on some paths and applied twice on others

**Extend `cost_discount_config` or `cost_margin_config`**. They are proxy-wide and keyed by provider or model, so they can't express a ratio per key group or a discount per org, and they skip the early-return cost paths

**Read the group or org at spend time**. The ratio or discount could change between auth and the spend write, and the failure path would need its own lookups

## Consequences

Benefits:

- One number per request, fixed at auth, so a ratio edit mid-request can't change it halfway
- Observability tools keep the provider cost basis without any change

Costs:

- `spend` in spend logs and `cost_breakdown.total_cost` differ by the multiplier, which a reader has to know
- `x-litellm-response-cost` and the other cost headers show list cost, not the billed amount
- A new path that writes spend without going through those two functions bills at list price until it applies the multiplier itself
