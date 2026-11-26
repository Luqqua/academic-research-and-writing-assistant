---
name: init
description: Creates a new project for an academic paper in the current folder (folder structure, project.md, STATUS.md, rules, permissions). Only on explicit request of the user.
argument-hint: "[project name]"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read AskUserQuestion
---

# Create a new project

Language: `${user_config.ui_language}` (`en` = English, `de` = German). If that is empty, use the language the
user writes in. No software jargon.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

1. **Check the folder.** Tell the user the current working folder (result of `pwd`) in one sentence. One project
   per paper, so this must be a separate, preferably empty folder that the session was started in.
   - If it is the home folder, the desktop, Documents or Downloads themselves, or a folder full of files that have
     nothing to do with a paper: create nothing. Say in two sentences: create a new, empty folder and open it
     (VS Code: File → Open Folder; desktop app: choose the folder for the session), start a new session there and
     run `/paper:init` again. Then stop.
   - Never create the project in another folder (no `--dir`) and never ask where it should go: only a session
     started in the project folder gets the project's permission rules and logs every input.
2. **Project name.** Project name: `$ARGUMENTS`. If it is empty, ask for it in the same question round as below
   (short, e.g. "What should the project be called? For example 'Term paper platform economics'").
3. **Two questions in ONE AskUserQuestion** (suggested answer first):
   - Language in which the plugin talks to the user: "Deutsch" / "English". Suggest `${user_config.ui_language}`
     if it is set, otherwise the language of the computer (`paper doctor`, line "Language"/"Sprache"), otherwise
     the language the user writes in. The paper itself can be in another language; that is asked in step 1.
   - How the chapters are written: "Plain text (Recommended if you do not know LaTeX)" → `markdown`, or "LaTeX
     (if you work with LaTeX or Overleaf)" → `latex`. Both give Word, PDF and Overleaf at the end; the choice
     only matters if you edit chapter files yourself. It can be changed later, but existing chapters are not
     converted.
4. **Create:** `paper init --name "<name>" --format <markdown|latex> --lang <de|en>`
   - If the command reports that the folder is not empty: show the user the files named and ask whether the
     project should be created here anyway. Existing files are never overwritten. Only on "yes" call it again
     with `--force`.
   - If it reports another error: explain the message in plain words and stop.
5. **Result.** Summarise in two or three sentences what was created (without listing all files). Mention:
   - The panel "Paper" beside the chat shows where the paper stands and what to do next (`/paper-panel` opens it).
   - When Claude Code asks whether to trust this folder: yes. Only then the plugin's permission rules apply;
     otherwise Claude asks before every search.
   - In the folder `own_sources/` the user can put PDFs they got themselves and then write the citation into the
     chat; Claude writes the citation file exactly as given (the panel's page "Sources" says the same).
   - If `paper setup check` lists something recommended as not set up: `/paper:setup` once.
   - Next step: `/paper:topic`.
