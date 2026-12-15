#!/usr/bin/env python3
"""Synthetic application, HTTP transport, durable job and catalog. No live credentials."""
import base64
from contextlib import redirect_stdout
import io
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
temp = tempfile.TemporaryDirectory(dir="/private/tmp" if sys.platform == "darwin" else None)
run = Path(temp.name).resolve()
os.environ.update({"SAAS_ENV": "development", "SAAS_TESTING": "1", "SAAS_DB": str(run / "api.db"),
                   "SAAS_TENANTS_DIR": str(run / "tenants"), "SAAS_BOT_ROOT": str(run / "no-worker"),
                   "SAAS_AI_MASTER_KEY": base64.b64encode(b"x" * 32).decode(),
                   "SAAS_PUBLIC_ORIGIN": "http://testserver", "SAAS_TRUSTED_HOSTS": "testserver",
                   "SAAS_ALLOW_REGISTRATION": "1", "SAAS_KNOWLEDGE_ONLY": "1",
                   "SAAS_UPDATE_MAINTENANCE_FILE": str(run / "maintenance.json"),
                   "SAAS_CUSTOMER_SERVICE_ONLY": "1", "SAAS_DISABLE_UPSTREAM_UPDATES": "1",
                   "XIANYU_GUANJIA_APPID": "demo", "XIANYU_GUANJIA_AppSecret": "synthetic",
                   "XIANYU_GUANJIA_TARGET_USERNAME": "store0", "XIANYU_GUANJIA_TARGET_USER_ID": "900001"})
sys.path.insert(0, str(ROOT / "backend"))
from fastapi.testclient import TestClient
import app
import guanjia_api
import shop_sync
from job_consumer import JobConsumer
from ai_customer_service import AIServiceError

START = 10000000000000001
rows = {START + i: {"product_id": START + i, "product_status": 22, "title": f"模拟商品 {i}",
                    "stock": 1, "update_time": 1000, "online_time": 999, "outer_id": "IGNORE999-99",
                    "price": 12345, "sold": 0} for i in range(150)}
calls = []


class HTTP:
    status = 200
    error = False
    incomplete = False
    pause = False
    multi = False
    wrong_identity = False

    def __init__(self, host, timeout):
        assert host == "open.goofish.pro"

    def request(self, method, url, body, headers):
        assert method == "POST" and headers["Content-Type"] == "application/json"
        path = urlsplit(url)
        query = parse_qs(path.query)
        assert set(query) == {"appid", "sign", "timestamp"} and query["appid"] == ["demo"]
        digest = hashlib.md5(body).hexdigest()
        text = f"demo,{digest},{query['timestamp'][0]},synthetic"
        assert hashlib.md5(text.encode()).hexdigest() == query["sign"][0]
        self.path, self.body = path.path, json.loads(body)
        calls.append((self.path, self.body))

    def getresponse(self):
        return self

    def close(self):
        pass

    def read(self, limit):
        if self.error:
            return b'{"code":100001,"msg":"synthetic_do_not_leak"}'
        if self.path == "/api/open/user/authorize/list":
            assert self.body == {}
            data = {"list": [{"user_name": f"store{i}", "user_identity": f"identity{i}",
                              "user_nick": f"样例店铺 {i}", "is_valid": True} for i in range(3)]}
        elif self.path == "/api/open/product/list":
            page = self.body["page_no"]
            assert self.body == {"page_no": page, "page_size": 100, "product_status": 22}
            active = [r for r in rows.values() if r["product_status"] == 22]
            data = {"page_no": page, "page_size": 100, "count": len(active),
                    "list": active[(page-1)*100:page*100]}
            if page == 2 and self.incomplete:
                data["list"].pop()
        else:
            assert self.path == "/api/open/product/detail"
            pid = self.body["product_id"]
            i = pid - START
            assert self.body == {"product_id": pid}
            link = {"user_name": f"store{i % 3}", "status": 1, "item_id": 20000+i,
                    "title": f"样例鞋款 {i}", "content": f"测试鞋 TEST{1000+i}-01-42", "images": []}
            if i == 0:
                link["images"] = ["http://img.alicdn.com/demo.jpg"]
            data = {**rows[pid], "publish_status": 3, "publish_shop": [link]}
            if self.wrong_identity:
                data["product_id"] = pid + 1
            if self.multi and i == 0:
                data["publish_shop"].append({**link, "user_name": "store1", "item_id": 30000})
            if self.pause:
                app.write_secret(1, "catalog_sync_control.json", '{"version":1,"paused":true}', "default")
        return json.dumps({"code": 0, "data": data}).encode()


def main():
    headers = {"Origin": "http://testserver", "X-SaaS-Browser-Intent": "browser-write"}
    with (patch.object(app, "maintenance_active", return_value=False), patch.object(app, "start_services"),
          patch.object(guanjia_api.http.client, "HTTPSConnection", HTTP),
          patch.object(guanjia_api, "time", wraps=guanjia_api.time) as clock,
          patch.object(shop_sync, "_request", side_effect=AssertionError("legacy call")),
          patch.object(app.ai_service.__class__, "read_catalog_image",
                       return_value={"status": "clear", "codes": ["TEST1000-01"]}) as vision,
          patch.object(app, "_autostart_account_worker", side_effect=AssertionError("unexpected start")),
          TestClient(app.app) as client):
        clock.sleep.return_value = None
        creds = {"username": "catalog-admin", "password": "fixture-local-account"}
        assert client.post("/api/auth/register", json=creds, headers=headers).status_code == 200
        login = client.post("/api/auth/login", json=creds, headers=headers)
        client.cookies.set("xianyu_saas_session", login.cookies.get("xianyu_saas_session"), path="/")
        account = app.db.ensure_default_shop_account(1)
        worker = JobConsumer(db=app.db, maintenance_func=lambda: False)
        url = "/api/bot/catalog"

        def view():
            res = client.get(url)
            assert res.status_code == 200, res.text[:160]
            assert "synthetic" not in res.text and "IGNORE999" not in res.text
            return res.json()

        def post(body=None, action="sync"):
            return client.post(url + "/" + action, json=body or {}, headers=headers)

        def sync(counts, body=None, fail=False, action="sync"):
            calls.clear()
            res = post(body, action)
            assert res.status_code == 202, res.text[:180]
            job = res.json()["job"]["id"]
            if action == "sync":
                assert post(body).json()["job"]["id"] == job
            assert not calls
            with redirect_stdout(io.StringIO()) as logs:
                assert worker.run_once() == 1
            assert "synthetic" not in logs.getvalue() and "sign=" not in logs.getvalue()
            assert logs.getvalue().count("[catalog-request]") == sum(counts)
            print(f"job {job} profile/list/detail {counts}")
            row = app.db.get_job(job)
            assert row["status"] == ("dead_letter" if fail else "completed"), (row["status"], row["last_error"])
            assert "synthetic" not in row["payload_json"] + row["last_error"]
            progress = client.get(url + "/progress", params={"job_id": job}).json()["progress"]
            result = client.get(f"/api/bot/jobs/{job}")
            assert result.status_code == (503 if fail else 200), result.text[:120]
            assert "synthetic" not in result.text
            assert progress and tuple(progress["requests"][k] for k in ("profile", "listing", "detail")) == counts, progress
            assert len(calls) == sum(counts) == progress["requests"]["total"]
            return view()

        initial = view()
        assert initial["account_identity"] and not initial.get("setup_error")
        assert not app.read_secret(1, "cookies.txt", "default")
        first = sync((1, 2, 150))
        assert len(first["products"]) == 150
        assert not app.read_secret(1, "shop_snapshot.json", "default")
        assert not app.read_secret(1, "auth_status.json", "default")
        assert not client.get("/api/bot/status").json()["connected"]
        assert not app.db.get_shop_account(1, account_key="default")["account_ref"]
        calls.clear()
        ref = app.account_ref({"unb": "900001"})

        def verify(candidate, *, verify_only, previous_snapshot):
            assert verify_only and previous_snapshot is None
            return {"version": 1, "account_ref": ref, "nickname": "store0", "products": [],
                    "verification_requests": {"profile": 1}}

        with patch.object(app, "sync_shop", verify):
            app._run_shop_sync_inner(1, "unb=900001; _m_h5_tk=fixture_tail", True, account=account)
        assert not calls and len(app.load_verified_snapshot(1, "default")["products"]) == 50
        assert view()["account_identity"] == initial["account_identity"]
        assert view()["settings"]["manual_only"] and not calls
        app._catalog_schedule_once()
        assert not worker.run_once()
        try:
            shop_sync.sync_shop("unb=900001; _m_h5_tk=fixture_tail")
            raise AssertionError("legacy catalog should be disabled")
        except shop_sync.ShopSyncError as exc:
            assert exc.code == "guanjia_only"
        assert client.put(url + "/settings", json={"enabled": True, "interval_hours": 24},
                          headers=headers).status_code == 409
        # Simulate a verified login followed by one old product request
        # before switching providers. Reads must not mutate auth or start a job.
        account = app.db.get_shop_account(1, account_key="default")
        app._sync_account_state(1, "risk_control", account=account)
        app._clear_auth_status(1, "default")
        stamp = time.time() - 8100

        def record(at=stamp, seller=ref, kind="detail", code="risk_control"):
            checked = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")
            shop_sync.save_sync_state(1, code, checked_at=checked, account_ref_value=ref)
            app.write_secret(1, "catalog_request_window.json", json.dumps(
                {"version": 1, "seller": seller, "events": [[at, kind]]}), "default")

        def status():
            response = client.get("/api/bot/status")
            assert response.status_code == 200
            return response.json()

        for opts in ({"at": time.time()}, {"at": time.time()-300}, {"seller": "other"}, {"kind": "profile"}, {"code": "verification_required"}):
            record(**opts)
            current = status()
            assert not current["connected"] and current["auth_renewal"]["needs_verification"]
        record()
        with patch("catalog_requests._circuit_until", return_value=time.time()+60):
            assert not status()["connected"]
        with patch.dict(os.environ, {"XIANYU_GUANJIA_TARGET_USER_ID": "900002"}):
            assert not status()["connected"]
        for code in ("risk_control", "verification_required", "session_expired"):
            app.write_secret(1, "auth_status.json", json.dumps({"code": code, "needs_human": True}), "default")
            current = status()
            assert not current["connected"] and current["auth_renewal"]["failure_code"] == code
        assert len(sync((0, 2, 0))["products"]) == 150
        assert status()["auth_renewal"]["needs_scan"] and not status()["connected"]
        calls.clear()
        app._clear_auth_status(1, "default")
        current = status()
        assert current["previous_catalog_limit_at"] and current["connected"]
        assert current["account"]["status"] == "ready" and not current["account"]["last_error_code"]
        assert current["auth_renewal"]["failure_code"] == "ok" and not current["auth_renewal"]["last_success_at"]
        assert not current["running"] and not calls
        assert shop_sync.load_sync_state(1)["code"] == "risk_control"
        saved = app.db.get_shop_account(1, account_key="default")
        assert saved["last_error_code"] == "risk_control"
        assert app._shop_account_payload(saved, 1)["status"] == "ready"
        alerts = app._attention_payload(app.db.get_user_by_id(1), saved)["_items"]
        assert not any(a["kind"] == "shop_account" and a["error_code"] == "risk_control" for a in alerts)
        app.write_secret(1, "auth_status.json", json.dumps({
            "version": 2, "phase": "DEGRADED", "session": {"state": "VALID"}, "updated_at": time.time(),
            "code": "network_error", "failure_class": "TRANSIENT", "next_retry_at": time.time()+5}), "default")
        assert status()["auth_renewal"]["failure_code"] == "network_error"
        app.db.set_worker_desired(1, True, mode="rules_ai", account_id=account["id"])
        with patch.object(app, "_stop_account_worker_locked") as stop:
            app._catalog_runtime_protection_once()
            stop.assert_not_called()
        app.db.set_worker_desired(1, False, account_id=account["id"])
        app._clear_auth_status(1, "default")
        result = sync((0, 2, 0))
        assert status()["connected"] and status()["previous_catalog_limit_at"]
        assert len(result["shops"]) == 3 and len(result["products"]) == 150
        assert [s["id"] for s in result["shops"] if s["customer_service"]] == ["store0"]
        assert result["products"][0]["product_id"] == str(START)
        assert result["products"][0]["price"] == "123.45"
        assert result["products"][0]["code"] == "TEST1000-01", result["products"][0]
        assert result["products"][1]["knowledge_status"] == "archive"
        assert vision.call_count == 1
        snapshot = app.load_verified_snapshot(1, "default")
        assert len(snapshot["products"]) == 50 and all(p["shop"] == "store0" for p in snapshot["products"])
        assert "IGNORE999" not in json.dumps(snapshot)
        assert result["traffic"]["windows"]["1"]["detail"] == 150
        # A Cookie rotation changes neither the archive nor the auth cache.
        app.write_secret(1, "cookies.txt", "unb=900001; _m_h5_tk=new_tail", "default")
        assert view()["account_identity"] == result["account_identity"]
        assert view()["products"] == result["products"]
        assert post({"item_ids": ["29999"]}).status_code >= 400
        sync((0, 2, 0))
        assert vision.call_count == 1
        rows[START]["price"] += 100
        rows[START]["update_time"] += 1
        rows[START+1]["outer_id"] = "IGNORE999-01"
        assert sync((0, 2, 0))["products"][0]["price"] == "124.45"
        rows[START+1]["update_time"] += 1
        sync((0, 2, 1))
        HTTP.multi = True
        assert len(sync((0, 0, 1), {"item_ids": ["20000"]})["products"]) == 151
        assert calls[0][1] == {"product_id": START}
        rows[START]["product_status"] = 33
        rows[START+1]["product_status"] = 31
        result = sync((0, 2, 2))
        assert result["catalog_sync"]["active_count"] == 148
        snapshot = app.load_verified_snapshot(1, "default")
        assert snapshot["product_count"] == 49 and snapshot["inactive_item_ids"] == ["20000"]
        try:
            app.ai_service._effective_reply_inputs((1, account["id"], "default"), item_id="20000",
                item_context={"id": "20000", "title": "旧商品卡片"}, store_config_override=None,
                knowledge_override=None, require_enabled=False, allow_sandbox_defaults=True, tolerant_item=True)
            raise AssertionError("retired item must not be reactivated from chat context")
        except AIServiceError as exc:
            assert exc.code == "item_not_found"
        assert {p["status"] for p in result["products"]} == {"已售出", "已下架", "在售"}
        sync((0, 2, 0))
        before = view()
        HTTP.incomplete = True
        failed = sync((0, 2, 0), fail=True)
        assert failed["products"] == before["products"] and failed["synced_at"] == before["synced_at"]
        HTTP.incomplete = False
        HTTP.error = True
        failed = sync((0, 1, 0), fail=True)
        assert failed["catalog_sync"] == before["catalog_sync"] and failed["products"] == before["products"]
        assert failed["traffic"]["windows"]["30"]["total"] == before["traffic"]["windows"]["30"]["total"] + 3
        HTTP.error = False
        HTTP.pause = True
        assert sync((1, 2, 1), {"refresh_all": True})["paused"]
        HTTP.pause = False
        assert not sync((0, 2, 147), action="resume")["paused"]
        sync((1, 2, 148), {"refresh_all": True})
        rows[START+150] = {**rows[START+2], "product_id": START+150}
        assert sync((0, 2, 1))["catalog_sync"]["new_count"] == 1
        HTTP.wrong_identity = True
        failed = sync((0, 0, 1), {"item_ids": ["20150"]}, fail=True)
        assert failed["catalog_sync"]["target_count"] == 50
        HTTP.wrong_identity = False
        with patch("guanjia_catalog.time", wraps=guanjia_api.time) as tomorrow:
            tomorrow.time.return_value = guanjia_api.time.time() + 86401
            sync((1, 2, 0))
        with patch.dict(os.environ, {"XIANYU_GUANJIA_APPID": "rotated"}):
            assert not view()["products"]
        with patch.dict(os.environ, {"XIANYU_GUANJIA_AppSecret": ""}):
            assert view()["setup_error"] and post().status_code >= 400
        with patch.dict(os.environ, {"XIANYU_GUANJIA_TARGET_USER_ID": "900002"}):
            assert view()["products"] == [] and post().status_code >= 400
        # An explicit disconnect removes chat credentials only. Rebuilding
        # the archive must not forge a session or unpause the worker.
        assert client.delete("/api/bot/accounts/default", headers=headers).status_code == 200
        assert not status()["connected"] and not app.read_secret(1, "cookies.txt", "default")
        assert sync((0, 2, 0))["products"] and not status()["connected"]
        assert not app.read_secret(1, "shop_snapshot.json", "default")
    temp.cleanup()
    print("Guanjia catalog contract passed")


if __name__ == "__main__":
    main()
