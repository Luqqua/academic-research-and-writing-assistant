"""Public statistics without a key (paper data fetch): Eurostat and the World Bank, through their official APIs.

Only the plugin fetches; an analysis script never goes online (its guard refuses the network). Each fetch stores
in 07_data/raw_data/:
  <name>.json         the answer of the service, unchanged
  <name>.csv          the same as a table (one row per value), for ps.load("<name>.csv")
  <name>.source.json  provider, dataset, query, address, time of retrieval, SHA-256 of both files, how to cite
Sent to the service: the dataset or indicator code and the filters (countries, years), nothing else.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
from typing import Dict, List, Optional, Tuple

from . import net
from .common import PaperError, Project, now_iso, sha256_bytes, write_text_atomic
from .i18n import t

EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
WORLDBANK = "https://api.worldbank.org/v2"
MAX_ROWS = 200_000
CODE = re.compile(r"^[A-Za-z0-9_.\-]{1,80}$")
NAME = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,60}$")


def _code(value: str, what: str) -> str:
    if not CODE.match(value or ""):
        raise PaperError(t("err.opendata_code", what=what, value=value))
    return value


# ---------------------------------------------------------------- Eurostat (JSON-stat 2.0)

def eurostat_url(dataset: str, filters: Dict[str, List[str]], since: str = "", until: str = "") -> str:
    params: List[Tuple[str, str]] = [("format", "JSON"), ("lang", "EN")]
    for dim, values in sorted(filters.items()):
        for v in values:
            params.append((_code(dim, "filter"), _code(v, "filter")))
    if since:
        params.append(("sinceTimePeriod", _code(since, "since")))
    if until:
        params.append(("untilTimePeriod", _code(until, "until")))
    return f"{EUROSTAT}/{_code(dataset, 'dataset')}?" + urllib.parse.urlencode(params)


def eurostat_rows(answer: dict) -> Tuple[List[str], List[List[str]]]:
    """JSON-stat to a long table: one column per dimension (code and label) and the value."""
    ids, sizes = answer.get("id") or [], answer.get("size") or []
    if not ids or len(ids) != len(sizes) or not isinstance(answer.get("value"), (dict, list)):
        raise PaperError(t("err.opendata_format", provider="Eurostat"))
    codes = []
    for dim in ids:
        cat = answer["dimension"][dim]["category"]
        index = cat.get("index") or {}
        order = sorted(index, key=index.get) if isinstance(index, dict) else list(index)
        labels = cat.get("label") or {}
        codes.append([(c, labels.get(c, c)) for c in order])
    values = answer["value"]
    items = values.items() if isinstance(values, dict) else enumerate(values)
    header = [h for dim in ids for h in (dim, f"{dim}_label")] + ["value"]
    rows = []
    for flat, value in items:
        if value is None:
            continue
        i, coords = int(flat), []
        for size in reversed(sizes):
            coords.append(i % size)
            i //= size
        coords.reverse()
        row = [x for d, c in enumerate(coords) for x in codes[d][c]]
        rows.append(row + [str(value)])
        if len(rows) > MAX_ROWS:
            raise PaperError(t("err.opendata_too_large", n=MAX_ROWS))
    return header, rows


# ---------------------------------------------------------------- World Bank (API v2)

def worldbank_url(indicator: str, countries: List[str], years: str = "") -> str:
    places = ";".join(_code(c, "country") for c in countries) or "all"
    params = {"format": "json", "per_page": "20000"}
    if years:
        if not re.fullmatch(r"\d{4}(:\d{4})?", years):
            raise PaperError(t("err.opendata_code", what="years", value=years))
        params["date"] = years
    return f"{WORLDBANK}/country/{places}/indicator/{_code(indicator, 'indicator')}?" + urllib.parse.urlencode(params)


def worldbank_rows(answer) -> Tuple[List[str], List[List[str]]]:
    if not isinstance(answer, list) or len(answer) < 2 or not isinstance(answer[1], list):
        message = answer[0].get("message") if isinstance(answer, list) and answer and isinstance(answer[0], dict) else None
        raise PaperError(t("err.opendata_format", provider="World Bank") + (f" ({message})" if message else ""))
    header = ["country", "country_label", "iso3", "year", "indicator", "indicator_label", "value"]
    rows = []
    for r in answer[1]:
        if r.get("value") is None:
            continue
        rows.append([r["country"]["id"], r["country"]["value"], r.get("countryiso3code", ""), r["date"],
                     r["indicator"]["id"], r["indicator"]["value"], str(r["value"])])
    rows.sort(key=lambda x: (x[0], x[3]))
    return header, rows


# ---------------------------------------------------------------- fetch and store

CITE = {"eurostat": "Source: Eurostat ({dataset}), retrieved {date}. Reuse allowed with acknowledgement.",
        "worldbank": "Source: World Bank, World Development Indicators ({dataset}), retrieved {date}. CC BY 4.0."}


def fetch(project: Project, provider: str, dataset: str, *, filters: Optional[Dict[str, List[str]]] = None,
          since: str = "", until: str = "", countries: Optional[List[str]] = None, years: str = "",
          name: str = "") -> dict:
    from . import data
    data.require_on(project)
    if provider == "eurostat":
        url = eurostat_url(dataset, filters or {}, since, until)
        convert = eurostat_rows
        query = {"filters": filters or {}, "since": since, "until": until}
    elif provider == "worldbank":
        url = worldbank_url(dataset, countries or [], years)
        convert = worldbank_rows
        query = {"countries": countries or [], "years": years}
    else:
        raise PaperError(t("err.opendata_provider", provider=provider))
    name = name or re.sub(r"[^a-z0-9_\-]", "_", f"{provider}_{dataset}".lower())
    if not NAME.match(name):
        raise PaperError(t("err.opendata_name", name=name))
    resp = net.request(url, headers={"Accept": "application/json"}, timeout=120, max_bytes=50 * 1024 * 1024)
    if not resp.ok:
        raise PaperError(t("err.opendata_fetch", provider=provider, msg=resp.message or resp.code))
    try:
        answer = json.loads(resp.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PaperError(t("err.opendata_format", provider=provider))
    if isinstance(answer, dict) and answer.get("error"):
        raise PaperError(t("err.opendata_fetch", provider=provider, msg=str(answer["error"])[:200]))
    header, rows = convert(answer)
    if not rows:
        raise PaperError(t("err.opendata_empty", provider=provider))
    folder = project.root / "07_data" / "raw_data"
    folder.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    csv_text = buf.getvalue()
    (folder / f"{name}.json").write_bytes(resp.body)
    write_text_atomic(folder / f"{name}.csv", csv_text)
    retrieved = now_iso()
    source = {"provider": provider, "dataset": dataset, "query": query, "url": url, "retrieved": retrieved,
              "sha256_answer": sha256_bytes(resp.body), "sha256_csv": sha256_bytes(csv_text.encode("utf-8")),
              "rows": len(rows), "files": [f"{name}.json", f"{name}.csv"],
              "cite": CITE[provider].format(dataset=dataset, date=retrieved[:10])}
    write_text_atomic(folder / f"{name}.source.json", json.dumps(source, ensure_ascii=False, indent=1) + "\n")
    source["key"] = _record_source(project, provider, dataset, answer, rows, query, retrieved, name)
    return {"file": f"07_data/raw_data/{name}.csv", "rows": len(rows), "columns": header, "source": source}


PUBLISHER = {"eurostat": ("Eurostat", "Eurostat", "https://ec.europa.eu/eurostat/databrowser/view/{dataset}/default/table",
                          "reuse allowed with acknowledgement"),
             "worldbank": ("World Bank", "WorldBank", "https://data.worldbank.org/indicator/{dataset}", "CC BY 4.0")}


def _record_source(project: Project, provider: str, dataset: str, answer, rows: List[List[str]], query: dict,
                   retrieved: str, name: str) -> str:
    """A fetched dataset is a data source of its own, recorded without asking: public statistics hold no details about
    persons. Fetched again under the same name, it keeps its key."""
    from . import datasources
    author, base, page, licence = PUBLISHER[provider]
    if provider == "eurostat":
        label = str(answer.get("label") or "") if isinstance(answer, dict) else ""
        filters = "; ".join(f"{k}={','.join(v)}" for k, v in sorted((query.get("filters") or {}).items()))
        filters = "; ".join(x for x in (filters, f"since {query['since']}" if query.get("since") else "",
                                        f"until {query['until']}" if query.get("until") else "") if x)
    else:
        label = rows[0][5] if rows and len(rows[0]) > 5 else ""
        filters = "; ".join(x for x in (f"countries {','.join(query.get('countries') or [])}"
                                        if query.get("countries") else "",
                                        f"years {query['years']}" if query.get("years") else "") if x)
    files = [f"{name}.json", f"{name}.csv"]
    key = next((k for k, r in datasources.all_sources(project).items() if set(r.get("files") or {}) == set(files)),
               None) or datasources.free_key(project, base + retrieved[:4])
    datasources.record(project, key, files, title=f"{label} ({dataset})" if label else dataset, author=author,
                       year=retrieved[:4], url=page.format(dataset=dataset), retrieved=retrieved[:10], filters=filters,
                       personal="no", user_input=None, license=licence, provider=provider)
    return key
