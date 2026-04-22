from datetime import datetime
import requests


class SlackNotifier:
    def __init__(self, webhook_url: str):
        self.url = webhook_url

    def send(self, signal_results: list[dict]):
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"📊 볼린저밴드 매매 신호 — {now}",
                },
            },
            {"type": "divider"},
        ]

        for item in signal_results:
            for sig in item["bb"]["signals"]:
                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            f"{sig['emoji']} *[{sig['label']}]  {item['name']} ({item['ticker']})*\n"
                            f"현재가: *{item['today']['price']:,.0f}원*  |  "
                            f"보유: {item['quantity']}주  |  "
                            f"평균단가: {item['avg_price']:,.0f}원\n"
                            f"_{sig['detail']}_\n"
                            f"MA20: {item['bb']['ma']:,.0f}  "
                            f"상단: {item['bb']['upper']:,.0f}  "
                            f"하단: {item['bb']['lower']:,.0f}"
                        ),
                    },
                })
                blocks.append({"type": "divider"})

        total_signals = sum(len(i["bb"]["signals"]) for i in signal_results)
        blocks.append({
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"총 {len(signal_results)}개 종목 / {total_signals}개 신호 감지",
                }
            ],
        })

        resp = requests.post(self.url, json={"blocks": blocks}, timeout=10)
        resp.raise_for_status()
