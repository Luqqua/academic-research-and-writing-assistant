---
name: write
description: Step 4 of an academic paper with the plugin "paper" - writes one chapter from the assigned sources, with every statement from a source cited by key and printed page. One chapter per call, or with "all" the chapters of the next batch in the writing order. Only on explicit request of the user, as the command or in plain words in the chat (e.g. "write the next chapter", "revise chapter 2").
argument-hint: "<chapter ID> | all"
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Grep Write Edit Agent
---

# Step 4: write one chapter

Talk to the user in `ui_language`; write the chapter in `thesis_language` (both in `project.md`).

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

## 0. Check
- **Writing order** (earlier: the introduction was proposed first, though it is written last):
  `paper write-order` shows it. If it says "not confirmed yet", show the order once as a numbered list (number
  and title) with the reason in one sentence: the chapters with the content first, in the order of the outline,
  then the conclusion, the introduction last, because both rest on what the chapters found. Ask whether it fits or
  what to change; then `paper write-order set <all chapter IDs in that order> --input <n>`. From then on take the
  next chapter from this order; never propose another one.
- Chapter: `$ARGUMENTS`. If empty: the next chapter of the writing order (`paper state check` names it); ask whether
  to take it. `all`: see "Writing all at once" below. In questions and options name chapters by number and title
  ("2 Lock-in practices"), never by their ID. A chapter the user names explicitly is written, also out of order.
- `paper state check`. If step 3 is not `done`: say so and stop (the plugin blocks chapter files anyway).
- If the chapter is `done` and not `outdated`: ask whether to revise it. A revision needs a new approval (the
  approval covers exactly the text the user read) and a new check of the changed sentences in step 5; say so.
- `paper state set <chapter ID> running`.
- Read `project.md` (writing mode, citation style, length), `03_outline/research_question.md`,
  `03_outline/outline.md` (where the chapter sits, what comes before and after) and the chapters already written
  next to it, so the text connects.

## 1. Extracts
- `paper extracts <chapter ID>` lists the assigned sources and whether their extract is up to date.
- **An edited volume** (a handbook; `paper extracts` or the plugin's note says so: its entry names editors, no
  authors) is not cited as a whole. Find the chapters of it you need in its full text (table
  of contents; on the chapter's first page its authors and title; its first and last printed page), name them to the
  user and, after their yes, make each a source of its own:
  `paper add-chapter <volume key> --pages <first>-<last> --authors "Family, Given; Family, Given" --title "..."
  [--doi <chapter DOI>] --input <n>`. It is assigned like the volume; cite the chapter's key, only on its pages.
- For each source with "no extract yet" or "outdated": start the subagent `paper:extractor` with the full text
  `paper extracts` names (`sources/<key>.md`; for a chapter of an edited volume the volume's full text, and tell the
  extractor to read only the chapter's pages), the chapter (title and topic) and the language for its statements
  (`thesis_language`).
  Save its JSON unchanged with the Write tool as `_work/extract.json`, then
  `paper save-extract <key> --file _work/extract.json`. One source per call.
- Read the extracts `sources/<key>.extract.md`. Use only excerpts marked as verified. For anything else, look
  it up in the full text `sources/<key>.md` yourself before using it.

## 2. Write
File: `04_chapters/<chapter ID>.tex` for `chapter_format: latex`, `.md` for `markdown`. Only the text of the
chapter, without its heading (the heading comes from the outline). Rules:
- Every statement taken from a source carries key and **printed page** of exactly the version in `sources/`:
  - latex: `\autocite[14]{Mueller2021}`, also `\textcite`, `\parencite`; pages `14--16`, `14\psq`, `14\psqq`
  - markdown: `[@Mueller2021, p. 14]` (English paper) or `[@Mueller2021, S. 14]` (German paper)
- In a `content` chapter cite only the sources assigned to it; `frame` chapters may cite all sources in
  `sources.csv`. The plugin blocks other citations and pages marked as blocked.
- Numbers, effect sizes and table values only as they stand in the full text, with page. Otherwise
  `[MISSING SOURCE]`.
- Verbatim quotes only as an exact character sequence from the full text, in quotation marks (latex:
  `\enquote{...}`), with page. Paraphrases do not copy longer stretches of wording.
- **Quotation marks only for verbatim quotes.** A term, label or concept you want to highlight (e.g. *land
  grabbing*, *responsible investment*) is set in italics (markdown `*...*`, latex `\emph{...}`), never in quotation
  marks: the plugin reads everything in quotation marks next to a citation as a verbatim quote and looks for it on
  the cited page (earlier: terms in quotation marks led to 26 corrections across all chapters).
- One page or one range per citation (`p. 14`, `pp. 14–16`). Two places in the same source are two citations,
  each after the part it supports.
- Never invent a source, a quote, a page or a number. If evidence is missing: `[MISSING SOURCE]`.
- Own analysis and connecting thoughts are welcome and are not dressed up with citations. An interpretation or a
  judgement of your own that goes beyond the sources (e.g. a conclusion drawn from them, a view on how reliable a
  study is) is marked `[OWN: short description]` in every chapter, so the user sees it and can make it their own;
  plain transitions and announcements need no marker. In `own_analysis` chapters mark own results the same way; results of the data module only by reference:
  `\result{<analysis ID>}{<name>}` (latex) or `[RESULT: <analysis ID>/<name>]` (markdown), from approved analyses
  (`paper data results`). Never type such a number.
- A chapter that uses results, tables or figures of an analysis cites the analysis's data source at least once,
  like a source but without a page: `[@<key>]` / `\autocite{<key>}` (`paper data sources` lists the keys; earlier: the
  Land Matrix was missing from the bibliography). The plugin refuses the chapter otherwise. The
  line "Source: own calculation based on ..." under tables and figures is set by the export; do not write it.
- **Results against the sources**: compare each result you use with the
  extracts of the chapter's sources. Where they disagree, the chapter says so: both sides, each with its citation or
  reference, then possible reasons (coverage and selection of the data, definitions, period, region, method) marked
  `[OWN: ...]`. Never leave out, soften or explain away one side, and never choose results to fit the literature.
  Name each such contradiction at the checkpoint (4), so the user decides how to treat it.
- Tables and figures of approved analyses are placed where they belong, never named by their file name ("table
  tab_scope" stays so in the paper): markdown `[TABLE: <analysis ID>/<name>]`, `[FIGURE: <analysis ID>/<name>]` on a
  line of their own, and `[REF: <analysis ID>/<name>]` in the text ("as [REF: a_x/tab_scope] shows"); latex
  `\resulttable{<ID>}{<name>}`, `\resultfigure{<ID>}{<name>}`, `\resultref{<ID>}{<name>}`. The export numbers them
  ("Table 2", "Figure 1") and sets the caption; `paper data results <ID>` lists the tables and figures of an analysis.
  A statement about a table (shares, most common category) needs the value as `[RESULT: …]` or the reference, and
  must say what the table shows for every group it names (earlier: "forestry plays a minor role" was
  true for one of the two countries only).
- Secondary citations ("cited in") only if the primary source is not available, with both details; the citing
  source must be in `sources.csv`. An editorial, a review or the introduction of a handbook often reports the work
  of others ("Ngutu et al. [26] discuss …"): such a finding names its original authors in the sentence ("Ngutu et al.,
  as summarised by Haller et al., …" with the citation of the source in `sources.csv`), never as the finding of the
  cited authors. A chapter of an edited book names the authors of the chapter.
- Writing mode `draft`: running text. `outline_and_evidence`: bullet points per paragraph with the evidence
  (key, page, verified excerpt), no running text. Do not comment on the choice.
- Length: in proportion to `target_words` and the number of chapters.

If a write is blocked, read the reason, fix the citation (or use `[MISSING SOURCE]`) and write again. Never work
around the block.

## 3. After writing
- `paper claims sync <chapter ID>`: lists the statements with sources. Fix every note about unknown keys,
  missing pages or unusual citation forms, and every note "read as a verbatim quote": quote exactly, or set the
  term in italics.
- `paper similarity <chapter ID>`: if sentences are too close to the original wording, rephrase them or quote
  them verbatim. If it names a sentence that stands almost word for word in another chapter, write it anew: an
  introduction or a conclusion names a finding of the chapters in other words and shorter, and never copies their
  sentences (e.g. six such sentences in the introduction and the conclusion).
- For every verbatim quote: `paper find-quote <key> "<quote>" --page <page>`. Fix quotes that are not
  `verified`.
- `paper ai-log <chapter ID>` (records mode and cited sources in `logs/ai_log.md`).
- `paper state set <chapter ID> waiting_for_user`.

## 4. Checkpoint
Tell the user in a few lines: file, length in words (the number `paper claims sync` prints, which STATUS.md and the
reports use too; never count with `wc`), which sources are cited, where `[MISSING SOURCE]` stands
(and that `/paper:followup` can search narrowly for it, only with their consent), and each contradiction between a
result of an own analysis and a source (2). **No chapter text in the chat**,
not even a part of it (earlier: the texts flooded chat and panel): give the file as a link
(`[04_chapters/<chapter ID>.md](04_chapters/<chapter ID>.md)`) and ask the user to read it there (the panel's page
Chapters links it too). The approval covers exactly the text the file holds when they approve. Ask them to read it:
approve, or what to change. If they ask to see a passage in the chat, show only that passage.
This rule is only for chapter texts: the writing order, the sources of a chapter, open points and everything else
short that the user confirms stay in the chat, as in the other steps.
Never ask for the approval in the same message that only announces the chapter. Revise as often as wanted (back
to 2 and 3).

## Writing all at once (`all`)
Only when the user asks for it (`/paper:write all`, "write all chapters"). `paper write-order` names the batch: the
content chapters still to write; once they are all approved, the conclusion and the introduction (they rest on
approved chapters, never on drafts that may still change; say so if the user expected them in the first batch).
- Confirm the writing order first (0), then say in one sentence which chapters you write now, in that order, and
  that their texts will be in their files, not in the chat.
- Write the chapters one after another, each through 0 to 3 exactly as a single chapter (extracts, the rules of 2,
  `paper claims sync`, `paper similarity`, quotes), each one reading the chapters written before it. A chapter that
  stops with an error or a `[MISSING SOURCE]` does not stop the others; name it at the end.
- Then **one** message: per chapter number, title, link to its file, words, cited sources, open points
  (`[MISSING SOURCE]`, notes of the checks, contradictions between results and sources). No chapter texts in the chat. Ask the user to read the files and to
  approve them, all or by number, or to say what to change. Record each approval with `paper state done <chapter ID> --input <n>`; an
  answer that approves only some approves only those.
- Length: the batch keeps to the share of `target_words` that the chapters have together; say the total.

Only after an explicit approval: `paper state done <chapter ID> --input <n>`. For LaTeX projects this also
renews `main.tex`. Next: offer two equal ways on, one line each, without recommending one (earlier:
the user wanted both side by side; the panel shows them so too):
- check this chapter now with `/paper:check <chapter ID>`,
- or write the next chapter of the writing order with `/paper:write <next chapter ID>` (or the rest of the batch with
  `/paper:write all`) and check later; `/paper:check all` then checks
  every approved chapter in one go. The overview of all chapters (words,
cited sources, own thoughts) is `reports/4_chapters.md`; when the command says step 4 is complete, pass that on:
the user can stop here or go on with `/paper:check`.
