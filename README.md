# Academic Research and Writing Assistant – a Claude Code plugin

**A plugin for Claude Code (Claude plugin) for academic research and writing:** "paper" takes your term paper or
thesis from the topic through the literature search to the finished text, and checks every citation against its
source.

**English** | [Deutsch](README.de.md)

Version 1.0.0-rc.3, beta · macOS (Apple silicon and Intel) · Linux untested · Windows follows

[What it is](#what-it-is) · [How it works](#how-it-works) · [How sources and statements are checked](#how-sources-and-statements-are-checked) ·
[Requirements](#requirements) · [Setup](#setup) · [Keys and settings](#keys-and-settings) · [Experimental: own analyses](#experimental-own-analyses) ·
[Privacy](#privacy) · [Limits](#limits) · [Help](#help)

## What it is

"paper" is a plugin for Claude Code. It guides a term paper, seminar paper, bachelor's or master's thesis in business
or economics through five steps, from the topic to a Word file, a PDF or a zip for Overleaf.

- **You decide:** the research question, the sources, when a chapter is done. Claude proposes, you approve.
- **Every citation is checked:** each statement taken from a source is looked up on the page it cites.
- **Only sources it could check:** a readable full text and citation data confirmed by a register.
- **Stop whenever you like:** every step ends with a report, e.g. step 2 alone gives you a checked literature list.

## How it works

After each step you look at the result and approve it, or have it redone. A panel beside the chat shows where you
stand and what comes next; `/paper:next` says the same in the chat.

<img src="docs/diagrams/flow.en.png" width="684" alt="Flow: topic, literature, outline, writing, checking, export">

Topic, literature search, outline, export and setup start only with their command (`/paper:topic`,
`/paper:literature`, ...). Writing and checking a chapter, and taking over a PDF of your own, Claude also starts when
you simply ask in the chat. Your approvals count only when you write them yourself, and only for what
you saw: an answer you gave before a chapter was revised does not approve the revision.

## How sources and statements are checked

Scripts check first, without AI. Claude only rates and proposes. Only you decide. Grey: script · blue: Claude or one
of its assistants · yellow: you.

### A source

<img src="docs/diagrams/source-check.en.png" width="316" alt="Checks of a source: script 1–7, Claude 8, you 9–10, reading assistant 11">

| # | Who | What exactly | If it does not pass |
|---|---|---|---|
| 1 | Script | **Settings:** kind of source (article, book, chapter, working paper, report; no theses), year, language | sorted out |
| 2 | Script | **Citation data:** title, first author and year must match an entry in Crossref, OpenAlex, DNB or EconBiz; missing details such as volume or pages are filled in from it | no match: sorted out (list B if relevant); several matches: you choose, or "none of them" |
| 3 | Script | **Retracted?** checked against the retraction data of Crossref and OpenAlex | sorted out; a source found retracted later (`paper recheck-sources`) can no longer be cited, and there is no final version until it is replaced |
| 4 | Script | **Free full text:** the PDF is downloaded, the published version first; paywalls, logins and blocks are never bypassed | no free PDF: list B if the source matters; free only in a browser: list B with a link; you put the PDF into `own_sources/` |
| 5 | Script | **Readability:** a text layer (no scan), no broken characters, columns in the right order; single bad pages are blocked | sorted out (list B if relevant), or you decide about single hard pages |
| 6 | Script | **Version:** published article, working paper or manuscript, from signs in the PDF and the register; allowed is what your setting allows. A cover sheet of the publisher or a repository in front of the article does not count | borderline case for you, or sorted out (list B if relevant) |
| 7 | Script | **Page numbers:** printed page numbers recognised, mapped to the PDF pages and matching the page range of the citation | you confirm the numbering with a look at the PDF (the plugin names the pages and accepts only what fits what it read), or the source stays out |
| 8 | Claude | **Relevance 0–3** to the research question and the chapters, from title, journal or publisher and abstract only, with a one-sentence reason: 3 central, 2 clearly useful, 1 marginal, 0 off-topic | below 2 sorted out (adjustable) |
| 9 | You | **Borderline cases** (unclear version, several register entries, missing details, single hard pages), decided with the PDF named in the question and, where there is one, a passage from it | you decide what happens to the source |
| 10 | You | **Your choice** from list A | not chosen: not used |
| 11 | Reading assistant | **Sample:** are a few pages of each chosen source cleanly readable? | unreadable pages blocked for quotes; more than half of the sample damaged: you decide; unreadable as a whole: not taken over |

A PDF of your own goes through checks 2 to 7 and 11. You put it into `own_sources/` and say "import"; you do not
have to give its citation: the plugin takes it from the hit of your search the PDF is, or from the register entry
of the DOI or ISBN on the first pages (only if title and first author stand there too), and shows it to you. For a
DOI the journal name and the first names come from the register, not from a short form. A citation you give
yourself still counts. Get the original PDF with the download button: a printout from the browser ("Export as PDF")
often loses columns and letters, and the plugin warns you about it.

A source you no longer want or a citation key you want different is no problem later: say so in the chat. A source can
be taken out as long as no chapter cites it; a new key is also changed in the chapters, and checked statements stay
checked.

### A statement in a chapter

<img src="docs/diagrams/statement-check.en.png" width="646" alt="Checks of a statement: script 1–3; a verbatim quote found by script 4 is verified at once, a paraphrase or figure goes to checking assistant and script 5–6, then you confirm in 7">

| # | Who | What exactly | If it does not pass |
|---|---|---|---|
| 1 | Script | **Extract per source:** every verbatim passage Claude relies on must stand exactly so in the full text | the passage is marked "do not use" |
| 2 | Script, while writing | Citations in a content chapter only from the **sources assigned to it**; in every chapter not from blocked pages, not from retracted sources and not from a full text changed outside the plugin. Claude changes a chapter only with its edit tools, so these checks always run; a change by script is blocked | the chapter is not saved; a statement from a source without a page only gets a note while writing, step 5 counts it as not supported |
| 3 | Script | **Closeness to the original:** passages taken over too literally without quotation marks; also sentences that stand almost word for word in another chapter | Claude rephrases them or quotes them verbatim; a repeated sentence is written anew |
| 4 | Script | **Verbatim quotes** searched character by character on the cited page | another page: not supported; only similar: check by hand |
| 5 | Checking assistant | **Paraphrases and figures:** proposes the evidence passage word for word and judges "fits", "partly", "does not fit" or "not found" | "partly": unclear; no passage or "does not fit": not supported |
| 6 | Script | looks for that **passage on the cited page** | on another page: not supported (wrong page) |
| 7 | You | **confirm** each paraphrase or figure whose passage was found, one by one or all at once (a verbatim quote found on its page counts as verified at once) | only then the statement counts as verified |

**Not checked:** own thoughts (marked `[OWN: …]`) and tables, formulas and figures in the sources; those you check
by hand. Relevance is rated from title and abstract, not from the whole text. While `[MISSING SOURCE]` stands in a
chapter, there is no final version.

## Requirements

**Short version:** you need the Claude app and a Mac. Everything else the plugin can install for you with one command,
`/paper:setup`, and only after you agree to each item. Nothing is installed on your whole computer: all of it goes
into the plugin's own data folder (on macOS under `~/.claude/plugins/data/`, it survives plugin updates), so deleting
that folder removes it again. No account, no administrator rights, no server of the plugin.

### What you bring yourself

| What | Details |
|---|---|
| Claude | the desktop app (Code tab) or VS Code with the Claude Code extension, version 2.1.299 or newer, plus a Claude subscription or API access |
| Computer | macOS (Linux is untested, Windows follows) |
| Internet | for searching, checking citation data and the downloads of the setup |

### What the plugin needs, and how it gets there

Only the first two are needed for every paper. The rest depends on what you want to do.

| Component | What for | Installed for you by `/paper:setup` | If you install it yourself |
|---|---|---|---|
| **Python** 3.9 or newer | runs the checks and the protection rules; without it the protection rules block everything in a paper project and tell you to run `/paper:setup` | the plugin's own copy: Python 3.12.15 from GitHub (python-build-standalone), about 25 MB, checksum checked | any Python 3.9+ is found by itself (`python3` on your PATH, Homebrew, python.org). On a Mac, `/usr/bin/python3` only counts once the Xcode command line tools are installed (`xcode-select --install`) |
| **PDF reader** (`pypdfium2` 5.9.0) | turns the full texts of your sources into text with page numbers; needed for every source | into the plugin's own environment `.venv`, about 4 MB from PyPI | `python3 -m pip install pypdfium2==5.9.0` into the Python the plugin uses, or set the variable `PAPER_VENV_PYTHON` to a Python that has it. Use exactly this version: newer ones need macOS 12 or later |
| **Node.js** 20.19+, 22.14+ or 23+ | only for the search in Google Scholar, which is off by default. The search in EconBiz, OpenAlex and CORE and the checks at Crossref, OpenAlex and the national library run on Python alone | portable Node.js 24.21.0 from nodejs.org, about 55 MB, checksum checked, only if no suitable Node is installed | any suitable Node on your computer is found by itself (Homebrew, nvm, `/usr/local/bin`) |
| **Pandoc** | Word export | Pandoc 3.9 as the Python package `pypandoc_binary` 1.17, about 25 MB from PyPI, into `.venv` | `brew install pandoc`; a `pandoc` on your PATH is found |
| **TeX** (`latexmk` and `biber`) | PDF export on this computer; not needed if you use Overleaf (the Overleaf export needs nothing) | Tectonic 0.17.0 and Biber 2.17, 50–110 MB (the first PDF loads another 40 MB), checksums checked, only if no TeX installation with `latexmk` and `biber` exists | install MacTeX or BasicTeX with `latexmk` and `biber`; they are found by themselves |
| **Statistics packages** (beta) | only for the experimental own analyses, off by default | `pandas`, `numpy`, `scipy`, `statsmodels`, `matplotlib`, `openpyxl` in fixed versions, about 330 MB from PyPI, into `.venv` | `<data folder>/.venv/bin/python -m pip install pandas==2.3.3 numpy==2.3.5 scipy==1.16.3 statsmodels==0.14.5 matplotlib==3.10.0 openpyxl==3.1.5` (these versions were tested together) |

**How the automatic installation works:** `/paper:setup` lists what is missing, with size and source, and Claude asks
for each item before anything is downloaded. Downloads of programs are checked against a fixed checksum; Python
packages, with all their dependencies, are installed in a fixed version and checked against the checksums of their
files (`pip --require-hashes`). You can say no to any item and run `/paper:setup` again later.

**How to check what is there:** ask Claude to run `paper setup check`. A tick (✓) means ready, a dot (•) means
recommended and missing, a circle (○) means optional. The first line also shows whether your OpenAlex key arrived
(see Keys and settings). After installing something yourself, run it again to see that the plugin found it.

### If the automatic setup does not work

The minimum that really has to be there is **Python and the PDF reader**. Node.js is not part of it: you only need it
if you switch on the search in Google Scholar. Pandoc and TeX are only for the Word and PDF export.

1. **Install Python 3.9 or newer** yourself (the installer from python.org, or `brew install python`). Check in the
   Terminal: `python3 --version`.
2. **Create the plugin's environment and install the PDF reader** (Terminal; this is exactly what the setup does):
   ```
   python3 -m venv ~/.claude/plugins/data/paper-academic-research-and-writing-assistant/.venv
   ~/.claude/plugins/data/paper-academic-research-and-writing-assistant/.venv/bin/python -m pip install pypdfium2==5.9.0
   ```
   The folder `~/.claude/plugins/data/paper-academic-research-and-writing-assistant` is the plugin's data folder if you installed it from the
   marketplace `academic-research-and-writing-assistant`; `paper setup check --json` shows the real one as `data_folder`.
3. **Only if you want them:** Node.js, Pandoc or TeX as in the table above.
4. **Start a new chat** and ask Claude to run `paper setup check`. "PDFs lesen / Reading PDFs" should show a tick.

## Setup

**You need:** what is listed under [Requirements](#requirements).

**Install in the desktop app:** click **+** next to the prompt box → **Plugins** → **Add marketplace** →
`Luqqua/academic-research-and-writing-assistant` → add the plugin **paper** for your user account.

**Install in VS Code:** type `/plugins` → tab **Marketplaces** → add `Luqqua/academic-research-and-writing-assistant` → tab **Plugins** →
**Install** next to **paper** → **Install for you**. Right after installing, a form asks for the plugin's settings
(see below); all of them can stay empty.

In a terminal it is one line: `/plugin install paper --marketplace Luqqua/academic-research-and-writing-assistant`.

**First start:**
1. Type **`/paper:setup`** once, in any folder. It lists what is missing (the plugin's own Python, the PDF reader,
   optionally Word and PDF export) with size and source, and sets up only what you tick, in the plugin's own data
   folder.
2. Create an **empty folder** for your paper and open it (VS Code: File → Open Folder; desktop app: choose the folder
   for the session). When asked whether you trust the folder: **yes**, otherwise Claude asks before every search.
3. Type **`/paper:init`**. The panel opens beside the chat and suggests each next step.

### Keys and settings

All of these can stay empty; the plugin works without them.

| Setting | What for | Recommended |
|---|---|---|
| OpenAlex API key | your own daily budget for searching and checking at OpenAlex; without it you share a small free one, which is often used up. After entering it start a new chat; `paper setup check` then shows whether it arrived | **yes**, free at openalex.org |
| CORE API key | switches on the search in CORE (open access papers from university repositories); their PDFs mostly open only in a browser, so they land in list B | optional, free at core.ac.uk |
| E-mail for Crossref | more reliable checks of citation data; sent to Crossref only | optional |
| Hits per search | how many hits each search brings, 1 to 20 | 20 |
| Language / Sprache | en or de; empty = the language of your computer | as you like |
| Semantic Scholar API key, delay between Google Scholar queries | only for Google Scholar, which is off by default | leave as they are |

Keys are stored by Claude Code as secrets, never in your project. **To change them later:** in VS Code `/plugins` →
the gear icon next to **paper**; in a terminal `/plugin` → **Installed** → **paper** → **Configure options**. The
terminal, the desktop app and VS Code on one computer share these settings.

Settings of a single paper (title, type of paper, citation style, search services, years, allowed versions) are in the
panel under **Settings**; the defaults fit most papers.

## Experimental: own analyses

**Experimental and switched off by default.** Besides the literature, a paper can use your own data: a survey
(exports of LimeSurvey, Google Forms or Microsoft Forms) or public statistics (Eurostat, World Bank).

- **Switch on:** panel → **Settings** → **Analyses**, then `/paper:data`. Switched off again, the paper goes on
  without them; chapters that still use their results are named until they are revised.
- **How it works:** Claude never sees your raw data, only column names and summarised values. Claude drafts an
  analysis plan and you approve it; a script then computes the figures on your computer, after asking you. You
  approve results and report, and a chapter can only refer to approved results, never type a number itself.
- **Where the data come from:** every data file is recorded with its source, download date, selection and checksum;
  the data source is cited like literature and listed in an appendix of the paper.
- **Results that contradict the literature or add nothing:** the outline step says for each analysis whether its
  results support or contradict the literature; a contradiction is discussed in the chapter as a finding, never left
  out. An analysis that adds nothing can be dropped at any time, with its reason; chapters that still use it are named
  until they are revised.
- **Privacy rule:** groups under 5 answers stay hidden, and a table may not repeat a row of your data. Only for a
  data source you record as holding **no details about persons** (public statistics, a database of land deals) is
  this rule off, on your word.

**What changes in each step when the module is on** (switched off, none of this happens and Claude does not even
ask about analyses):

| Step | With own analyses |
|---|---|
| 1 Topic | Claude suggests analyses where they carry the paper; you decide. |
| 2 Literature | unchanged |
| 2b Data | a step of its own between literature and outline: analysis plan, your approval, the script, results and report, the origin of each data file. |
| 3 Outline | each analysis is judged like a source of the literature: assigned to chapters or dropped, and compared with the literature (supports, partly supports, contradicts). |
| 4 Writing | a chapter with results cites the data source at least once, or it is blocked; tables and figures get the line "Source: own calculation based on ...". |
| 5 Checking | result numbers are checked against the approved calculation. |
| Export | appendix "Data sources" (can be left out) and the statement of own contribution, which names dropped analyses with their reason. |

**When results do not fit the outline:** Claude offers four ways and recommends the first: (1) keep the analysis and
discuss the contradiction in its chapter, (2) adjust the outline, (3) revise the analysis in `/paper:data` and judge
it again, (4) drop it. Claude never proposes to drop an analysis only because its results contradict the literature
or your expectation. Nothing changes by itself: the outline stays as you approved it until you change it, and dropping
an analysis after a chapter was written names the chapters that still use it but does not mark them as outdated.

## Privacy

The plugin has no server and no account of its own; everything stays in your project folder. The main data flows:

| To | What | When |
|---|---|---|
| Anthropic (Claude) | your messages and the files Claude reads (topic, outline, full texts, chapters) | while you work with Claude |
| EconBiz, OpenAlex, CORE (core.ac.uk); Google Scholar only if switched on | your search words; your OpenAlex or CORE key, if you entered one | during a literature search |
| Crossref, OpenAlex, DNB, Open Library | title, author, year, DOI or ISBN of a hit; your e-mail only to Crossref, only if you entered it | when sources are checked |
| publishers and repositories | the download of a freely available PDF | when sources are checked |
| Eurostat, World Bank | the dataset code and your filters | only for own analyses (experimental) |
| GitHub, PyPI, nodejs.org, SourceForge | downloads of the plugin's tools | only during `/paper:setup`, after you agree |

- **Your other files stay yours:** of your own folders the plugin reads only `own_sources/`, what you put there yourself. It never looks into your Downloads folder.
- **Your own data** are never read by Claude: only column names and summarised values, no row, no free text answer.
- **Switched off on purpose:** the cloud language model of the bundled Google Scholar tool ScholarMCP and its own
  PDF import; a test keeps them off. Claude's own web tools (WebSearch, WebFetch) are not used in a paper project.
- **Keys and your e-mail** are not handed to Claude: the plugin keeps them in a file of its data folder that the
  protection rules close to Claude, and never writes them into its cache.

Every single data flow: [paper/docs/PRIVACY.md](paper/docs/PRIVACY.md). Honest to the best of our knowledge, not
legally reviewed.

## Limits

- Paywalls, logins and blocks are never bypassed, and access through your university library is not used. What the
  plugin cannot get freely, it recommends you to get yourself (list B), at the end of every search with a link to
  click for each.
- It does not replace reading your paper and answering for it.
- Tables, formulas and figures in sources are checked by you, not by a script.
- The protection rules are thorough, but no operating-system sandbox.
- macOS only so far; Linux is untested, Windows follows.

**Costs:** the plugin is free; working with Claude uses your Claude subscription or API credit. A whole paper reads a
lot of text, so start each step in a new chat: everything is saved in the project files.

## Help

| What happens | What helps |
|---|---|
| Claude asks before every search | trust the project folder; `/paper:next` brings the rules up to date |
| The panel does not appear | `/paper-panel`; after an update start a new session |
| "Python is missing" | `/paper:setup` |
| OpenAlex is blocked although you entered a key | ask Claude to run `paper setup check`: its first line says whether the key arrived and whether OpenAlex accepts it; if not, check the setting and start a new chat |
| A source has odd line breaks or words like "diIerent" | it is probably a printout from the browser: get the original PDF with the download button and import it |
| You don't know how to go on | `/paper:next`, or ask in the chat |

## License

The plugin is free for non-commercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE): for yourself,
for study and research, and at universities and other non-profit organisations. Commercial use needs a separate
licence. What you write with the plugin is yours; the licence covers only the plugin. Third-party parts keep their
own licences ([THIRD_PARTY_LICENSES.md](paper/THIRD_PARTY_LICENSES.md)).
