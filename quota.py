"""Free fix quota and Pro fair use counters.

Unit: one fix is one photo. Five free photos per day, not five
listings, because one listing run can hold 10 photos and five free
listings would give away 50 photos a day.

Identity without accounts: the server sets a random browser cookie
and hashes it together with the IP address. Only the hash and counts
by UTC date are stored. No raw IP, email, filename, or image content
is kept here or in funnel counters.

Honest limits: counters live in memory. A Render restart or redeploy
resets the daily quota, so a user could get a fresh five after a
restart. Clearing cookies or changing IP with a VPN also resets the
identity. That abuse is accepted for v2 because the cost per fix is
our own CPU and the goal is first sales, not perfect enforcement.
Shared IP note: an office or household behind one IP with different
browsers gets separate cookies, so each browser keeps its own five,
because the cookie is part of the hash.

Pro fair use: 500 fixes per calendar month per Pro token, no daily
cap, batch size stays 10 photos per run. Free alone is about 150 a
month, so Pro mainly buys same day volume and batch days.
"""

import datetime
import hashlib
import os
import threading

FREE_PER_DAY = 5
PRO_MONTHLY_CAP = 500
PRO_PRICE_USD = "4.99"
RESET_NOTE = "midnight UTC"

_lock = threading.Lock()
_free_used = {}
_pro_used = {}
_today_override = None


def today():
    if _today_override is not None:
        return _today_override
    return datetime.datetime.now(datetime.timezone.utc).date()


def set_today_for_tests(value):
    global _today_override
    _today_override = value


def _salt():
    return (os.environ.get("QUOTA_SALT", "").strip()
            or os.environ.get("CREEM_API_KEY", "").strip()
            or "local-dev-salt")


def identity_hash(ip, cookie_value):
    raw = "%s|%s|%s" % (_salt(), ip or "", cookie_value or "")
    return hashlib.sha256(raw.encode()).hexdigest()


def _prune_locked():
    keep = today().isoformat()
    for key in [k for k in _free_used if k[0] != keep]:
        del _free_used[key]
    month = today().isoformat()[:7]
    for key in [k for k in _pro_used if k[0] != month]:
        del _pro_used[key]


def free_status(ident):
    with _lock:
        _prune_locked()
        used = _free_used.get((today().isoformat(), ident), 0)
    return {
        "limit": FREE_PER_DAY,
        "used": used,
        "remaining": max(0, FREE_PER_DAY - used),
        "resets": RESET_NOTE,
        "unit": "photos",
    }


def consume_free(ident, wanted):
    """Grant up to the remaining free fixes. Returns granted count."""
    with _lock:
        _prune_locked()
        key = (today().isoformat(), ident)
        used = _free_used.get(key, 0)
        granted = max(0, min(wanted, FREE_PER_DAY - used))
        if granted:
            _free_used[key] = used + granted
        return granted


def pro_key(jti):
    return hashlib.sha256(("%s|pro|%s" % (_salt(), jti)).encode()).hexdigest()


def pro_status(jti):
    with _lock:
        _prune_locked()
        used = _pro_used.get((today().isoformat()[:7], pro_key(jti)), 0)
    return {
        "limit": PRO_MONTHLY_CAP,
        "used": used,
        "remaining": max(0, PRO_MONTHLY_CAP - used),
        "unit": "photos per month",
    }


def consume_pro(jti, wanted):
    """All or nothing: a Pro run is granted in full or not at all, so
    a batch never half unlocks under Pro."""
    with _lock:
        _prune_locked()
        key = (today().isoformat()[:7], pro_key(jti))
        used = _pro_used.get(key, 0)
        if wanted > PRO_MONTHLY_CAP - used:
            return 0
        _pro_used[key] = used + wanted
        return wanted


def snapshot_for_tests():
    with _lock:
        return {
            "free": {"%s|%s" % k: v for k, v in _free_used.items()},
            "pro": {"%s|%s" % k: v for k, v in _pro_used.items()},
        }


def reset():
    with _lock:
        _free_used.clear()
        _pro_used.clear()
