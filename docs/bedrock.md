# Bedrock (T06)

Measured 2026-11-22 from a laptop with the `durable` profile (AdministratorAccess), Converse API,
temperature 0, the four tools from `agent/model.py`. These are observations, not guarantees.

## Decision

**`amazon.nova-lite-v1:0`**, called in the instance's own region (`AWS_REGION`). Set with
`MODEL_MODE=bedrock` and optionally `BEDROCK_MODEL_ID`.

- On-demand in both us-east-1 and us-west-2, so region B does not depend on region A.
  Cross-region `us.` inference profiles could route a "region B" call to another US region.
- No access form needed.
- Anthropic models are blocked until someone submits the one-time Anthropic use-case form in the
  Bedrock console. `us.anthropic.claude-haiku-4-5-20251001-v1:0` answered the first smoke call
  (about 860 ms, correct tool), then started failing with `ResourceNotFoundException: Model use case
  details have not been submitted`. `claude-haiku-5-5` returns `AccessDeniedException` for this account.

## Smoke test: one tool-use call per region

| Region | Model | Result | Latency | Tokens in / out |
|---|---|---|---|---|
| us-east-1 | amazon.nova-lite-v1:0 | `lookup_payment {"orderId": "ORD-1001"}` | 3,097 ms (first), 768 ms (warm) | 420 / 79 |
| us-west-2 | amazon.nova-lite-v1:0 | same | 3,525 ms (first), 1,259 ms (warm) | 420 / 83 |
| both | us.anthropic.claude-haiku-4-5-20251001-v1:0 | same on the first call, then use-case form error | 858–864 ms | 586 / 60 |
| both | us.anthropic.claude-haiku-5-5 | AccessDeniedException | n/a | n/a |

## Dataset v0 through the agent loop (laptop, in-process tools, in-memory store)

| Region | Correct | Model calls | Tokens in / out | Call latency median / max |
|---|---|---|---|---|
| us-east-1 | 20/20 | 83 | 82,239 / 3,983 | 701 / 2,384 ms |
| us-west-2 | 19/20 | 82 | 81,126 / 3,976 | 876 / 2,796 ms |

- Every ticket used the expected tools in the expected order, with the expected refund rows. The one
  miss (us-west-2, v0-18, a status question about an already-refunded order) was only the final
  label: "refunded" instead of "informed". Temperature 0 is not fully deterministic, which is why
  intents are persisted (a resumed iteration reuses the recorded decision, not a new model call).
- A first run with a vaguer prompt got 18/20 (both misses were labels). The definitions in `SYSTEM`
  were tightened after that.
- Per ticket: about 4 model calls, about 4,100 input and 200 output tokens. Read the price from the
  Bedrock pricing page before quoting a cost.

## Still to do (T27)

- The same check from an EC2 instance using its instance role (`bedrock:InvokeModel` is in
  `infra/iam.tf`), once service v1 is running in A (T24).
