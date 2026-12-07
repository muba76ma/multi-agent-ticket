# multi-agent-ticket

Fail-closed, public-data-only, append-only orchestration kit.
Sequences **Scout → Analyst → Skeptic → Risk → Handoff** in one thread.
Risk is **deterministic code, not an LLM**.

## Guarantees

- Public data only. Every evidence item carries `source` + `as_of`.
- Chat/log is append-only and hash-chained (no update/delete API).
- Risk fails closed if any hard cap is unset.
- Risk cannot be overridden by Scout, Analyst, or Skeptic.
- Output is a **proposed ticket only**. `execution_authority: USER_ONLY`.
- No exchange client, no API keys, no order path in this repo.

## Run

    python example_run.py

Stdlib only. No network. Writes `run.log.jsonl`.

## Hard caps (all required)

| cap | meaning |
|---|---|
| `max_notional_per_ticket` | absolute notional ceiling |
| `max_portfolio_pct` | % of equity per ticket |
| `max_daily_loss_pct` | daily loss ceiling; also caps per-ticket risk |
| `max_open_positions` | concurrency ceiling |
| `max_slippage_bps` | max spread/slippage |
| `min_liquidity_usd` | liquidity floor |
| `allowed_assets` | whitelist (empty = refuse to run) |
| `forbidden_assets` | blocklist (checked first) |
| `require_stop` | reject tickets without invalidation price |

## Flow

1. **SCOUT** surfaces candidates from public data. No thesis, no sizing.
2. **ANALYST** states thesis + explicit kill conditions. No sizing.
3. **SKEPTIC** attacks the evidence. Can `BLOCK`.
4. **RISK** (deterministic) applies caps, sizes to the tighter of notional
   ceiling and stop-risk budget, and emits `HANDOFF` or `REJECT`.
5. **HANDOFF** returns the complete ticket. The user executes or rejects.

## Non-goals

Not a trading bot. Not an executor. Not financial advice.
