"""Aggregate funnel counters for MainImage Pass.

Only counts are stored, grouped by UTC date and event name. No IP
address, email, filename, checkout id, or image content is recorded.

Persistence, honestly: counters live in memory and reset when the
process restarts. On Render free tier the filesystem is ephemeral, so
a file here would also vanish on restart or redeploy. Two mitigations
are built in and neither is magic:
  1. Every increment prints one aggregate line to stdout, which lands
     in the Render logs. Logs survive longer than the process and can
     be read back to rebuild daily totals.
  2. If FUNNEL_COUNTERS_PATH is set, counters are also written to that
     JSON file. Point it at a persistent disk if one is ever attached.
     Without a persistent disk the file is a convenience, not a record.

Read counts locally with:
  curl -H "X-Funnel-Token: $FUNNEL_ADMIN_TOKEN" \\
      http://127.0.0.1:8000/api/funnel-counts
The endpoint returns 404 when FUNNEL_ADMIN_TOKEN is not set, so it is
never open by accident in production.
"""

import datetime
import json
import os
import threading

EVENTS = (
    "page_view",
    "free_check",
    "preview_shown",
    "checkout_start",
    "payment_verified",
    "download",
    "free_fix_used",
    "quota_exhausted",
    "paid_unlock",
)

_lock = threading.Lock()
_counters = {}


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _path():
    return os.environ.get("FUNNEL_COUNTERS_PATH", "").strip()


def _save_locked():
    path = _path()
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_counters, fh, sort_keys=True)
        os.replace(tmp, path)
    except Exception:
        pass


def _load_locked():
    path = _path()
    if not path or _counters:
        return
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            for date, events in data.items():
                if isinstance(events, dict):
                    _counters[str(date)] = {
                        str(k): int(v) for k, v in events.items()
                        if k in EVENTS
                    }
    except Exception:
        pass


def record(event):
    """Increment one aggregate counter. Unknown events are ignored."""
    if event not in EVENTS:
        return None
    with _lock:
        _load_locked()
        day = _counters.setdefault(_today(), {})
        day[event] = day.get(event, 0) + 1
        count = day[event]
        _save_locked()
    print("FUNNEL %s %s %d" % (_today(), event, count), flush=True)
    return count


def snapshot():
    """Return a copy of all counters, oldest date first."""
    with _lock:
        _load_locked()
        return {date: dict(_counters[date]) for date in sorted(_counters)}


def reset():
    """Clear counters. Used by tests only."""
    with _lock:
        _counters.clear()
