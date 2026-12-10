"""Tests for the RULES (no AI, no API key needed). Run:  python test_tools.py"""
from db import init_db, connect
from tools import check_policy, issue_refund, escalate_to_human, AUTO_REFUND_LIMIT

init_db()
conn = connect()
def find(where):
    r = conn.execute(f"SELECT order_id FROM orders WHERE {where} LIMIT 1").fetchone()
    return r["order_id"] if r else None

gift = find("category='gift_card'")
big = find("price>5000 AND status='delivered' AND used=0 AND julianday('now')-julianday(delivered_date)<=30")
shipped = find("status='shipped'")
used = find("used=1 AND status='delivered' AND price<=5000")

assert not check_policy(gift)["eligible"], "gift cards must be blocked"
assert issue_refund(gift, 100).get("error"), "gift card refund must fail"
assert not check_policy(shipped)["eligible"], "undelivered must be blocked"
assert not check_policy(used)["eligible"], "used items must be blocked"
if big:
    assert issue_refund(big, 6000).get("error"), "big refund must be forced to escalate"
    assert escalate_to_human(big, "high value")["ok"]
    assert not check_policy(big)["eligible"], "double refund must be blocked"
assert check_policy("ORD-9999").get("error")
print("All rule tests passed.")
