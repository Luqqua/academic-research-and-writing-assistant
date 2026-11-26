---
name: next
description: Tells where the academic paper stands and what to do next, with the counters of sources and checked statements. Use it when the user asks how to continue, where they stand, what the status is or what the next step is.
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read
---

# Where do I stand, what comes next?

Answer in the language set as `ui_language` in `project.md` (`en` = English, `de` = German). The panel "Paper"
beside the chat shows the same; mention it once if the user seems not to know it (`/paper-panel` opens it).

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

1. Run `paper --json status`. It checks whether files changed since a step was completed, renews `STATUS.md` and
   returns the steps, the next command and the counters.
   - If the command reports that there is no project here: say so in one sentence and offer `/paper:init`. Do
     nothing else.
2. Run `paper import --check-only` (only looks at `own_sources/`, changes nothing) and read `STATUS.md`.
3. Answer in **two to five sentences**, without software jargon and without internal names:
   - where the user stands (which step, what is done) and the counters in one line (usable sources; statements
     with evidence / still open, only if there are any),
   - what comes next and **which command** starts it (`next_command`). If `next_also` is set, there are two
     equally good ways on, as the panel shows them side by side (e.g. check the approved chapter now, or write the
     next chapter first and check later): name both, one line each with its command and its reason (`why`), and
     recommend neither,
   - **explicitly** if something is outdated: what changed, and that they can run the step again or say the change
     did not matter; only after their explicit "it did not matter" run `paper state accept <target> --reason
     "<their words>" --input <n>` (n = the number of that answer),
   - a chapter whose text changed after the approval needs a new approval: ask them to read it (panel, tab
     Chapters) and approve it,
   - open notes from `STATUS.md` (own sources without a citation file or new pairs to import with
     `/paper:import`, key sources recommended to get yourself, setup missing → `/paper:setup`),
   - **explicitly** if protected files were changed outside the plugin: name them; they can keep the change
     (`paper integrity --accept --reason "..." --input <n>`, only after their consent, given after you named the
     change) or get the earlier version back (`paper versions`, then `paper restore <backup> --input <n>`, only after
     their consent; the plugin's own records in `logs/` are never put back),
   - if `STATUS.md` says the permission rules are not up to date: run `paper permissions` (it only renews the
     plugin's own rules in `.claude/settings.json`) and say so in one sentence.
4. Do **not** start anything else yourself. If the next command is `/paper:write`, `/paper:check` or
   `/paper:import`, ask: "Shall I start it?" and start it only on "yes"; with two ways (`next_also`) ask which of
   the two they want and start only the one they name. Every other step (topic, literature,
   outline, export, setup, a new project, own analyses) only the user starts: name the command and say that the
   panel's suggestion puts it into the prompt box.

Do not list all files.
