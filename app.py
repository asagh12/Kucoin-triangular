import os, time, threading, logging
from datetime import datetime
from collections import deque
from flask import Flask, jsonify, render_template, request
import ccxt

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")
log = logging.getLogger("app")

API_KEY = os.environ.get("KUCOIN_API_KEY", "")
API_SECRET = os.environ.get("KUCOIN_SECRET", "")
API_PASSPHRASE = os.environ.get("KUCOIN_PASSPHRASE", "")

app = Flask(__name__)

state = {
    "running": True,
    "paper_mode": os.environ.get("PAPER_MODE", "true").lower() == "true",
    "live_trading": False,
    "amount_usdt": float(os.environ.get("AMOUNT_USDT", "100")),
    "min_profit_pct": float(os.environ.get("MIN_PROFIT_PCT", "0.5")),
    "fee": 0.001,
    "scan_count": 0,
    "opp_count": 0,
    "total_profit": 0.0,
    "balance": 100.0,
    "last_scan": None,
    "last_error": None,
}

opportunities = deque(maxlen=50)

exchange = ccxt.kucoin({
    'apiKey': API_KEY,
    'secret': API_SECRET,
    'password': API_PASSPHRASE,
    'enableRateLimit': True,
    'options': {'defaultType': 'spot'},
})

def get_best(ob, side):
    if not ob.get(side): return None
    return ob[side][0][0], ob[side][0][1]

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
            log.info(f"Scan #{state['scan_count']} started")

            try:
                ob_btc = exchange.fetch_order_book('BTC/USDT', limit=5)
                btc_ask = get_best(ob_btc, 'asks')
                btc_bid = get_best(ob_btc, 'bids')
            except Exception as e:
                log.error(f"BTC fetch failed: {e}")
                state["last_error"] = str(e)
                time.sleep(5)
                continue

            for alt in ["ETH","SOL","BNB","XRP","DOGE"]:
                try:
                    ob_alt_usdt = exchange.fetch_order_book(f'{alt}/USDT', limit=5)
                    ob_alt_btc = exchange.fetch_order_book(f'{alt}/BTC', limit=5)
                    alt_ask = get_best(ob_alt_usdt, 'asks')
                    alt_bid = get_best(ob_alt_usdt, 'bids')
                    alt_btc_ask = get_best(ob_alt_btc, 'asks')
                    alt_btc_bid = get_best(ob_alt_btc, 'bids')
                    if not alt_ask or not alt_bid or not alt_btc_ask or not alt_btc_bid:
                        continue
                    btc_amt = amount / btc_ask[0]
                    alt_amt = btc_amt / alt_btc_ask[0]
                    net_fwd = alt_amt * alt_bid[0] * (1 - state["fee"])**3
                    profit_fwd = (net_fwd / amount - 1) * 100
                    alt_amt2 = amount / alt_ask[0]
                    btc_amt2 = alt_amt2 * alt_btc_bid[0]
                    net_rev = btc_amt2 * btc_bid[0] * (1 - state["fee"])**3
                    profit_rev = (net_rev / amount - 1) * 100
                    for direction, profit, net in [("FORWARD", profit_fwd, net_fwd), ("REVERSE", profit_rev, net_rev)]:
                        if profit > state["min_profit_pct"]:
                            opp = {"direction": direction, "alt": alt, "profit_pct": round(profit,3), "net": round(net,2), "time": datetime.now().strftime("%H:%M:%S"), "gain": round(net-amount,2)}
                            opportunities.appendleft(opp)
                            state["opp_count"] += 1
                            if state["paper_mode"]:
                                state["total_profit"] += opp["gain"]
                                state["balance"] += opp["gain"]
                            log.info(f"OPP {direction} {alt} {profit:.3f}%")
                except Exception as e:
                    log.error(f"{alt} error: {e}")
                    continue

            log.info(f"Scan #{state['scan_count']} done | Opps: {state['opp_count']}")
            time.sleep(5)
        except Exception as e:
            state["last_error"] = str(e)
            log.error(f"Scanner error: {e}")
            time.sleep(5)

threading.Thread(target=scanner_loop, daemon=True).start()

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
