// Contract of the panel's values in $.state (hooks/panel.tsx). The data come from 'paper panel'
// (scripts/paper_lib/panel.py), already labelled; the panel itself keeps only the open tab, the marks in the
// selection list, the answer picked for a borderline case, the chapter shown in the chapter and check pages,
// whether the advanced settings are open, the language chosen outside a project, what was last put into the prompt
// box, a short note and the file of the last report export.

/** What a colour means; the panel maps it to the surface's theme and always adds a word or a symbol. */
export type PanelTone = 'done' | 'attention' | 'your_turn' | 'problem' | 'neutral'
/** 'home' is the first screen (steps, suggestion, the list "Open"); the others are its pages. */
export type PanelTab = 'home' | 'overview' | 'sources' | 'chapters' | 'check' | 'data' | 'settings' | 'report'
export type PanelChoice = 'take' | 'reject'

/** current: the step to work on now; reason: why a locked step is locked; what: what the step does, in one
 *  sentence. Each step is a module: report is its result in reports/ (null until the step has something to show),
 *  exports the formats it can be exported as. */
export type PanelStep = {
  step: string; name: string; status: string; tone: PanelTone; current: boolean; label: string; reason: string
  /** what the step does and how it starts, one short line each; model: the model recommended for it ("Opus") */
  what: string; start: string; model: string
  report: string | null; exports: { format: 'word' | 'bib'; label: string }[]
}
/** Where a suggestion leads inside the panel. */
export type PanelGo = { label: string; tab: PanelTab; chapter: string | null }
/** One sentence and at most one text for the prompt box: a command ("/paper:…", kind "command") or a fixed sentence
 *  (kind "message"). Other ways on: go (to a page of the panel), links (a project folder, shown by name) and also
 *  (a second, equal suggestion beside the first, e.g. "write the next chapter" beside "check"). */
export type PanelNow = {
  text: string; fill: string | null; kind: 'command' | 'message' | null; go: PanelGo | null
  links: { label: string; open: string }[]; tone: PanelTone; also: { text: string; fill: string } | null
}
export type PanelChapter = {
  id: string; number: string; title: string; display: string; level: number
  write: string; write_label: string; check: string; check_label: string; tone: PanelTone; words: number
  file: string | null; passages_found: number
  next: { text: string; fill: string } | null; next_also: { text: string; fill: string } | null
  fill_accept_all: string | null
  /** where the chapter stands in one plain phrase; check_ready: approved and can be checked now */
  stage: string; check_ready: boolean; check_hint: string
}
export type PanelCandidate = {
  no: string; kid: string; title: string; authors: string; year: string; relevance: string; stars: string
  reason: string; key_source: boolean; version: string; readability: string
  /** set when the reading sample follows the selection */
  note: string
}
export type PanelSource = { key: string; title: string; authors: string; year: string; file: string | null }
/** A borderline case the user decides: question, short passages from the PDF, the citation, fixed answers. */
export type PanelReview = {
  no: string; kid: string; kind: string; title: string; question: string; evidence: string[]; citation: string
  /** what the plugin could not do alone, and how much the source matters for this paper */
  why: string; importance: string
  /** then: what happens after this answer */
  options: { label: string; fill: string; then: string; recommended: boolean }[]; pdf: string | null; link: string | null
}
/** Part B of the literature list: worth getting yourself; fill is the one-click command when the download works */
export type PanelSelfFetch = {
  kid: string; title: string; year: string; authors: string; stars: string; tags: string[]
  why: string; why_not: string; how: string; state: string; fill: string | null; links: { label: string; url: string }[]
}
export type PanelClaim = {
  id: string; chapter: string; sentence: string; key: string; page: string; status: string; tone: PanelTone
  label: string; evidence: string; evidence_page: string
}
export type PanelCheckSummary = { chapter: string; verified: number; open: number; own: number }
export type PanelResult = { name: string; label: string; value: string }
export type PanelAnalysis = {
  a_id: string; title: string; state: string; label: string; tone: PanelTone; results: PanelResult[]
  report: string; report_cut: boolean; tables: string[]; figures: string[]; folder: string
}
export type PanelSettingChoice = { value: string; label: string }
/** One switch of a list setting, e.g. a search source. */
export type PanelSettingToggle = { value: string; label: string; on: boolean }
export type PanelSetting = {
  key: string; label: string; group: string; group_label: string; advanced: boolean; value: string
  value_label: string; choices: PanelSettingChoice[]; hint: string; problem: string | null
  toggles?: PanelSettingToggle[]
  /** A longer explanation under the hint, e.g. where the API keys of the search sources go. */
  note?: string
}
export type PanelData = {
  project: string | null
  labels: Record<string, string>
  language?: string
  languages?: string[]
  root?: string
  steps?: PanelStep[]
  now?: PanelNow
  counters?: { sources: number; claims_verified: number; claims_open: number; chapters_to_check: number; words: number; target_words: string }
  hints?: string[]
  chapters?: PanelChapter[]
  selection?: PanelCandidate[]
  taken?: PanelSource[]
  self_fetch?: PanelSelfFetch[]
  /** own_sources/ by its full path (named, not opened), its files with how far each got, PDFs left beside it */
  own_sources?: { folder: string; files: { name: string; state: string; tone: PanelTone }[]; loose: string; fill: string }
  review?: PanelReview[]
  check?: { items: PanelClaim[]; cut: number }
  check_summary?: PanelCheckSummary[]
  data?: { analyses: PanelAnalysis[] } | null
  settings?: PanelSetting[]
  paths?: Record<string, string>
  setup_missing?: boolean
  /** Pandoc is there, so a report can be exported as Word */
  word_ready?: boolean
}

declare module 'claude-code' {
  interface PluginState {
    paper: {
      panel: Shaped<PanelData | null>
      tab: Shaped<PanelTab>
      choices: Shaped<Record<string, PanelChoice>>
      picked: Shaped<Record<string, number>>
      language: Shaped<string>
      filled: Shaped<{ text: string; ok: boolean }>
      chapter: Shaped<string>
      advanced: Shaped<boolean>
      note: Shaped<string>
      exported: Shaped<string>
      /** the step whose report was exported last: its result stands under its buttons */
      'exported-for': Shaped<string>
      report: Shaped<{ step: string; path: string; text: string; error: string }>
    }
  }
}
