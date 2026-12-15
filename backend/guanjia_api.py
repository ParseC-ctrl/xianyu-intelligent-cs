"""Read-only, server-side client for the three XianGuanJia catalog endpoints."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import time
from urllib.parse import urlencode

from shop_sync import ShopSyncError, account_ref


def enabled():
    return (os.getenv("XIANYU_CATALOG_SOURCE", "").lower() == "guanjia"
            or any(key.startswith("XIANYU_GUANJIA_") for key in os.environ))


def target():
    return os.getenv("XIANYU_GUANJIA_TARGET_USERNAME", "").strip()


def matches_account(account):
    uid = os.getenv("XIANYU_GUANJIA_TARGET_USER_ID", "").strip()
    return bool(re.fullmatch(r"[0-9]{1,30}", uid) and target()
                and account["account_ref"] == account_ref({"unb": uid}))


def _credentials():
    appid = os.getenv("XIANYU_GUANJIA_APPID", "").strip()
    secret = next((os.environ[k].strip() for k in (
        "XIANYU_GUANJIA_AppSecret", "XIANYU_GUANJIA_APPSECRET", "XIANYU_GUANJIA_APP_SECRET"
    ) if os.getenv(k, "").strip()), "")
    if not appid or not secret or not target() or not os.getenv("XIANYU_GUANJIA_TARGET_USER_ID"):
        raise ShopSyncError("guanjia_config", "请配置闲管家应用凭据、目标店铺会员名和会员 ID")
    return appid, secret


def scope(account):
    appid, _ = _credentials()
    if not matches_account(account):
        raise ShopSyncError("guanjia_account", "请先切换并验证已配置的客服店铺账号")
    return hashlib.sha256(json.dumps([appid, target(), account["account_ref"]]).encode()).hexdigest()[:24]


ENDPOINTS = {"profile": "user/authorize/list", "listing": "product/list", "detail": "product/detail"}


class Client:
    def __init__(self, progress, check):
        self.counts, self.check, self.audit = progress.requests, check, progress.audit
        self.next_request = 0

    def __call__(self, kind, params):
        delay = self.next_request - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.check()
        appid, secret = _credentials()
        stamp = int(time.time())
        body = json.dumps(params, ensure_ascii=False, separators=(",", ":")).encode()
        digest = hashlib.md5(body).hexdigest()
        sign = hashlib.md5(f"{appid},{digest},{stamp},{secret}".encode()).hexdigest()
        query = urlencode({"appid": appid, "timestamp": stamp, "sign": sign})
        connection = http.client.HTTPSConnection("open.goofish.pro", timeout=15)
        sent = self.audit.send(kind)
        diagnostic, outcome = {}, "failed"
        self.next_request = time.monotonic() + 0.25
        self.counts[kind] += 1
        self.counts["total"] += 1
        try:
            connection.request("POST", f"/api/open/{ENDPOINTS[kind]}?{query}", body,
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            diagnostic["http_status"] = response.status
            if response.status != 200:
                raise ShopSyncError("guanjia_http", f"闲管家返回 HTTP {response.status}，已停止请求")
            raw = response.read(8_388_609)
            if len(raw) > 8_388_608:
                raise ValueError()
            result = json.loads(raw)
            if not isinstance(result, dict) or type(result.get("code")) is not int:
                raise ValueError()
            diagnostic["platform_code"] = result["code"]
            if result["code"] != 0:
                raise ShopSyncError("guanjia_api", f"闲管家请求失败，错误码 {result['code']}，请核对授权与额度")
            if not isinstance(result.get("data"), dict):
                raise ValueError()
            outcome = "success"
            return result["data"]
        except ShopSyncError as exc:
            outcome = exc.code
            raise
        except (http.client.HTTPException, OSError, ValueError, RecursionError):
            outcome = "guanjia_response"
            # URLs contain a signature. Never propagate a transport exception or remote message.
            raise ShopSyncError("guanjia_response", "闲管家连接失败或返回格式异常，已停止请求") from None
        finally:
            connection.close()
            self.audit.result(sent, kind, diagnostic, outcome)
