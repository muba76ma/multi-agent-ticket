from __future__ import annotations
import hashlib, json, time
from dataclasses import dataclass, asdict
from typing import Any, Callable, Dict, List, Optional

PUBLIC_ONLY = True

def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def _sha(x: Any) -> str:
    return hashlib.sha256(_canon(x).encode("utf-8")).hexdigest()

class AppendOnlyLog:
    """Hash-chained append-only log. No update/delete API."""
    def __init__(self, path: Optional[str] = None):
        self.entries: List[Dict[str, Any]] = []
        self.path = path

    def append(self, role: str, typ: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        prev = self.entries[-1]["hash"] if self.entries else "GENESIS"
        body = {
            "seq": len(self.entries) + 1,
            "ts": _now(),
            "role": role,
            "type": typ,
            "payload": payload,
            "prev_hash": prev,
        }
        body["hash"] = _sha(body)
        self.entries.append(body)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(body, sort_keys=True, ensure_ascii=False) + "\n")
        return body

    def verify(self) -> bool:
        prev = "GENESIS"
        for e in self.entries:
            if e["prev_hash"] != prev:
                return False
            body = {k: e[k] for k in ("seq", "ts", "role", "type", "payload", "prev_hash")}
            if _sha(body) != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def dump(self) -> str:
        return "\n".join(json.dumps(e, sort_keys=True, ensure_ascii=False) for e in self.entries)

@dataclass(frozen=True)
class HardCaps:
    max_notional_per_ticket: Optional[float] = None
    max_portfolio_pct: Optional[float] = None
    max_daily_loss_pct: Optional[float] = None
    max_open_positions: Optional[int] = None
    max_slippage_bps: Optional[float] = None
    min_liquidity_usd: Optional[float] = None
    allowed_assets: tuple = ()
    forbidden_assets: tuple = ()
    require_stop: bool = True

    def missing(self) -> List[str]:
        names = []
        for n in (
            "max_notional_per_ticket", "max_portfolio_pct", "max_daily_loss_pct",
            "max_open_positions", "max_slippage_bps", "min_liquidity_usd",
        ):
            if getattr(self, n) is None:
                names.append(n)
        if not self.allowed_assets:
            names.append("allowed_assets")
        return names

SCOUT_SYS = """You are SCOUT. Public data only. Surface up to 5 candidates.
Return JSON only:
{"candidates":[{"symbol":"","rationale":"","signals":[{"claim":"","source":"","as_of":""}]}]}
No thesis, no sizing, no orders, no private data. Exclude forbidden assets."""

ANALYST_SYS = """You are ANALYST. Given one candidate and public data only, return JSON only:
{"thesis":"","direction":"LONG|SHORT|NO_TRADE","horizon":"","catalyst":"",
 "kill_conditions":[{"condition":"","metric_or_price":"","source":"","as_of":""}],
 "invalidation_price":null,"confidence":"LOW|MEDIUM|HIGH",
 "evidence":[{"claim":"","source":"","as_of":""}]}
No new candidates, no sizing, no orders. Every claim cites public source+as_of."""

SKEPTIC_SYS = """You are SKEPTIC. Attack the evidence, not the candidate list.
Return JSON only:
{"verdict":"PASS|PASS_WITH_CAVEATS|BLOCK","severity":"LOW|MEDIUM|HIGH|BLOCK",
 "objections":[],"unsupported_claims":[],"missing_data":[],
 "stale_data":[],"liquidity_concerns":[]}
Do not add candidates. Do not size. Do not order."""

def risk_gate(candidate, analyst, skeptic, public, caps, portfolio) -> Dict[str, Any]:
    def reject(reason: str, **kw: Any) -> Dict[str, Any]:
        return {"decision": "REJECT", "reason": reason, **kw}

    missing = caps.missing()
    if missing:
        return reject("CAPS_UNSET", missing=missing)

    sym = candidate["symbol"]
    if sym in caps.forbidden_assets:
        return reject("FORBIDDEN_ASSET")
    if sym not in caps.allowed_assets:
        return reject("NOT_IN_ALLOWED_ASSETS")
    if skeptic.get("verdict") == "BLOCK":
        return reject("SKEPTIC_BLOCK")
    if not analyst.get("kill_conditions"):
        return reject("NO_KILL_CONDITIONS")
    if analyst.get("direction") not in ("LONG", "SHORT"):
        return reject("NO_DIRECTION")
    if not public.get("source") or not public.get("as_of"):
        return reject("NO_PUBLIC_SOURCE")

    if float(public["liquidity_usd"]) < float(caps.min_liquidity_usd):
        return reject("LIQUIDITY_CAP")
    if float(public["spread_bps"]) > float(caps.max_slippage_bps):
        return reject("SPREAD_CAP")
    if int(portfolio["open_positions"]) >= int(caps.max_open_positions):
        return reject("MAX_OPEN_POSITIONS")
    if float(portfolio.get("daily_loss_pct", 0)) >= float(caps.max_daily_loss_pct):
        return reject("DAILY_LOSS_CAP")

    equity = float(portfolio["equity"])
    price = float(public["last_price"])
    notional = min(
        float(caps.max_notional_per_ticket),
        equity * float(caps.max_portfolio_pct) / 100.0,
    )
    qty = notional / price

    stop = analyst.get("invalidation_price")
    if caps.require_stop and stop is None:
        return reject("NO_STOP")
    stop = float(stop)
    per_unit_risk = abs(price - stop)
    if per_unit_risk <= 0:
        return reject("BAD_STOP")

    max_ticket_loss = equity * float(caps.max_daily_loss_pct) / 100.0
    risk_at_stop = per_unit_risk * qty
    if risk_at_stop > max_ticket_loss:
        qty = max_ticket_loss / per_unit_risk
        notional = qty * price

    if qty <= 0:
        return reject("ZERO_SIZE")

    side = "BUY" if analyst["direction"] == "LONG" else "SELL"
    return {
        "decision": "HANDOFF",
        "reason": "PASS",
        "caps_checked": {
            "max_notional_per_ticket": caps.max_notional_per_ticket,
            "max_portfolio_pct": caps.max_portfolio_pct,
            "max_daily_loss_pct": caps.max_daily_loss_pct,
            "max_open_positions": caps.max_open_positions,
            "max_slippage_bps": caps.max_slippage_bps,
            "min_liquidity_usd": caps.min_liquidity_usd,
        },
        "proposed_order": {
            "symbol": sym,
            "side": side,
            "order_type": "LIMIT",
            "limit_price": price,
            "quantity": round(qty, 8),
            "notional": round(notional, 2),
            "stop_price": stop,
            "time_in_force": "DAY",
        },
    }

class Orchestrator:
    def __init__(self, llm, public_data, caps, portfolio, log=None):
        self.llm = llm
        self.public_data = public_data
        self.caps = caps
        self.portfolio = portfolio
        self.log = log or AppendOnlyLog()

    def run(self, universe: List[str]) -> Dict[str, Any]:
        scout = self.llm("SCOUT", {
            "system": SCOUT_SYS,
            "input": {"universe": universe, "caps": asdict(self.caps)},
        })
        self.log.append("SCOUT", "CANDIDATES", scout)

        tickets = []
        for cand in scout.get("candidates", []):
            public = self.public_data(cand["symbol"])
            analyst = self.llm("ANALYST", {
                "system": ANALYST_SYS,
                "input": {"candidate": cand, "public": public},
            })
            self.log.append("ANALYST", "THESIS", analyst)

            skeptic = self.llm("SKEPTIC", {
                "system": SKEPTIC_SYS,
                "input": {"candidate": cand, "public": public, "analyst": analyst},
            })
            self.log.append("SKEPTIC", "ATTACK", skeptic)

            risk = risk_gate(cand, analyst, skeptic, public, self.caps, self.portfolio)
            self.log.append("RISK", "GATE", risk)

            if risk["decision"] == "HANDOFF":
                ticket = {
                    "ticket_id": f"TCK-{_sha([cand['symbol'], _now()])[:12]}",
                    "created_at": _now(),
                    "status": "HANDOFF_TO_USER",
                    "execution_authority": "USER_ONLY",
                    "candidate": cand,
                    "public_data": public,
                    "thesis": analyst,
                    "skeptic": skeptic,
                    "risk": risk,
                    "proposed_order": risk["proposed_order"],
                    "user_action_required": "EXECUTE_OR_REJECT",
                }
                self.log.append("ORCHESTRATOR", "TICKET", ticket)
                tickets.append(ticket)

        handoff = {
            "mode": "USER_EXECUTES_OR_REJECTS",
            "tickets": tickets,
            "log_tail_hash": self.log.entries[-1]["hash"] if self.log.entries else None,
            "log_verified": self.log.verify(),
        }
        self.log.append("ORCHESTRATOR", "HANDOFF", handoff)
        return handoff
