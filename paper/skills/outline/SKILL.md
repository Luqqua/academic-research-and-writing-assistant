---
name: outline
description: Step 3 of an academic paper with the plugin "paper" - adjusts research question and outline to the sources found and assigns the sources to the chapters. Only on explicit request of the user.
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Edit
---

# Step 3: adjust the outline to the literature

Answer in the language set as `ui_language` in `project.md`. Short, concrete, no software jargon. Research
question and outline are decided by the user; you propose and justify with the literature.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

## 0. Check
- `paper state check`. Step 3 `locked`: say that step 2 comes first (`/paper:literature`) and stop.
- Step 3 `done`: ask whether to change the outline. Changes later make exactly the affected chapters `outdated`;
  say so. Only continue on "yes".
- `paper state set 3 running`.
- Read `01_topic/topic.md`, `01_topic/outline_draft.md` (or `03_outline/outline.md` if it exists),
  `sources.csv`, `02_literature/review_short.md`. For a source whose content you need to judge, read its extract
  (`sources/<key>.extract.md`) if there is one, otherwise skim its full text `sources/<key>.md`.

## 1. Propose
- **Research question** (or guiding question, hypotheses, objective, see `guiding_question` in `project.md`):
  keep it or sharpen it so that the sources can carry it. Justify changes with the literature in one sentence.
- **Outline:** keep the chapter IDs of the draft; new chapters get new IDs (`ch_` + words in the language of the paper, as in step 1), removed
  ones simply disappear. Titles and order may change; the ID never does. Types as in step 1 (`content`, `frame`,
  `own_analysis`).
- **Assignment:** which sources belong to which `content` chapter (a source may belong to several chapters).
  Justify briefly from abstract or extract, e.g. "ch_market_power: Mueller2021 (measures market power of
  marketplaces), Schmidt2020". `frame` chapters may cite all sources and need no assignment.
- **Chapters without sources:** mark them and offer `/paper:literature <chapter ID>` or own sources
  (`own_sources/` + `/paper:import`).
- **Chapters on weak journals only:** `STATUS.md` names a chapter whose sources all come from journals with weak
  quality signals (earlier: the South Sudan chapter rested on three such articles with no citations).
  Say so at the checkpoint and propose `/paper:followup <chapter ID>` or other sources; the user decides.
- **Own analyses, judged like the literature** (only if own analyses are on):
  `paper data list` shows each analysis with its state. Judge each one against the research question as you judge
  a source: from its report and results (`paper data results <ID>`) once approved, otherwise from its plan
  (`07_data/analyses/<ID>/plan.md`), and say which of the two. Propose for each the chapter(s) it belongs to
  (usually a chapter of type `own_analysis`, or a content chapter whose argument it supports), or that it is
  dropped because it adds nothing, with the reason in one sentence. Step 3 can be completed only once every
  analysis is assigned or dropped.
- **Results against the literature** (only if own analyses are on): for each
  approved analysis compare its results with what the sources of its chapters say (`02_literature/review_short.md`,
  extracts, abstracts) and with the outline. Say per analysis in one line whether its results **support, partly
  support or contradict** the literature, with the point and the sources (e.g. "contradicts: Mueller2021 and
  Schmidt2020 report growing deal sizes, the analysis finds shrinking ones"). This is a first look from summaries;
  the chapter compares exactly in step 4. For a contradiction, or results that do not fit the outline, offer these
  ways, one line each, and let the user choose:
  1. keep the analysis and discuss the contradiction in its chapter (recommend this: a contradiction is a finding;
     the chapter names both sides and possible reasons, such as coverage of the data, definitions, period, region),
  2. adjust the research question or the outline to what the data show,
  3. revise the analysis in `/paper:data` (new plan, run, approval) and judge it again,
  4. drop it.
  Never propose to drop an analysis because its results contradict the literature or what was expected: dropping
  is for an analysis that does not carry the research question or whose data are in doubt, and the reason says
  which. If the user drops it for another reason, record their reason in their words.

- **Own analysis, only if own analyses are switched on:** `paper set data_module` shows the setting. If it is `off`,
  do not propose, mention or ask about own analyses (earlier: step 1 proposed one with the module
  off); only the user switches it on (panel → Settings, or by starting `/paper:data`). If it is `on` and the user
  has not decided on analyses in step 1: check whether an own analysis would carry the research question, e.g. a
  small survey (LimeSurvey, Google Forms, Microsoft Forms) or public data (Eurostat, World Bank, a database the user
  downloads). Propose at most two, each in one or two sentences: which data, which method, what it adds to the
  paper. Propose nothing if it would not help; say so in one sentence for empirical approaches. The user decides;
  record each decision: `paper data proposal --decision yes|no --text "<data, method, use>" --input <n>`. If
  accepted, add a chapter of type `own_analysis` to the outline; the analysis itself is made in the step "Data"
  (`/paper:data`), which comes after the literature and before the outline.

Show before and after side by side (question; outline as a list with IDs; assignment as a short table: each
chapter with the sources assigned to it). Show this **in the chat itself**, so the user confirms it there; a link to
a file comes in addition, never instead (earlier: a link did not open). Only whole chapter texts stay
out of the chat (`/paper:write`).

## 2. Checkpoint
- `paper state set 3 waiting_for_user`. The user confirms or changes; repeat as often as wanted.
- After confirmation write with the Write tool (not through Bash, so the plugin checks and backs up the files):
  - `03_outline/research_question.md`: only the final text (from now on the question lives only here),
  - `03_outline/outline.md`: the outline in the same format as the draft
    (`## 2.2 Market power {#ch_market_power type=content}`),
  - the assignment with `paper assign <chapter ID> <key> <key> ... --input <n>` per chapter
    (to remove: `paper assign <chapter ID> <key> --remove --input <n>`),
  - each analysis: `paper data assign <ID> --chapters <chapter ID>,<chapter ID> --input <n>`, or
    `paper data drop <ID> --reason "<why it adds nothing>" --input <n>` (its results can then no longer be cited;
    `paper data assign` brings it back).
- If the confirmed outline no longer fits the title (`paper set` shows `title`; empty means the topic), e.g. other
  countries for the case studies than the title names, propose a fitting title in the same question as the outline
  and after the confirmation record it with `paper set title "<title>" --input <n>` (e.g. the
  export bore "e.g. South Sudan vs. Kenya" above a paper on Zambia and Kenya).
- `paper state done 3 --input <n>` with the number of the confirming input. For LaTeX projects this also creates
  `main.tex` (all chapters in the order of the outline) and once `preamble.tex` for the user's own settings.
- Say that `main.tex` is renewed automatically and that own LaTeX settings belong in `preamble.tex`.
- The command prints that step 3 is complete and where its report is (`reports/3_outline.md`: every chapter with
  its sources, chapters without a source, sources without a chapter). Pass this on in your words: the user can stop
  here or go on with `/paper:write` (it proposes the writing order first: content chapters, then conclusion, the
  introduction last; `/paper:write all` writes the content chapters in one go).
