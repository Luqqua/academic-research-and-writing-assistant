---
name: check
description: Step 5 of an academic paper with the plugin "paper" - checks every statement of a chapter against its source (quotes by script, paraphrases and figures with an evidence passage on the cited page) and lets the user confirm. Only on explicit request of the user, as the command or in plain words in the chat (e.g. "check chapter 2", "check all chapters").
argument-hint: "<chapter ID | all>"
allowed-tools: Bash(paper *) Bash(sh ${CLAUDE_PLUGIN_ROOT}/scripts/run.sh cli *) Read Write Edit Agent
---

# Step 5: check a chapter

Answer in the language set as `ui_language` in `project.md`. Short and concrete.

Keep the user informed: before each question say in one or two plain sentences why you
ask and what each answer leads to; after each part say what happened, what the user does next and why. Never
leave them with an error message or a technical term without saying what it means for them and what to do.

The command `paper` does all the work. If it is not found, use
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" cli` with the same arguments.
If `paper` reports an internal error of the plugin (exit code 70), tell the user in one sentence what did not
work and that their files are safe, then stop this step. Never change the plugin's own code.

Ground rule: a script decides before you do. An LLM verdict alone never makes a statement "verified"; for
paraphrases and figures that takes the user's confirmation. You correct nothing in this step.

## 0. Check
- Chapter: `$ARGUMENTS`. If empty, take the next one named by `paper state check`.
- `all`, or the user asks to check several or all chapters: take every chapter that is approved in step 4 and not
  yet checked (`paper state check`), and do 1 and 2 for each of them; start the checker subagents for all of them
  at once (parts of about 15 statements, several subagents side by side) and record each answer as it comes. Then
  **one** checkpoint (3) for all these chapters together, with a short table per chapter (earlier:
  "check all other chapters" had to be improvised).
- `paper state check`. Step 5 of the chapter `locked`: the chapter has to be approved in step 4 first (also after
  a revision: the approval covers exactly the text the user read); say so and stop.
- `paper state set <chapter ID>:5 running`.

## 1. Machine checks
- `paper check-claims <chapter ID>`: reconciles the statements with the chapter (unchanged sentences keep their
  status, changed ones are checked again) and checks verbatim quotes and pages. If it says that the chapter has
  nothing to check (no cited statement, no [MISSING SOURCE]), step 5 of the chapter is already closed: tell the
  user in one sentence and stop here, without a question.
- `paper similarity <chapter ID>`: sentences too close to the original wording without quotation marks. Report
  them; they are fixed with `/paper:write`.
- `paper recheck-sources`: retractions again. A retracted source must not be cited; report it at once.

## 2. Checker
- The output of `paper --json check-claims <chapter ID>` lists under `to_checker` the paraphrases and figures.
  Start the subagent `paper:checker` with this list (in parts of about 15) and the language for its reasons.
- Save its JSON unchanged with the Write tool as `_work/check.json`, then
  `paper record-check --file _work/check.json`. The script searches every passage on the **cited** page and sets
  the status; passages found elsewhere count as "not supported" (wrong page).

A sentence that cites a **data source** (a key from `paper data sources`) has no page to look up. The script
verifies it when the sentence carries a result of an analysis of that data source, and refuses a figure typed
beside it; any other such sentence (what the data set covers, who keeps it) comes as "check by hand" with the
address of the data source: the user compares it with the documentation there.

## 2b. What no citation covers
The script checks each statement against its own source; two kinds of error pass it. Look for them yourself and
report what you find at the checkpoint as notes (they do not block; fixes go through `/paper:write`):
- **Own analysis chapters** (`type=own_analysis`): every sentence without `[RESULT: …]` that states something about
  the data ("leases are the most common form", "forestry plays a minor role") is compared with the tables of the
  analysis (`07_data/analyses/<ID>/tables/*.csv`, listed by `paper data results <ID>`). Name each sentence the
  tables do not bear out, with the numbers ("forestry: Kenya 6 of 82, South Sudan 6 of 23").
- **The argument across chapters**, when all chapters are checked (or with `/paper:check all`): read the frame
  chapters, the comparison and every `[OWN: …]` against the chapters they sum up. Name a source used for a claim that
  another chapter says it cannot carry (a study of all FDI cited as evidence for land investment), a causal
  conclusion drawn from descriptive figures, and a case or conclusion the chapters do not support.

## 3. Checkpoint
- Read `05_check/check_report.md`. Sentences without a source and without a marker are listed there as a note,
  not as a task: mention them in one sentence (fine for transitions; a fact needs a source, an own conclusion
  `[OWN: …]`, both via `/paper:write`); they do not block this step. Add the notes of 2b.
- Before asking, say in plain words what the user decides and why: the script found the passages, but only a
  person can judge whether a paraphrase says the same as the source; confirmed statements count as verified.
- Show the user, per open statement, sentence, evidence passage and page side by side (short table), grouped by
  status. A sentence with two citations is one line with both passages (the report shows it so); the user decides
  it once, and you pass all its ids together. Grouped by status:
  - **passage found**: the user may confirm all of them at once ("accept all passages found in <chapter>"). Offer
    in addition a sample of five to read closely, and say once that confirming all at once means trusting the
    checker for those passages (the statement of own contribution records it as "confirmed in one go").
  - **check by hand** (tables, figures, formulas, medium readability, tolerance hits) and **unclear**: the user
    reads the place in `sources/<key>.md` (name file and page) and decides one by one.
  - **not supported**: wrong page, no evidence, `[MISSING SOURCE]`: these are fixed in the chapter with
    `/paper:write <chapter ID>`; for missing evidence offer `/paper:followup <chapter ID>` (only with consent).
- `paper state set <chapter ID>:5 waiting_for_user`.
- Record the user's decision (their input is logged with a number):
  - all at once: `paper accept-claims --input <n> --chapter <chapter ID> --all passage_found`
  - single ones: `paper accept-claims --input <n> --ids <id,id>`; rejected: `--reject <id,id>`
- When everything is verified or own analysis: `paper state done <chapter ID>:5 --input <n>`. The plugin refuses
  as long as statements are open or `[MISSING SOURCE]` stands in the chapter; then name what is missing.
  It prints where the overview of all checks is (`reports/5_check.md`) and what comes next; pass this on. When it
  says step 5 is complete, the paper is checked: the user can stop here or export it with `/paper:export`.
- After corrections in step 4, run this step again: unchanged statements keep their status.

## 4. When the user wants the problems fixed right away
Fixing is a revision of the chapter under the rules of `/paper:write` (same citation rules, `paper claims sync`,
`paper similarity`, `paper state set <chapter ID> running` and later a new approval). Keep it to **one round with
the user** (earlier: four rounds of "approve again" and the question "why again? when is it
finished?"):
1. Before changing anything, say in one or two sentences how many sentences you will change and that the user
   then answers once.
2. Change the sentences with the **Edit tool**, one sentence per edit, never with a script, `sed` or a
   redirection (the plugin blocks those): only Edit keeps the version before in `_versions/`, checks the citations
   and records the revision for the statement of own contribution. Then, before showing anything, check your own changes: `paper check-claims` for the
   changed chapters and the checker on the changed statements, record the result. If a changed sentence is again
   unclear or not supported because of your wording, fix it and check again.
3. Only then **one** message: every changed sentence before and after (with the passage it now rests on), the
   found passages waiting for confirmation, and what stays for a check by hand. Ask for one answer that covers the
   approval of the changed chapters and the confirmation (e.g. "approve the changes and accept all passages
   found"). Record it: `paper state done <chapter ID> --input <n>` for each changed chapter, then
   `paper accept-claims` as in 3.
4. If something is still open after that, say exactly what and why, and how many answers are left.
