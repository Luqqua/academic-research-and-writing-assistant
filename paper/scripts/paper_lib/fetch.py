"""Download a PDF (freely accessible files only; never follows login pages, never bypasses a paywall or a block)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict

from . import net
from .common import sha256_bytes
from .i18n import t

MAX_PDF_BYTES = 60 * 1024 * 1024
UNKNOWN_HOST = net.UNKNOWN_HOST
# Seconds without any answer (connecting, or between two parts of the file). A timeout is not retried in the same
# run: the source stays open and the next check tries again (earlier: a mirror that never answered,
# three times 60 seconds, held a decision of the user).
PDF_TIMEOUT = 30


def fetch_pdf(url: str, dest: Path) -> Dict[str, object]:
    """Result: {status: ok|no_pdf|no_access|blocked|unreachable|broken|network_error, reason, url, bytes, sha256}."""
    if not re.match(r"https?://", url or "", re.I):
        return {"status": "no_pdf", "url": url, "reason": t("fetch.not_a_link")}   # never a network error
    resp = net.request(url, headers={"Accept": "application/pdf,*/*;q=0.8"}, timeout=PDF_TIMEOUT,
                       max_bytes=MAX_PDF_BYTES, retry_timeouts=False)
    if resp.code == 403 and ("cloudflare" in resp.headers.get("server", "").lower() or resp.headers.get("cf-ray")):
        return {"status": "blocked", "url": url, "reason": t("fetch.blocked")}
    if resp.code in (401, 402, 403, 405, 406, 451):       # the server refuses the plugin; trying again does not help
        return {"status": "no_access", "url": url, "reason": t("fetch.denied", code=resp.code), "code": resp.code}
    if "CERTIFICATE_VERIFY_FAILED" in (resp.message or ""):
        # the check is never switched off; a browser knows more certificates (e.g. LSE)
        return {"status": "blocked", "url": url, "reason": t("fetch.certificate")}
    if any(sign in (resp.message or "") for sign in UNKNOWN_HOST):
        return {"status": "unreachable", "url": url, "reason": t("fetch.unknown_host")}
    if resp.status == net.NOT_FOUND:
        return {"status": "no_pdf", "url": url, "reason": t("fetch.dead", code=resp.code)}
    if resp.status == net.NETWORK_ERROR:
        return {"status": "network_error", "url": url, "reason": resp.message or t("fetch.network")}
    body = resp.body
    start = body[:1024].lstrip()
    if not start.startswith(b"%PDF"):
        ctype = resp.headers.get("content-type", "")
        if "html" in ctype or start[:1] == b"<":
            return {"status": "no_access", "url": resp.url or url, "reason": t("fetch.webpage")}
        return {"status": "broken", "url": url, "reason": t("fetch.not_pdf", type=ctype or "?")}
    if b"%%EOF" not in body[-2048:]:
        return {"status": "broken", "url": url, "reason": t("fetch.incomplete")}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    return {"status": "ok", "reason": "", "url": resp.url or url, "bytes": len(body), "sha256": sha256_bytes(body)}
