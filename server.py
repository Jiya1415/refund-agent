"""Serves the ShopEasy frontend and connects it to the REAL agent.

Run with:  python server.py      then open  http://localhost:8000
Uses only Python's standard library for the web part (no Flask needed).
"""
import json, os, uuid, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

os.chdir(os.path.dirname(os.path.abspath(__file__)))   # so policy.md and shop.db are found

from db import connect, init_db, DB_PATH
from tools import decide_pending

if not os.path.exists(DB_PATH):
    init_db()

PORT = int(os.getenv("PORT", "8000"))
INDEX = os.path.join("frontend", "index.html")


def inr(n):
    try:
        return "₹{:,.0f}".format(float(n))
    except Exception:
        return str(n)


def build_trace(session):
    """Turn this session's audit-log rows into steps for the frontend."""
    conn = connect()
    rows = conn.execute("SELECT kind, detail FROM audit_log WHERE session=? ORDER BY id", (session,)).fetchall()
    conn.close()
    steps, tools_used, label, cls = [], [], None, None
    had_error = False
    for r in rows:
        try:
            d = json.loads(r["detail"])
        except Exception:
            d = r["detail"]
        kind = r["kind"]
        if kind == "retry":
            steps.append({"cls": "t-warn", "fn": "retry", "txt": str(d), "node": 0})
        elif kind == "error":
            had_error = True
            steps.append({"cls": "t-bad", "fn": "error", "txt": str(d)[:160], "node": 3})
        elif kind == "tool_call" and isinstance(d, dict):
            t, inp, out = d.get("tool"), d.get("input", {}), d.get("output", {})
            oid = inp.get("order_id", "")
            tools_used.append((t, out))
            steps.append({"cls": "", "fn": t, "txt": str(oid), "node": {"get_order": 1, "check_policy": 2}.get(t, 3)})
            if t == "get_order":
                if "error" in out:
                    steps.append({"cls": "t-bad", "fn": "→ result", "txt": "not found", "node": 1})
                else:
                    steps.append({"cls": "t-ok", "fn": "→ result",
                                  "txt": "%s · %s · %s" % (out.get("item"), inr(out.get("price")), out.get("status")), "node": 1})
            elif t == "check_policy":
                if out.get("eligible"):
                    steps.append({"cls": "t-ok", "fn": "→ eligible", "txt": "Meets all policy rules.", "node": 2})
                else:
                    steps.append({"cls": "t-bad", "fn": "→ ineligible",
                                  "txt": " ".join(out.get("reasons", [out.get("error", "")])), "node": 2})
            elif t == "issue_refund":
                ok = out.get("ok")
                steps.append({"cls": "t-ok" if ok else "t-bad", "fn": "→ result",
                              "txt": out.get("message") or out.get("error", ""), "node": 3})
            elif t == "escalate_to_human":
                steps.append({"cls": "t-warn", "fn": "→ result", "txt": out.get("message") or out.get("error", ""), "node": 3})
    if had_error:
        label, cls = "ERROR", "s-bad"
    elif any(t == "escalate_to_human" and o.get("ok") for t, o in tools_used):
        label, cls = "ESCALATED", "s-warn"
    elif any(t == "issue_refund" and o.get("ok") for t, o in tools_used):
        label, cls = "REFUNDED", "s-ok"
    elif any(t == "get_order" and "error" in o for t, o in tools_used) and len(tools_used) == 1:
        label, cls = "NOT FOUND", "s-bad"
    elif tools_used:
        label, cls = "REFUSED", "s-bad"
    else:
        label, cls = "NEED INFO", "s-warn"
    return steps, label, cls


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                return self._send(200, f.read(), "text/html")
        if path == "/api/health":
            return self._send(200, {"ok": True})
        conn = connect()
        try:
            if path == "/api/refunds":
                rows = conn.execute("SELECT r.id, r.order_id AS 'order', o.item, r.amount, r.status, r.reason "
                                    "FROM refunds r JOIN orders o USING(order_id) ORDER BY r.id DESC").fetchall()
                return self._send(200, [dict(x) for x in rows])
            if path == "/api/log":
                rows = conn.execute("SELECT ts, kind, detail FROM audit_log ORDER BY id DESC LIMIT 200").fetchall()
                out = []
                for x in rows:
                    try:
                        d = json.loads(x["detail"])
                    except Exception:
                        d = x["detail"]
                    if isinstance(d, dict) and "tool" in d:
                        d = "%s %s → %s" % (d["tool"], json.dumps(d.get("input")), json.dumps(d.get("output"), ensure_ascii=False))
                    out.append({"t": x["ts"], "k": x["kind"], "d": str(d)})
                return self._send(200, out)
        finally:
            conn.close()
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        body = self._json_body()
        if path == "/api/chat":
            msg = str(body.get("message", "")).strip()
            if not msg:
                return self._send(400, {"error": "empty message"})
            from agent import run_agent          # imported here so the page still loads if the key is missing
            session = uuid.uuid4().hex[:8]
            try:
                reply = run_agent(msg, session=session)
            except Exception as e:
                reply = "Sorry, something went wrong: %s" % e
            steps, label, cls = build_trace(session)
            return self._send(200, {"reply": reply, "steps": steps, "label": label, "cls": cls})
        if path == "/api/decide":
            decide_pending(int(body.get("id", 0)), bool(body.get("approve")))
            return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = "http://localhost:%d" % PORT
    print("ShopEasy Refund Agent running at", url, "(press Ctrl+C to stop)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
