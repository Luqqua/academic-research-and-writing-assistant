"""PDF -> Markdown with page markers, printed page numbers, readability (stage 1 of the readability check).

Needs pypdfium2 (PDFium, BSD/Apache licence; in the plugin's .venv). All thresholds are at the top and tested
against test files.

Page markers in the Markdown:  <!-- PDF page 3 | printed 347 -->
                              <!-- PDF page 4 | printed 348 | blocked: garbled text -->
"""

from __future__ import annotations

import ctypes
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .common import PaperError, now_iso, write_text_atomic
from .i18n import t
from .textnorm import family_key, normalize_loose

# header/footer zone (share of the page height)
ZONE = 0.09
# a line in that zone is running text if it continues a column: type size within this share, left edge within this
# many line heights of the line before it
ZONE_SIZE_TOLERANCE = 0.2
ZONE_INDENT = 2.0
# a lone number this close to the top or bottom edge is a page number candidate
NEAR_ZONE = 0.20
# line numbers: at least this many bare numbers in the left margin of a page
LINE_NUMBER_MIN = 15
# page mapping: share of content pages with a recognised, consecutive page number
PAGE_COVERAGE_MIN = 0.90
# page quality
GARBAGE_BAD, GARBAGE_MEDIUM = 0.02, 0.005
WORDLIKE_BAD, WORDLIKE_MEDIUM = 0.60, 0.80
FUNCWORD_BAD, FUNCWORD_MEDIUM = 0.05, 0.12
MIN_TOKENS_FOR_RATIOS = 50
EMPTY_CHARS = 40
# document: share of poor or medium content pages
DOC_BAD_MAX_FOR_GOOD, DOC_MEDIUM_MAX_FOR_GOOD = 0.10, 0.20
DOC_BAD_MAX_FOR_MEDIUM = 0.25
SCAN_SHARE = 0.5
# pages with little running text (a figure, a table of numbers) are blocked instead of lowering the readability of
# the whole document, unless they are more than this share of the content pages
FIGURE_MAX_SHARE = 0.5
# lines, rows and columns from the characters (gaps in units of the line height)
COLUMN_GAP = 2.0          # a horizontal gap this wide inside a line separates two columns
NEW_LINE_SHIFT = 0.1      # a character whose middle lies this far above or below the line starts a new line
PARAGRAPH_OVERLAP = 0.5   # pieces of one paragraph may overlap this much vertically
BLOCK_GAP = 0.8           # a vertical gap this large between two lines starts a new paragraph
COLUMN_TEXT = 0.25        # running text in a column: the line covers this share of the page width
CHANNEL_CROSSING = 0.05   # a gutter is crossed by at most this share of the lines (or 2)
WIDE_LINE = 0.6           # a line across this share of the width separates bands (not part of a column)
TWO_COLUMN_SHARE = 0.2    # two columns of running text: this share of the rows (at least 3) has text on both sides

FUNCTION_WORDS = set("""
der die das und in zu den von mit sich des auf für ist im dem nicht ein eine als auch es an werden aus er hat dass
sie nach wird bei einer um am sind noch wie einem über einen so zum war haben nur oder aber vor zur bis mehr durch
man sein wurde sei kann diese dieser dieses wenn wir können ob zwischen sowie damit jedoch
the of and to in a is that for it as was with be by on not he this are or at from which an have has but their
its they been were more can also than these such between may other into would there only however both
le la les des et un une du en est que dans pour sur pas au par el los las del y que en un una es por con para
""".split())
_ROMAN = re.compile(r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I)


def require_pdfium():
    try:
        import pypdfium2
        return pypdfium2
    except ImportError:
        raise PaperError(t("err.pdf_reader_missing"))


# ---------------------------------------------------------------- read a page

def _is_garbage(c: str) -> bool:
    o = ord(c)
    return c == "�" or 0xE000 <= o <= 0xF8FF or (unicodedata.category(c) == "Cc" and c not in "\n\t\r")


def page_quality(text: str) -> Tuple[str, str]:
    """(good|medium|poor|empty, reason)."""
    stripped = text.strip()
    if len(stripped) < EMPTY_CHARS:
        return "empty", t("pdf.no_text")
    garbage = sum(1 for c in stripped if _is_garbage(c)) / len(stripped)
    tokens = re.findall(r"[^\W\d_]{2,}", stripped)
    if garbage > GARBAGE_BAD:
        return "poor", t("pdf.broken_chars")
    if not tokens:
        return "medium", t("pdf.only_numbers")
    wordlike = sum(1 for tok in tokens if re.search(r"[aeiouyäöüàéèóú]", tok, re.I)) / len(tokens)
    func = sum(1 for tok in tokens if tok.lower() in FUNCTION_WORDS) / len(tokens)
    if len(tokens) >= 30 and wordlike < WORDLIKE_BAD:
        return "poor", t("pdf.garbled_words")
    if len(tokens) >= MIN_TOKENS_FOR_RATIOS and func < FUNCWORD_BAD:
        return "poor", t("pdf.garbled_common")
    if garbage > GARBAGE_MEDIUM:
        return "medium", t("pdf.some_broken_chars")
    if len(tokens) < 30:
        return "medium", t("pdf.little_text")
    if wordlike < WORDLIKE_MEDIUM or (len(tokens) >= MIN_TOKENS_FOR_RATIOS and func < FUNCWORD_MEDIUM):
        return "medium", t("pdf.partly_unreadable")
    return "good", ""


def _number_candidates(text: str) -> Tuple[List[int], List[str]]:
    """Possible page numbers in a header/footer line: (arabic, roman)."""
    text = text.strip()
    arabic, roman = [], []
    if re.fullmatch(r"\d{1,4}", text):
        return [int(text)], []
    if _ROMAN.match(text) and len(text) <= 6:
        return [], [text.lower()]
    for m in (re.match(r"^(\d{1,4})\b", text), re.search(r"\b(\d{1,4})$", text)):
        if m:
            n = int(m.group(1))
            if not 1900 <= n <= 2099:
                arabic.append(n)
    m = re.search(r"(?:page|seite|s\.|p\.)\s*(\d{1,4})", text, re.I)
    if m:
        arabic.append(int(m.group(1)))
    return arabic, roman


def _order_blocks(blocks: List[tuple], width: float, gutter: Optional[float] = None) -> List[tuple]:
    """Reading order in two-column layouts: bands between full-width blocks, left before right within a band.
    The columns meet at the gutter (found by _gutter), otherwise at the middle of the page."""
    mid, tol = _divide(width, gutter)
    blocks = sorted(blocks, key=lambda b: (round(b[1], 1), b[0]))
    ordered: List[tuple] = []
    band_left: List[tuple] = []
    band_right: List[tuple] = []

    def flush():
        ordered.extend(sorted(band_left, key=lambda b: b[1]))
        ordered.extend(sorted(band_right, key=lambda b: b[1]))
        band_left.clear()
        band_right.clear()

    for b in blocks:
        x0, x1 = b[0], b[2]
        if x1 <= mid + tol:
            band_left.append(b)
        elif x0 >= mid - tol:
            band_right.append(b)
        else:
            flush()
            ordered.append(b)
    flush()
    return ordered


def _to_view(page):
    """Function (x, y in PDF space) -> (x, y) from the top left of the page as it is shown, and the shown size."""
    left, bottom, right, top = page.get_cropbox()
    w, h = right - left, top - bottom
    rot = page.get_rotation() % 360
    if rot == 90:
        return (lambda x, y: (y - bottom, x - left)), h, w
    if rot == 180:
        return (lambda x, y: (w - (x - left), y - bottom)), w, h
    if rot == 270:
        return (lambda x, y: (h - (y - bottom), w - (x - left))), h, w
    return (lambda x, y: (x - left, h - (y - bottom))), w, h


def page_lines(page, raw) -> Tuple[float, float, List[dict]]:
    """(width, height, lines) of a page; a line is {text, bbox (x0, y0, x1, y1) from the top left}, in the order of
    the PDF. PDFium gives characters with boxes; a line ends at its line breaks, at a jump up or down and at a gap
    as wide as a column gutter."""
    view, width, height = _to_view(page)
    textpage = page.get_textpage()
    lines: List[dict] = []
    chars: List[str] = []
    box: List[float] = []                  # x0, y0, x1, y1 of the current line
    last_x1 = None
    rect = raw.FS_RECTF()

    def flush():
        nonlocal chars, box, last_x1
        text = "".join(chars)
        if text.strip() and box:
            lines.append({"text": text, "bbox": tuple(box)})
        chars, box, last_x1 = [], [], None

    try:
        tp = textpage.raw
        for i in range(raw.FPDFText_CountChars(tp)):
            code = raw.FPDFText_GetUnicode(tp, i)
            if code in (10, 13):
                flush()
                continue
            if code == 0:
                continue
            char = "-" if code in (2, 0xFFFE) else chr(code)        # PDFium's mark for a hyphen at a line end
            if raw.FPDFText_IsGenerated(tp, i) == 1 or char.isspace():
                if chars and not chars[-1].isspace():
                    chars.append(" ")
                continue
            if not raw.FPDFText_GetLooseCharBox(tp, i, ctypes.byref(rect)):
                chars.append(char)
                continue
            (ax, ay), (bx, by) = view(rect.left, rect.top), view(rect.right, rect.bottom)
            cx0, cx1, cy0, cy1 = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
            if box:
                lh = max(box[3] - box[1], cy1 - cy0, 1.0)
                centre = (cy0 + cy1) / 2
                if centre < box[1] - NEW_LINE_SHIFT * lh or centre > box[3] + NEW_LINE_SHIFT * lh or \
                        (last_x1 is not None and cx0 - last_x1 > COLUMN_GAP * lh):
                    flush()
            if box:
                box = [min(box[0], cx0), min(box[1], cy0), max(box[2], cx1), max(box[3], cy1)]
            else:
                box = [cx0, cy0, cx1, cy1]
            chars.append(char)
            last_x1 = cx1
        flush()
    finally:
        textpage.close()
    return width, height, lines


def _divide(width: float, gutter: Optional[float]) -> Tuple[float, float]:
    """(x where the two columns meet, tolerance)."""
    return (width / 2, width * 0.04) if gutter is None else (gutter, width * 0.01)


def _gutter(lines: List[dict], width: float) -> Optional[float]:
    """x of the free channel between two columns (or a margin column and the text): the middle of the widest
    stretch between 15 and 85 percent of the width that the fewest lines cross; None if no stretch is nearly free.
    Lines across most of the width (titles, captions, single-column text) separate bands and do not count."""
    narrow = [ln for ln in lines if ln["bbox"][2] - ln["bbox"][0] < WIDE_LINE * width]
    if not narrow:
        return None
    need = max(2, 0.1 * len(narrow))          # a channel has lines on both sides, it is not the page margin
    xs, crossing = [], []
    for k in range(281):
        x = width * (0.15 + 0.7 * k / 280)
        if min(sum(1 for ln in narrow if ln["bbox"][2] <= x), sum(1 for ln in narrow if ln["bbox"][0] >= x)) >= need:
            xs.append(x)
            crossing.append(sum(1 for ln in narrow if ln["bbox"][0] < x - 1 and ln["bbox"][2] > x + 1))
    if not xs:
        return None
    low = min(crossing)
    if low > max(2, CHANNEL_CROSSING * len(narrow)):
        return None
    best, run = (0, 0), None
    for k, c in enumerate(crossing + [low + 1]):
        if c == low and run is None:
            run = k
        elif c != low and run is not None:
            if k - run > best[1] - best[0]:
                best = (run, k)
            run = None
    return (xs[best[0]] + xs[best[1] - 1]) / 2


def _rows(lines: List[dict]) -> List[List[dict]]:
    """Lines that stand side by side (table cells, the two halves of a two-column page) form a row, left to
    right; rows from top to bottom. A line belongs to a row if each one's middle lies within the other's height
    (measured on the row's first line, so that a tall formula does not swallow the next line)."""
    rows: List[List[dict]] = []
    for line in sorted(lines, key=lambda ln: ((ln["bbox"][1] + ln["bbox"][3]) / 2, ln["bbox"][0])):
        y0, y1 = line["bbox"][1], line["bbox"][3]
        if rows:
            r0, r1 = rows[-1][0]["bbox"][1], rows[-1][0]["bbox"][3]
            if r0 <= (y0 + y1) / 2 <= r1 and y0 <= (r0 + r1) / 2 <= y1:
                rows[-1].append(line)
                continue
        rows.append([line])
    return [sorted(row, key=lambda ln: ln["bbox"][0]) for row in rows]


def _piece(lines: List[dict]) -> tuple:
    return (min(ln["bbox"][0] for ln in lines), min(ln["bbox"][1] for ln in lines),
            max(ln["bbox"][2] for ln in lines), max(ln["bbox"][3] for ln in lines),
            " ".join(ln["text"].strip() for ln in lines))


def _aligned(left: List[dict], right: List[dict]) -> bool:
    """Both halves of a row share baseline and type size (a table row, or two columns set on one grid)."""
    a, b = left[0]["bbox"], right[0]["bbox"]
    ha, hb = a[3] - a[1], b[3] - b[1]
    h = max(ha, hb, 1.0)
    return abs((a[1] + a[3]) / 2 - (b[1] + b[3]) / 2) <= 0.15 * h and abs(ha - hb) <= 0.1 * h


def _split_rows(lines: List[dict], width: float) -> Tuple[List[List[dict]], list, bool, Optional[float]]:
    """(rows, each row as (left, right, aligned) split at the gutter or None, whether the page itself has two
    columns of running text: at least 3 rows and a share of TWO_COLUMN_SHARE with text on both sides, gutter)."""
    rows = _rows(lines)
    gutter = _gutter(lines, width) if lines else None
    if gutter is None:
        return rows, [None] * len(rows), False, None
    mid, tol = _divide(width, gutter)
    splits, text_rows = [], 0
    for row in rows:
        left = [ln for ln in row if ln["bbox"][2] <= mid + tol]
        right = [ln for ln in row if ln["bbox"][0] >= mid - tol and ln not in left]
        if left and right and len(left) + len(right) == len(row):
            splits.append((left, right, _aligned(left, right)))
            if min(sum(ln["bbox"][2] - ln["bbox"][0] for ln in side) for side in (left, right)) >= COLUMN_TEXT * width:
                text_rows += 1
        else:
            splits.append(None)
    return rows, splits, text_rows >= max(3, TWO_COLUMN_SHARE * len(rows)), gutter


def _pieces(rows: List[List[dict]], splits: list, two_columns: bool) -> List[tuple]:
    """Rows as pieces (x0, y0, x1, y1, text). A row is split at the gutter if the page has two columns of running
    text, or if its halves do not share a baseline (a margin column beside the text); otherwise it stays whole,
    so that a table keeps its rows."""
    pieces: List[tuple] = []
    for row, split in zip(rows, splits):
        if split and (two_columns or not split[2]):
            pieces += [_piece(split[0]), _piece(split[1])]
        else:
            pieces.append(_piece(row))
    return pieces


def _join(pieces: List[tuple], width: float, gutter: Optional[float] = None) -> str:
    """Pieces in reading order to text: a line break inside a paragraph, a blank line between paragraphs."""
    mid, tol = _divide(width, gutter)

    def side(b):
        return "left" if b[2] <= mid + tol else "right" if b[0] >= mid - tol else "full"

    out: List[str] = []
    prev = None
    for b in pieces:
        if prev is not None:
            lh = max(prev[3] - prev[1], b[3] - b[1], 1.0)
            same = side(prev) == side(b) or "full" in (side(prev), side(b)) and abs(b[0] - prev[0]) < lh
            out.append("\n" if same and -PARAGRAPH_OVERLAP * lh <= b[1] - prev[3] <= BLOCK_GAP * lh else "\n\n")
        out.append(b[4])
        prev = b
    return "".join(out)


def _same_column(a: dict, b: dict) -> bool:
    """Two lines of one column of running text: the same type size, the same left edge (a paragraph indent allowed)
    and overlapping horizontally."""
    ax0, ay0, ax1, ay1 = a["bbox"]
    bx0, by0, bx1, by1 = b["bbox"]
    ha, hb = ay1 - ay0, by1 - by0
    if min(ha, hb) <= 0 or abs(ha - hb) > ZONE_SIZE_TOLERANCE * max(ha, hb):
        return False
    overlap = min(ax1, bx1) - max(ax0, bx0)
    return abs(ax0 - bx0) <= ZONE_INDENT * max(ha, hb) and overlap >= 0.5 * min(ax1 - ax0, bx1 - bx0)


def _running_text_in_zone(lines: List[dict], height: float) -> set:
    """Lines inside the header/footer zone that continue running text (ids): the last lines of a column reach into
    the footer zone, the first ones into the header zone (earlier: the bottom two or three lines of
    every column of a two-column journal page were dropped as a footer, sentences broke off at each column change
    and the reader judged the pages damaged). Such a line follows a line of the column outside the zone at the normal
    line spacing and in the same type size; a header or footer stands apart. A lone number never counts as text."""
    def zone(line, top):
        y0, y1 = line["bbox"][1], line["bbox"][3]
        return (y1 < height * ZONE) if top else (y0 > height * (1 - ZONE))

    def candidate(line):
        return len(line["text"].strip()) < 90 and not re.fullmatch(r"\s*[\divxlcdm]{1,6}\s*", line["text"], re.I)

    running: set = set()
    for top in (False, True):
        body = [ln for ln in lines if not zone(ln, top)]
        # footer zone from the top down (each admitted line carries the column on), header zone from the bottom up
        todo = sorted((ln for ln in lines if zone(ln, top) and candidate(ln)),
                      key=lambda ln: -ln["bbox"][1] if top else ln["bbox"][1])
        for line in todo:
            h = line["bbox"][3] - line["bbox"][1]
            for ref in body:
                gap = (ref["bbox"][1] - line["bbox"][3]) if top else (line["bbox"][1] - ref["bbox"][3])
                if -NEW_LINE_SHIFT * h <= gap <= BLOCK_GAP * h and _same_column(line, ref):
                    running.add(id(line))
                    body.append(line)
                    break
    return running


def read_page(page, raw) -> dict:
    """Lines, page numbers and markers of a page; the text follows in finish_page, once it is known whether the
    document is set in two columns."""
    width, height, lines = page_lines(page, raw)
    kept: List[dict] = []
    zone_lines: List[str] = []
    near_numbers: List[int] = []
    margin_numbers = 0
    running = _running_text_in_zone(lines, height)
    for line in lines:
        text = line["text"]
        x0, y0, x1, y1 = line["bbox"]
        in_zone = (y1 < height * ZONE or y0 > height * (1 - ZONE)) and len(text.strip()) < 90 \
            and id(line) not in running
        if re.fullmatch(r"\s*\d{1,3}\s*", text) and x1 < width * 0.12:
            margin_numbers += 1
            if in_zone:
                # Springer prints the page number of left pages at the left edge of the header (earlier: Mann/Bürgi
                # Bonanomi lost half of its page numbers as "line numbers")
                zone_lines.append(text)
            continue
        if in_zone:
            zone_lines.append(text)
            continue
        if re.fullmatch(r"\s*\d{1,4}\s*", text) and (y1 < height * NEAR_ZONE or y0 > height * (1 - NEAR_ZONE)):
            # a lone number a little above the footer (IIED report, below the footnotes): only a candidate,
            # the text stays; the vote over all pages decides whether it is a page number
            near_numbers.append(int(text))
        kept.append(line)
    rows, splits, two_columns, gutter = _split_rows(kept, width)
    arabic, roman = list(near_numbers), []
    for line in zone_lines:
        a, r = _number_candidates(line)
        arabic += a
        roman += r
    return {"width": width, "gutter": gutter, "rows": rows, "splits": splits, "two_columns": two_columns,
            "arabic": sorted(set(arabic)), "roman": roman, "line_numbers": margin_numbers >= LINE_NUMBER_MIN,
            "image": next(page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,)), None) is not None,
            "zones": "\n".join(zone_lines)}


def finish_page(page: dict, two_column_document: bool) -> dict:
    """Text and quality of a page from read_page. A page of a two-column document is split at the gutter wherever
    the gutter is free (also beside a figure); a page with its own two columns of running text anyway."""
    width, gutter, two_columns = page.pop("width"), page.pop("gutter"), page.pop("two_columns")
    pieces = _pieces(page.pop("rows"), page.pop("splits"), two_column_document or two_columns)
    text = _join(_order_blocks(pieces, width, gutter), width, gutter)
    quality, reason = page_quality(text)          # measured on the raw text: broken characters count
    if quality == "empty" and page["image"]:
        reason = t("pdf.image_only")
    figure = quality == "medium" and reason in (t("pdf.little_text"), t("pdf.only_numbers"))
    return dict(page, text=clean_text(text), zones=clean_text(page.get("zones", "")), quality=quality, reason=reason,
                figure=figure)


LIGATURE_DAMAGE_MIN = 3
_LIGATURE_DAMAGE = re.compile(r"\b[a-z]+I[a-z]+\b")     # "diIerent", "eIect": a printout loses ff and fi
_URL_TITLE = re.compile(r"^(https?://|[\w-]+(\.[\w-]+)+/)", re.I)
BROWSERS = ("safari", "chrome", "chromium", "firefox", "mozilla", "edg/", "skia/pdf")


def ligature_damage(text: str) -> int:
    return len(_LIGATURE_DAMAGE.findall(text))


def printout_signs(metadata: Dict[str, str]) -> bool:
    """A PDF a browser printed or exported instead of the publisher's file (earlier: Safari gave it
    the last name it had used, "Datenblatt...", as title the address, and its text lost columns and ligatures)."""
    made_by = f"{metadata.get('Creator', '')} {metadata.get('Producer', '')}".lower()
    return any(b in made_by for b in BROWSERS) or bool(_URL_TITLE.match(metadata.get("Title", "").strip()))


def clean_text(text: str) -> str:
    """Without control characters and private-use glyphs (e.g. \\x07 before every heading of
    a full text), which would break the search for verbatim quotes, and without lone surrogates, which PDFium
    returns for some glyphs and which cannot be written as UTF-8 (the conversion crashed on a real PDF)."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Co", "Cs"))


# ---------------------------------------------------------------- page mapping

def page_offset(pages: List[dict]) -> Tuple[Optional[int], float]:
    """(offset printed - PDF page, coverage). Content pages = not empty and from printed page 1 on; the first
    and the last page only count if a matching number is there (title pages often have none)."""
    votes: Counter = Counter()
    for i, p in enumerate(pages, start=1):
        for n in p["arabic"]:
            votes[n - i] += 1
    if not votes:
        return None, 0.0
    offset, count = votes.most_common(1)[0]
    if count < 2 and len(pages) > 2:
        return None, 0.0
    # front matter before printed page 1 (cover, unnumbered pages) does not count
    content = [i for i, p in enumerate(pages, start=1) if p["quality"] != "empty" and i + offset >= 1]
    hit = {i for i, p in enumerate(pages, start=1) if (i + offset) in p["arabic"]}
    # up to three pages without a number in front of the first numbered one (two cover sheets and the article's first
    # page) never count against the mapping (e.g. two repository cover pages, mapping "unsure")
    lead = min(hit) - 1 if hit else 0
    front = set(range(1, lead + 1)) if lead <= 3 else {1}
    denom = [i for i in content if i in hit or (i not in front and i != len(pages))]
    coverage = len([i for i in denom if i in hit]) / len(denom) if denom else 0.0
    return offset, coverage


def _label(pdf_no: int, page: dict, offset: Optional[int]) -> str:
    if offset is not None and pdf_no + offset >= 1:
        return str(pdf_no + offset)
    if page["roman"]:
        return page["roman"][0]
    return "?"


# ---------------------------------------------------------------- document

def document_quality(pages: List[dict]) -> Tuple[str, str, List[int]]:
    """(good|medium|poor|scan, reason, blocked PDF pages)."""
    n = len(pages)
    if n == 0:
        return "poor", t("pdf.no_pages"), []
    empty_img = sum(1 for p in pages if p["quality"] == "empty" and p["image"])
    if empty_img / n >= SCAN_SHARE:
        return "scan", t("pdf.scan", n=empty_img, total=n), []
    content = [(i, p) for i, p in enumerate(pages, start=1) if p["quality"] != "empty"]
    if not content:
        return "poor", t("pdf.no_readable_text"), []
    # Figure and table pages (earlier: 6 full-page figures made a clean open-access article
    # "medium" and unusable) are blocked and left out of the shares, as long as running text dominates.
    figures = [i for i, p in content if p.get("figure")]
    if len(figures) > FIGURE_MAX_SHARE * len(content):
        figures = []
    text_pages = [(i, p) for i, p in content if i not in figures]
    bad = [i for i, p in text_pages if p["quality"] == "poor"]
    medium = [i for i, p in text_pages if p["quality"] == "medium"]
    share_bad, share_med = len(bad) / len(text_pages), len(medium) / len(text_pages)
    reasons = Counter(p["reason"] for _, p in content if p["quality"] in ("poor", "medium"))
    detail = "; ".join(f"{r} ({k}×)" for r, k in reasons.most_common(3))
    blocked = sorted(bad + figures)
    if share_bad > DOC_BAD_MAX_FOR_MEDIUM:
        return "poor", t("pdf.doc_poor", n=len(bad), total=len(content), detail=detail), blocked
    if share_bad > DOC_BAD_MAX_FOR_GOOD or share_med > DOC_MEDIUM_MAX_FOR_GOOD:
        return "medium", t("pdf.doc_medium", n=len(bad) + len(medium), total=len(content), detail=detail), blocked
    return "good", (t("pdf.doc_good_blocked", n=len(blocked), detail=detail) if blocked else ""), blocked


def _spread(items: list, n: int) -> list:
    """At most n items spread over the list (the evidence is only shown to the user, a few pages are enough)."""
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]


def convert(pdf_path: Path, md_path: Path, label: str = "", offset_override: Optional[int] = None) -> dict:
    """Converts a PDF and returns the check data (without the full text)."""
    pdfium = require_pdfium()
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except pdfium.PdfiumError as exc:
        if exc.err_code == pdfium.raw.FPDF_ERR_PASSWORD:
            return {"ok": False, "reason": t("pdf.password")}
        return {"ok": False, "reason": t("pdf.cannot_open", error=exc.__class__.__name__)}
    except Exception as exc:
        return {"ok": False, "reason": t("pdf.cannot_open", error=exc.__class__.__name__)}
    try:
        pages = []
        printout = printout_signs(doc.get_metadata_dict())
        for i in range(len(doc)):
            page = doc[i]
            try:
                pages.append(read_page(page, pdfium.raw))
            finally:
                page.close()
    finally:
        doc.close()
    with_rows = [p for p in pages if len(p["rows"]) >= 10]
    two_column_document = bool(with_rows) and sum(p["two_columns"] for p in with_rows) >= 0.5 * len(with_rows)
    pages = [finish_page(p, two_column_document) for p in pages]
    offset, coverage = page_offset(pages)
    auto_offset = offset
    # the pages on which the automatic mapping rests: what the user is shown to confirm it (decisions.pages_help)
    evidence = [{"pdf": i, "printed": i + auto_offset} for i, p in enumerate(pages, start=1)
                if auto_offset is not None and (i + auto_offset) in p["arabic"]]
    if offset_override is not None:
        offset, coverage = offset_override, 1.0
    quality, reason, blocked = document_quality(pages)
    labels = [_label(i, p, offset) for i, p in enumerate(pages, start=1)]
    out = [f"<!-- paper: full text {label}, created {now_iso()}, {len(pages)} PDF pages, page offset "
           f"{offset if offset is not None else 'unknown'} -->", ""]
    for i, (p, lab) in enumerate(zip(pages, labels), start=1):
        lock = f" | blocked: {p['reason']}" if i in blocked else ""
        out += [f"<!-- PDF page {i} | printed {lab}{lock} -->", "", p["text"].strip(), ""]
    write_text_atomic(md_path, "\n".join(out))
    arabic_labels = [int(lab) for lab in labels if lab.isdigit()]
    return {
        "ok": True,
        "pdf_pages": len(pages),
        "page_offset": offset,
        "page_coverage": round(coverage, 3),
        "page_auto": {"offset": auto_offset, "evidence": _spread(evidence, 6)},
        # the PDF pages that print their own number: a cover sheet in front prints none
        "numbered": [e["pdf"] for e in evidence],
        "page_mapping_ok": offset is not None and coverage >= PAGE_COVERAGE_MIN,
        "first_page": min(arabic_labels) if arabic_labels else None,
        "last_page": max(arabic_labels) if arabic_labels else None,
        "readability": quality,
        "readability_reason": reason,
        "blocked_pages": blocked,
        "printout": printout or sum(ligature_damage(p["text"]) for p in pages) >= LIGATURE_DAMAGE_MIN,
        "line_numbers": sum(1 for p in pages if p["line_numbers"]) >= max(1, len(pages) // 3),
        "page_quality": [{"pdf": i, "printed": lab, "quality": p["quality"], "reason": p["reason"]}
                         for i, (p, lab) in enumerate(zip(pages, labels), start=1)],
        "text_start": "\n".join(p["text"] for p in pages[:2])[:12000],
        "header_text": "\n".join(p["zones"] for p in pages[:3])[:4000],
    }


# ---------------------------------------------------------------- checks on the text

def title_in_text(title: str, text: str) -> bool:
    words = [w for w in normalize_loose(title).split() if len(w) >= 4]
    if not words:
        return True
    hay = normalize_loose(text)
    return sum(1 for w in words if w in hay) / len(words) >= 0.7


def author_in_text(family: str, text: str) -> bool:
    key = family_key(family)
    return bool(key) and re.search(r"\b" + re.escape(key) + r"\b", normalize_loose(text)) is not None


# ---------------------------------------------------------------- read Markdown with page markers

MARKER = re.compile(r"<!-- PDF page (\d+) \| printed ([^|>]+?)(?: \| blocked: ([^>]*?))? -->")


def split_pages(md_text: str) -> List[Dict[str, object]]:
    """[{pdf, printed, blocked, text}] from a converted file."""
    pages = []
    matches = list(MARKER.finditer(md_text))
    for k, m in enumerate(matches):
        end = matches[k + 1].start() if k + 1 < len(matches) else len(md_text)
        pages.append({"pdf": int(m.group(1)), "printed": m.group(2).strip(), "blocked": m.group(3) or "",
                      "text": md_text[m.end():end].strip()})
    return pages
