# 주식 매수매도 신호 알람 서비스 — 기술 설계 문서

> **작성일**: 2026-04-22  
> **버전**: 1.0  
> **상태**: 설계 확정 전 검토용

---

## 1. 서비스 개요

### 목적
개인 주식 계좌에 보유된 종목이 볼린저밴드 이탈 구간에 진입하면, 매수/매도 신호를 Slack으로 자동 발송하는 알람 시스템.

### 핵심 동작 흐름
```
[Windows Task Scheduler - 매 거래일 오후 1시]
        │
        ▼
[한국 거래일 여부 확인] ──── 장 미개장 ────▶ [종료]
        │ 개장일
        ▼
[KIS API — 보유 주식 목록 조회]
        │
        ▼
[KIS API — 종목별 20일 일봉 OHLCV 조회]
        │
        ▼
[볼린저밴드 계산 (20일, 2σ)]
        │
        ▼
[당일 고가 > BB 상단 → 매도 신호]
[당일 저가 < BB 하단 → 매수 신호]
        │
        ▼
[Slack Incoming Webhook — 알람 발송]
```

---

## 2. 아키텍처 결정 사항

| 항목 | 결정 | 비고 |
|---|---|---|
| 증권사 API | KIS Developers (한국투자증권) | 아래 주의사항 참고 |
| 볼린저밴드 | 기간 20일, 표준편차 2σ, 종가 기준 | 업계 표준 기본값 |
| 알람 조건 | 당일 장중 고가/저가 기준 | 오후 1시 체크 |
| 알람 정책 | 조건 충족 시 매 거래일 발송 | 중복 필터 없음 |
| 스케줄 방식 | Windows Task Scheduler | 로컬 PC 항시 실행 환경 |
| 알림 채널 | Slack Incoming Webhook | 별도 Bot 앱 불필요 |

> ℹ️ **API 선택 근거**  
> 미래에셋증권은 2017년 이후 공개 REST API 신규 신청이 중단되어 외부 연동이 불가합니다.  
> **한국투자증권 KIS Developers API** (2022년 출시, REST 기반)가 국내 증권사 중 가장 완성도 높은 공개 API이므로 이를 기준으로 구현합니다.

---

## 3. 디렉토리 구조

```
stock_price_alarm/
│
├── main.py                    # 진입점 — 스케줄 체크 후 전체 파이프라인 실행
├── config.yaml                # API 키, Slack Webhook URL, 볼린저밴드 파라미터
├── requirements.txt
├── run.bat                    # Windows Task Scheduler 실행 파일
│
├── broker/
│   ├── __init__.py
│   └── kis_client.py          # KIS API 인증 + 잔고 조회 + OHLCV 조회
│
├── analysis/
│   ├── __init__.py
│   └── bollinger.py           # 볼린저밴드 계산 및 신호 생성
│
├── notification/
│   ├── __init__.py
│   └── slack_notifier.py      # Slack Webhook 메시지 전송
│
└── utils/
    ├── __init__.py
    └── market_calendar.py     # 한국 거래일 여부 판단
```

---

## 4. 기술 스택

```
Python 3.11+

# HTTP / API
requests==2.32.3

# 데이터 처리
pandas==2.2.2
numpy==1.26.4

# 한국 공휴일/거래일 판단
exchange-calendars==4.5.4      # XKRX 캘린더 내장

# 설정 파일
PyYAML==6.0.1

# 환경변수 관리 (API 키 보안)
python-dotenv==1.0.1
```

---

## 5. 컴포넌트 상세 설계

### 5.1 `main.py` — 진입점

```python
"""
Windows Task Scheduler에 의해 매 거래일 13:00 KST 실행.
거래일 여부를 재확인 후 전체 파이프라인 수행.
"""
from utils.market_calendar import is_korean_market_open
from broker.kis_client import KISClient
from analysis.bollinger import check_bollinger_signals
from notification.slack_notifier import SlackNotifier
import yaml, os

def main():
    if not is_korean_market_open():
        print("오늘은 장 미개장일. 종료.")
        return

    cfg = yaml.safe_load(open("config.yaml"))
    client = KISClient(cfg["kis"])
    notifier = SlackNotifier(cfg["slack"]["webhook_url"])

    holdings = client.get_holdings()          # 보유 종목 리스트
    signals = []

    for stock in holdings:
        ohlcv = client.get_daily_ohlcv(stock["ticker"], days=25)
        today = client.get_today_price(stock["ticker"])
        result = check_bollinger_signals(ohlcv, today)
        if result:
            signals.append({**stock, **result})

    if signals:
        notifier.send(signals)
    else:
        print("신호 없음.")

if __name__ == "__main__":
    main()
```

---

### 5.2 `broker/kis_client.py` — KIS API 클라이언트

#### 인증 (OAuth2 — Access Token 발급)

```
POST https://openapi.koreainvestment.com:9443/oauth2/tokenP

Body (JSON):
{
  "grant_type": "client_credentials",
  "appkey":    "<APP_KEY>",
  "appsecret": "<APP_SECRET>"
}

Response:
{
  "access_token": "...",
  "token_type": "Bearer",
  "expires_in": 86400
}
```

- 토큰은 24시간 유효 → 로컬 파일(`token_cache.json`)에 캐시하여 불필요한 재발급 방지
- 만료 5분 전 자동 갱신

#### 보유 주식 조회

```
GET https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/trading/inquire-balance

Headers:
  Authorization: Bearer <access_token>
  appkey / appsecret
  tr_id: TTTC8434R          # 실전투자
         VTTC8434R          # 모의투자

Query:
  CANO: <계좌번호 앞 8자리>
  ACNT_PRDT_CD: <계좌번호 뒤 2자리>
  AFHR_FLPR_YN: N
  OFL_YN: ""
  INQR_DVSN: 02
  UNPR_DVSN: 01
  FUND_STTL_ICLD_YN: N
  FNCG_AMT_AUTO_RDPT_YN: N
  PRCS_DVSN: 01
  CTX_AREA_FK100: ""
  CTX_AREA_NK100: ""

반환 데이터 (output1 리스트):
  pdno: 종목코드
  prdt_name: 종목명
  hldg_qty: 보유수량
  pchs_avg_pric: 매입평균가
  prpr: 현재가
```

#### 일별 OHLCV 조회 (볼린저밴드용)

```
GET https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/quotations/inquire-daily-price

tr_id: FHKST01010400

Query:
  FID_COND_MRKT_DIV_CODE: J        # 주식
  FID_INPUT_ISCD: <종목코드>
  FID_INPUT_DATE_1: <시작일 YYYYMMDD>   # 오늘 - 35영업일
  FID_INPUT_DATE_2: <오늘 YYYYMMDD>
  FID_PERIOD_DIV_CODE: D           # 일봉
  FID_ORG_ADJ_PRC: 0              # 수정주가 미반영

반환: output (list) — stck_bsop_date, stck_clpr(종가), stck_hgpr(고가), stck_lwpr(저가), acml_vol(거래량)
```

#### 당일 장중 고가/저가 조회

```
GET https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/quotations/inquire-price

tr_id: FHKST01010100

반환 (output):
  stck_hgpr: 당일 고가
  stck_lwpr: 당일 저가
  stck_prpr: 현재가
```

---

### 5.3 `analysis/bollinger.py` — 볼린저밴드 계산

#### 알고리즘

```
입력: 최근 20 거래일 종가 데이터 (DataFrame), 당일 고가/저가

1. 20일 이동평균 (MA₂₀) = mean(close[-20:])
2. 20일 표준편차 (σ₂₀)  = std(close[-20:], ddof=1)
3. 상단밴드 (Upper)       = MA₂₀ + 2 × σ₂₀
4. 하단밴드 (Lower)       = MA₂₀ - 2 × σ₂₀

매도 신호: 당일 고가 > Upper Band
매수 신호: 당일 저가  < Lower Band
```

```python
import pandas as pd

def check_bollinger_signals(ohlcv: pd.DataFrame, today: dict, period=20, std_mult=2) -> dict | None:
    close = ohlcv["close"].tail(period)
    ma   = close.mean()
    std  = close.std(ddof=1)
    upper = ma + std_mult * std
    lower = ma - std_mult * std

    signals = []
    if today["high"] > upper:
        signals.append({"type": "SELL", "reason": f"당일 고가({today['high']:,}) > BB 상단({upper:,.0f})"})
    if today["low"] < lower:
        signals.append({"type": "BUY",  "reason": f"당일 저가({today['low']:,}) < BB 하단({lower:,.0f})"})

    if not signals:
        return None
    return {"signals": signals, "upper": upper, "lower": lower, "ma": ma}
```

---

### 5.4 `notification/slack_notifier.py` — Slack 알림

#### 메시지 포맷 (Block Kit)

```
📊 주식 신호 알람 — 2026-04-22 13:00

────────────────────────────
🔴 [매도 신호] 삼성전자 (005930)
   현재가: 75,400원
   당일 고가: 76,100원 > BB 상단: 75,830원
   보유수량: 10주 / 매입평균가: 71,000원

🔵 [매수 신호] SK하이닉스 (000660)
   현재가: 182,000원
   당일 저가: 179,500원 < BB 하단: 180,200원
   보유수량: 5주 / 매입평균가: 190,000원
────────────────────────────
총 2개 종목에서 신호 감지
```

#### Webhook 전송

```python
import requests, json

class SlackNotifier:
    def __init__(self, webhook_url: str):
        self.url = webhook_url

    def send(self, signals: list):
        blocks = self._build_blocks(signals)
        resp = requests.post(self.url, json={"blocks": blocks}, timeout=10)
        resp.raise_for_status()
```

---

### 5.5 `utils/market_calendar.py` — 한국 거래일 판단

```python
import exchange_calendars as xcals
from datetime import date

def is_korean_market_open(today: date = None) -> bool:
    cal = xcals.get_calendar("XKRX")         # 한국거래소 캘린더
    check = today or date.today()
    return cal.is_session(str(check))
```

`exchange_calendars`는 KRX 공휴일 및 임시 휴장일을 포함한 공식 거래일 데이터를 제공합니다.

---

## 6. 설정 파일

### `config.yaml`

```yaml
kis:
  app_key: ""           # KIS Developers 발급 APP KEY
  app_secret: ""        # KIS Developers 발급 APP SECRET
  account_no: ""        # 계좌번호 앞 8자리
  account_code: "01"    # 계좌번호 뒤 2자리
  mode: "real"          # real | paper (모의투자)

bollinger:
  period: 20
  std_multiplier: 2

slack:
  webhook_url: ""       # Slack Incoming Webhook URL
```

> ⚠️ `config.yaml`에 API 키를 직접 작성하지 말고 `.env` 파일 또는 Windows 환경 변수로 관리 권장.

### `.env` (권장)

```
KIS_APP_KEY=your_app_key_here
KIS_APP_SECRET=your_app_secret_here
KIS_ACCOUNT_NO=12345678
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
```

---

## 7. Windows Task Scheduler 설정

### `run.bat`

```bat
@echo off
cd /d "C:\Users\user\practice AI\stock_price_alarm"
call .venv\Scripts\activate.bat
python main.py >> logs\alarm.log 2>&1
```

### Task Scheduler 설정값

| 항목 | 값 |
|---|---|
| 트리거 | 매일 반복 |
| 시작 시간 | 오후 1:00:00 (13:00 KST) |
| 반복 | 없음 (1일 1회) |
| 실행 프로그램 | `C:\Users\user\practice AI\stock_price_alarm\run.bat` |
| 조건 | "AC 전원 연결 시에만 실행" 체크 해제 |
| 설정 | "작업이 이미 실행 중이면 새 인스턴스 실행 안 함" 선택 |

> Task Scheduler 등록 명령어 (PowerShell 관리자 권한):
> ```powershell
> $action  = New-ScheduledTaskAction -Execute "C:\Users\user\practice AI\stock_price_alarm\run.bat"
> $trigger = New-ScheduledTaskTrigger -Daily -At "13:00"
> Register-ScheduledTask -TaskName "StockAlarm" -Action $action -Trigger $trigger -RunLevel Highest
> ```

---

## 8. 보안 고려사항

| 위협 | 대응 |
|---|---|
| API 키 노출 | `.env` 파일 사용, `.gitignore`에 추가 |
| 토큰 탈취 | `token_cache.json` 파일 권한을 소유자 읽기 전용으로 제한 |
| Webhook URL 유출 | 환경변수로 관리, 하드코딩 금지 |
| 네트워크 오류 | `requests` timeout 설정 + 재시도 로직 (최대 3회) |
| 장 미개장 오발동 | `exchange_calendars` 캘린더로 이중 검증 |

---

## 9. 에러 핸들링 정책

```
API 인증 실패    → 토큰 재발급 1회 시도 후 Slack에 에러 알림 발송
보유 종목 0건   → 정상 종료 (알람 없음)
OHLCV 조회 실패  → 해당 종목 스킵, 나머지 종목 계속 처리
Slack 전송 실패  → 로컬 로그 기록 후 종료 (재시도 없음)
데이터 부족     → 20일치 미만이면 해당 종목 스킵 + 로그 경고
```

---

## 10. 개발 로드맵

### Phase 1 — 핵심 기능 (1~2주)
- [ ] KIS API 인증 모듈 구현 및 토큰 캐시
- [ ] 보유 주식 조회 구현
- [ ] 일봉 OHLCV + 당일 고가/저가 조회
- [ ] 볼린저밴드 계산 로직
- [ ] Slack Webhook 메시지 전송

### Phase 2 — 안정화 (1주)
- [ ] Windows Task Scheduler 연동 및 실 환경 테스트
- [ ] 에러 핸들링 및 로깅 (`logs/alarm.log`)
- [ ] 한국 공휴일 엣지 케이스 검증

### Phase 3 — 개선 (선택)
- [ ] 미래에셋 Open API 전환 지원 (브로커 추상화 레이어)
- [ ] 다중 계좌 지원
- [ ] 볼린저밴드 파라미터 종목별 커스터마이징
- [ ] 알람 이력 DB (SQLite) 및 중복 발송 억제 옵션

---

## 11. KIS Developers API 등록 방법

1. [KIS Developers](https://apiportal.koreainvestment.com/) 접속
2. 한국투자증권 계좌로 로그인 → 앱 등록
3. `APP_KEY` / `APP_SECRET` 발급
4. 실전투자 계좌번호 등록 (앞 8자리 / 뒤 2자리)
5. `.env` 파일에 발급된 키 입력 (`.env.example` 참고)

---

## 12. 추가 확인 필요 사항 (구현 전)

- [ ] 실전투자 계좌 vs 모의투자 계좌 여부 → `tr_id` 결정
- [ ] Slack 워크스페이스 및 알람 수신 채널명 확정
- [ ] KIS 또는 미래에셋 API 계정 등록 완료 여부
- [ ] 보유 계좌가 단일 계좌인지 복수 계좌인지
