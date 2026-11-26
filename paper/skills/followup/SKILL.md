---
name: followup
description: Follow-up search of the plugin "paper" for statements without evidence ([MISSING SOURCE] or not supported) in one chapter - a narrow search whose hits go through the same checks as every source. Only on explicit request of the user.
argument-hint: "<chapter ID>"
disable-model-invocation: true
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Agent
---

# Follow-up search for missing evidence

Answer in the language set as `ui_language` in `project.md`. Short and concrete.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

Only for statements with `[MISSING SOURCE]` or status "not supported". New sources pass the same gate as in
step 2: only complete sources the user selects are used.

1. `paper check-claims <chapter ID>` and read `05_check/check_report.md`. Choose the statements without evidence
   (not more than five per run) and show them to the user.
2. For each, derive a **narrow** search with the active services: OpenAlex or EconBiz with precise words; Google
   Scholar advanced search (`exact_phrase`, `title_only`, `author`, `year_range` always with start and end) only if
   it is switched on, and its hits are leads to get yourself, not sources. Show the queries with their number (the
   limit per run applies) and ask: start, or change?
3. Start the subagent `paper:scout` with topic, the statements and the exact list of calls. It only searches.
   Then `paper add-candidates --all`, `paper check-candidates --free-only --limit 15`, and rate what passed:
   `paper --json candidates --to-rate`, ratings `[{"kid", "relevance", "reason"}]` as `_work/rating.json`,
   `paper add-candidates --rating _work/rating.json`.
4. Then the reading check (`paper reading-check pending`, `sample`, subagent
   `paper:reader`, `verdict`), `paper selection` – exactly as in `/paper:literature` steps 4 and 5.
5. Show the complete new sources with their abstract (`paper abstracts`) and ask which to take. Then
   `paper confirm --input <n> <selection as written by the user>` and assign them to the chapter:
   `paper assign <chapter ID> <key> --input <n>`. Only this chapter becomes outdated.
6. Record the run: `paper followup-log <chapter ID> --claim <id> ... --query "<query>" ... --taken <key> ...
   --input <n>`.
7. Next: `/paper:write <chapter ID>` to put the new evidence in, then `/paper:check <chapter ID>`. Never insert a
   citation without the chapter being written again through step 4.
