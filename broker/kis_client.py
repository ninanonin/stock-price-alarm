import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

REAL_BASE_URL = "https://openapi.koreainvestment.com:9443"
PAPER_BASE_URL = "https://openapivts.koreainvestment.com:29443"
TOKEN_CACHE_FILE = Path(__file__).parent.parent / "token_cache.json"

# KIS API 초당 호출 제한(20건) 대응: 호출 간 최소 간격
_REQUEST_INTERVAL = 0.1


class KISClient:
    def __init__(self, cfg: dict):
        self.app_key = os.getenv("KIS_APP_KEY") or cfg.get("app_key", "")
        self.app_secret = os.getenv("KIS_APP_SECRET") or cfg.get("app_secret", "")
        self.account_no = os.getenv("KIS_ACCOUNT_NO") or cfg.get("account_no", "")
        self.account_code = cfg.get("account_code", "01")
        self.mode = cfg.get("mode", "real")
        self.base_url = REAL_BASE_URL if self.mode == "real" else PAPER_BASE_URL
        self._last_request_time = 0.0

    def _throttle(self):
        elapsed = time.time() - self._last_request_time
        if elapsed < _REQUEST_INTERVAL:
            time.sleep(_REQUEST_INTERVAL - elapsed)
        self._last_request_time = time.time()

    def _get_token(self) -> str:
        if TOKEN_CACHE_FILE.exists():
            cache = json.loads(TOKEN_CACHE_FILE.read_text(encoding="utf-8"))
            if time.time() < cache.get("expires_at", 0) - 300:
                return cache["access_token"]

        self._throttle()
        resp = requests.post(
            f"{self.base_url}/oauth2/tokenP",
            json={
                "grant_type": "client_credentials",
                "appkey": self.app_key,
                "appsecret": self.app_secret,
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        token = data["access_token"]
        expires_at = time.time() + data.get("expires_in", 86400)
        TOKEN_CACHE_FILE.write_text(
            json.dumps({"access_token": token, "expires_at": expires_at}),
            encoding="utf-8",
        )
        return token

    def _headers(self, tr_id: str) -> dict:
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
            "tr_id": tr_id,
            "Content-Type": "application/json; charset=utf-8",
        }

    def _get(self, path: str, tr_id: str, params: dict) -> dict:
        self._throttle()
        resp = requests.get(
            f"{self.base_url}{path}",
            headers=self._headers(tr_id),
            params=params,
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        rt_cd = data.get("rt_cd", "0")
        if rt_cd != "0":
            raise RuntimeError(f"KIS API 오류 [{tr_id}]: {data.get('msg1', '')}")
        return data

    def get_holdings(self) -> list[dict]:
        tr_id = "TTTC8434R" if self.mode == "real" else "VTTC8434R"
        params = {
            "CANO": self.account_no,
            "ACNT_PRDT_CD": self.account_code,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "01",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        data = self._get(
            "/uapi/domestic-stock/v1/trading/inquire-balance", tr_id, params
        )
        return [
            {
                "ticker": item["pdno"],
                "name": item["prdt_name"],
                "quantity": int(item["hldg_qty"]),
                "avg_price": float(item["pchs_avg_pric"]),
            }
            for item in data.get("output1", [])
            if int(item.get("hldg_qty", 0)) > 0
        ]

    def get_daily_ohlcv(self, ticker: str, days: int = 25) -> list[dict]:
        end_date = datetime.today().strftime("%Y%m%d")
        # 공휴일/주말 포함 여유분 확보를 위해 2배 기간 조회
        start_date = (datetime.today() - timedelta(days=days * 2)).strftime("%Y%m%d")
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-daily-price",
            "FHKST01010400",
            {
                "FID_COND_MRKT_DIV_CODE": "J",
                "FID_INPUT_ISCD": ticker,
                "FID_INPUT_DATE_1": start_date,
                "FID_INPUT_DATE_2": end_date,
                "FID_PERIOD_DIV_CODE": "D",
                "FID_ORG_ADJ_PRC": "0",
            },
        )
        rows = [
            {
                "date": row["stck_bsop_date"],
                "close": float(row["stck_clpr"]),
                "high": float(row["stck_hgpr"]),
                "low": float(row["stck_lwpr"]),
                "volume": int(row["acml_vol"]),
            }
            for row in data.get("output", [])
            if row.get("stck_clpr", "0") not in ("", "0")
        ]
        rows.sort(key=lambda x: x["date"])
        return rows[-days:]

    def get_today_price(self, ticker: str) -> dict:
        data = self._get(
            "/uapi/domestic-stock/v1/quotations/inquire-price",
            "FHKST01010100",
            {
                "FID_COND_MRKT_DIV_CODE": "J",
                "FID_INPUT_ISCD": ticker,
            },
        )
        output = data.get("output", {})
        return {
            "price": float(output.get("stck_prpr", 0)),
            "high": float(output.get("stck_hgpr", 0)),
            "low": float(output.get("stck_lwpr", 0)),
        }
