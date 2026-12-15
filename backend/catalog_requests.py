"""Local per-seller catalogue traffic. The existing sync lease serializes writers."""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone

from shop_sync import REQUEST_TIMEOUT, RISK_COOLDOWN_SECONDS, ShopSyncError, _circuit_until

HISTORY_FILE = "catalog_request_window.json"
GUANJIA_HISTORY = "guanjia_request_window.json"
WINDOWS = (1, 5, 30)
KINDS = ("profile", "listing", "detail")
# Local safeguards only. These are not claimed platform quotas.
DETAIL_LIMIT = 3
DETAIL_WINDOW = 300
DETAIL_SPACING = 10


def _events(raw, reference, now):
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("events"), list):
        raise ValueError("invalid catalogue request history")
    if data.get("seller") != reference:
        return []
    events = []
    for stamp, kind in data["events"]:
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or kind not in KINDS:
            raise ValueError("invalid catalogue request event")
        if stamp > now - WINDOWS[-1] * 60:
            events.append((stamp, kind))
    return events


def historical_product_limit(raw, reference, checked_at):
    """Correlate the old account-scoped audit even after the rolling window expired."""
    now = time.time()
    try:
        checked = datetime.fromisoformat(checked_at)
        if checked.tzinfo is None:
            return False
        end = checked.timestamp()
        events = _events(raw, reference, end)
        if not events:
            return False
        sent, kind = events[-1]
        # The old result time was truncated to whole seconds. A profile/login
        # check, unrelated request or still active cooldown is never excused.
        return (kind in ("detail", "listing") and 0 < sent
                and -1 < end - sent <= REQUEST_TIMEOUT
                and now >= max(end, sent) + RISK_COOLDOWN_SECONDS
                and now >= _circuit_until())
    except (TypeError, ValueError, OSError, OverflowError):
        return False


def window_counts(events, now):
    result = {}
    for minutes in WINDOWS:
        counts = dict.fromkeys(KINDS, 0)
        for stamp, kind in events:
            if stamp > now - minutes * 60:
                counts[kind] += 1
        result[str(minutes)] = {**counts, "total": sum(counts.values())}
    return result


def detail_wait(events, now):
    stamps = sorted(t for t, kind in events if kind == "detail" and t > now - DETAIL_WINDOW)
    if not stamps:
        return 0
    deadline = stamps[-1] + DETAIL_SPACING
    if len(stamps) >= DETAIL_LIMIT:
        deadline = max(deadline, stamps[-DETAIL_LIMIT] + DETAIL_WINDOW)
    return max(0, math.ceil(deadline - now))


def traffic_snapshot(raw, reference, *, guanjia=False):
    now = time.time()
    events = _events(raw, reference, now)
    return {"windows": window_counts(events, now), "detail_wait_seconds": 0 if guanjia else detail_wait(events, now),
            "as_of": datetime.fromtimestamp(now, timezone.utc).isoformat()}


class CatalogRequestLog:
    """Reserve at dispatch so failures count even if the snapshot isn't saved."""

    def __init__(self, progress, reference, raw, mode, *, guanjia=False):
        self.storage = progress.storage
        self.user_id, self.account_key = progress.user_id, progress.account_key
        self.ensure_current, self.requests = progress.ensure_current, progress.requests
        self.reference = reference
        self.context = {"job_id": progress.identity["job_id"], "account_id": progress.identity["account_id"],
                        "mode": mode}
        self.guanjia = guanjia
        if guanjia:
            self.context["provider"] = "guanjia"
        self.events = _events(raw, reference, time.time())
        self.started = time.monotonic()

    def send(self, kind):
        now = time.time()
        if kind == "detail" and not self.guanjia:
            wait = detail_wait(self.events, now)
            if wait:
                raise ShopSyncError("detail_cooldown", "本店详情查询正在本地冷却，请稍后手动继续", wait)
        self.ensure_current()
        self.events = [(t, k) for t, k in self.events if t > now - WINDOWS[-1] * 60]
        self.events.append((now, kind))
        self.storage.write_text(self.user_id, self.account_key, GUANJIA_HISTORY if self.guanjia else HISTORY_FILE,
            json.dumps({"version": 1, "seller": self.reference, "events": self.events}, separators=(",", ":")))
        return now, time.monotonic()

    def result(self, sent, kind, diagnostic, outcome):
        stamp, start = sent
        payload = {**self.context, "kind": kind, "sequence": self.requests["total"],
                   "sent_at": datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                   "duration_ms": round((time.monotonic() - start) * 1000),
                   "http_status": diagnostic.get("http_status"), "platform_code": diagnostic.get("platform_code"),
                   "outcome": outcome, "windows": window_counts(self.events, stamp)}
        previous = next((t for t, k in reversed(self.events[:-1]) if k == kind), None)
        if previous is not None:
            payload["same_kind_gap_ms"] = round((stamp - previous) * 1000)
        if outcome in {"risk_control", "verification_required", "risk_cooldown"}:
            payload["local_protection_seconds"] = max(0, math.ceil(_circuit_until() - time.time()))
        print("[catalog-request]", json.dumps(payload, separators=(",", ":")), flush=True)

    def summary(self, reason):
        now = time.time()
        return {**self.context, "stopped_reason": reason, "elapsed_ms": round((time.monotonic() - self.started) * 1000),
                "windows": window_counts(self.events, now), "detail_wait_seconds": 0 if self.guanjia else detail_wait(self.events, now)}
