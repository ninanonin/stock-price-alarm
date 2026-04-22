import logging
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "alarm.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)


def main():
    from utils.market_calendar import is_korean_market_open
    from broker.kis_client import KISClient
    from analysis.bollinger import check_bollinger_signals
    from notification.slack_notifier import SlackNotifier

    if not is_korean_market_open():
        log.info("오늘은 한국 주식시장 미개장일. 종료.")
        return

    cfg = yaml.safe_load((BASE_DIR / "config.yaml").read_text(encoding="utf-8"))

    client = KISClient(cfg["kis"])
    webhook_url = os.getenv("SLACK_WEBHOOK_URL") or cfg["slack"]["webhook_url"]
    notifier = SlackNotifier(webhook_url)

    holdings = client.get_holdings()
    if not holdings:
        log.info("보유 주식 없음. 종료.")
        return
    log.info(f"보유 종목 {len(holdings)}개 조회 완료.")

    bb_cfg = cfg.get("bollinger", {})
    period = bb_cfg.get("period", 20)
    std_mult = float(bb_cfg.get("std_multiplier", 2.0))

    signal_results = []
    for stock in holdings:
        ticker = stock["ticker"]
        try:
            ohlcv = client.get_daily_ohlcv(ticker, days=period + 5)
            today = client.get_today_price(ticker)
            bb = check_bollinger_signals(ohlcv, today, period=period, std_mult=std_mult)
            if bb:
                signal_results.append({**stock, "today": today, "bb": bb})
                for sig in bb["signals"]:
                    log.info(f"[{ticker}] {stock['name']}: {sig['detail']}")
        except Exception as e:
            log.warning(f"[{ticker}] 처리 중 오류 (스킵): {e}")

    if signal_results:
        notifier.send(signal_results)
        log.info(f"Slack 알람 발송 완료 — {len(signal_results)}개 종목.")
    else:
        log.info("신호 없음. 알람 미발송.")


if __name__ == "__main__":
    main()
