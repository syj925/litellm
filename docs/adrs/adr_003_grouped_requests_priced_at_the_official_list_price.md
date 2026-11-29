# ADR 003: A grouped request is priced at the official Anthropic list price through a per-request base_model

Status: Accepted

## Context

Channel groups serve the same public model name from different channels, such as the Anthropic API and Bedrock. Their cost-map prices differ (Bedrock's regional `us.` and `eu.` profiles cost more than Anthropic's own price), but a customer should pay one list price per public model name whichever channel serves the request

## Decision

When the router picks a deployment for a request that carries `user_api_key_channel_group`, it sets `base_model` on that request's copy of `model_info` to the official Anthropic cost-map entry for the public model name, found by the public name first and then by the Claude id inside the provider model string. Cost calculation already prices by `model_info.base_model`, so every cost path (streaming, `/v1/messages`, `/v1/responses`, failures) picks it up with no change

The stored deployment is not changed. A deployment that is official already, has custom pricing or an explicit `base_model`, or has no official entry keeps its own price. Ungrouped requests keep today's per-deployment price

## Alternatives Considered

**Admins set custom pricing on every grouped deployment**. It works today but needs manual entry for every deployment and silently drifts when list prices change

**Write `base_model` onto the stored deployment**. It would also reprice ungrouped and admin traffic, and the model edit form could save it back to the database

**A canonical price table per public name**. More code and a second source of prices next to the cost map

## Consequences

Benefits:

- The same usage records the same list cost on every channel, and the list price follows cost-map updates

Costs:

- `base_model` also reaches provider transformations through `litellm_params`. Bedrock reads it mainly when an application inference profile ARN hides the model, where a Claude name is the right answer anyway, but a new transformation that reads `base_model` has to keep grouped requests in mind
- Budget reservation still estimates from the deployment's own price, so its estimate can differ slightly from the charge
