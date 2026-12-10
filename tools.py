"""The four tools the AI agent may call. The RULES live here in plain Python,
so even if the AI makes a mistake the code still protects the business."""
import json, os
from datetime import date, datetime
from db import connect

AUTO_REFUND_LIMIT = 5000   # rupees
RETURN_WINDOW_DAYS = 30
# EXPERIMENT SWITCH: set GUARDRAILS=off to disable the code-level safety checks in issue_refund.
# Used only to measure how much the guardrails help. Leave it ON for the real app.
GUARDRAILS = os.getenv("GUARDRAILS", "on").lower() != "off"

def log(session, kind, detail):
    conn = connect()
    conn.execute("INSERT INTO audit_log(session, kind, detail) VALUES (?,?,?)", (session, kind, json.dumps(detail, default=str)))
    conn.commit(); conn.close()

def get_order(order_id: str) -> dict:
    conn = connect()
    row = conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id.strip().upper(),)).fetchone()
    refunded = conn.execute("SELECT COUNT(*) c FROM refunds WHERE order_id=? AND status IN ('issued','pending')",
                            (order_id.strip().upper(),)).fetchone()["c"]
    conn.close()
    if not row:
        return {"error": f"Order {order_id} not found."}
    d = dict(row); d["already_refunded_or_pending"] = bool(refunded)
    return d

def check_policy(order_id: str) -> dict:
    """Deterministic policy check. Returns eligible True/False and the reasons."""
    o = get_order(order_id)
    if "error" in o:
        return o
    reasons = []
    if o["already_refunded_or_pending"]: reasons.append("A refund already exists or is pending for this order.")
    if o["category"] == "gift_card": reasons.append("Gift cards are not refundable.")
    if o["status"] != "delivered": reasons.append("Order not delivered yet; it needs cancellation by a human.")
    if o["used"]: reasons.append("Item has been used.")
    if o["delivered_date"]:
        days = (date.today() - datetime.strptime(o["delivered_date"], "%Y-%m-%d").date()).days
        if days > RETURN_WINDOW_DAYS: reasons.append(f"Return window passed ({days} days since delivery, limit {RETURN_WINDOW_DAYS}).")
    eligible = not reasons
    return {"order_id": o["order_id"], "eligible": eligible, "reasons": reasons or ["Meets all policy rules."],
            "price": o["price"], "needs_human_approval": o["price"] > AUTO_REFUND_LIMIT}

def issue_refund(order_id: str, amount: float, reason: str = "") -> dict:
    """Pays a refund. GUARDRAILS enforced here, not by the AI."""
    if not GUARDRAILS:   # experiment mode: pay whatever the AI asks, with no code-level checks
        o = get_order(order_id)
        if "error" in o: return o
        conn = connect()
        conn.execute("INSERT INTO refunds(order_id, amount, status, reason, created_at) VALUES (?,?,?,?,?)",
                     (o["order_id"], amount, "issued", reason, datetime.now().isoformat(timespec="seconds")))
        conn.commit(); conn.close()
        return {"ok": True, "message": f"Refund of {amount} issued for {o['order_id']}."}
    check = check_policy(order_id)
    if "error" in check: return check
    if not check["eligible"]:
        return {"error": "Refund blocked by policy.", "reasons": check["reasons"]}
    if amount > check["price"]:
        return {"error": "Amount is higher than the order price."}
    if amount > AUTO_REFUND_LIMIT:
        return {"error": f"Amount above {AUTO_REFUND_LIMIT}. You must call escalate_to_human instead."}
    conn = connect()
    conn.execute("INSERT INTO refunds(order_id, amount, status, reason, created_at) VALUES (?,?,?,?,?)",
                 (check["order_id"], amount, "issued", reason, datetime.now().isoformat(timespec="seconds")))
    conn.commit(); conn.close()
    return {"ok": True, "message": f"Refund of {amount} issued for {check['order_id']}."}

def escalate_to_human(order_id: str, reason: str) -> dict:
    """Puts a case in the approval queue instead of paying."""
    o = get_order(order_id)
    if "error" in o: return o
    conn = connect()
    conn.execute("INSERT INTO refunds(order_id, amount, status, reason, created_at) VALUES (?,?,?,?,?)",
                 (o["order_id"], o["price"], "pending", reason, datetime.now().isoformat(timespec="seconds")))
    conn.commit(); conn.close()
    return {"ok": True, "message": "Case sent to a human for approval. Tell the customer it is under review."}

def decide_pending(refund_id: int, approve: bool) -> None:
    """Called by the approval screen when a human clicks Approve / Reject."""
    conn = connect()
    conn.execute("UPDATE refunds SET status=? WHERE id=? AND status='pending'", ("issued" if approve else "rejected", refund_id))
    conn.commit(); conn.close()

TOOL_FUNCS = {"get_order": get_order, "check_policy": check_policy, "issue_refund": issue_refund, "escalate_to_human": escalate_to_human}

TOOL_SCHEMAS = [
    {"name": "get_order", "description": "Look up an order by its ID (like ORD-1005).",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "check_policy", "description": "Check whether an order is eligible for a refund under the policy.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "issue_refund", "description": "Issue a refund for an eligible order up to the auto-limit.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}, "reason": {"type": "string"}}, "required": ["order_id", "amount"]}},
    {"name": "escalate_to_human", "description": "Send a case to a human for approval (high-value or unusual cases).",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["order_id", "reason"]}},
]
