---
name: topic
description: Step 1 of an academic paper with the plugin "paper" - records topic and type of work, then proposes research question (or guiding question, hypotheses, objective), a two-level outline with chapter IDs and search terms. Only on explicit request of the user.
argument-hint: "[topic in a few words]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Edit
---

# Step 1: topic, type of work, outline draft

Answer in the language set as `ui_language` in `project.md`. Short, concrete, no software jargon, no
judgement or lecturing about the user's choices.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

## 0. Check
- `paper state check`. If there is no project: offer `/paper:init` and stop.
- Step 1 `done`: ask whether the user wants to redo it (the old files are backed up automatically). Otherwise stop.
- Read `project.md` and `STATUS.md`. Then `paper state set 1 running`.

## 1. Ask (at most four questions per round, AskUserQuestion with suggested answers; skip what is already filled)
Options are shown to the user in plain words in their language (e.g. "Hausarbeit", "Literaturarbeit"); the values
in brackets below are only for the `paper set` command and are never shown.
Round 1:
- **Topic**: `$ARGUMENTS` if given, otherwise ask in one free sentence.
- **Type of work** (`work_type`): term_paper, seminar_paper, bachelor_thesis, master_thesis.
- **Approach** (`approach`): literature_review, empirical_quantitative, empirical_qualitative, theoretical,
  case_study, conceptual.
- **Field**: business or economics and the sub-field (free text).

Round 2 (only what matters, suggest typical values):
- target length in words (`target_words`), citation style (`citation_style`), language of the paper
  (`thesis_language`),
- requirements of the chair: formalities, expected methods, whether working papers or manuscript versions may be
  cited (→ `allowed_versions`: published_only | working_papers | manuscripts),
- rules on AI use (e.g. labelling required).

Record the answers:
- settings and the type of work with `paper set <key> <value> --input <n>` (n = number of the user input the
  answer came in; the plugin shows it after each input),
- topic, field, requirements of the chair and AI rules as plain text in the sections of `project.md` (Edit tool).
  Do not touch the lines `- key: value` there yourself.

## 2. Type of work
Write at the top of `01_topic/topic.md` a section "Type of work" (in `thesis_language`): three to five sentences
on what is expected for this type and approach (scope, method, how much own analysis), without judging.

## 3. Research question or something else?
One AskUserQuestion: what should guide the paper?
- "Research question (Recommended)" → `research_question` (the default)
- "Guiding question", "Hypotheses", "Objective"
Say in the question text itself that the user can also type an exact research question of their own under "Other"
(earlier: nothing showed that this was possible), e.g. "… or type your own research question under
'Other'". A question typed there counts as "Research question": record `research_question` and use its wording
unchanged as the draft in step 4; a sharper wording is only a proposal next to it, which the user accepts or not.
Record with `paper set guiding_question <value> --input <n>`.

## 4. Propose
In `01_topic/topic.md` (below "Type of work"), in `thesis_language`:
- **Topic** in two or three sentences.
- **Research question (draft)** (or guiding question / hypotheses / objective, as chosen). Only a draft: the final
  text is fixed in step 3.
- **Working title**: one short line in `thesis_language` that names what the paper does, e.g. "Land grabbers or
  responsible investors? Large-scale land investments in Zambia and Kenya". Never the assignment's sentence with its
  hints ("case studies may be selected, e.g. …"); the topic stays as it is in `project.md`.
- **Search terms** in German and English, grouped by chapter, as they would be typed into Google Scholar.
- **Known key authors (to verify)**: only names you are really sure of; they are only search terms, never a
  source. If unsure, leave the section out.

In `01_topic/outline_draft.md` an outline on two levels. Every writing unit has a stable ID and a type:
```
# Outline (draft)

## 1 Introduction {#ch_introduction type=frame}
## 2 Foundations
### 2.1 Platform markets {#ch_platform_markets}
### 2.2 Market power {#ch_market_power type=content}
## 3 Conclusion {#ch_conclusion type=frame}
```
- IDs: `ch_` plus one to three lowercase words in the language of the paper, joined with `_` (only a–z, 0–9 and
  `_`; write umlauts out: `ch_einfuehrung`, `ch_marktmacht`). The user reads and types them. They never change
  later, even if the title does.
- Types: `content` (default; cites only sources assigned to it), `frame` (introduction, conclusion; may cite all
  sources), `own_analysis` (own evaluation).
- `approach` empirical: chapters for method and data with `type=own_analysis`.
- **Own analysis, only if own analyses are switched on:** `paper set data_module` shows the setting. If it is `off`,
  do not propose, mention or ask about own analyses (earlier: step 1 proposed one with the module
  off); only the user switches it on (panel → Settings, or by starting `/paper:data`). If it is `on`: check whether
  an own analysis would carry the research question, e.g. a small survey (LimeSurvey, Google Forms, Microsoft Forms)
  or public data (Eurostat, World Bank, a database the user downloads). Propose at most two, each in one or two
  sentences: which data, which method, what it adds to the paper. Propose nothing if it would not help; say so in
  one sentence for empirical approaches. The user decides; record each decision: `paper data proposal --decision
  yes|no --text "<data, method, use>" --input <n>`. If accepted, add a chapter of type `own_analysis` to the
  outline; the analysis itself is made in the step "Data" (`/paper:data`), which comes after the literature and
  before the outline.
- `approach` literature_review: mention that the search log (`02_literature/search_log.md`) is part of the
  method and is written automatically.

## 5. Checkpoint
- `paper state set 1 waiting_for_user`.
- Show the proposal briefly (question, outline as a list). Ask: confirm, or what to change. Change and show again
  as often as wanted.
- Only after an explicit confirmation: `paper state done 1 --input <n>` with the number of the confirming input,
  and `paper set title "<working title>" --input <n>` (the title above the exported paper; the user can change it
  at any time, it never makes a step outdated).
  It prints that step 1 is complete and where its report is (`reports/1_topic.md`: frame, topic, question, draft
  outline). Pass this on in your words: the user can stop here or go on with `/paper:literature`.
