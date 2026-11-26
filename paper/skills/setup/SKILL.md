---
name: setup
description: Sets up this computer once for the plugin "paper" in one guided pass - shows what is missing (own Python, reading PDFs, Google Scholar search, Word and PDF export, own analyses) with size and source, installs what the user agrees to into the plugin's own folder, and says what comes next. Only on explicit request of the user.
argument-hint: "[probe]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) AskUserQuestion
---

# Set up this computer

Language: `${user_config.ui_language}` (`en` = English, `de` = German). If that is empty, use the language the
user writes in (`paper doctor` shows the language of the computer under "Language"/"Sprache"). No software
jargon: say "reading PDFs", not "pypdfium2 venv".

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

Nothing is installed globally: everything goes into the plugin's own data folder and survives plugin updates.
**Every download needs the user's consent first.** Every download has a fixed version and is checked against a
fixed checksum.

## 1. What is there
Run `paper setup check`.
- If it ends with "no working Python 3.9 or newer found" (exit code 3), nothing else works yet. Explain in one
  sentence that the plugin needs Python for its checks and offers its own copy (about 25 MB from GitHub, checksum
  checked, only in the plugin's folder). Only after "yes": `paper setup python`, then `paper setup check` again.
  If the user does not want it: they can install Python 3.9 or newer themselves (python.org); stop here.
- Otherwise the output lists each component with what it does, its size and source, and whether it is set up
  (✓ set up, • recommended, ○ optional). `paper --json setup check` has the same under `components`.

## 2. Choose
If everything recommended is set up: say so in one sentence and go to step 4.
Otherwise show the missing components as a short list (name, what for, size, from where), then ask ONE
AskUserQuestion (single choice) "What should I set up now?" with always these options:
- "The recommended ones (<total size>)" (Recommended): every missing component marked recommended,
- "Choose myself": then a second AskUserQuestion with `multiSelect: true`, one option per missing component (at most
  four per question; with more, two questions), the label in plain words with the size (e.g. "PDFs lesen (4 MB)"),
  the recommended ones marked "(Recommended)". "Own analyses (beta)" is only for users who want to analyse their
  own data; never mark it recommended.
- "Install nothing – I have installed the requirements myself": its description names the link to the
  requirements that `paper setup check` prints in its last line (earlier: the user had everything
  and found no way to say so). On this answer install nothing and go to "Nothing installed" below.
Anything left out can be set up later with `/paper:setup`.

**Nothing installed:** run `paper setup check` again (it finds what the user installed themselves: a Python 3.9+,
Pandoc or TeX on the PATH, the PDF reader in the plugin's environment or in `PAPER_VENV_PYTHON`). Say in one or two
sentences what it found. If something recommended is still missing, name it, say what does not work without it
(without Python and the PDF reader the protection rules block every paper project) and give the link to the
requirements with its section on installing by hand; the user can run `/paper:setup` again at any time. Then step 4.

## 3. Install
`paper setup install <ids>` with the ids of the chosen components from `paper --json setup check`
(`python`, `pdf`, `node`, `word`, `pdf_export`, `data`), all in one call. It installs in the right order, goes on
if one fails, and prints one line per component and the next step. Say before that it may take a few minutes.
Report the result in two or three sentences, with the lines it printed for anything that failed.

## 4. Finish
- If the output says the Google Scholar search needs a new session: tell the user exactly that sentence. Before
  that, `/mcp` shows the Scholar server as failed; that is expected and blocks nothing.
- Tell the user the next step from the output: `/paper:init` in an empty folder for the paper, or `/paper:next`
  in an existing project.
- When Claude Code asks whether to trust a new project folder, answer yes: only then the plugin's permission rules
  apply, otherwise Claude asks before every search.

## Optional: settings and test search
- Plugin settings (dialog "Manage plugins" → paper → configure), only if the user asks:
  - language (empty = the computer's language),
  - OpenAlex key (optional, free at openalex.org): without it OpenAlex works on a small daily budget shared with
    everyone on the same network,
  - e-mail for Crossref (optional, only sent to Crossref),
  - delay between Google Scholar queries (default 1000 ms).
- Test the servers (no query to Google Scholar): `paper setup probe scholarmcp` and `paper setup probe econbiz`.
  A real test search only with argument `probe` or on request, after asking, because it sends one query to Google
  Scholar: `paper setup probe scholarmcp --query <two or three words> --n 3`.
- Own search profiles for other MCP servers: see `${CLAUDE_PLUGIN_ROOT}/profiles/README.md`;
  `paper profiles check <name>` shows which fields of a profile were filled after a search.
