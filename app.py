# ============ FASTER SCANNER - Fetch BTC once per scan ============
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

            # Fetch BTC books ONCE, no be 30 times
            try:
                ob_btc_usdt = exchange.fetch_order_book('BTC/USDT', limit=5)
                btc_ask = get_best(ob_btc_usdt, 'asks')
                btc_bid = get_best(ob_btc_usdt, 'bids')
            except Exception as e:
                log.error(f"BTC fetch failed: {e}")
                state["last_error"] = str(e)
                time.sleep(5)
                continue

            # Use only 5 coins first for speed test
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

                    # FORWARD: USDT -> BTC -> ALT -> USDT
                    btc_amt = amount / btc_ask[0]
                    alt_amt = btc_amt / alt_btc_ask[0]
                    net_fwd = alt_amt * alt_bid[0] * (1 - state["fee"])**3
                    profit_fwd = (net_fwd / amount - 1) * 100

                    # REVERSE: USDT -> ALT -> BTC -> USDT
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
