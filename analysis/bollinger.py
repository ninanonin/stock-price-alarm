def check_bollinger_signals(
    ohlcv: list[dict],
    today: dict,
    period: int = 20,
    std_mult: float = 2.0,
) -> dict | None:
    if len(ohlcv) < period:
        return None

    closes = [row["close"] for row in ohlcv[-period:]]
    ma = sum(closes) / period
    variance = sum((c - ma) ** 2 for c in closes) / (period - 1)
    std = variance ** 0.5
    upper = ma + std_mult * std
    lower = ma - std_mult * std

    signals = []
    if today["high"] > upper:
        signals.append({
            "type": "SELL",
            "label": "매도 신호",
            "emoji": "🔴",
            "detail": f"당일 고가 {today['high']:,.0f}원 > BB 상단 {upper:,.0f}원",
        })
    if today["low"] < lower:
        signals.append({
            "type": "BUY",
            "label": "매수 신호",
            "emoji": "🔵",
            "detail": f"당일 저가 {today['low']:,.0f}원 < BB 하단 {lower:,.0f}원",
        })

    if not signals:
        return None

    return {"signals": signals, "upper": upper, "lower": lower, "ma": ma}
