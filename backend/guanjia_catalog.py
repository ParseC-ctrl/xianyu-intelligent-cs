"""Manual catalog scans. The multi-shop archive never enters a worker snapshot."""
from __future__ import annotations

import hashlib
import json
import re
import time

import guanjia_api as api
from account_storage import AccountStorageError
from catalog_sku import enrich_snapshot_skus, safe_image_url
from catalog_requests import CatalogRequestLog, GUANJIA_HISTORY
from catalog_sync import CatalogProgressWriter, catalog_sync_paused, report_progress
from shop_sync import ShopSyncError, extract_product_codes, SNAPSHOT_NAME


ARCHIVE = "guanjia_catalog.json"
PENDING = "guanjia_pending.json"
PAGE_SIZE = 100
VALID_FOR = 86400


def _require(ok):
    if not ok:
        raise ShopSyncError("guanjia_invalid", "闲管家数据缺失、归属冲突或分页变化，已停止本次同步")


def _id(value):
    _require(re.fullmatch(r"[1-9][0-9]{0,29}", str(value)))
    return str(value)


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def read(storage, user_id, key, scope, name=ARCHIVE):
    try:
        data = json.loads(storage.read_text(user_id, key, name))
    except AccountStorageError as exc:
        if isinstance(exc.__cause__, FileNotFoundError):
            return {}
        raise ShopSyncError("guanjia_storage", "无法读取本地商品资料") from None
    except ValueError:
        raise ShopSyncError("guanjia_storage", "本地商品资料格式异常") from None
    _require(isinstance(data, dict))
    if data.get("scope") != scope:
        return {}
    _require(data.get("version") == 1 and isinstance(data.get("records"), dict))
    return data


def items(records):
    for record in records.values():
        yield from record["products"]


def selected_ids(records, item_ids):
    by_item = {item["id"]: item["product_id"] for item in items(records)}
    if not item_ids or not set(item_ids) <= by_item.keys():
        raise ShopSyncError("guanjia_selection", "请从已同步的商品中选择要刷新的商品")
    return list(dict.fromkeys(by_item[i] for i in item_ids))


def _shops(call, previous, force):
    now = time.time()
    cached = previous.get("shops", {})
    if cached and not force and now < previous.get("shops_until", 0):
        return cached, previous["shops_until"]
    shops, until = {}, now + VALID_FOR
    rows = call("profile", {}).get("list")
    _require(isinstance(rows, list))
    for row in rows:
        _require(isinstance(row, dict))
        name = _text(row.get("user_name"), 128)
        _require(name and name not in shops)
        expires = row.get("authorize_expires")
        if row.get("is_valid") is False or (isinstance(expires, int) and 0 < expires <= now):
            continue
        if isinstance(expires, int) and expires > now:
            until = min(until, expires)
        identity = _text(row.get("user_identity"), 256)
        _require(identity)
        fingerprint = hashlib.sha256(identity.encode()).hexdigest()
        if name in cached:
            _require(cached[name]["identity"] == fingerprint)
        shops[name] = {"name": _text(row.get("user_nick") or row.get("shop_name"), 128) or name,
                       "identity": fingerprint}
    if api.target() not in shops:
        raise ShopSyncError("guanjia_authorization", "目标闲鱼会员名未匹配有效店铺，请检查授权")
    return shops, until


def _summary(row):
    _require(isinstance(row, dict))
    for key in ("price", "stock", "product_status", "update_time"):
        _require(type(row.get(key)) is int and (key == "product_status" or row[key] >= 0))
    return {key: row.get(key) for key in ("title", "product_status", "price", "stock", "sold",
                                         "online_time", "update_time")}


def _list(call, progress):
    result, total = {}, None
    for page in range(1, 101):
        response = call("listing", {"product_status": 22, "page_no": page, "page_size": PAGE_SIZE})
        count, rows = response.get("count"), response.get("list")
        _require(type(count) is int and 0 <= count <= 10000 and total in (None, count)
                 and response.get("page_no") == page and response.get("page_size") == PAGE_SIZE
                 and isinstance(rows, list) and len(rows) == min(PAGE_SIZE, count - len(result)))
        total = count
        for row in rows:
            summary = _summary(row)
            pid = _id(row.get("product_id"))
            _require(pid not in result and summary["product_status"] == 22)
            result[pid] = summary
        report_progress(progress, "listing", total=max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE),
                        completed=page, succeeded=page)
        if len(result) == total:
            return result
    _require(False)


def _status(summary, published, selected):
    code = summary["product_status"]
    if code in (23, 33) or published == 5:
        return "已售出"
    if code in (-1, 21, 31, 36) or published == 4 or selected == 2:
        return "已下架"
    if code == 22 and published == 3 and selected == 1 and summary["stock"] > 0:
        return "在售"
    return "待核实"


def _facts(summary):
    cents = summary["price"]
    return {"price": f"{cents // 100}.{cents % 100:02d}", "stock": summary["stock"]}


def _detail(pid, row, old, listed, shops):
    _require(isinstance(row, dict) and _id(row.get("product_id")) == pid)
    summary = _summary(row)
    stamp = _stamp()
    published = row.get("publish_status")
    links = row.get("publish_shop")
    _require(links is None or isinstance(links, list))
    if summary["product_status"] == 22:
        _require(links and type(published) is int)
    products = {}
    for link in links or []:
        _require(isinstance(link, dict) and type(link.get("status")) is int and link["status"] in (1, 2))
        name = _text(link.get("user_name"), 128)
        if link["status"] == 2:
            continue
        item_id = _id(link.get("item_id"))
        _require(name in shops and item_id not in products)
        title = _text(link.get("title") or row.get("title"), 512)
        desc = _text(link.get("content") or row.get("content"), 20000)
        images = link.get("images") or []
        _require(isinstance(images, list) and len(images) <= 100)
        urls = [safe_image_url(url) for url in images]
        status = _status(summary, published, link["status"])
        _require(title or status != "在售")
        products[item_id] = {
            "id": item_id, "product_id": pid, "shop": name, "source": "guanjia",
            "status": status, **_facts(summary), "title": title, "description": desc,
            "image_urls": urls, "image_url": next((u for u in urls if u), ""),
            "codes": extract_product_codes(title, desc), "description_source": "detail",
            "updated_at": stamp, "detail_synced_at": stamp, "detail_sync_status": "ready",
        }
    if summary["product_status"] == 22 and published == 3:
        _require(products)
    # A relisting can change the Xianyu item id. Retire the former link, never transfer its binding.
    for item in old.get("products", []):
        if item["id"] in products:
            _require(products[item["id"]]["shop"] == item["shop"])
        elif item["shop"] in shops:
            status = _status(summary, published, 2)
            products[item["id"]] = {**item, "status": status, "updated_at": stamp}
    in_list = bool(listed) and summary["product_status"] == 22
    return {"summary": listed if in_list else summary,
            "products": list(products.values()), "listed": in_list}


def _reuse(old, summary):
    before = old.get("summary")
    if not before or not old.get("listed") or not old["products"]:
        return None
    if before == summary:
        return old
    changed = {k for k in summary if before[k] != summary[k]}
    if (any(p["status"] == "在售" for p in old["products"]) and summary["stock"]
            and changed <= {"price", "sold", "stock", "update_time"} and changed - {"update_time"}):
        return {**old, "summary": summary,
                "products": [{**p, **_facts(summary), "updated_at": _stamp()} if p["status"] == "在售" else p
                             for p in old["products"]]}
    return None


def _enrich(db, storage, user_id, account, records, previous, check, progress, selected):
    from ai_customer_service import AIService
    from user_ai_connection import UserAIConnections
    from catalog_sku import needs_sku_check

    old = {p["id"]: p for p in items(previous) if p["shop"] == api.target()}
    candidates = [p for p in items(records) if p["shop"] == api.target() and p["status"] == "在售"
                  and (not selected or p["product_id"] in selected) and needs_sku_check(p, old.get(p["id"]))]
    if not candidates:
        return
    service = AIService(storage.root)
    service.user_connections = UserAIConnections(db, service)
    scope = (user_id, int(account["id"]), str(account["account_key"]))
    for start in range(0, len(candidates), 20):
        check()
        batch = candidates[start:start + 20]
        updated = enrich_snapshot_skus({"products": batch}, {"products": list(old.values())},
                                        service, scope, check, progress=progress)
        for item, new in zip(batch, updated["products"]):
            item.update(new)
        check()


def customer_snapshot(saved):
    """Only the configured seller's active listings may enter the AI context."""
    target = api.target()
    rows = [p for p in items(saved["records"]) if p["shop"] == target]
    active = [p for p in rows if p["status"] == "在售"]
    snapshot = {"version": 1, "source": "guanjia", "account_ref": api.target_reference(),
                "synced_at": saved["synced_at"], "list_synced_at": saved["list_synced_at"],
                "nickname": saved["shops"][target]["name"], "active_only": True, "truncated": False,
                "products": active, "product_count": len(active), "catalog_sync": saved["catalog_sync"],
                "inactive_item_ids": [p["id"] for p in rows if p["status"] != "在售"]}
    if len(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()) > 16 * 1024 * 1024:
        raise ShopSyncError("guanjia_storage", "客服商品资料超出本地快照上限，已保留原有数据")
    return snapshot


def apply_to_verified_login(storage, user_id, key, snapshot):
    """Project an existing local archive only after the platform confirmed the seller."""
    if not api.enabled() or not api.matches_account(snapshot):
        return snapshot
    try:
        saved = read(storage, user_id, key, api.catalog_scope())
        if not saved:
            return snapshot
        local = customer_snapshot(saved)
    except (ShopSyncError, KeyError, TypeError, ValueError, OSError):
        # Login remains available when the catalog needs attention.
        return snapshot
    return {**snapshot, **local, "nickname": snapshot["nickname"]}


def run(db, storage, user_id, account, payload, job_id, ensure):
    key = str(account["account_key"])
    scope = api.scope(account)
    if scope != payload.get("cookie_fingerprint"):
        raise ShopSyncError("guanjia_account", "商品来源已变化，请重新同步")
    previous = read(storage, user_id, key, scope)
    old = previous.get("records", {})
    pending = read(storage, user_id, key, scope, PENDING)
    resume = payload.get("continue_batch") and bool(pending)
    force = pending["refresh_all"] if resume else payload.get("refresh_all", False)
    item_ids = pending.get("item_ids") if resume else payload.get("item_ids")
    mode = "single" if item_ids else "full" if force else "incremental"
    selected = selected_ids(old, item_ids) if item_ids else None
    cached = pending.get("records", {}) if (resume or mode == "incremental") else {}
    identity = {"job_id": job_id, "account_id": int(account["id"]),
                "account_generation": int(account["generation"]), "cookie_fingerprint": scope}
    progress = CatalogProgressWriter(storage, user_id, key, identity, ensure)

    def check():
        ensure()
        if catalog_sync_paused(storage, user_id, key):
            raise ShopSyncError("catalog_paused", "商品同步已暂停")

    def save(name, value):
        ensure()
        storage.write_text(user_id, key, name, json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    try:
        history = storage.read_text(user_id, key, GUANJIA_HISTORY)
    except AccountStorageError as exc:
        if not isinstance(exc.__cause__, FileNotFoundError):
            raise ShopSyncError("guanjia_storage", "无法读取本地请求统计") from None
        history = ""
    progress.audit = CatalogRequestLog(progress, scope, history, mode, guanjia=True)
    call = api.Client(progress, check)
    base = {"version": 1, "scope": scope}
    completed = {}
    checkpoint = {**base, "records": completed, "refresh_all": force, "item_ids": item_ids}
    try:
        report_progress(progress, "listing", total=None)
        shops, until = _shops(call, pending if cached else previous, force and not resume)
        checkpoint.update(shops=shops, shops_until=until)
        listing = {} if selected else _list(call, progress)
        records = dict(old)
        requests = []
        if selected:
            requests = selected
        else:
            for pid, summary in listing.items():
                record = _reuse(cached.get(pid, {}), summary)
                if record is None and not force:
                    record = _reuse(old.get(pid, {}), summary)
                if record and all(p["shop"] in shops for p in record["products"]):
                    records[pid] = record
                    if pid in cached:
                        completed[pid] = record
                else:
                    requests.append(pid)
            for pid, record in old.items():
                if pid not in listing and (record["listed"] or any(
                        p["status"] in ("在售", "待核实") for p in record["products"])):
                    requests.append(pid)
        skipped = len(listing.keys() - set(requests))
        report_progress(progress, "details", total=len(requests), skipped=skipped)
        for idx, pid in enumerate(requests, 1):
            row = call("detail", {"product_id": int(pid)})
            links = row.get("publish_shop")
            if isinstance(links, list) and any(isinstance(s, dict) and s.get("status") == 1
                                               and _text(s.get("user_name"), 128) not in shops for s in links):
                shops, until = _shops(call, {"shops": shops}, True)
                checkpoint.update(shops=shops, shops_until=until)
            record = _detail(pid, row, old.get(pid, {}), listing.get(pid), shops)
            if selected:
                record["listed"] = record["summary"]["product_status"] == 22
            records[pid] = completed[pid] = record
            report_progress(progress, "details", total=len(requests), completed=idx, succeeded=idx, skipped=skipped)
        seen = set()
        for record in records.values():
            record["products"] = [p for p in record["products"] if p["shop"] in shops]
            for p in record["products"]:
                _require(p["id"] not in seen)
                seen.add(p["id"])
        check()
        _enrich(db, storage, user_id, account, records, old, check, progress, selected)
        check()
        stamp = _stamp()
        target_items = [p for p in items(records) if p["shop"] == api.target()]
        active = [p for p in target_items if p["status"] == "在售"]
        receipt = {"status": "ready", "mode": mode, "requests": progress.requests, "skipped": skipped,
                   "new_count": len(records.keys() - old.keys()), "full_review": bool(force),
                   "remaining_pending": sum(bool(p.get("sku_check_pending")) for p in active),
                   "active_count": sum(p["status"] == "在售" for p in items(records)),
                   "target_count": len(active)}
        saved = {**base, "shops": shops, "shops_until": until, "records": records, "catalog_sync": receipt,
                 "synced_at": stamp, "list_synced_at": previous.get("list_synced_at", "") if selected else stamp}
        # An archive alone must never establish a login. The first successful
        # verification will project these same records without any API scan.
        snapshot = customer_snapshot(saved) if api.matches_account(account) and account["last_verified_at"] else None
        report_progress(progress, "saving", total=1)
        check()
        save(ARCHIVE, saved)
        try:
            if snapshot is not None:
                save(SNAPSHOT_NAME, snapshot)
        except (OSError, AccountStorageError):
            save(ARCHIVE, previous)
            raise ShopSyncError("guanjia_storage", "客服商品快照保存失败，已保留原有数据") from None
        save(PENDING, {})
        db.update_shop_account_if_current(user_id, account["id"], account["generation"], last_sync_at=time.time())
        report_progress(progress, "saving", total=1, completed=1, succeeded=1)
        progress.finish("completed")
    except ShopSyncError as exc:
        paused = exc.code == "catalog_paused"
        if paused or completed:
            save(PENDING, checkpoint)
        progress.finish("paused" if paused else "failed", exc.code)
        if not paused:
            raise
