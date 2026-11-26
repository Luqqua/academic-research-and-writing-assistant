---
name: literature
description: Step 2 of an academic paper with the plugin "paper" - searches OpenAlex, EconBiz and CORE (Google Scholar only if switched on, as leads), checks every hit for a readable full text and a matching verified citation, and lets the user select sources. With a chapter ID it searches only for that chapter. Only on explicit request of the user.
argument-hint: "[chapter ID]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Agent
---

# Step 2: literature

Answer in the language set as `ui_language` in `project.md`. Short, concrete, no software jargon.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

**Commands that check sources take minutes** (`check-candidates`, `review decide`, `decide`, `fetch`, `import`):
each one may load PDFs from slow servers. Always run them with the Bash timeout 600000, and say before how long it
may take. If one is still moved to the background, do not end with "I wait": tell the user in one sentence that it
goes on by itself, that you continue as soon as it is done and that they need not do anything (e.g. the user saw only "I
wait" and broke the run off).

Ground rule: **search broadly, use strictly.** Only sources with a readable full text and a matching, verified
citation can be selected. You never decide that yourself; the scripts do. You never read `02_literature/inbox/`
or `02_literature/raw/` (the plugin blocks it).

## 0. Check
- `paper state check`. Step 2 `locked`: say that step 1 comes first (`/paper:topic`) and stop.
- `paper setup check`: if the PDF environment is missing, say that `/paper:setup` is needed first and stop.
  Its first line says whether the OpenAlex key arrived in this chat. If not, tell the user before the search starts
  (a free key from openalex.org goes into the plugin settings, then a new chat); without it OpenAlex is often
  blocked after one request. Do not run the search with OpenAlex if the user wants the key first.
  If Google Scholar is switched on but Node.js is missing, Google Scholar is not available; say so and search with
  the other services.
- Read `01_topic/topic.md`, the outline (`03_outline/outline.md` if step 3 is done, else
  `01_topic/outline_draft.md`) and the search settings (`paper set`, section "Search").
- Chapter ID `$ARGUMENTS` given: search only for this chapter. Otherwise for the whole outline.

## 1. Plan the searches and show them
Derive the searches from research question, chapters and search terms. Per active search profile at most
`max_queries_per_run` searches (the plugin refuses more), each with `results_per_query` hits:
- `scholarmcp`:
  - `mcp__plugin_paper_scholar__search_google_scholar_key_words` with `query`, `num_results`
  - `mcp__plugin_paper_scholar__search_google_scholar_advanced` with `query` and optionally `author`,
    `exact_phrase`, `title_only`, `num_results`, and `year_range` only if `year_from` or `year_to` is set:
    always with both values, `{"start": <year_from or 1900>, "end": <year_to or the current year>}`
- `econbiz`: `mcp__plugin_paper_econbiz__search_econbiz` with `query`, `size`, and from the settings
  `year_from`, `year_to`, `languages` (list), optionally `type` (`article` or `book`). Plan at least one query with
  `only_free: true` (EconStor, every hit has a free PDF); EconStor is small, so give it short queries of two or
  three words.
- `openalex`: `mcp__plugin_paper_openalex__search_openalex` with `query`, `per_page` and `year_from`, `year_to`,
  `languages`. It returns only works with a free PDF unless `only_fulltext: false`; with
  `allowed_versions: published_only` add `only_published: true`.
- `core`: `mcp__plugin_paper_core__search_core` with `query` (no quotation marks), `size`, `year_from`, `year_to`.
  Only hits with a download link; the metadata are often thin, the plugin checks them.
Never add an e-mail address to a search or to OpenAlex: the plugin sends the e-mail from the settings only to
Crossref (README, "Privacy").

German and English terms, few but precise queries (Google Scholar blocks on too many). Show the plan as a short
table (profile, words, filters) with the number of queries and the most hits they can bring (queries ×
`results_per_query`, before duplicates are merged) and ask: start, or change? Only after "start":
`paper state set 2 running`.

## 2. Search with the scout
Start the subagent `paper:scout` once. Give it the topic and the **exact list of calls** (full tool name +
arguments as JSON). It only runs the searches and answers with a short JSON: how many hits each search gave and
whether a service stopped. It does not rate; rating comes after the check, only for the few hits that are usable.
- If it reports that Google Scholar blocks (`stopped`): no question needed. Tell the user in one plain sentence,
  e.g. "Google Scholar lässt gerade keine automatischen Suchen zu; ich suche mit EconBiz und OpenAlex weiter."
  If `openalex` is not among the active profiles, run the planned Google Scholar queries instead with
  `paper openalex search <words>` (works without a key on a small shared daily budget; if OpenAlex refuses too,
  say that a free key from openalex.org in the plugin settings helps, or to try again later). Never retry Google
  Scholar in the same run.
- If it reports that OpenAlex was refused: pass on the plugin's own message in plain words (it says whether a key
  arrived and when OpenAlex is free again). Never call it "the daily limit is used up" on your own: that is wrong
  when the key did not arrive, and the user's own budget is then untouched.
- Then `paper add-candidates --all`: the script takes every hit of the stored answers in (duplicates merged, type,
  year and language filtered). Report the number of new candidates in one sentence.

## 3. Snowball (optional)
Ask briefly whether to follow references of up to three highly rated candidates (default: no). If yes, per
candidate `paper openalex snowball <id> --direction references` (or `cited_by`), then `paper add-candidates --all`.

## 4. Check, then rate
- `paper check-candidates --free-only` checks **every** candidate with a known free PDF link (citation data,
  retraction, full text, version, page numbers, readability), taking turns between the search services. About
  3 seconds per hit, so a few minutes; say so before, with the number of hits. Hits only Google Scholar found are
  not checked: they are leads for the list to get yourself. Its output ends with the reasons why candidates are not
  usable, grouped. Do not query `candidates.csv` yourself.
- After the check, say in two or three plain sentences what each service brought (table "What each search service
  brought" in `02_literature/search_log.md`).
- If clearly fewer usable sources are there than the paper needs (the line "usable" in `paper --json
  check-candidates ...`), run `paper check-candidates --until <number needed>` once: it goes on with the remaining
  candidates in a useful order and stops when enough are usable. Never check in many small rounds.
- **Rate:** `paper --json candidates --to-rate` lists every hit still without a rating, in one list: what passed the
  check, what waits for a decision, what is free only in the browser, then all others, the most cited first (also
  unchecked leads, e.g. from Google Scholar). Rated hits of relevance 2–3 that the plugin cannot use go into part B
  of the literature list. Rate **all** of them in this one pass, each on the 0–3 scale below from title, source and
  excerpt, with one short reason in `ui_language` for 2 and 3. Save
  `[{"kid": "...", "relevance": 0-3, "reason": "..."}]` with the Write tool as `_work/rating.json` (a list of more
  than 150 in several files of up to 150, `_work/rating_1.json`, …), then `paper add-candidates --rating <file>`
  for each. Afterwards `--to-rate` is empty; never ask for it again in rounds. Below the minimum relevance a
  candidate leaves the list.
  3 = central for the research question or a chapter, 2 = clearly useful, 1 = marginal, 0 = off-topic.
- **After the rating:** run `paper check-candidates --rated` once. It checks the relevant hits (rated 2–3) that the
  first pass skipped for lack of a known free link or left open after a network error. Say in one sentence how
  many were still open before and how many are now usable.
- The reading check by the agent comes **after the selection** (step 6), only for the chosen sources.

## 4b. Borderline cases (setting `source_review`, default on)
`paper review list` numbers the candidates a person decides with one look at the PDF: unclear version, only the
working paper free, a free PDF without register entry, a few hard pages; only rated hits, so marginal ones never
become questions. A hit free only in the browser is no question: it stands in part B of the literature list with a
link. If there are no cases, go on. Otherwise:
- Explain first, in two or three plain sentences: the plugin only uses sources it could check itself (readable full
  text, verified citation); for these few it needs one short answer from the user each; how many sources are
  ready already and how many cases follow.
- For at most 4 cases (the first in the list): `paper --json review show <no>` gives the question, `why` (what the
  plugin could not do alone), `importance` (how much the source matters for this paper), `recommended` (the
  suggested answer, may be empty), short passages from the PDF with their page, the citation as it would stand in
  the bibliography and the answers, each with `then` (what happens after it). You never read the PDF itself. Show
  each case as a short card: title, importance, why, the passages in quotation marks with page, the citation. The
  user can open the PDF in the panel (tab Sources, "Check briefly") or in the folder.
- For a case of kind `meta` whose citation lacks details (volume, pages, journal): `paper review sample <no>`
  writes the title page as a sample file; start the subagent `paper:reader` with this one file and the request
  for the details of the title page (its second task); save its JSON as `_work/fields.json` and run
  `paper review fields <no> --file _work/fields.json`. Only values that stand word for word on the title page are
  taken over; `review show` then marks them "title page". Do this for all such cases with one reader call.
- Ask in **one** AskUserQuestion, one question per case. Each question starts exactly with the case's prefix in
  the user's language ("Borderline case no. <no>:" / "Grenzfall Nr. <no>:"), followed by the short title, the
  PDF in brackets when `review show` gives one ("(PDF: 02_literature/inbox/c0094.pdf)"; the question window hides
  the cards above it, earlier: "where can I read the PDF?") and the question. The options are the answers' labels
  exactly as `review show` gives them and **in that order**; each
  option's description is its `then`. Add " (recommended)" / " (empfohlen)" after the label of the `recommended`
  answer, nowhere else. Corrections (e.g. volume and pages) come under "Other", in the user's own words.
- Per case: `paper review decide <no> <choice> --input <n>`, all cases of the round with the same input number
  (a case keeps its number until it is decided); for a correction
  `paper review decide <no> correct --set volume=32 --set pages=72-79 --input <n>` with only the values the user
  wrote (the command refuses others). If the citation is still incomplete, ask the user for the missing details.
  "Later" leaves a case open; do not ask again in this run. Never decide for the user.
- Say in one sentence per case what now happens to it (its `then`).
- Answer "I'll download the published version myself" (only the working paper was free): do the download as
  described in step 6 ("Getting a source yourself").

## 5. Short review and lists
- `paper selection` (numbers the complete candidates), then `paper abstracts`.
- Write `02_literature/review_short.md` (in `ui_language`): per complete candidate, under its number and title,
  one or two sentences on question, method, finding and relevance for the outline, **only from the abstract shown
  by `paper abstracts`**, and the note "(from the abstract only)". Without an abstract write just that. This text
  never supports a statement in the paper.
- Read `02_literature/selection.md` and the literature list `reports/2_literature.md` (generated by the plugin:
  A usable for the AI, B worth getting yourself, the rest counted).

## 6. Checkpoint: the literature list and the selection
`paper state set 2 waiting_for_user`. Tell the user in a few plain lines:
- **The result of this step is the literature list** `reports/2_literature.md` (also in the panel, page Sources):
  how many hits, how many usable for the AI (part A), how many worth getting yourself (part B), how many sorted out.
  Say that the parts add up, so nothing disappears unseen.
- **Part A:** the sources ready for the selection (`02_literature/selection.md`, short review in `review_short.md`).
  **Show them in the chat**, so the user can choose there (e.g. only a link to the short review
  was given, and it did not open): one line per source with its number, authors, year, short title and the one or
  two sentences of `review_short.md`, plus the "⚠" where it stands. The file links come in addition, never instead.
  Those marked "reading sample follows" are checked by the reader agent once chosen. A "⚠" under a source means weak
  quality signals of its journal (OpenAlex: open access but not in the DOAJ, or a low h-index outside the core list
  of the Leiden Ranking). Name these sources neutrally as a signal, not a verdict: the user
  decides whether to take them.
- **Part B:** run `paper top-sources` and show its output to the user unchanged (do not shorten it, do not drop the
  links: each entry has a link to click). Then offer to get one ("Getting a source yourself" below); the user can also
  do it later with `/paper:import <ID>`. Do this at the end of every literature search, also of a follow-up search
  (`paper top-sources --n 3` is enough there); the user can ask for it again at any time. If the user says they do
  not want one of the entries, run `paper skip <ID> --input <n>`: it leaves every list. A source already taken over
  is taken back with `paper remove-source <key> --input <n>`; a citation key the user wants different is changed with
  `paper rekey <old> <new> --input <n>`, also in the chapters. Never move or edit these files by hand.
- several register entries fit: a borderline case; ask with its options as for every case (`paper review show`). Each
  option says what it is; "none" hides the hit. If the published version is not on offer, say that the user can get it
  through the library and import it.
- other open decisions (pending): page offset unsure. Explain the signals in one
  sentence each and let the user decide; then `paper decide meta <id> <value> --input <n>` and
  `paper check-candidates --kid <id>`. For the page numbering run `paper decide pages <id>` (no value), for an own PDF only after its
  reading check found it readable: it names what the user is to look at in the PDF (a proposal to confirm, or two PDF pages whose printed numbers they read). Then
  `paper decide pages <id> <offset or page:number,page:number> --input <n>` with exactly what the user said; the
  command refuses any other number. Never decide for the user. Borderline cases are step 4b.

Ask which sources to take: e.g. "all", "1-8", "1-8 without 5". The user's answer is logged with a number (shown
after the input). Then:
`paper confirm --input <n> <selection exactly as the user wrote it>` (for "without": `--reject <numbers>`).
`confirm` refuses if the selection is not literally in that input; then ask again instead of working around it.
It takes complete sources over at once; those whose reading sample follows are "chosen":
- **Reading check** for the chosen ones: say that a reader agent now looks at four sample pages of each, so that
  the plugin only takes over full texts it can read cleanly. `paper reading-check pending` lists their IDs. For each:
  `paper reading-check sample <id>`. Then start the subagent `paper:reader` once with the list of all sample files
  and the language for its reasons. For each ID store its verdicts unchanged:
  `paper reading-check verdict <id> --page <page>:<verdict>[:<reason>] ...` (one `--page` per sample page). The
  output says per source whether it was taken over or why not; tell the user in one sentence each.

**Getting a source yourself** (part B, entries with the command `/paper:import <ID>`, or a borderline
answer "… myself"): the citation is checked already. Run `paper fetch open <id>`; it prepares the citation file and
opens the page in the user's own browser (if it could not, it prints the link: give it to the user). Tell the user
plainly: which page is open, that they use the download button (logging in with their university account if the page
asks; not printing or "Export as PDF"), that they put the PDF into `own_sources/` (any file name), and to answer "done"
or say they could not get it. Wait for that answer. Then:
- "done": `paper import` checks it like every source (with the reading check as in `/paper:import`). If it says the PDF
  is not there, tell the user the folder again; never look for the file anywhere else;
- a printout from the browser (the message says so): say that its text is often damaged and offer to get the original;
- the user gives up on it: `paper fetch drop <id>`.

## 7. End
- Report which sources were taken over (keys).
- Ask whether the literature search is finished for now. Only on "yes" and with at least one source:
  `paper state done 2 --input <n>`.
- Say, as the command prints it, that step 2 is complete on its own: the literature list `reports/2_literature.md` is its result, and the user
  can stop here if they only wanted the research. To go on: `/paper:outline`, best in a new chat (this step leaves
  a long conversation behind; the state is in the files, so a new chat costs less and loses nothing).
- Running the step again later is fine: selected sources stay, new hits are added, checked ones are not downloaded
  again.
