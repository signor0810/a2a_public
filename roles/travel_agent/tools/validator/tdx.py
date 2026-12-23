from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any
import requests

from .models import Claim, Finding, Severity, Verdict
from .paths import cache_dir as default_cache_dir


def norm_station(name: str) -> str:
    """站名正規化：去除空白，並將「臺」替換為「台」。絕不做模糊比對。"""
    if not name:
        return ""
    s = "".join(name.split())
    return s.replace("臺", "台")


def get_station_name(stop: dict[str, Any]) -> str:
    """從 StopTimes 元素取得繁體中文站名。"""
    st_name = stop.get("StationName")
    if isinstance(st_name, dict):
        return st_name.get("Zh_tw", "")
    return str(st_name or "")


class TDXClient:
    """真實存取 TDX API 的用戶端，具備 Token 快取與 API 回應快取。"""

    AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
    BASE_URL = "https://tdx.transportdata.tw/api/basic"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache_dir: Path | None = None,
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.cache_dir = default_cache_dir(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # 確保 .cache 目錄有 .gitignore
        gi = self.cache_dir / ".gitignore"
        if not gi.exists():
            gi.write_text("*\n", encoding="utf-8")

    def _load_credentials(self) -> tuple[str, str]:
        if self.client_id and self.client_secret:
            return self.client_id, self.client_secret

        # 1. 環境變數
        cid = os.environ.get("TDX_CLIENT_ID")
        csec = os.environ.get("TDX_CLIENT_SECRET")
        if cid and csec:
            return cid, csec

        # 2. TRAVEL_SECRETS 指定的檔案
        secrets_env = os.environ.get("TRAVEL_SECRETS")
        if secrets_env:
            p = Path(secrets_env)
            if p.exists():
                cid, csec = self._parse_env_file(p)
                if cid and csec:
                    return cid, csec

        raise RuntimeError("TDX 金鑰未設定（環境變數 TDX_CLIENT_ID / TDX_CLIENT_SECRET，或 --secrets-file／TRAVEL_SECRETS 指的檔案）")

    @staticmethod
    def _parse_env_file(path: Path) -> tuple[str | None, str | None]:
        cid, csec = None, None
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k == "TDX_CLIENT_ID":
                        cid = v
                    elif k == "TDX_CLIENT_SECRET":
                        csec = v
        except Exception:
            pass
        return cid, csec

    def get_token(self) -> str:
        """取得 TDX OAuth2 Access Token，快取至過期前 5 分鐘。"""
        token_file = self.cache_dir / "token.json"
        now = time.time()

        if token_file.exists():
            try:
                cached = json.loads(token_file.read_text(encoding="utf-8"))
                if cached.get("expires_at", 0) > now:
                    return cached["access_token"]
            except Exception:
                pass

        cid, csec = self._load_credentials()
        resp = requests.post(
            self.AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": cid,
                "client_secret": csec,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"TDX 認證失敗 HTTP {resp.status_code}: {resp.text}")

        data = resp.json()
        access_token = data["access_token"]
        expires_in = int(data.get("expires_in", 86400))
        expires_at = now + expires_in - 300  # 過期前 5 分鐘失效

        try:
            token_file.write_text(
                json.dumps({"access_token": access_token, "expires_at": expires_at}),
                encoding="utf-8",
            )
        except Exception:
            pass

        return access_token

    def get_daily_timetable(self, train_no: str, date: str) -> object:
        """查詢台鐵當日或指定日車次時刻表。"""
        train_no_str = str(train_no).strip()
        date_str = str(date).strip()

        # 檢查磁碟快取 (§9: 當日 1 小時，指定日 24 小時)
        today_str = time.strftime("%Y-%m-%d")
        ttl = 3600 if date_str == today_str else 86400

        train_cache_dir = self.cache_dir / "train"
        train_cache_dir.mkdir(parents=True, exist_ok=True)
        cache_key = f"{train_no_str}_{date_str}"
        cache_file = train_cache_dir / f"{hashlib.sha1(cache_key.encode('utf-8')).hexdigest()}.json"

        now = time.time()
        if cache_file.exists():
            try:
                cached_data = json.loads(cache_file.read_text(encoding="utf-8"))
                if now - cached_data.get("fetched_at", 0) < ttl:
                    return cached_data["payload"]
            except Exception:
                pass

        token = self.get_token()
        if date_str == today_str:
            endpoint = f"/v2/Rail/TRA/DailyTimetable/Today/TrainNo/{train_no_str}?$format=JSON"
        else:
            endpoint = f"/v2/Rail/TRA/DailyTimetable/TrainNo/{train_no_str}/TrainDate/{date_str}?$format=JSON"

        url = f"{self.BASE_URL}{endpoint}"
        resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)

        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text}")

        data = resp.json()

        # 若回傳的是合法時刻清單（list），寫入磁碟快取
        if isinstance(data, list):
            try:
                cache_file.write_text(
                    json.dumps({"fetched_at": now, "payload": data}, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass

        return data


def verify_train_claim(claim: Claim, timetable: dict[str, Any]) -> list[Finding]:
    """查核 claim:train。逐項檢查到底，所有不符項皆產出 finding。"""
    daily_info = timetable.get("DailyTrainInfo", {})
    stop_times = timetable.get("StopTimes", [])
    train_no = claim.args.get("no", "")
    findings: list[Finding] = []

    # 1. 停駛判定
    if daily_info.get("SuspendedFlag") == 1:
        return [
            Finding(
                line=claim.line,
                check="train",
                severity=claim.severity,
                verdict=Verdict.CONTRADICTED,
                asserted=train_no,
                actual="停駛",
                source="TDX DailyTimetable",
                message=f"車次 {train_no} 當日停駛",
            )
        ]

    # 2. 比對發車時間 dep
    if "dep" in claim.args:
        claim_dep = claim.args["dep"]
        if "from" in claim.args:
            norm_from = norm_station(claim.args["from"])
            from_stop = None
            for s in stop_times:
                if norm_station(get_station_name(s)) == norm_from:
                    from_stop = s
                    break
            if not from_stop:
                findings.append(
                    Finding(
                        line=claim.line,
                        check="train",
                        severity=claim.severity,
                        verdict=Verdict.CONTRADICTED,
                        asserted=claim.args["from"],
                        actual=None,
                        source="TDX DailyTimetable",
                        message=f"車次 {train_no} 未經過起點站 {claim.args['from']}",
                    )
                )
            else:
                actual_dep = from_stop.get("DepartureTime")
                if actual_dep and claim_dep != actual_dep:
                    findings.append(
                        Finding(
                            line=claim.line,
                            check="train",
                            severity=claim.severity,
                            verdict=Verdict.CONTRADICTED,
                            asserted=claim_dep,
                            actual=actual_dep,
                            source="TDX DailyTimetable",
                            message=f"車次 {train_no} 發車時間不符：行程寫 {claim_dep}，實際為 {actual_dep}",
                        )
                    )
        else:
            actual_dep = stop_times[0].get("DepartureTime") if stop_times else None
            if actual_dep and claim_dep != actual_dep:
                findings.append(
                    Finding(
                        line=claim.line,
                        check="train",
                        severity=claim.severity,
                        verdict=Verdict.CONTRADICTED,
                        asserted=claim_dep,
                        actual=actual_dep,
                        source="TDX DailyTimetable",
                        message=f"車次 {train_no} 發車時間不符：行程寫 {claim_dep}，實際為 {actual_dep}",
                    )
                )

    # 3. 比對到達站 at 與抵達時間 arr
    if "at" in claim.args:
        at_station = claim.args["at"]
        norm_at = norm_station(at_station)
        target_stop = None
        for s in stop_times:
            if norm_station(get_station_name(s)) == norm_at:
                target_stop = s
                break

        if not target_stop:
            findings.append(
                Finding(
                    line=claim.line,
                    check="train",
                    severity=claim.severity,
                    verdict=Verdict.CONTRADICTED,
                    asserted=at_station,
                    actual=None,
                    source="TDX DailyTimetable",
                    message=f"車次 {train_no} 不停靠 {at_station}",
                )
            )
        else:
            if "arr" in claim.args:
                claim_arr = claim.args["arr"]
                actual_arr = target_stop.get("ArrivalTime")
                if claim_arr != actual_arr:
                    findings.append(
                        Finding(
                            line=claim.line,
                            check="train",
                            severity=claim.severity,
                            verdict=Verdict.CONTRADICTED,
                            asserted=claim_arr,
                            actual=actual_arr,
                            source="TDX DailyTimetable",
                            message=f"車次 {train_no} 抵達 {at_station} 時間不符：行程寫 {claim_arr}，實際為 {actual_arr}",
                        )
                    )
    elif "arr" in claim.args:
        # 沒有給 at 但給了 arr：比對終點站
        claim_arr = claim.args["arr"]
        actual_arr = stop_times[-1].get("ArrivalTime") if stop_times else None
        if actual_arr and claim_arr != actual_arr:
            findings.append(
                Finding(
                    line=claim.line,
                    check="train",
                    severity=claim.severity,
                    verdict=Verdict.CONTRADICTED,
                    asserted=claim_arr,
                    actual=actual_arr,
                    source="TDX DailyTimetable",
                    message=f"車次 {train_no} 終點抵達時間不符：行程寫 {claim_arr}，實際為 {actual_arr}",
                )
            )

    if findings:
        return findings

    return [
        Finding(
            line=claim.line,
            check="train",
            severity=claim.severity,
            verdict=Verdict.CONFIRMED,
            asserted=f"{train_no} 次",
            actual=f"{train_no} 次",
            source="TDX DailyTimetable",
            message=f"車次 {train_no} 時刻查證相符",
        )
    ]


def verify_stops_claim(claim: Claim, timetable: dict[str, Any]) -> list[Finding]:
    """查核 claim:stops。"""
    daily_info = timetable.get("DailyTrainInfo", {})
    stop_times = timetable.get("StopTimes", [])
    train_no = claim.args.get("no", "")
    must_stop = claim.args.get("must_stop", "")

    if daily_info.get("SuspendedFlag") == 1:
        return [
            Finding(
                line=claim.line,
                check="stops",
                severity=claim.severity,
                verdict=Verdict.CONTRADICTED,
                asserted=train_no,
                actual="停駛",
                source="TDX DailyTimetable",
                message=f"車次 {train_no} 當日停駛",
            )
        ]

    norm_target = norm_station(must_stop)
    found = any(norm_station(get_station_name(s)) == norm_target for s in stop_times)

    if found:
        return [
            Finding(
                line=claim.line,
                check="stops",
                severity=claim.severity,
                verdict=Verdict.CONFIRMED,
                asserted=must_stop,
                actual=must_stop,
                source="TDX DailyTimetable",
                message=f"車次 {train_no} 確認停靠 {must_stop}",
            )
        ]
    else:
        return [
            Finding(
                line=claim.line,
                check="stops",
                severity=claim.severity,
                verdict=Verdict.CONTRADICTED,
                asserted=must_stop,
                actual="不停靠",
                source="TDX DailyTimetable",
                message=f"車次 {train_no} 不停靠 {must_stop}",
            )
        ]


def evaluate_tdx_claim(
    claim: Claim,
    tdx_client: Any,
    timetable_cache: dict[tuple[str, str], tuple[Any, Exception | None]],
) -> list[Finding]:
    """評估單一 train 或 stops claim。"""
    # 檢查必要參數
    if claim.type == "train":
        if "no" not in claim.args or "date" not in claim.args:
            return [
                Finding(
                    line=claim.line,
                    check="train",
                    severity=claim.severity,
                    verdict=Verdict.UNVERIFIED,
                    reason="missing_args",
                    message="claim:train 缺少必要參數 (no, date)",
                )
            ]
    elif claim.type == "stops":
        if "no" not in claim.args or "date" not in claim.args or "must_stop" not in claim.args:
            return [
                Finding(
                    line=claim.line,
                    check="stops",
                    severity=claim.severity,
                    verdict=Verdict.UNVERIFIED,
                    reason="missing_args",
                    message="claim:stops 缺少必要參數 (no, date, must_stop)",
                )
            ]

    train_no = str(claim.args["no"]).strip()
    date_str = str(claim.args["date"]).strip()
    cache_key = (train_no, date_str)

    if cache_key in timetable_cache:
        body, exc = timetable_cache[cache_key]
    else:
        try:
            body = tdx_client.get_daily_timetable(train_no, date_str)
            exc = None
        except Exception as e:
            body = None
            exc = e
        timetable_cache[cache_key] = (body, exc)

    if exc is not None:
        return [
            Finding(
                line=claim.line,
                check=claim.type,
                severity=claim.severity,
                verdict=Verdict.UNVERIFIED,
                reason="tool_error",
                source="TDX DailyTimetable",
                message=f"TDX 呼叫失敗: {exc}",
            )
        ]

    # 陷阱 2：超速率限制時 HTTP 仍是 200，但 body 變成 {"message": "API rate limit exceeded"}
    if isinstance(body, dict):
        msg = body.get("message", str(body))
        return [
            Finding(
                line=claim.line,
                check=claim.type,
                severity=claim.severity,
                verdict=Verdict.UNVERIFIED,
                reason="tool_error",
                source="TDX DailyTimetable",
                message=f"TDX API 錯誤: {msg}",
            )
        ]

    if not isinstance(body, list):
        return [
            Finding(
                line=claim.line,
                check=claim.type,
                severity=claim.severity,
                verdict=Verdict.UNVERIFIED,
                reason="tool_error",
                source="TDX DailyTimetable",
                message=f"TDX 回傳非預期格式: {type(body)}",
            )
        ]

    # 真正空陣列才算查無此車次
    if len(body) == 0:
        return [
            Finding(
                line=claim.line,
                check=claim.type,
                severity=claim.severity,
                verdict=Verdict.CONTRADICTED,
                asserted=train_no,
                actual="查無此車次",
                source="TDX DailyTimetable",
                message=f"車次 {train_no} 查無時刻資料（車次不存在）",
            )
        ]

    timetable = body[0]
    if claim.type == "train":
        return verify_train_claim(claim, timetable)
    elif claim.type == "stops":
        return verify_stops_claim(claim, timetable)

    return [
        Finding(
            line=claim.line,
            check=claim.type,
            severity=claim.severity,
            verdict=Verdict.UNVERIFIED,
            reason="unknown_claim_type",
            message=f"未知 claim 型別: {claim.type}",
        )
    ]

