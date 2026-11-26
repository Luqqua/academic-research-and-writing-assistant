---
name: export
description: Export of the academic paper with the plugin "paper" - PDF, Word (.docx) or a zip for Overleaf into 06_export/, in the citation style of the project. A final version only when every chapter is approved and checked; otherwise a draft on explicit request. Only on explicit request of the user.
argument-hint: "pdf | word | overleaf | report <step 1-5> [bib]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read
---

# Export

Answer in the language set as `ui_language` in `project.md`. Short, no software jargon.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

## Report of a step
If `$ARGUMENTS` starts with `report`, or the user wants the report of a step or the literature list to take away:
`paper report export <step> [--format bib]`. Word needs Pandoc; if it is missing, explain and ask yes or no in a
question of its own exactly as in 1 below, and only after "yes" run `paper setup word`. BibTeX (only step 2, the
literature list, for Zotero or Citavi) needs nothing. Say where the copy is (`06_export/reports/`) and that nothing
in the project changed; for BibTeX, that entries marked "citation not checked" come from the search service and
should be checked before citing. Then stop; the rest of this skill is about exporting the paper.

## 0. Which format
Format: `$ARGUMENTS`. If empty, ask with three options (AskUserQuestion), recommended first:
- **Overleaf** (recommended without own TeX installation): a zip to upload to overleaf.com ("New project" →
  "Upload project"); Overleaf makes the PDF. Nothing to install. The zip holds only main.tex, preamble.tex, refs.bib,
  the chapters and the results of approved analyses, never full texts or raw data.
- **PDF** on this computer: with an own TeX installation (latexmk and biber), otherwise Tectonic and Biber in the
  plugin's folder (see 1).
- **Word** (.docx): through Pandoc, citations and bibliography in the citation style of the project.

Name the title that will stand above the paper (`paper set` shows `title`; empty means the first line of the topic
in `project.md`) in the format question. If it is empty, or reads like the assignment rather than a title (hints
such as "e.g.", "may be selected", alternatives in brackets), propose a short title in the same AskUserQuestion; the
user's choice is recorded with `paper set title "<title>" --input <n>` before the export.

## 1. Check
- `paper export --check` lists what stands against a final version (chapters not approved or not checked,
  `[MISSING SOURCE]`, open steps). If the list is not empty, show it and offer: finish first (name the next
  command, e.g. `/paper:check <chapter>`), or a **draft** now. A draft only after an explicit "yes": its title and
  file name say "draft".
- `paper setup check` shows what the format needs:
  - Word and Overleaf with Markdown chapters need Pandoc. If missing: explain (pypandoc_binary 1.17, about 25 MB
    from PyPI, into the plugin's folder) and ask yes or no in a question of its own; choosing the format is not the
    consent. Only after "yes": `paper setup word`.
  - PDF without own TeX installation: explain (Tectonic 0.17.0 from GitHub, about 22 MB, and Biber 2.17 from
    SourceForge, 25–90 MB, both checked against fixed checksums, into the plugin's folder; the first PDF also loads
    the TeX files it needs, about 40 MB, from Tectonic's server, which learns only which files are loaded). Offer
    Overleaf as the way without installation. Only after "yes": `paper setup pdf`.

## 2. Export
`paper export <pdf|word|overleaf>` (add `--draft` only after the user's "yes" to a draft). It writes into
`06_export/`, backs up an earlier file of the same name to `_versions/` and notes the export in `logs/decisions.md`.
`[OWN: ...]` markers are removed; in a draft `[MISSING SOURCE]` stays visible.
Ask once whether to add the **statement of own contribution** (who decided, wrote and computed what, built from the
project's records; useful where the university asks how AI was used). On "yes" add `--contribution`: it is written
as `<name>_contribution.md` beside the export. If the rules on AI use in `project.md` ask for the use to be marked
(`paper export --check` then names them), say so in the question and recommend "yes".
With own analyses the paper gets an appendix **"Data sources"** after the bibliography: per data source its
citation, publisher, address, download date, the selection before the download and each file with its checksum, so
a reader can see exactly which data were analysed. Under every table and figure stands "Source: own calculation based
on ...". Say so in one sentence; only if the user does not want the appendix add `--no-data-appendix` (the data
sources stay in the bibliography and under the tables).
If the export prints a note on the rules on AI use (no statement beside the file, e.g. after "no", or because the
statement could not be built), pass it on in plain words: the paper is not ready to hand in until the AI use is
declared, by the statement or by the university's own form (earlier: the statement failed, the paper
was exported without it, and nothing said that the rule "AI use must be marked" was still open).

If the PDF run fails, show the error lines it reports. Typical causes: a package in `preamble.tex` that is not
available, or a LaTeX error in a chapter (name the chapter). Do not change chapters on your own; propose the fix.

## 3. Tell the user
File and where it is. For Word: the citation style used (an own `.csl` file in `06_export/` replaces it, and
`06_export/template.docx` sets fonts and margins). For Overleaf: the three clicks to upload. Remind briefly that
the export does not replace reading the whole paper once more.
