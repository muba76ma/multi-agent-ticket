"""Offline smoke test: canned LLM + canned public data. No network, no keys."""
import json
from multi_agent_ticket import Orchestrator, HardCaps, AppendOnlyLog

CAPS = HardCaps(
    max_notional_per_ticket=500.0,
    max_portfolio_pct=5.0,
    max_daily_loss_pct=2.0,
    max_open_positions=3,
    max_slippage_bps=15.0,
    min_liquidity_usd=1_000_000.0,
    allowed_assets=("BTCUSDT",),
    forbidden_assets=(),
    require_stop=True,
)

PORTFOLIO = {"equity": 10_000.0, "open_positions": 0, "daily_loss_pct": 0.0}

PUBLIC = {
    "BTCUSDT": {
        "source": "public-canned-fixture",
        "as_of": "2026-12-07T00:00:00Z",
        "last_price": 60_000.0,
        "liquidity_usd": 50_000_000.0,
        "spread_bps": 2.0,
    }
}

def public_data(symbol):
    return PUBLIC[symbol]

def llm(role, payload):
    if role == "SCOUT":
        return {"candidates": [{"symbol": "BTCUSDT", "rationale": "fixture",
                                "signals": [{"claim": "fixture", "source": "public-canned-fixture",
                                             "as_of": "2026-12-07T00:00:00Z"}]}]}
    if role == "ANALYST":
        return {
            "thesis": "fixture thesis",
            "direction": "LONG",
            "horizon": "days",
            "catalyst": "fixture",
            "kill_conditions": [{"condition": "break stop", "metric_or_price": "58000",
                                 "source": "public-canned-fixture",
                                 "as_of": "2026-12-07T00:00:00Z"}],
            "invalidation_price": 58_000.0,
            "confidence": "LOW",
            "evidence": [{"claim": "fixture", "source": "public-canned-fixture",
                          "as_of": "2026-12-07T00:00:00Z"}],
        }
    if role == "SKEPTIC":
        return {"verdict": "PASS", "severity": "LOW", "objections": [],
                "unsupported_claims": [], "missing_data": [], "stale_data": [],
                "liquidity_concerns": []}
    raise ValueError(f"unknown role {role}")

if __name__ == "__main__":
    log = AppendOnlyLog("run.log.jsonl")
    out = Orchestrator(llm, public_data, CAPS, PORTFOLIO, log).run(["BTCUSDT"])
    print(json.dumps(out, indent=2))
    assert out["log_verified"] is True
    assert out["mode"] == "USER_EXECUTES_OR_REJECTS"
    assert len(out["tickets"]) == 1
    assert out["tickets"][0]["user_action_required"] == "EXECUTE_OR_REJECT"
    assert log.verify() is True
    print("\nOK: ticket handed off. You execute or reject.")
