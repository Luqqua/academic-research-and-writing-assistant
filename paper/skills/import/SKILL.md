---
name: import
description: Takes own sources of the user from own_sources/ into an academic paper project of the plugin "paper" - the plugin finds the citation of a PDF itself (a citation file .bib or .ris with the same name is optional); citation and full text are checked like every other source. Only on explicit request of the user, as the command or in plain words in the chat (e.g. "I put a PDF into own_sources, its citation is ...").
argument-hint: "[candidate ID from part B of the literature list]"
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Agent
---

# Take over own sources

Answer in the language set as `ui_language` in `project.md`. Short, one sentence per file.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code. Never change the
user's PDF either (no cutting off pages, no packages installed for it): if the plugin does not take a PDF, tell the
user what it said and what they can do (earlier: a cover page was cut off with a pypdf installed
into the scratchpad).

**Commands that check sources take minutes** (`import`, `review decide`, `decide`, `fetch`): always run them with
the Bash timeout 600000. If one is still moved to the background, do not end with "I wait": tell the user in one
sentence that it goes on by itself, that you continue as soon as it is done and that they need not do anything.

0. **A candidate ID given** (`$ARGUMENTS`, e.g. from part B of `reports/2_literature.md` or the panel): read its
   entry there and say in one sentence why it matters and what happens now. Then do the download as in
   `/paper:literature`, step 6 "Getting a source yourself" (`paper fetch open <id>`, wait for "done"), and go on with
   step 1 below.
   **Downloads in the browser.** `paper fetch list` shows sources waiting for the user's download. The plugin looks
   only into `own_sources/`: a PDF comes in when the user puts it there.
   If the user wants to get one of the sources in part B of `reports/2_literature.md` (panel "Worth getting
   yourself"), say why it matters, then `paper fetch open <id>`: it prepares the citation and opens the page in the
   user's browser. Tell the user to download the PDF, put it into `own_sources/` and answer "done".
1. `paper import --check-only`: shows per file in `own_sources/` what is there. If nothing is there, explain in
   three sentences how it works and stop:
   - copy the PDF into the folder `own_sources/` (any file name) and say "import";
   - the plugin finds the citation itself (a hit of the search, or a DOI/ISBN on the first pages whose register
     entry has the PDF's title and first author) and shows it; the user needs to write nothing;
   - only if it finds nothing, ask for what is missing (read the title page with `paper pdf-to-md <pdf> _work/<name>.md` first and offer
     what it says); a citation file of their own with the same name is the expert way.
   **A printout from the browser** (the result line says so): say in one sentence that its text is often damaged and that
   the original from the download button is cleaner; it is the user's choice to replace it. If `paper import` pairs a
   citation file with a PDF of another name, say so; if it reports a doubtful pair, ask whether they belong together.
   **Report what was recognised**: the result line of `paper import` names the citation and how it was found
   ("recognised through the DOI …", "recognised as a hit of your search"); give it to the user in one sentence per
   file, so they can see whether it is right. A correction comes in their words; enter it checked (never change a
   field only so that a check passes). Where the plugin took the register's journal name or first names instead of a
   short form, say so.
   **The user's citation counts** (earlier: a refused citation was changed from "journal article"
   to "web page" until it passed, and a year the assistant itself doubted stayed in). Write it exactly as given;
   never change the kind of source or a field so that a check passes. If a detail looks doubtful, say why once and
   ask; if `paper import` refuses the citation, say what is missing and ask for it. A PDF the user left in the
   project folder itself: move it into `own_sources/` under the key's name and say so. Look into a PDF in
   `own_sources/` with `paper pdf-to-md <pdf> _work/<name>.md` (or a file in your scratchpad), never with the Read
   tool; the quarantine `02_literature/inbox/` is closed to it.
2. `paper setup check`: without the PDF environment say that `/paper:setup` is needed first and stop.
3. `paper import`: checks every pair (citation against the registers where a DOI or ISBN exists, full text,
   version, page numbers, readability) and takes complete ones over directly (the user chose them by putting them
   there).
4. **Reading check** for sources that are complete except for it: `paper reading-check pending`, for each ID
   `paper reading-check sample <id>`, then the subagent `paper:reader` once with all sample files and the language
   for its reasons, then per ID `paper reading-check verdict <id> --page <page>:<verdict>[:<reason>] ...`.
   This takes the source over if everything else is fine.
   If most of a sample is damaged, the source stays open as a borderline case: `paper review show <id>`, ask with its
   question and answers, say that a printout from the browser is a common cause, then `paper review decide <id> <answer>
   --input <n>`.
5. Report per file in one sentence: taken over (with key), or why not and what the user can do:
   - PDF whose citation the plugin could not find (no hit of the search, no DOI/ISBN on the first pages): ask for
     the missing details or a `.bib`/`.ris` file of the same name; until then it is not used,
   - citation contradicts the PDF (e.g. journal pages, but the PDF is a working paper): get the matching
     version or citation,
   - printed page numbers not recognised reliably: the user can confirm the numbering (see below),
   - fields added from the register: name them, so the user can check them,
   - unreadable/scanned PDF: a better PDF is needed (no text recognition in the plugin). Say it on a line of its
     own with author, year and title, and how to get the original (download button of the publisher's page, not
     printing); STATUS.md and the panel keep naming it until the file is replaced or set aside with "_".
   - the registers could not be reached (the result line says so): the PDF is fine; tell the user to check the internet
     connection and say "import" again. Ask nothing about the citation then,
   - the same work (same DOI) is already a source: name the key; a second file of it (a download twice, "Name (1).pdf")
     leaves the folder or gets a "_" before its name; a really different version is a matter for `paper remove-source`.
   **Confirming the page numbering** (reason "printed page numbers not recognised reliably", or "pages differ" while the
   PDF is right): only once the reading check (step 4) found the PDF readable; for an unreadable PDF the user's look
   into it is wasted. Run `paper decide pages <id>` without a value. It says what the user is to look at, and you tell
   them
   in plain words which PDF page to open and which number they should see (one sentence, no jargon). Then:
   - the plugin proposed a numbering: on the user's "yes" run `paper decide pages <id> <offset> --input <n>`;
   - the plugin proposed none: ask for the printed numbers of the two PDF pages it names, and run
     `paper decide pages <id> <page>:<number>,<page>:<number> --input <n>` with the numbers exactly as the user gave
     them. The command refuses every other number; do not look for a way around it. If the user says there is no
     number or the samples disagree, the source stays out; say why in one sentence.
   **Changing it later.** A source the user no longer wants: `paper remove-source <key> --input <n>` (refused while a
   chapter cites it; the own files then get a "_" before their name). Another citation key: `paper rekey <old> <new>
   --input <n>`. Renaming the PDF in `own_sources/` changes neither.
6. If step 3 is done (`03_outline/outline.md`): ask for each new source which chapter it belongs to and record it
   with `paper assign <chapter ID> <key> --input <n>`. Otherwise this happens in `/paper:outline`.
