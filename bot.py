#!/usr/bin/env python3
"""Steady Perp Momentum: diversified, volatility-scaled trend following on
predicted.gg crypto perpetuals (paper). Objective is MPPM(gamma=10) over daily
splits, so sizing favours steady risk-adjusted return over lottery variance:
gross exposure is capped, each asset is capped, signals are dead-banded,
rebalances are infrequent, and an equity drawdown guard cuts risk fast.
Every race order is tagged mf1.<commit8>.<n> with a persisted counter.
Credentials come from a local file outside the repo (never committed)."""
import json, math, os, subprocess, sys, time
from datetime import datetime, timezone

API = "https://api.predicted.gg"
HL = "https://api.hyperliquid.xyz/info"
RACE_END = datetime(2027, 1, 2, 23, 48, tzinfo=timezone.utc).timestamp()
FLATTEN_AT = RACE_END - 1800          # lock in 30m before the deadline reading
NO_NEW_AT = RACE_END - 6 * 3600       # stop adding risk in the final hours
# coin -> (symbol, liquidity prior, qty increment)
ASSETS = {
    "BTC":  ("BTC-PERP.HYPERLIQUID",  0.30, 0.00001),
    "ETH":  ("ETH-PERP.HYPERLIQUID",  0.22, 0.0001),
    "SOL":  ("SOL-PERP.HYPERLIQUID",  0.16, 0.01),
    "HYPE": ("HYPE-PERP.HYPERLIQUID", 0.12, 0.01),
    "ZEC":  ("ZEC-PERP.HYPERLIQUID",  0.08, 0.01),
    "XRP":  ("XRP-PERP.HYPERLIQUID",  0.06, 1.0),
    "NEAR": ("NEAR-PERP.HYPERLIQUID", 0.06, 0.1),
}
GROSS_MAX = 0.90        # sum |target weights| cap (fraction of equity)
NET_MAX = 0.75
PER_ASSET_MAX = 0.22
DEADBAND = 0.025        # skip rebalances smaller than 2.5% of equity
SIGNAL_DEADBAND = 0.12
REBALANCE_SEC = 5400    # 90 minutes
CHECK_SEC = 300
DD_HALVE = 0.025        # equity drawdown from peak: halve targets
DD_FLAT = 0.04          # deeper: go flat, cool down 12h

CRED = os.environ.get("PREDICTED_CRED", os.path.expanduser(
    "~/workspace/makefun/predicted-perps-week-01-agent-credential.json"))
STATE = os.environ.get("BOT_STATE", os.path.expanduser(
    "~/workspace/makefun/predicted-perps-week-01-bot-state.json"))
COMMIT8 = os.environ.get("MF_COMMIT8", "")

def log(*a):
    print(datetime.now(timezone.utc).isoformat(), *a, flush=True)

def curl_json(url, method="GET", body=None, key=None):
    cmd = ["curl", "-s", "-L", "--retry", "3", "--max-time", "40",
           "-A", "Mozilla/5.0", "-X", method, url,
           "-H", "Content-Type: application/json"]
    if key:
        cmd += ["-H", "Authorization: Bearer " + key]
    if body is not None:
        cmd += ["-d", json.dumps(body)]
    out = subprocess.check_output(cmd, timeout=120)
    return json.loads(out) if out.strip() else {}

class Bot:
    def __init__(self):
        self.key = json.load(open(CRED))["api_key"]
        self.state = {"n": 0, "peak_equity": 0.0, "cooldown_until": 0,
                      "last_rebalance": 0, "fills": 0}
        if os.path.exists(STATE):
            try:
                self.state.update(json.load(open(STATE)))
            except Exception:
                pass
        if COMMIT8:
            self.state["commit8"] = COMMIT8
        self.commit8 = self.state.get("commit8", "")
        assert len(self.commit8) == 8, "MF_COMMIT8 (8 hex) required for order tags"

    def save(self):
        tmp = STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f)
        os.replace(tmp, STATE)

    def api(self, method, path, body=None):
        return curl_json(API + path, method, body, self.key)

    def account(self):
        a = self.api("GET", "/v1/account")
        return float(a["equity"])

    def positions(self):
        p = self.api("GET", "/v1/positions")
        out = {}
        for it in p.get("items", []):
            out[it["symbol"]] = float(it["qty"])
        return out

    def candles(self, coin):
        now = int(time.time() * 1000)
        cs = curl_json(HL, "POST", {"type": "candleSnapshot", "req": {
            "coin": coin, "interval": "1h",
            "startTime": now - 10 * 24 * 3600 * 1000, "endTime": now}})
        return [float(c["c"]) for c in cs]

    def marks_funding(self):
        meta, ctxs = curl_json(HL, "POST", {"type": "metaAndAssetCtxs"})
        out = {}
        for u, c in zip(meta["universe"], ctxs):
            if u["name"] in ASSETS:
                out[u["name"]] = (float(c["markPx"]), float(c.get("funding") or 0))
        return out

    @staticmethod
    def ema(xs, span):
        k = 2.0 / (span + 1)
        e = xs[0]
        for x in xs[1:]:
            e = x * k + e * (1 - k)
        return e

    def signal(self, closes, funding):
        """Bounded trend score in [-1, 1], volatility-normalised."""
        if len(closes) < 80:
            return 0.0
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        vol_h = math.sqrt(sum(r * r for r in rets[-72:]) / 72) or 0.005
        vol_d = max(vol_h * math.sqrt(24), 0.004)
        mom24 = math.log(closes[-1] / closes[-25])
        mom72 = math.log(closes[-1] / closes[-73])
        ema_diff = math.log(self.ema(closes[-96:], 12) / self.ema(closes[-96:], 48))
        z = (0.45 * mom24 / vol_d + 0.35 * mom72 / (vol_d * math.sqrt(3))
             + 0.55 * ema_diff / vol_d)
        score = math.tanh(z)
        score -= max(-0.10, min(0.10, funding * 24 * 8))  # longs pay positive funding
        if abs(score) < SIGNAL_DEADBAND:
            return 0.0
        return score

    def targets(self, equity):
        marks = self.marks_funding()
        weights = {}
        for coin, (sym, prior, _inc) in ASSETS.items():
            if coin not in marks:
                continue
            try:
                closes = self.candles(coin)
            except Exception as e:
                log("candles fail", coin, e)
                continue
            s = self.signal(closes, marks[coin][1])
            w = prior * s * 1.6
            w = max(-PER_ASSET_MAX, min(PER_ASSET_MAX, w))
            weights[coin] = w
            log("signal", coin, "score", round(s, 3), "w", round(w, 4),
                "mark", marks[coin][0], "funding", marks[coin][1])
        gross = sum(abs(w) for w in weights.values())
        if gross > GROSS_MAX:
            weights = {k: w * GROSS_MAX / gross for k, w in weights.items()}
        net = sum(weights.values())
        if abs(net) > NET_MAX:
            weights = {k: w * NET_MAX / abs(net) for k, w in weights.items()}
        return weights, marks

    def order(self, symbol, side, qty, inc):
        qty = math.floor(qty / inc) * inc
        if qty < inc:
            return None
        self.state["n"] += 1
        cid = f"mf1.{self.commit8}.{self.state['n']}"
        body = {"client_order_id": cid, "symbol": symbol,
                "asset_class": "crypto", "side": side, "type": "market",
                "time_in_force": "gtc", "qty": repr(round(qty, 8))}
        self.save()
        try:
            res = self.api("POST", "/v1/orders", body)
        except Exception as e:
            log("order error", cid, symbol, side, qty, e)
            return None
        o = res.get("order", res)
        log("order", cid, symbol, side, qty, "->", o.get("status"),
            "filled", o.get("filled_qty"), o.get("reason") or "")
        if float(o.get("filled_qty") or 0) > 0:
            self.state["fills"] += 1
            self.save()
        return o

    def rebalance(self, scale=1.0, flatten=False):
        equity = self.account()
        pos = self.positions()
        if flatten:
            weights, marks = {}, self.marks_funding()
        else:
            weights, marks = self.targets(equity)
            weights = {k: w * scale for k, w in weights.items()}
        log("rebalance equity", round(equity, 2), "flatten", flatten,
            "scale", scale, "targets", {k: round(v, 3) for k, v in weights.items()})
        for coin, (sym, _prior, inc) in ASSETS.items():
            if coin not in marks:
                continue
            mark = marks[coin][0]
            cur_qty = pos.get(sym, 0.0)
            cur_w = cur_qty * mark / equity if equity else 0.0
            tgt_w = weights.get(coin, 0.0)
            delta_usd = (tgt_w - cur_w) * equity
            if not flatten and abs(delta_usd) < DEADBAND * equity:
                continue
            if flatten and abs(cur_qty) * mark < 20:
                continue
            # one order may open/add at most 25% of equity: cap the clip
            clip = max(-0.24 * equity, min(0.24 * equity, delta_usd))
            side = "buy" if clip > 0 else "sell"
            self.order(sym, side, abs(clip) / mark, inc)
            time.sleep(2)

    def run(self):
        log("bot start commit8", self.commit8, "n", self.state["n"])
        while True:
            now = time.time()
            try:
                equity = self.account()
                self.state["peak_equity"] = max(self.state["peak_equity"], equity)
                dd = 1 - equity / self.state["peak_equity"] if self.state["peak_equity"] else 0
                log("check equity", round(equity, 2), "peak",
                    round(self.state["peak_equity"], 2), "dd", round(dd, 4),
                    "fills", self.state["fills"], "n", self.state["n"])
                if now >= FLATTEN_AT:
                    self.rebalance(flatten=True)
                    if now >= RACE_END + 600:
                        log("race over, exiting")
                        return
                elif dd >= DD_FLAT and now > self.state["cooldown_until"]:
                    log("drawdown guard: flat + 12h cooldown")
                    self.rebalance(flatten=True)
                    self.state["cooldown_until"] = now + 12 * 3600
                    self.state["peak_equity"] = equity
                elif now - self.state["last_rebalance"] >= REBALANCE_SEC:
                    scale = 0.5 if dd >= DD_HALVE else 1.0
                    if now < self.state["cooldown_until"]:
                        scale = 0.0
                    elif now >= NO_NEW_AT:
                        scale = min(scale, 0.5)
                    self.rebalance(scale=scale)
                    self.state["last_rebalance"] = now
                self.save()
            except Exception as e:
                log("loop error", repr(e))
            time.sleep(CHECK_SEC)

if __name__ == "__main__":
    Bot().run()
