import os
import time
import threading
import logging
from datetime import datetime
from collections import deque
from flask import Flask, jsonify, render_template, request
import ccxt

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")
log = logging.getLogger("app")

# ============ CONFIG ============
API_KEY = os.environ.get("KUCOIN_API_KEY", "")
API_SECRET = os.environ.get("KUCOIN_SECRET", "")
API_PASSPHRASE = os.environ.get("KUCOIN_PASSPHRASE", "")

app = Flask(__name__)

# State - shared between scanner thread and frontend
state = {
    "running": True,
    "paper_mode": os.environ.get("PAPER_MODE", "true").lower() == "true",
    "live_trading": False,
    "amount_usdt": float(os.environ.get("AMOUNT_USDT", "100")),
    "min_profit_pct": float(os.environ.get("MIN_PROFIT_PCT", "0.5")),
    "fee": float(os.environ.get("FEE_PER_TRADE", "0.001")),
    "scan_count": 0,
    "opp_count": 0,
    "total_profit": 0.0,
    "balance": float(os.environ.get("AMOUNT_USDT", "100")),
    "last_scan": None,
    "last_error": None,
}

opportunities = deque(maxlen=50)  # Last 50 opportunities

TRIANGLES = ["ETH","SOL","BNB","XRP","ADA","DOGE","AVAX","LINK","LTC","DOT","NEAR","ATOM","FIL","APT","ARB"]

exchange = ccxt.kucoin({
    'apiKey': API_KEY,
    'secret': API_SECRET,
    'password': API_PASSPHRASE,
    'enableRateLimit': True,
    'options': {'defaultType': 'spot'},
})

# ============ SCANNER LOGIC ============
def get_best(ob, side):
    if not ob.get(side): return None
    return ob[side][0][0], ob[side][0][1]

def has_depth(ob, side, need):
    total = 0
    for price, vol in ob[side][:5]:
        total += price * vol
        if total >= need * 1.5:
            return True
    return False

def calc_forward(amount, alt):
    try:
        ob_btc = exchange.fetch_order_book('BTC/USDT', limit=5)
        ob_alt_btc = exchange.fetch_order_book(f'{alt}/BTC', limit=5)
        ob_alt_usdt = exchange.fetch_order_book(f'{alt}/USDT', limit=5)
        ask_btc = get_best(ob_btc, 'asks')
        ask_alt_btc = get_best(ob_alt_btc, 'asks')
        bid_alt = get_best(ob_alt_usdt, 'bids')
        if not ask_btc or not ask_alt_btc or not bid_alt: return None
        if not has_depth(ob_btc, 'asks', amount): return None
        if not has_depth(ob_alt_usdt, 'bids', amount): return None
        btc = amount / ask_btc[0]
        alt_amt = btc / ask_alt_btc[0]
        usdt_end = alt_amt * bid_alt[0]
        net = usdt_end * (1 - state["fee"]) ** 3
        profit = (net / amount - 1) * 100
        return {"direction":"FORWARD","alt":alt,"profit_pct":round(profit,3),"net":round(net,2),"prices":[ask_btc[0],ask_alt_btc[0],bid_alt[0]]}
    except Exception as e:
        return None

def calc_reverse(amount, alt):
    try:
        ob_alt_usdt = exchange.fetch_order_book(f'{alt}/USDT', limit=5)
        ob_alt_btc = exchange.fetch_order_book(f'{alt}/BTC', limit=5)
        ob_btc = exchange.fetch_order_book('BTC/USDT', limit=5)
        ask_alt = get_best(ob_alt_usdt, 'asks')
        bid_alt_btc = get_best(ob_alt_btc, 'bids')
        bid_btc = get_best(ob_btc, 'bids')
        if not ask_alt or not bid_alt_btc or not bid_btc: return None
        if not has_depth(ob_alt_usdt, 'asks', amount): return None
        if not has_depth(ob_btc, 'bids', amount): return None
        alt_amt = amount / ask_alt[0]
        btc = alt_amt * bid_alt_btc[0]
        usdt_end = btc * bid_btc[0]
        net = usdt_end * (1 - state["fee"]) ** 3
        profit = (net / amount - 1) * 100
        return {"direction":"REVERSE","alt":alt,"profit_pct":round(profit,3),"net":round(net,2),"prices":[ask_alt[0],bid_alt_btc[0],bid_btc[0]]}
    except Exception as e:
        return None

def scanner_loop():
    log.info("Scanner thread started")
    while True:
        try:
            if not state["running"]:
                time.sleep(2)
                continue
            state["scan_count"] += 1
            state["last_scan"] = datetime.now().strftime("%H:%M:%S")
            amount = state["amount_usdt"]
            for alt in TRIANGLES:
                for func in [calc_forward, calc_reverse]:
                    opp = func(amount, alt)
                    if opp and opp["profit_pct"] > state["min_profit_pct"]:
                        opp["time"] = datetime.now().strftime("%H:%M:%S")
                        opp["gain"] = round(opp["net"] - amount, 2)
                        opportunities.appendleft(opp)
                        state["opp_count"] += 1
                        if state["paper_mode"]:
                            state["total_profit"] += opp["gain"]
                            state["balance"] += opp["gain"]
                        log.info(f"OPP {opp['direction']} {alt} {opp['profit_pct']}% Net ${opp['net']}")
            time.sleep(3)
        except Exception as e:
            state["last_error"] = str(e)
            log.error(f"Scanner error: {e}")
            time.sleep(5)

# Start scanner in background
threading.Thread(target=scanner_loop, daemon=True).start()

# ============ FRONTEND ROUTES ============
@app.route("/")
def home():
    return render_template("index.html")

@app.route("/api/status")
def api_status():
    return jsonify(state)

@app.route("/api/opportunities")
def api_opps():
    return jsonify(list(opportunities))

@app.route("/api/control", methods=["POST"])
def api_control():
    data = request.get_json() or {}
    if "running" in data:
        state["running"] = bool(data["running"])
    if "amount_usdt" in data:
        state["amount_usdt"] = float(data["amount_usdt"])
    if "min_profit_pct" in data:
        state["min_profit_pct"] = float(data["min_profit_pct"])
    return jsonify({"ok": True, "state": state})

@app.route("/health")
def health():
    return jsonify({"status": "ok", "scans": state["scan_count"]})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
