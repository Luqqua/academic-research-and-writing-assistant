"""HTTP for registers and downloads: timeout, few retries, cache, clear error classes.

Ground rule: a network error (timeout, no connection, 429, 5xx) is never the same as "not found".
Only a definite answer of the server (404, 410) yields NOT_FOUND.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from . import __version__
from .common import PLUGIN_ROOT, plugin_data_dir, sha256_text
from .i18n import t

OK = "ok"
NOT_FOUND = "not_found"
NETWORK_ERROR = "network_error"

TIMEOUT = 25
RETRIES = 2                    # additional attempts after the first
BACKOFF = (2.0, 5.0)           # wait before attempt 2 and 3 (seconds)
CACHE_DAYS = 30
MAX_JSON_BYTES = 20 * 1024 * 1024


@dataclass
class Response:
    status: str                      # ok, not_found, network_error
    code: Optional[int] = None       # HTTP status, if any
    body: bytes = b""
    headers: Dict[str, str] = field(default_factory=dict)
    url: str = ""                    # final address after redirects
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == OK

    def json(self):
        return json.loads(self.body.decode("utf-8"))

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


# Transport: (method, url, headers, timeout, max_bytes) -> (code, headers, body, final url).
# Raises OSError/URLError on connection errors. Replaced by a fake in tests.
Transport = Callable[[str, str, Dict[str, str], float, int], Tuple[int, Dict[str, str], bytes, str]]

# Python from python.org ships without root certificates on macOS (unless "Install Certificates.command"
# was run). Then the system certificates are loaded.
CA_FALLBACKS = ("/etc/ssl/cert.pem", "/usr/local/etc/openssl@3/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem",
                "/etc/ssl/certs/ca-certificates.crt")
_ssl_context: Optional[ssl.SSLContext] = None


def ssl_context() -> ssl.SSLContext:
    global _ssl_context
    if _ssl_context is None:
        ctx = ssl.create_default_context()
        if ctx.cert_store_stats().get("x509_ca", 0) == 0:
            for cafile in (os.environ.get("SSL_CERT_FILE", ""),) + CA_FALLBACKS:
                if cafile and os.path.isfile(cafile):
                    try:
                        ctx.load_verify_locations(cafile=cafile)
                        break
                    except (OSError, ssl.SSLError):
                        continue
        _ssl_context = ctx
    return _ssl_context


def tls_status() -> str:
    count = ssl_context().cert_store_stats().get("x509_ca", 0)
    return t("net.tls_ok", n=count) if count else t("net.tls_missing")


_LOCAL_NAMES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")


def public_address(url: str) -> bool:
    """http(s) to a host that is not this computer or a local network by its name or number (earlier:
    a pdf_url from a register's metadata could point to http://127.0.0.1/...)."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme.lower() not in ("http", "https") or not host:
        return False
    if host == "localhost" or host.endswith(_LOCAL_NAMES):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def _resolves_public(url: str, strict: bool = False) -> bool:
    """strict: a failed lookup is raised, so that it is not repeated by urlopen (e.g. an unknown
    host costs 30 seconds per lookup on macOS)."""
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        if strict:
            raise
        return True                                   # urlopen reports the error itself
    return all(ipaddress.ip_address(str(i[4][0]).split("%")[0]).is_global for i in infos)


UNKNOWN_HOST = ("nodename nor servname", "Name or service not known", "getaddrinfo failed",
                "Temporary failure in name resolution")


def _unknown_host(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, socket.gaierror) or any(sign in str(reason) for sign in UNKNOWN_HOST)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to a public http(s) address and never takes a key (Authorization) to another host
    (the CORE key goes only to CORE)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public_address(newurl) or not _resolves_public(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect to a non-public address refused", headers, fp)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            for name in [h for h in list(new.headers) if h.lower() == "authorization"]:
                del new.headers[name]
            new.unredirected_hdrs.pop("Authorization", None)
        return new


def _urllib_transport(method: str, url: str, headers: Dict[str, str], timeout: float,
                      max_bytes: int) -> Tuple[int, Dict[str, str], bytes, str]:
    try:
        public = _resolves_public(url, strict=True)
    except OSError as exc:
        raise urllib.error.URLError(exc)              # one lookup only; the name is unknown or DNS is down
    if not public:
        raise urllib.error.URLError(t("net.internal_address"))
    req = urllib.request.Request(url, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()), _SafeRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(max_bytes + 1) if method != "HEAD" else b""
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, body, resp.geturl()
    except urllib.error.HTTPError as exc:
        body = exc.read(64 * 1024) if exc.fp else b""
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, body, url


_transport: Transport = _urllib_transport
_sleep: Callable[[float], None] = time.sleep


def set_transport(transport: Optional[Transport], sleep: Optional[Callable[[float], None]] = None) -> None:
    """For tests: replace the transport (and waiting); None restores the real one."""
    global _transport, _sleep
    _transport = transport or _urllib_transport
    _sleep = sleep or time.sleep


def _plugin_name() -> str:
    """The plugin's name from its manifest, so that a rename touches one place."""
    try:
        return json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["name"]
    except (OSError, ValueError, KeyError):
        return "paper"


def user_agent(mailto: str = "") -> str:
    agent = f"{_plugin_name()}-plugin/{__version__} (Claude Code plugin for academic papers)"
    return f"{agent}; mailto:{mailto}" if mailto else agent


def _without_contact(url: str) -> str:
    """The contact address (mailto=) and keys (api_key=) never go into cache files or cache keys (earlier: the OpenAlex
    key stood in plain text in the cache)."""
    return re.sub(r"([?&])(?:mailto|api_key)=[^&]*&?", r"\1", url).rstrip("?&")


def _cache_file(url: str) -> Optional[Path]:
    data = plugin_data_dir()
    return data / "cache" / "http" / (sha256_text(_without_contact(url))[:40] + ".json") if data else None


def _cache_get(url: str) -> Optional[Response]:
    path = _cache_file(url)
    if path is None or not path.is_file() or time.time() - path.stat().st_mtime > CACHE_DAYS * 86400:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return Response(data["status"], data.get("code"), data.get("body", "").encode("utf-8"), {}, data.get("url", url))


def _cache_put(url: str, resp: Response) -> None:
    path = _cache_file(url)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"status": resp.status, "code": resp.code, "url": _without_contact(resp.url),
                                    "body": resp.body.decode("utf-8", errors="replace")}), encoding="utf-8")
    except OSError:
        pass


def classify(code: int) -> str:
    if 200 <= code < 300:
        return OK
    if code in (404, 410):
        return NOT_FOUND
    return NETWORK_ERROR


def online() -> bool:
    """Can names be resolved at all? Tells a server that is gone from a computer without internet."""
    try:
        socket.getaddrinfo("doi.org", 443)
        return True
    except OSError:
        return False


def clean_url(url: str) -> str:
    """Spaces, control characters and non-ASCII letters in an address are percent-escaped (earlier:
    a publisher's address '...?filename=LAND GRABBING AND FOOD.pdf' crashed the check of 140 hits at number 105).
    An address that is plain ASCII already stays as it is."""
    if re.fullmatch(r"[\x21-\x7e]+", url or ""):
        return url
    parts = urllib.parse.urlsplit((url or "").strip())
    host = parts.netloc
    try:
        host.encode("ascii")
    except UnicodeEncodeError:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            pass
    safe = "/%:@!$&'()*+,;=~"
    return urllib.parse.urlunsplit((parts.scheme, host, urllib.parse.quote(parts.path, safe=safe),
                                    urllib.parse.quote(parts.query, safe=safe + "?"),
                                    urllib.parse.quote(parts.fragment, safe=safe + "?")))


MAX_RETRY_AFTER = 30         # seconds; a longer "Retry-After" is returned at once


def retry_after(headers: Dict[str, str]) -> float:
    """Seconds the service asks to wait (header Retry-After as a number; 0 if absent or a date)."""
    try:
        return float((headers or {}).get("retry-after", "0"))
    except (TypeError, ValueError):
        return 0.0


def request(url: str, *, method: str = "GET", headers: Optional[Dict[str, str]] = None, mailto: str = "",
            timeout: float = TIMEOUT, max_bytes: int = MAX_JSON_BYTES, cache: bool = False,
            truncate: bool = False, retry_timeouts: bool = True) -> Response:
    """One retrieval with retries on network errors, 429 and 5xx. An unknown host is never retried: its name does
    not come back within seconds. retry_timeouts=False: a timeout is answered at once (PDF downloads; e.g. two dead
    mirrors of one source held a decision for over four minutes)."""
    if cache:
        cached = _cache_get(url)
        if cached is not None:
            return cached
    hdrs = {"User-Agent": user_agent(mailto), "Accept": "*/*"}
    hdrs.update(headers or {})
    last = Response(NETWORK_ERROR, message=t("net.no_attempt"))
    send_url = clean_url(url)
    if not public_address(send_url):
        return Response(NETWORK_ERROR, None, b"", {}, url, t("net.internal_address"))     # never this computer
    for attempt in range(RETRIES + 1):
        if attempt:
            _sleep(BACKOFF[min(attempt - 1, len(BACKOFF) - 1)])
        try:
            code, rhdrs, body, final = _transport(method, send_url, hdrs, timeout, max_bytes)
        except (http.client.InvalidURL, UnicodeError, ValueError):
            return Response(NETWORK_ERROR, None, b"", {}, url, t("net.bad_address"))     # no retry helps
        except (socket.timeout, TimeoutError):
            last = Response(NETWORK_ERROR, message=t("net.timeout"))
            if not retry_timeouts:
                return last
            continue
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):   # urlopen wraps a timeout while connecting
                last = Response(NETWORK_ERROR, message=t("net.timeout"))
                if not retry_timeouts:
                    return last
                continue
            last = Response(NETWORK_ERROR, message=t("net.no_connection", reason=reason))
            if _unknown_host(exc):
                return last
            continue
        if len(body) > max_bytes and truncate:
            body = body[:max_bytes]
        elif len(body) > max_bytes:
            return Response(NETWORK_ERROR, code, b"", rhdrs, final, t("net.too_large", mb=max_bytes // (1024 * 1024)))
        status = classify(code)
        resp = Response(status, code, body, rhdrs, final, "" if status == OK else f"HTTP {code}")
        if status == NETWORK_ERROR and (code == 429 or code >= 500):
            last = resp
            if code == 429 and retry_after(rhdrs) > MAX_RETRY_AFTER:
                return resp          # a budget used up for hours (OpenAlex: 9,000 s): waiting seconds does not help
            continue
        if cache and status in (OK, NOT_FOUND):
            _cache_put(url, resp)
        return resp
    return last


def get_json(url: str, *, mailto: str = "", cache: bool = True) -> Tuple[Response, Optional[object]]:
    """Retrieval with JSON decoding. Unreadable JSON counts as a network error (e.g. an error page)."""
    resp = request(url, headers={"Accept": "application/json"}, mailto=mailto, cache=cache)
    if not resp.ok:
        return resp, None
    try:
        return resp, resp.json()
    except (ValueError, UnicodeDecodeError):
        return Response(NETWORK_ERROR, resp.code, resp.body, resp.headers, resp.url, t("net.invalid_json")), None


def check_url(url: str) -> Tuple[str, str]:
    """Reachability of a link: (ok|redirect|dead|unclear, hint). Never supports a claim."""
    resp = request(url, method="HEAD", timeout=15)
    if resp.code in (405, 403, 501) or resp.status == NETWORK_ERROR:
        resp = request(url, method="GET", timeout=15, max_bytes=256 * 1024, truncate=True)
    if resp.status == NOT_FOUND:
        return "dead", f"HTTP {resp.code}"
    if resp.status == NETWORK_ERROR:
        return "unclear", resp.message
    if resp.url and resp.url.rstrip("/") != url.rstrip("/"):
        return "redirect", resp.url
    return "ok", ""
