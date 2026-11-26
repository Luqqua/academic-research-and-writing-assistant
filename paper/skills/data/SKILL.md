---
name: data
description: Own analyses of the plugin "paper" (beta, off by default) - one analysis per call of the user's own data, a survey (LimeSurvey, Google Forms, Microsoft Forms) or public statistics (Eurostat, World Bank) - describe the data, plan (user approves), analysis script, run, report with plain-language methods, approval. Results go into chapters only by reference. Only on explicit request of the user.
argument-hint: "[analysis ID]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Edit
---

# Own analyses: one analysis

This is the step "Data" (2b in the panel): after the literature, before the outline. In step 3 each analysis is
judged like a source and assigned to a chapter or dropped; an analysis not finished by then is judged by its plan, so
the user may go on to `/paper:outline` at any time. When `paper data approve` says that step 2b is complete, pass it
on: the user can stop here or go on with `/paper:outline`.

Answer in the language set as `ui_language` in `project.md`, without software jargon. The user chooses the
question and the method; you explain options briefly and neutrally. The plugin does not replace knowledge of
methods; say so once if the user seems unsure.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

Ground rules:
- **You never read the raw data** (`07_data/raw_data/`); the plugin blocks it. You see only what
  `paper data describe` shows: column names, kinds, counts and summarised values. Free text answers and groups of
  fewer than five answers are never shown, so persons in a survey stay unrecognisable; only for a data source the
  user recorded as holding no details about persons are all categories shown (step 1).
- **You never type a result.** Every number comes from the script via `ps.result(...)` and reaches report and
  chapters only as reference: LaTeX `\result{<analysis ID>}{<name>}`, Markdown `[RESULT: <analysis ID>/<name>]`.
- **The script never goes online.** Public statistics are fetched by the plugin before the run (step 1).

## 0. Check
- `paper set data_module` shows whether own analyses are on. If they are off: explain in two sentences what they
  do (own data or public statistics analysed with scripts on this computer, results only by reference) and that
  they are a beta; switch them on only after "yes": `paper set data_module on --input <n>`.
- `paper setup check`: if "Own analyses" is not set up, ask for consent, then `paper setup install data`
  (pandas, statsmodels, matplotlib, openpyxl with numpy and scipy, about 330 MB from PyPI, into the plugin folder).

## 1. Data
One of these, as the user wants:
- **Own data or a survey:** the user puts the file into `07_data/raw_data/` themselves (a CSV from LimeSurvey or
  Google Forms, an Excel file from Microsoft Forms, any CSV or Excel table). Ask them to delete names, e-mail
  addresses and other personal details before, if the export has them.
- **Public statistics, no key:** propose the dataset in one sentence and fetch only after "yes":
  - Eurostat: `paper data fetch eurostat <dataset code> --filter geo=DE,FR --filter unit=... --since 2015
    [--until 2023] [--as <file name>]` (dataset codes from the Eurostat database, e.g. `prc_hicp_aind`)
  - World Bank: `paper data fetch worldbank <indicator> --countries DEU,FRA --years 2010:2022 [--as <file name>]`
    (e.g. `NY.GDP.MKTP.CD`)
  Only the dataset code and the filters are sent. The plugin stores the unchanged answer, a table
  (`<name>.csv`) and `<name>.source.json` (address, time, checksum), and records the data source itself, with its
  citation key (it prints it).
- **A database the user downloads** (e.g. the Land Matrix, a table of a statistics office): the user puts the
  files into `07_data/raw_data/` themselves.
- **Record where the data come from** (earlier: the Land Matrix was missing from the bibliography).
  `paper data sources` lists the files without a recorded source. For each data source ask the user, in one
  message: title of the data set, who publishes it, web address, date of the download, what was selected before
  the download (countries, years, filters), licence and version if stated, and whether the data hold details about
  persons (e.g. answers of a survey). Propose the citation the publisher asks for (its website often says) and a
  key such as `LandMatrix2026`. After their answer:
  `paper data source <key> --files <a.csv,b.csv> --title "..." --author "..." --year <year> --url <address>
  --retrieved <YYYY-MM-DD> --filters "..." [--license "..."] [--data-version "..."] --personal yes|no --input <n>`.
  On the question about persons say in one sentence what the answer changes: "no" (public statistics, a database
  of deals or companies) lets the plugin show every category and lets tables name small groups or single records;
  "yes" (a survey, interviews) keeps groups under five hidden. Never answer it for the user.
  The plugin stores each file's checksum and puts the data source into `refs.bib`; an analysis can be approved only
  once every file it uses is recorded and unchanged. If a file is downloaded again, record it again with the new
  date. In a chapter the data source is cited like a source, without a page: `[@<key>]` / `\autocite{<key>}`.
- Then `paper data describe` and tell the user in two or three sentences what is in the data.

## 2. Plan (checkpoint)
- Analysis ID `$ARGUMENTS`, or a new one: `paper data new a_<short_name> --title "<title>"`.
- Fill `07_data/analyses/<ID>/plan.md`: question, data (file and variables), method and the names of the results
  to report. Methods available: descriptive statistics, cross tables, correlations (Pearson, Spearman), figures,
  t-test, chi-square test, OLS with robust standard errors, logit; for surveys Likert coding, Cronbach's alpha,
  Mann-Whitney U, one-way ANOVA and a simple exploratory factor analysis.
- Show the plan; after the user's approval: `paper data approve-plan <ID> --input <n>`.

## 3. Script
Write `07_data/analyses/<ID>/analysis.py` with the helper library only:
```python
import paper_stats as ps

df = ps.load("survey.csv")                      # files in 07_data/raw_data/ only
ps.result("n", len(df), label="respondents")
ps.result("mean_price", df["price"].mean(), label="mean price", decimals=2, unit="EUR")
test = ps.ttest(df, "price", "platform")       # Welch t-test: t, p, df, mean, n
ps.result("t_p", test["p"], label="p-value", decimals=3)
model = ps.ols(df, "price ~ platform + C(region)")   # robust standard errors (HC1)
ps.regression_table("ols_price", model, caption="...")   # also results ols_price_n, ols_price_r2
ps.table("descriptives", ps.describe(df, ["price", "age"]))
ps.crosstab(df, "region", "platform"); ps.correlation(df, ["price", "age"]); ps.chi2(df, "region", "platform")
ps.logit(df, "bought ~ price + age")
import matplotlib.pyplot as plt
df.boxplot(column="price", by="platform"); ps.figure("price_box", caption="Price by platform")
```
Surveys:
```python
df = ps.load_survey("forms.csv")                # LimeSurvey / Google Forms CSV, Microsoft Forms Excel
items = ["Trust 1", "Trust 2", "Trust 3 (reversed)"]
coded = ps.likert(df, items, reverse=["Trust 3 (reversed)"])   # labels like "stimme zu" -> 1..5
alpha = ps.cronbach_alpha(coded, items)         # alpha, items, n
coded["trust"] = coded[items].mean(axis=1); coded["use"] = df["Use"]
ps.anova(coded, "trust", "use")                 # F, p, df, means; ps.mann_whitney(...) for two groups
fa = ps.factor_analysis(coded, items)           # loadings (table), eigenvalues, explained, factors, n
ps.table("loadings", fa["loadings"])
```
Allowed are only `paper_stats` (as `ps`), pandas, numpy, scipy, statsmodels, matplotlib, math, statistics. No
`print`, no `open`, no reading or writing files yourself (`ps.load`, `ps.table`, `ps.figure` do that).
`paper data check <ID>` shows problems before the run.

## 4. Run
`paper data run <ID>`. Claude Code asks the user before every run; tell them in one sentence beforehand that the
script now runs on their computer. The script runs in the plugin's environment under a guard (no network, no
programs, no files except its outputs) and stores `results.json`, `tables/`, `figures/` and `run.json` (hashes of
data and script, package versions, methods used). On an error: fix the script, run again. If the run lists refused
actions, do not try another way: tell the user what was refused and write the script without it.
`paper data results <ID>` lists what can be cited after the approval; before that read `results.json`.

## 5. Report and approval (checkpoint)
- `paper data explain <ID>` gives each method the run used in plain words, with requirements and limits, in the
  language of the paper.
- Every table and figure gets a caption (`ps.table(..., caption=...)`, `ps.figure(..., caption=...)`): it stands
  in the paper under its number.
- Write `07_data/analyses/<ID>/report.md`: the interpretation in words, every number only as reference
  (`\result{<ID>}{<name>}`), tables and figures by file name, and a section "Methods in plain words" built from
  `paper data explain` (it is a building block for the methods chapter; in a chapter it needs a citation of a
  methods textbook like any other statement, or it stays `[OWN: ...]`).
- **Results against the literature**: say in a few lines whether the results
  agree with what `02_literature/review_short.md` says on the same question, and name a contradiction plainly as a
  finding. Never change plan, script or the selection of data afterwards to make results fit; a revision needs a
  reason in the data or the method, and the user's yes. Where the analysis belongs is judged in step 3
  (`/paper:outline`); a contradiction is discussed in its chapter.
- Show the user the results (names, values from `results.json`, tables, figures) and the report. After their
  approval: `paper data approve <ID> --input <n>`. Only then can chapters refer to the results; `07_data/results.tex`
  (LaTeX) is generated, `main.tex` includes it.
- If data or script change later, the analysis becomes outdated: references are refused until it is run and
  approved again, and checked chapters that use it become outdated.
- Chapters of type `own_analysis` (step 4) cite results only by reference; figures without reference are reported.
- Mention once that `paper contribution` writes a statement of who decided, wrote and computed what
  (`logs/contribution.md`); the export can add it.

## Dropping an analysis
An analysis that does not carry the research question, or whose data turn out doubtful, can be dropped at any time,
not only in step 3: say what dropping means, and only after the user's yes
`paper data drop <ID> --reason "<what the analysis lacks>" --input <n>`. A contradiction with the literature is no
reason (see 5). Its results can no longer be cited; its files, the reason and the user's decision stay visible (the
step reports, the statement of own contribution). If the command names chapters that still use its results, tables
or figures, tell the user that these chapters need a revision with `/paper:write <chapter ID>`; `STATUS.md` and
`paper export --check` name them until then. `paper data assign <ID> --chapters <chapter ID> --input <n>` brings it
back.
