"""Helper library for the analysis scripts of the data module (plugin "paper"). Runs in the plugin's .venv.

An analysis script (07_data/analyses/<a_id>/analysis.py) reads data only with load(), reports every number only with
result(), and writes tables and figures only with table() / regression_table() / figure(). 'paper data run'
starts it; the plugin records which data files were used and stores the results in results.json.

Stage 1: CSV and Excel, descriptive statistics, cross tables, correlations, figures, t-test, chi-square test,
OLS with robust standard errors, logit. Surveys (beta): exports of LimeSurvey, Google Forms and Microsoft Forms
(load_survey), Likert scales (likert), Cronbach's alpha, Mann-Whitney U, one-way ANOVA and a simple exploratory
factor analysis (principal components, varimax), with numpy and scipy only.

Every statistical method used is recorded (_methods); 'paper data explain' turns that into plain words for the
report and the methods chapter.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

_DIR = Path(os.environ.get("PAPER_ANALYSIS_DIR", ".")).resolve()
_DATA = Path(os.environ.get("PAPER_DATA_DIR", "../../raw_data")).resolve()
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_TABLE_ROWS = 200

MAX_TEXT = 120             # a result is a number or a short text (a label), never an answer
MIN_GROUP = 5              # as in describe: a value given by fewer people could point to a person

_results: Dict[str, dict] = {}
_used: Dict[str, str] = {}
# What the raw data hold, to refuse a result or a table that repeats them (PRIVACY.md: Claude never sees a row, a free
# text answer or a group under 5; e.g. ps.result("x", df.to_string()) passed every check).
_raw_frames: List[pd.DataFrame] = []
_rare: set = set()
# Files of data sources the user recorded as holding no details about persons ({file: SHA-256}, set by 'paper data
# run'): the rule on small groups and repeated rows is for persons, not for deals or countries (earlier:
# the Land Matrix analysis needed three plans because purposes found in fewer than five deals were refused).
try:
    _PERSONAL_FREE: Dict[str, str] = json.loads(os.environ.get("PAPER_PERSONAL_FREE") or "{}")
except ValueError:
    _PERSONAL_FREE = {}


def _remember(df: pd.DataFrame) -> pd.DataFrame:
    _raw_frames.append(df)
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("string"):
            counts = df[col].dropna().astype(str).str.strip().value_counts()
            _rare.update(v for v, n in counts.items() if n < MIN_GROUP and len(v) >= 2)
    return df


def _cell(value) -> str:
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _private_text(text: str) -> bool:
    text = text.strip()
    return text in _rare or any(len(v) >= 12 and v in text for v in _rare)


def _repeats_rows(df: pd.DataFrame) -> bool:
    """True if a row of the table is a row of the raw data (on the columns they share, at least two)."""
    for raw in _raw_frames:
        common = [c for c in df.columns if c in raw.columns]
        if len(common) < 2:
            continue
        rows = {tuple(_cell(v) for v in r) for r in raw[common].itertuples(index=False)}
        if any(tuple(_cell(v) for v in r) in rows for r in df[common].itertuples(index=False)):
            return True
    return False
_outputs: List[str] = []
_methods: List[str] = []


def _method(name: str) -> None:
    if name not in _methods:
        _methods.append(name)


def _check_name(name: str) -> None:
    if not _NAME.match(name):
        raise ValueError(f"name '{name}': only lowercase letters, digits and _ (starting with a letter)")


# ---------------------------------------------------------------- data

def load(name: str, sheet=None, **options) -> pd.DataFrame:
    """Read a file from 07_data/raw_data/ (CSV with ; or , or an Excel file). Files elsewhere are refused."""
    path = (_DATA / name).resolve()
    if _DATA not in path.parents:
        raise ValueError(f"'{name}' is not in 07_data/raw_data/")
    _used[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, sheet_name=sheet or 0, **options)
    else:
        options.setdefault("sep", None)
        options.setdefault("engine", "python")
        df = pd.read_csv(path, **options)
    # unchanged since the user said it holds no details about persons: no rule on small groups
    return df if _PERSONAL_FREE.get(path.name) == _used[name] else _remember(df)


def load_survey(name: str, sheet=None) -> pd.DataFrame:
    """Read a survey export (LimeSurvey or Google Forms as CSV, Microsoft Forms as Excel) from 07_data/raw_data/.
    Tries UTF-8 (with or without BOM), then Windows-1252, which older Excel saves; column names are trimmed."""
    path = (_DATA / name).resolve()
    if _DATA not in path.parents:
        raise ValueError(f"'{name}' is not in 07_data/raw_data/")
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        df = load(name, sheet=sheet)
    else:
        df = None
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                df = load(name, encoding=encoding)
                break
            except UnicodeDecodeError:
                continue
        if df is None:
            raise ValueError(f"'{name}' is neither UTF-8 nor Windows-1252 text")
    df.columns = [str(c).strip() for c in df.columns]
    return df


# Answer labels of common Likert scales (German and English), lowest first; matched without case and spaces.
LIKERT_SCALES = (
    ("stimme überhaupt nicht zu", "stimme nicht zu", "teils/teils", "stimme zu", "stimme voll und ganz zu"),
    ("stimme gar nicht zu", "stimme eher nicht zu", "weder noch", "stimme eher zu", "stimme voll zu"),
    ("trifft überhaupt nicht zu", "trifft eher nicht zu", "teils/teils", "trifft eher zu", "trifft voll und ganz zu"),
    ("trifft gar nicht zu", "trifft eher nicht zu", "teils, teils", "trifft eher zu", "trifft voll zu"),
    ("strongly disagree", "disagree", "neither agree nor disagree", "agree", "strongly agree"),
    ("strongly disagree", "disagree", "neutral", "agree", "strongly agree"),
    ("never", "rarely", "sometimes", "often", "always"),
    ("nie", "selten", "manchmal", "oft", "immer"),
)


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text).strip().lower())


def likert(df: pd.DataFrame, columns: List[str], scale: Optional[List[str]] = None,
           reverse: Optional[List[str]] = None) -> pd.DataFrame:
    """Code Likert answers as numbers 1..k. Answers may be numbers already, start with a number ("4 - agree"),
    or be labels of one of LIKERT_SCALES (or of `scale`, lowest first). `reverse` lists items coded the other way.
    Unknown answers become missing values. Returns a new frame with the coded columns."""
    _method("likert")
    out = pd.DataFrame(index=df.index)
    scales = [list(scale)] if scale else [list(sc) for sc in LIKERT_SCALES]
    for col in columns:
        raw = df[col]
        values = [v for v in raw.dropna().unique()]
        if all(isinstance(v, (int, float)) for v in values):
            coded = pd.to_numeric(raw, errors="coerce")
            k = int(coded.max()) if coded.notna().any() else 0
        else:
            labels = {_norm(v) for v in values}
            chosen = next((sc for sc in scales if labels <= {_norm(x) for x in sc}), None)
            if chosen is not None:
                index = {_norm(x): i + 1 for i, x in enumerate(chosen)}
                coded = raw.map(lambda v: index.get(_norm(v)) if pd.notna(v) else None).astype("float")
                k = len(chosen)
            else:
                lead = raw.astype(str).str.extract(r"^\s*(\d+)")[0]
                coded = pd.to_numeric(lead, errors="coerce")
                k = int(coded.max()) if coded.notna().any() else 0
        if reverse and col in reverse:
            coded = (k + 1) - coded
        out[col] = coded
    return out


def cronbach_alpha(df: pd.DataFrame, columns: List[str]) -> dict:
    """Internal consistency of a scale: alpha, number of items and of complete answers."""
    _method("cronbach_alpha")
    data = df[columns].apply(pd.to_numeric, errors="coerce").dropna()
    k = len(columns)
    if k < 2 or len(data) < 2:
        raise ValueError("Cronbach's alpha needs at least two items and two complete answers")
    item_var = data.var(axis=0, ddof=1).sum()
    total_var = data.sum(axis=1).var(ddof=1)
    alpha = (k / (k - 1)) * (1 - item_var / total_var) if total_var else float("nan")
    return {"alpha": float(alpha), "items": k, "n": int(len(data))}


def mann_whitney(df: pd.DataFrame, value: str, group: str) -> dict:
    """Two groups without assuming a normal distribution: U, p, medians and n per group."""
    from scipy import stats
    _method("mann_whitney")
    groups = [(str(n), g[value].dropna()) for n, g in df.groupby(group)]
    if len(groups) != 2:
        raise ValueError(f"'{group}' must have exactly two groups, has {len(groups)}")
    res = stats.mannwhitneyu(groups[0][1], groups[1][1], alternative="two-sided")
    return {"u": float(res.statistic), "p": float(res.pvalue),
            "median": {n: float(g.median()) for n, g in groups}, "n": {n: int(g.count()) for n, g in groups}}


def anova(df: pd.DataFrame, value: str, group: str) -> dict:
    """One-way analysis of variance for two or more groups: F, p, degrees of freedom, means and n per group."""
    from scipy import stats
    _method("anova")
    groups = [(str(n), g[value].dropna()) for n, g in df.groupby(group)]
    if len(groups) < 2:
        raise ValueError(f"'{group}' needs at least two groups")
    res = stats.f_oneway(*[g for _, g in groups])
    n = sum(int(g.count()) for _, g in groups)
    return {"f": float(res.statistic), "p": float(res.pvalue), "df_between": len(groups) - 1,
            "df_within": n - len(groups), "mean": {k: float(g.mean()) for k, g in groups},
            "n": {k: int(g.count()) for k, g in groups}}


def _varimax(loadings, iterations: int = 100, tol: float = 1e-6):
    import numpy as np
    p, k = loadings.shape
    rotation = np.eye(k)
    last = 0.0
    for _ in range(iterations):
        rotated = loadings @ rotation
        u, s, vt = np.linalg.svd(loadings.T @ (rotated ** 3 - rotated @ np.diag((rotated ** 2).sum(axis=0)) / p))
        rotation = u @ vt
        if s.sum() < last * (1 + tol):
            break
        last = s.sum()
    return loadings @ rotation


def factor_analysis(df: pd.DataFrame, columns: List[str], factors: Optional[int] = None,
                    rotate: bool = True) -> dict:
    """A simple exploratory factor analysis: principal components of the correlation matrix, as many factors
    as eigenvalues above 1 (Kaiser) unless `factors` is given, varimax rotation. Returns the loadings as a table
    (items x factors), the eigenvalues, the share of variance explained and n."""
    import numpy as np
    _method("factor_analysis")
    data = df[columns].apply(pd.to_numeric, errors="coerce").dropna()
    if len(columns) < 3 or len(data) < len(columns) + 2:
        raise ValueError("a factor analysis needs at least three items and more complete answers than items")
    corr = np.corrcoef(data.to_numpy().T)
    eigenvalues, vectors = np.linalg.eigh(corr)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues, vectors = eigenvalues[order], vectors[:, order]
    k = factors or max(1, int((eigenvalues > 1).sum()))
    loadings = vectors[:, :k] * np.sqrt(eigenvalues[:k])
    if rotate and k > 1:
        loadings = _varimax(loadings)
    table = pd.DataFrame(loadings, index=columns, columns=[f"factor_{i + 1}" for i in range(k)])
    return {"loadings": table, "eigenvalues": [float(v) for v in eigenvalues],
            "explained": float(eigenvalues[:k].sum() / len(columns)), "factors": k, "n": int(len(data))}


# ---------------------------------------------------------------- results

def _plain(value):
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ValueError("result is not a finite number")
    return value


def result(name: str, value, label: str = "", decimals: Optional[int] = None, unit: str = "") -> None:
    """Report one number (or a short text) of the analysis. Only these can appear in the paper."""
    _check_name(name)
    value = _plain(value)
    if not isinstance(value, (int, float, str)):
        raise ValueError(f"result '{name}': number or text expected")
    if isinstance(value, str) and (len(value) > MAX_TEXT or _private_text(value)):
        raise ValueError(f"result '{name}': a text result is a short label; it must not repeat answers or rows of the "
                         "raw data (only aggregated results leave the analysis)")
    if decimals is None:
        decimals = 0 if isinstance(value, int) else 3
    _results[name] = {"value": value, "label": label, "decimals": decimals, "unit": unit}


# ---------------------------------------------------------------- tables and figures

def _fmt(value, decimals: int) -> str:
    if isinstance(value, (int,)) or (hasattr(value, "dtype") and str(getattr(value, "dtype", "")).startswith("int")):
        return str(value)
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "" if math.isnan(f) else f"{f:.{decimals}f}"


def _tex_escape(text) -> str:
    out = str(text)
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"), ("_", r"\_"),
                 ("{", r"\{"), ("}", r"\}")):
        out = out.replace(a, b)
    return out


def table(name: str, df: pd.DataFrame, caption: str = "", decimals: int = 3, index: bool = True) -> None:
    """Write tables/<name>.csv and tables/<name>.tex (a plain tabular, include with \\input)."""
    _check_name(name)
    if len(df) > MAX_TABLE_ROWS:
        raise ValueError(f"table '{name}' has {len(df)} rows; tables are for aggregated results (max {MAX_TABLE_ROWS})")
    cells = [_cell(v) for v in list(df.index) + [x for row in df.itertuples(index=False) for x in row]]
    if any(isinstance(v, str) and _private_text(v) for v in cells) or _repeats_rows(df):
        raise ValueError(f"table '{name}' repeats answers or rows of the raw data; tables are for aggregated results")
    folder = _DIR / "tables"
    folder.mkdir(exist_ok=True)
    df.to_csv(folder / f"{name}.csv", sep=";", index=index)
    frame = df.reset_index() if index else df
    cols = [str(c) for c in frame.columns]
    lines = [f"% generated by paper_stats ({name}); do not edit", "\\begin{tabular}{" + "l" * len(cols) + "}", "\\hline",
             " & ".join(_tex_escape(c) for c in cols) + " \\\\", "\\hline"]
    for _, row in frame.iterrows():
        lines.append(" & ".join(_tex_escape(_fmt(v, decimals)) for v in row) + " \\\\")
    lines += ["\\hline", "\\end{tabular}"]
    if caption:
        lines.insert(0, f"% caption: {caption}")
    (folder / f"{name}.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    _outputs.append(f"tables/{name}")


def figure(name: str, fig=None, caption: str = "") -> None:
    """Save the current (or given) matplotlib figure as figures/<name>.pdf and .png; the caption (figures/<name>.txt)
    stands under the figure in the paper, numbered by the export."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _check_name(name)
    fig = fig or plt.gcf()
    folder = _DIR / "figures"
    folder.mkdir(exist_ok=True)
    fig.savefig(folder / f"{name}.pdf", bbox_inches="tight")
    fig.savefig(folder / f"{name}.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    if caption:
        (folder / f"{name}.txt").write_text(" ".join(str(caption).split()) + "\n", encoding="utf-8")
    _outputs.append(f"figures/{name}")


# ---------------------------------------------------------------- statistics

def describe(df: pd.DataFrame, columns: Optional[List[str]] = None) -> pd.DataFrame:
    """n, mean, standard deviation, minimum, maximum of numeric columns."""
    _method("describe")
    data = df[columns] if columns else df.select_dtypes("number")
    return pd.DataFrame({"n": data.count(), "mean": data.mean(), "sd": data.std(), "min": data.min(), "max": data.max()})


def crosstab(df: pd.DataFrame, rows: str, cols: str, normalize=False) -> pd.DataFrame:
    _method("crosstab")
    return pd.crosstab(df[rows], df[cols], normalize=normalize, margins=not normalize)


def correlation(df: pd.DataFrame, columns: List[str], method: str = "pearson") -> pd.DataFrame:
    _method("correlation_spearman" if method == "spearman" else "correlation")
    return df[columns].corr(method=method)


def ttest(df: pd.DataFrame, value: str, group: str, equal_var: bool = False) -> dict:
    """Two groups: Welch t-test by default. Returns t, p, degrees of freedom, means and n per group."""
    from scipy import stats
    _method("ttest" if equal_var else "ttest_welch")
    groups = [g[value].dropna() for _, g in df.groupby(group)]
    if len(groups) != 2:
        raise ValueError(f"'{group}' must have exactly two groups, has {len(groups)}")
    res = stats.ttest_ind(groups[0], groups[1], equal_var=equal_var)
    names = list(df.groupby(group).groups)
    dof = getattr(res, "df", len(groups[0]) + len(groups[1]) - 2)
    return {"t": float(res.statistic), "p": float(res.pvalue), "df": float(dof),
            "mean": {str(n): float(g.mean()) for n, g in zip(names, groups)},
            "n": {str(n): int(g.count()) for n, g in zip(names, groups)}}


def chi2(df: pd.DataFrame, rows: str, cols: str) -> dict:
    from scipy import stats
    _method("chi2")
    stat, p, dof, _ = stats.chi2_contingency(pd.crosstab(df[rows], df[cols]))
    return {"chi2": float(stat), "p": float(p), "dof": int(dof), "n": int(df[[rows, cols]].dropna().shape[0])}


def ols(df: pd.DataFrame, formula: str, robust: str = "HC1"):
    """OLS with heteroscedasticity-robust standard errors (default HC1). Formula like 'y ~ x1 + C(group)'."""
    import statsmodels.formula.api as smf
    _method("ols")
    return smf.ols(formula, data=df).fit(cov_type=robust)


def logit(df: pd.DataFrame, formula: str):
    import statsmodels.formula.api as smf
    _method("logit")
    return smf.logit(formula, data=df).fit(disp=False)


def regression_table(name: str, model, caption: str = "", decimals: int = 3) -> None:
    """Coefficients, standard errors and p-values of a fitted model as a table, plus n (and R² for OLS)."""
    frame = pd.DataFrame({"coef": model.params, "se": model.bse, "p": model.pvalues})
    table(name, frame, caption=caption, decimals=decimals)
    result(f"{name}_n", int(model.nobs), label="n")
    if hasattr(model, "rsquared"):
        result(f"{name}_r2", float(model.rsquared), label="R²")


# ---------------------------------------------------------------- end of the run

def _finish(blocked=()) -> None:
    """Called by run_analysis.py after the script (not on import, so 'paper data describe' writes nothing)."""
    (_DIR / "results.json").write_text(json.dumps(_results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (_DIR / ".used.json").write_text(json.dumps({"data": _used, "outputs": _outputs, "blocked": list(blocked),
                                                 "methods": _methods}, indent=1) + "\n", encoding="utf-8")
