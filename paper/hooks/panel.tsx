// Panel "Paper" beside the chat: the first screen (the five steps, one suggestion, the list "Open", counters) and
// its pages: overview, sources, chapters with their text, check, own analyses and settings.
//
// It only draws what 'paper panel' (scripts/paper_lib/panel.py) returns, already labelled; it computes nothing.
// Three kinds of things are kept apart:
//  - a suggestion puts a command ("/paper:…") or a fixed sentence into the prompt box and never sends it; one blue
//    button, and the fixed note that nothing runs until Enter is pressed in the chat. Only the message the user
//    sends counts (it is logged with its number like any typed input, which 'paper confirm' and the approvals rely on).
//  - a row with › goes to another page of the panel (a step's report is read on a page of its own), a link with ↗
//    is a file:// link the surface opens, with the file's path beneath it, a folder is only named with its path
//    (earlier: launching 'open' from the panel did nothing, neither for files nor for folders), and
//    what to do next on a page is again a suggestion; two equal ways on stand side by side.
//  - the direct actions are a setting ('paper set <key> <value> --via panel', noted in logs/decisions.md; the
//    language switch EN | DE is such a setting inside a project, ui_language, and a stored choice outside) and the
//    export of a step's report ('paper report export', a copy into 06_export/reports/; nothing in the project changes).
//    Each step is a module: once it has a report, its row offers to read it and to export it.
// Outside a paper project the panel opens only on /paper-panel and then shows a welcome; after 'paper init' in a
// session it opens by itself.
//
// Colour carries meaning (green done, yellow check, blue your turn, red problem) and always comes with a word or a
// symbol; the counters are plain. Svg only where the surface has it (not the terminal, which gets text instead); the
// mobile app has no Input or Select, so choices are buttons there.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, RenderChildren } from 'claude-code'

import type {
  PanelChapter, PanelChoice, PanelClaim, PanelData, PanelSetting, PanelStep, PanelTab, PanelTone,
} from '../types'

const PANE = 'paper'

// Change a tag when the stored value's shape changes: an earlier version's value is then read as the initial one.
const panel = atom({ plugin: 'paper', key: 'panel' } as const, null as PanelData | null, { shape: 'panel-3' })
const tab = atom({ plugin: 'paper', key: 'tab' } as const, 'home' as PanelTab, { shape: 'tab-3' })
const choices = atom({ plugin: 'paper', key: 'choices' } as const, {} as Record<string, PanelChoice>,
  { shape: 'choices-1' })
const picked = atom({ plugin: 'paper', key: 'picked' } as const, {} as Record<string, number>,
  { shape: 'picked-1' })
// The language chosen in the panel outside a project (inside one, the project's ui_language counts).
const chosenLanguage = atom({ plugin: 'paper', key: 'language' } as const, '', { shape: 'language-1' })
// What was last put into the prompt box (the suggestion with that text says so) and whether it worked.
const filled = atom({ plugin: 'paper', key: 'filled' } as const, { text: '', ok: false }, { shape: 'filled-1' })
const chapter = atom({ plugin: 'paper', key: 'chapter' } as const, '', { shape: 'chapter-1' })
const advanced = atom({ plugin: 'paper', key: 'advanced' } as const, false, { shape: 'advanced-1' })
const note = atom({ plugin: 'paper', key: 'note' } as const, '', { shape: 'note-1' })
// The file of the last report export, so the panel can offer to open it, and the step it belongs to: the result
// stands right under the button that was pressed (earlier: the copy was made, but the note stood at the
// top of the pane and the user thought the buttons did nothing).
const exported = atom({ plugin: 'paper', key: 'exported' } as const, '', { shape: 'exported-1' })
const exportedFor = atom({ plugin: 'paper', key: 'exported-for' } as const, '', { shape: 'exported-for-1' })
// The report read on the page "report": which step, its file and text (read with $.fs), or why it could not be read.
const report = atom({ plugin: 'paper', key: 'report' } as const, { step: '', path: '', text: '', error: '' },
  { shape: 'report-1' })
const REPORT_CHARS = 30000

const THEME: Record<PanelTone, string | undefined> = {
  done: 'success', attention: 'warning', your_turn: 'suggestion', problem: 'error', neutral: undefined,
}
const SYMBOL: Record<PanelTone, string> = { done: '✓', attention: '!', your_turn: '→', problem: '✗', neutral: '○' }
// Fixed colours inside an Svg (it cannot follow the theme); readable on light and dark backgrounds.
const HEX: Record<PanelTone, string> = {
  done: '#2e7d32', attention: '#b26a00', your_turn: '#1565c0', problem: '#c62828', neutral: '#8a8a8a',
}

// The language of the panel outside a project: the choice made in the panel, else userConfig ui_language, else English.
// A project's own ui_language wins inside a project.
let language = 'en'

function cli($: EngineInterface, args: string[]): string[] {
  return ['/bin/sh', `${$.plugin.root}/scripts/run.sh`, 'cli'].concat(args)   // run.sh finds Python (as for the hooks)
}

function env(): Record<string, string> {
  return language ? { PAPER_UI_LANGUAGE: language } : {}
}

// openOnNew: a project that appeared since the last refresh ('paper init') opens the pane.
async function refresh($: EngineInterface, openOnNew = true): Promise<PanelData | null> {
  try {
    const before = await read($, panel)
    const r = await $.process.run(cli($, ['panel']), { env: env(), timeoutMs: 20000 })
    if (r.exitCode !== 0) return before
    const fresh = JSON.parse(r.stdout) as PanelData
    await update($, panel, () => fresh)
    const kids = new Set((fresh.selection ?? []).map(c => c.kid))
    await update($, choices, old => Object.fromEntries(Object.entries(old).filter(([kid]) => kids.has(kid))))
    const cases = new Set((fresh.review ?? []).map(c => c.kid))
    await update($, picked, old => Object.fromEntries(Object.entries(old).filter(([kid]) => cases.has(kid))))
    if (openOnNew && fresh.project && !before?.project) void openPane($)
    return fresh
  } catch {
    return await read($, panel)
  }
}

async function openPane($: EngineInterface) {
  return $.ui.open({ id: PANE, title: 'Paper' })
}

// The text goes into the prompt box with the cursor at its end. Where no prompt box takes it (under a dialog), the
// suggestion says so and shows the text to type or copy.
async function fill($: EngineInterface, text: string) {
  let isFilled = false
  try {
    isFilled = (await $.prompt.fill({ text, mode: 'replace', cursor: text.length })).isFilled
  } catch {
    isFilled = false
  }
  await update($, filled, () => ({ text, ok: isFilled }))
}

async function goTo($: EngineInterface, where: PanelTab, chapterId?: string | null) {
  await update($, tab, () => where)
  if (chapterId) await update($, chapter, () => chapterId)
  await update($, note, () => '')
  await update($, exported, () => '')
  await update($, exportedFor, () => '')
  await update($, filled, () => ({ text: '', ok: false }))
}

// EN | DE: inside a project the project's ui_language (the language of the whole plugin), else the panel's own.
async function chooseLanguage($: EngineInterface, code: string, inProject: boolean) {
  language = code
  if (inProject) {
    const r = await $.process.run(cli($, ['set', 'ui_language', code, '--via', 'panel']), { env: env(), timeoutMs: 60000 })
    await update($, exportedFor, () => '')
    await update($, note, () => (r.exitCode === 0 ? '' : (r.stderr || r.stdout).trim().split('\n').pop() ?? ''))
  } else {
    await update($, chosenLanguage, () => code)
  }
  await refresh($)
}

async function changeSetting($: EngineInterface, key: string, value: string, labels: Record<string, string>) {
  const r = await $.process.run(cli($, ['set', key, value, '--via', 'panel']), { env: env(), timeoutMs: 60000 })
  const said = (r.exitCode === 0 ? r.stdout : r.stderr).trim().split('\n').pop() ?? ''
  if (key === 'ui_language' && r.exitCode === 0) language = value
  await update($, exportedFor, () => '')
  await update($, note, () => (r.exitCode === 0 ? labels.settings_saved ?? '' : said))
  await refresh($)
}

// A step's report is read here and shown on a page of the panel, so reading it needs no other app.
async function readReport($: EngineInterface, step: string, path: string, root: string) {
  let text = ''
  let error = ''
  try {
    text = await $.fs.read(path.startsWith('/') ? path : `${root}/${path}`)
  } catch (err) {
    error = err instanceof Error ? err.message : String(err)
  }
  await update($, report, () => ({ step, path, text, error }))
  await goTo($, 'report')
}

// A file:// address the surface opens itself; each part of the path percent-encoded (umlauts, spaces).
function fileUrl(path: string): string {
  return 'file://' + path.split('/').map(part => encodeURIComponent(part)).join('/')
}

// A step's report as Word or BibTeX into 06_export/reports/; the command says what it wrote, or why it could not.
async function exportReport($: EngineInterface, step: string, format: string) {
  const r = await $.process.run(cli($, ['--json', 'report', 'export', step, '--format', format]),
    { env: env(), timeoutMs: 120000 })
  await update($, exportedFor, () => step)
  if (r.exitCode === 0) {
    const result = JSON.parse(r.stdout) as { file: string; message: string }
    await update($, exported, () => result.file)
    await update($, note, () => result.message)
  } else {
    await update($, exported, () => '')
    await update($, note, () => (r.stderr || r.stdout).trim().split('\n').pop() ?? '')
  }
}

function checkSvg(rows: NonNullable<PanelData['check_summary']>, titles: Record<string, string>): string {
  const height = 26
  const bars = rows.map((r, i) => {
    const total = Math.max(1, r.verified + r.open + r.own)
    const w = (n: number) => (n / total) * 300
    const y = i * height
    const name = (titles[r.chapter] ?? r.chapter).replace(/&/g, '&amp;').replace(/</g, '&lt;')
    return `<text x="0" y="${y + 15}" font-size="11" font-family="sans-serif" fill="${HEX.neutral}">`
      + `${name.length > 26 ? name.slice(0, 25) + '…' : name}</text>`
      + `<rect x="170" y="${y + 4}" width="${w(r.verified)}" height="14" fill="${HEX.done}"/>`
      + `<rect x="${170 + w(r.verified)}" y="${y + 4}" width="${w(r.open)}" height="14" fill="${HEX.attention}"/>`
      + `<rect x="${170 + w(r.verified) + w(r.open)}" y="${y + 4}" width="${w(r.own)}" height="14" fill="${HEX.your_turn}"/>`
  }).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 ${rows.length * height}">${bars}</svg>`
}

export const register: Register = (on, options) => {
  if (typeof options.ui_language === 'string' && options.ui_language) language = options.ui_language

  on('session.start', async ($, e, next) => {
    const started = await next(e)
    language = (await read($, chosenLanguage)) || language
    await $.command.register({ name: 'paper-panel', description: 'Paper: show the panel of your paper' })
    const data = await refresh($, false)
    if (data?.project) void openPane($)
    return started
  })

  on('command.run', { command: 'paper-panel' }, async $ => {
    const data = await refresh($)
    await openPane($)                                  // outside a project: the welcome
    return { text: data?.project ?? data?.labels.no_project ?? 'Paper' }
  })

  // Keep the panel current: after every turn in a project and after each 'paper ...' command.
  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    if ((await read($, panel))?.project) await refresh($)
    return done
  })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (/(^|[\s;&|])paper(\s|$)|paper_cli\.py|run\.sh cli/.test(e.command)) await refresh($)
    return ran
  }).catch(($, e, next) => next(e))     // a failed refresh must never change the command's result

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const { Box, Text, Button, Markdown, Link } = ui
    // Decided by the surface, as its element table says: the mobile app draws no fields yet, the terminal no Svg.
    const Select = e.surface !== 'mobile' && 'Select' in ui ? ui.Select : null
    const Input = e.surface !== 'mobile' && 'Input' in ui ? ui.Input : null
    const Svg = e.surface !== 'terminal' && 'Svg' in ui ? ui.Svg : null
    const data = await read($, panel)
    const L = data?.labels ?? {}
    const message = await read($, note)
    const last = await read($, filled)
    const width = e.props.bodyColumns ?? e.viewport?.columns ?? 60

    const heading = (text: string) => <Text weight="semibold">{text}</Text>
    const toned = (tone: PanelTone, text: string) => <Text color={THEME[tone]}>{SYMBOL[tone]} {text}</Text>
    const fillIn = (text: string, values: Record<string, string | number>) =>
      Object.entries(values).reduce((out, [k, v]) => out.replace(`{${k}}`, String(v)), text)

    // A suggestion: the text for the prompt box (a command or a fixed sentence), one blue button, the fixed note.
    // Nothing is sent; the user presses Enter in the chat.
    // The button sits in a row, so it is only as wide as its short label (a long one ran past a narrow pane).
    const suggestion = (key: string, text: string, intro?: string) => {
      const isCommand = text.startsWith('/')
      return (
        <Box flexDirection="column" rowGap={1} borderStyle="round" paddingX={1}>
          <Text dimColor>{isCommand ? L.suggest_command : L.suggest_message}</Text>
          {intro && <Text weight="semibold">{intro}</Text>}
          <Box borderStyle="round" borderDimColor paddingX={1}><Text>{text}</Text></Box>
          <Box flexDirection="row" flexWrap="wrap">
            <Button key={key} label={isCommand ? L.put_command : L.put_message} variant="primary"
              onPress={() => { void fill($, text) }} />
          </Box>
          {last.text === text && <Text color={last.ok ? THEME.done : THEME.attention}>
            {last.ok ? `✓ ${L.fill_note}` : L.fill_failed}</Text>}
          <Text dimColor>{L.nothing_runs}</Text>
        </Box>
      )
    }
    // A row that goes to another page of the panel; the arrow is the same for every such row.
    const pageRow = (key: string, label: string, onPress: () => void, right?: string) => (
      <Box key={`${key}-row`} flexDirection="row" justifyContent="space-between">
        <Button key={key} plain dimColor label={label} onPress={onPress} />
        <Text dimColor>{right ? `${right} ›` : '›'}</Text>
      </Box>
    )
    // A file: a link the surface opens, and its path beneath, which holds even where the click opens nothing.
    const absolute = (path: string) => path.startsWith('/') ? path : `${data?.root ?? ''}/${path}`
    const fileRow = (key: string, label: string, path: string) => (
      <Box key={key} flexDirection="column">
        <Markdown text={`[${label} ↗](${fileUrl(absolute(path))})`} />
        <Text dimColor>{absolute(path)}</Text>
      </Box>
    )
    // A folder is named, with its place in the project folder.
    const folderRow = (key: string, path: string) => (
      <Text key={key} dimColor>{L.folder}: {absolute(path)}</Text>
    )
    // Two equal ways on side by side where the pane is wide enough, else one below the other.
    const pair = (first: RenderChildren, second: RenderChildren | null | undefined) => !second ? first
      : width >= 72 ? (
        <Box flexDirection="row" columnGap={1}>
          <Box width={Math.floor((width - 1) / 2)}>{first}</Box>
          <Box width={Math.floor((width - 1) / 2)}>{second}</Box>
        </Box>
      ) : <Box flexDirection="column" rowGap={1}>{first}{second}</Box>
    const languageSwitch = (inProject: boolean) => (
      <Box flexDirection="row" columnGap={1}>
        {(data?.languages ?? ['en', 'de']).map((code, i) => (
          <Box key={`lang-${code}-box`} flexDirection="row" columnGap={1}>
            {i > 0 && <Text dimColor>|</Text>}
            <Button key={`lang-${code}`} plain label={code.toUpperCase()} dimColor={code !== (data?.language ?? language)}
              onPress={() => { void chooseLanguage($, code, inProject) }} />
          </Box>
        ))}
        <Button key="refresh" label="↻" plain dimColor onPress={() => { void refresh($) }} />
      </Box>
    )
    // The pane's own header already says "Paper": the language switch sits on the right above the title of the paper.
    const titleRow = (inProject: boolean, title: string) => (
      <Box flexDirection="column">
        <Box flexDirection="row" justifyContent="flex-end">{languageSwitch(inProject)}</Box>
        <Text size="heading" weight="semibold">{title}</Text>
      </Box>
    )

    if (!data?.project) {
      return (
        <Box flexDirection="column" rowGap={1} width={width}>
          {titleRow(false, L.welcome_title ?? 'Paper')}
          <Text>{L.welcome_text ?? ''}</Text>
          {suggestion('welcome-init', '/paper:init', L.welcome_init)}
          {suggestion('welcome-setup', '/paper:setup', L.welcome_setup)}
          {message && <Text color={THEME.your_turn}>{message}</Text>}
        </Box>
      )
    }

    const pages: PanelTab[] = ['overview', 'sources', 'chapters', 'check', ...(data.data ? ['data' as PanelTab] : []),
      'settings']
    const storedTab = await read($, tab)
    const current: PanelTab = storedTab === 'home' || storedTab === 'report' || pages.includes(storedTab) ? storedTab
      : 'home'
    const chapters = data.chapters ?? []
    const titles = Object.fromEntries(chapters.map(c => [c.id, c.display]))
    const chosenId = await read($, chapter)

    // Every chapter with where it stands, so "ready to check" is visible before one is chosen.
    const stages: Record<string, string> = Object.fromEntries(chapters.map(c => [c.id, c.stage]))
    const pickLabel = (id: string) => stages[id] ? `${titles[id] ?? id} · ${stages[id]}` : titles[id] ?? id
    const chapterPicker = (ids: string[], shown: string, keyPrefix: string) => Select ? (
      <Select key={`${keyPrefix}-chapter`} label={L.chapter_pick} value={shown}
        options={ids.map(id => ({ value: id, label: pickLabel(id) }))}
        onSelect={(value: string) => { void update($, chapter, () => value) }} />
    ) : (
      <Box flexDirection="row" flexWrap="wrap" columnGap={1}>
        {ids.map(id => (
          <Button key={`${keyPrefix}-${id}`} label={pickLabel(id)} variant={id === shown ? 'primary' : 'secondary'}
            onPress={() => { void update($, chapter, () => id) }} />
        ))}
      </Box>
    )

    // ---------------------------------------------------------------- first screen
    const steps = data.steps ?? []
    const lastExport = await read($, exported)
    const lastExportFor = await read($, exportedFor)
    // what the last export of a step's report gave, under its buttons
    const exportResult = (step: string, key: string) => lastExportFor === step && (message || lastExport) ? (
      <Box key={key} flexDirection="column" paddingX={1} marginLeft={4}>
        {message && <Text color={lastExport ? THEME.done : THEME.problem}>{lastExport ? '✓' : '✗'} {message}</Text>}
        {lastExport && fileRow(`${key}-file`, L.exported_open ?? '', lastExport)}
      </Box>
    ) : null
    const stepRow = (s: PanelStep) => {
      const locked = s.status === 'locked'
      const symbol = s.current ? '→' : s.status === 'done' ? '✓' : locked ? '🔒' : s.status === 'outdated' ? '!' : '○'
      const color = s.current ? THEME.your_turn : s.status === 'done' ? THEME.done : s.status === 'outdated'
        ? THEME.attention : undefined
      return (
        <Box key={`step-${s.step}`} flexDirection="column">
          <Box flexDirection="row" justifyContent="space-between" paddingX={1}
            borderStyle={s.current ? 'round' : undefined} borderColor={s.current ? THEME.your_turn : undefined}>
            <Text color={color} dimColor={locked} weight={s.current ? 'semibold' : undefined}>
              {symbol} {s.step} {s.name}
            </Text>
            <Text color={color} dimColor={!s.current}>{s.label}</Text>
          </Box>
          {s.what && <Box paddingX={1} marginLeft={4}><Text dimColor>{s.what}</Text></Box>}
          {(s.start || s.model) && <Box paddingX={1} marginLeft={4}><Text dimColor>
            {[s.start, s.model && `${L.model ?? ''}: ${s.model}`].filter(Boolean).join(' · ')}</Text></Box>}
          {s.reason && <Box paddingX={1} marginLeft={4}><Text dimColor>{s.reason}</Text></Box>}
          {s.report && (
            <Box flexDirection="row" flexWrap="wrap" columnGap={2} paddingX={1} marginLeft={4}>
              <Button key={`report-${s.step}`} plain dimColor label={`${L.report_read} ›`}
                onPress={() => { void readReport($, s.step, s.report ?? '', data?.root ?? '') }} />
              {s.exports.filter(x => x.format !== 'word' || data?.word_ready).map(x => (
                <Button key={`export-${s.step}-${x.format}`} plain dimColor label={`${x.label} ↓`}
                  onPress={() => { void exportReport($, s.step, x.format) }} />
              ))}
            </Box>
          )}
          {s.report && exportResult(s.step, `export-result-${s.step}`)}
        </Box>
      )
    }
    const now = data.now
    const nowMain = now && (now.fill ? suggestion('now', now.fill, now.text) : (
      <Box flexDirection="column" rowGap={1} borderStyle="round" borderColor={THEME[now.tone]} paddingX={1}>
        <Text weight="semibold">{now.text}</Text>
        {now.go && pageRow('now', now.go.label, () => { void goTo($, now.go?.tab ?? 'home', now.go?.chapter) })}
      </Box>
    ))
    const nowCard = now && nowMain && (
      <Box flexDirection="column" rowGap={1}>
        {pair(nowMain, now.also && suggestion('now-also', now.also.fill, now.also.text))}
        {now.links.map((l, i) => folderRow(`now-link-${i}`, l.open))}
      </Box>
    )
    const c = data.counters
    const counters = c && [
      c.target_words ? fillIn(L.words_line ?? '', { n: c.words, total: c.target_words })
        : fillIn(L.words_line_plain ?? '', { n: c.words }),
      fillIn(L.sources_line ?? '', { n: c.sources }),
      fillIn(L.verified_line ?? '', { n: c.claims_verified }),
    ].join(' · ')
    const hintCount = (data.hints ?? []).length
    const anyReport = steps.some(s => s.report)
    const home = (
      <Box flexDirection="column" rowGap={1}>
        <Box flexDirection="column">{steps.map(stepRow)}</Box>
        {L.start_note && <Text dimColor>{L.start_note}</Text>}
        {anyReport && <Text dimColor>{L.modules_note}</Text>}
        {anyReport && !data.word_ready && <Text dimColor>{L.word_missing}</Text>}
        {data.setup_missing && <Text color={THEME.attention}>! {L.setup_missing}</Text>}
        {nowCard}
        <Box flexDirection="column">
          <Text dimColor>{L.open_heading}</Text>
          {pages.map(name => pageRow(`tab-${name}`, L[`tab_${name}`] ?? name, () => { void goTo($, name) },
            name === 'overview' && hintCount > 0 ? `! ${hintCount}`
              : name === 'check' && (c?.claims_open ?? 0) > 0 ? fillIn(L.open_badge ?? '', { n: c?.claims_open ?? 0 })
              : name === 'check' && (c?.chapters_to_check ?? 0) > 0
                ? fillIn(L.ready_badge ?? '', { n: c?.chapters_to_check ?? 0 })
              : undefined))}
        </Box>
        {counters && <Text dimColor>{counters}</Text>}
      </Box>
    )

    // ---------------------------------------------------------------- pages
    let body
    if (current === 'overview') {
      body = (
        <Box flexDirection="column" rowGap={1}>
          {chapters.length > 0 && (
            <Box flexDirection="column">
              {heading(L.chapters ?? '')}
              {chapters.map(ch => (
                <Box flexDirection="row" marginLeft={Math.max(0, ch.level - 1) * 2}>
                  <Button key={`overview-${ch.id}`} plain onPress={() => { void goTo($, 'chapters', ch.id) }}>
                    <Text color={THEME[ch.tone]}>{SYMBOL[ch.tone]} </Text>{ch.display}
                    <Text dimColor> · {ch.write_label} · {ch.check_label} · {ch.words} {L.words}</Text>
                  </Button>
                </Box>
              ))}
            </Box>
          )}
          <Box flexDirection="column">
            {heading(L.hints ?? '')}
            {hintCount === 0 && <Text dimColor>{L.none}</Text>}
            {(data.hints ?? []).map(hint => <Text>• {hint}</Text>)}
          </Box>
          <Box flexDirection="column">
            {fileRow('open-status', L.open_file ?? '', data.paths?.status ?? 'STATUS.md')}
            {folderRow('show-project', data.root ?? '')}
          </Box>
        </Box>
      )
    } else if (current === 'sources') {
      const list = data.selection ?? []
      const marked = await read($, choices)
      const answers = await read($, picked)
      const numbers = (choice: PanelChoice) => list.filter(c => marked[c.kid] === choice).map(c => c.no)
      const take = numbers('take')
      const reject = numbers('reject')
      const toggle = (kid: string, choice: PanelChoice) =>
        update($, choices, old => {
          const copy = { ...old }
          if (copy[kid] === choice) delete copy[kid]
          else copy[kid] = choice
          return copy
        })
      const sendText = [
        take.length ? (L.fill_take ?? '').replace('{items}', take.join(', ')) : '',
        reject.length ? (L.fill_reject ?? '').replace('{items}', reject.join(', ')) : '',
      ].filter(Boolean).join(' ')
      const own = data.own_sources
      body = (
        <Box flexDirection="column" rowGap={1}>
          {own && (
            <Box flexDirection="column" rowGap={1} borderStyle="round" paddingX={1}>
              {heading(L.own_title ?? '')}
              <Text>{L.own_note}</Text>
              {folderRow('own-folder', own.folder)}
              {own.files.length === 0 && <Text dimColor>{L.own_empty}</Text>}
              {own.files.map(f => <Text>{toned(f.tone, f.name)}<Text dimColor> · {f.state}</Text></Text>)}
              {own.loose && <Text color={THEME.attention}>! {own.loose}</Text>}
              {suggestion('own-fill', own.fill, L.own_fill_intro)}
            </Box>
          )}
          <Box flexDirection="column">
            <Text dimColor>{L.literature_note}</Text>
            {pageRow('open-literature', L.literature_open ?? '',
              () => { void readReport($, '2', data.paths?.literature ?? 'reports/2_literature.md', data.root ?? '') })}
          </Box>
          {heading(L.selection_title ?? '')}
          {list.length === 0 ? <Text dimColor>{L.selection_empty}</Text> : <Text dimColor>{L.selection_note}</Text>}
          {list.map(c => (
            <Box flexDirection="column" borderStyle="round" paddingX={1}
              borderColor={marked[c.kid] === 'take' ? THEME.done : marked[c.kid] === 'reject' ? THEME.problem : undefined}>
              <Text weight="semibold">{c.no}. {c.title}</Text>
              <Text dimColor>{c.authors}{c.year ? ` (${c.year})` : ''}</Text>
              <Text><Text color={THEME.attention}>{c.stars}</Text> {L.relevance}
                {c.key_source && <Text color={THEME.your_turn}> · {L.key_source}</Text>}
                <Text dimColor> · {c.version} · {c.readability}</Text></Text>
              {c.reason && <Text dimColor>{c.reason}</Text>}
              {c.note && <Text dimColor>{c.note}</Text>}
              <Box flexDirection="row" columnGap={1}>
                <Button key={`take-${c.kid}`} label={`${marked[c.kid] === 'take' ? '✓ ' : ''}${L.take ?? 'take'}`}
                  variant={marked[c.kid] === 'take' ? 'primary' : 'secondary'} onPress={() => { void toggle(c.kid, 'take') }} />
                <Button key={`reject-${c.kid}`} label={`${marked[c.kid] === 'reject' ? '✗ ' : ''}${L.reject ?? 'reject'}`}
                  variant={marked[c.kid] === 'reject' ? 'primary' : 'secondary'} onPress={() => { void toggle(c.kid, 'reject') }} />
              </Box>
            </Box>
          ))}
          {sendText && suggestion('selection-fill', sendText)}
          <Box flexDirection="column">
            {heading(L.taken_title ?? '')}
            {(data.taken ?? []).length === 0 && <Text dimColor>{L.taken_empty}</Text>}
            {(data.taken ?? []).map(s => (
              <Text><Text color={THEME.done}>✓ </Text>{s.title}<Text dimColor> · {s.authors}{s.year ? ` (${s.year})` : ''} · {s.key}</Text></Text>
            ))}
          </Box>
          {(data.review ?? []).length > 0 && (
            <Box flexDirection="column" rowGap={1}>
              {heading(L.review_title ?? '')}
              <Text dimColor>{L.review_note}</Text>
              {(data.review ?? []).map(c => {
                const chosen = answers[c.kid]
                return (
                  <Box flexDirection="column" rowGap={1} borderStyle="round" borderColor={THEME.your_turn} paddingX={1}>
                    <Text weight="semibold">{c.no}. {c.title}</Text>
                    {c.importance && <Text>{c.importance}</Text>}
                    {c.why && <Text dimColor>{c.why}</Text>}
                    <Text>{c.question}</Text>
                    {c.evidence.map(line => <Text dimColor>{L.quote_open ?? '“'}{line}{L.quote_close ?? '”'}</Text>)}
                    {c.citation && <Text dimColor>{c.citation}</Text>}
                    {c.link && <Link href={c.link} label={c.link} />}
                    {c.pdf && fileRow(`review-${c.no}-pdf`, L.open_pdf ?? '', c.pdf)}
                    <Box flexDirection="column">
                      {c.options.map((o, i) => (
                        <Button key={`review-${c.no}-${i}`} plain
                          label={`${chosen === i ? '◉' : '○'} ${o.label}${o.recommended ? ` (${L.recommended ?? ''})` : ''}`}
                          onPress={() => {
                            void update($, picked, old => {
                              const copy = { ...old }
                              if (copy[c.kid] === i) delete copy[c.kid]
                              else copy[c.kid] = i
                              return copy
                            })
                          }} />
                      ))}
                    </Box>
                    {chosen === undefined ? <Text dimColor>{L.pick_answer}</Text>
                      : suggestion(`review-${c.no}-fill`, c.options[chosen]?.fill ?? '', c.options[chosen]?.then)}
                  </Box>
                )
              })}
            </Box>
          )}
          {(data.self_fetch ?? []).length > 0 && (
            <Box flexDirection="column" rowGap={1}>
              {heading(L.self_fetch_title ?? '')}
              <Text dimColor>{L.self_fetch_note}</Text>
              {(data.self_fetch ?? []).map(s => (
                <Box flexDirection="column" borderStyle="round" paddingX={1}>
                  <Text weight="semibold">{s.title}</Text>
                  <Text dimColor>{s.authors}{s.year ? ` (${s.year})` : ''} · <Text color={THEME.attention}>{s.stars}</Text>
                    {s.tags.length > 0 ? ` · ${s.tags.join(', ')}` : ''}</Text>
                  <Text>{L.why}: {s.why}</Text>
                  <Text dimColor>{L.why_not}: {s.why_not}</Text>
                  {s.state && <Text color={THEME.your_turn}>{L.state}: {s.state}</Text>}
                  {s.fill ? suggestion(`fetch-${s.kid}`, s.fill, L.fetch_intro) : <Text>{L.how}: {s.how}</Text>}
                  {s.links.map(link => <Link href={link.url} label={`${link.label} ↗`} />)}
                </Box>
              ))}
            </Box>
          )}
        </Box>
      )
    } else if (current === 'report') {
      const shown = await read($, report)
      const step = steps.find(st => st.step === shown.step)
      const cut = shown.text.length > REPORT_CHARS
      body = (
        <Box flexDirection="column" rowGap={1}>
          {step && heading(`${step.step} ${step.name}`)}
          {shown.error ? <Text color={THEME.problem}>✗ {shown.error}</Text>
            : <Markdown text={cut ? `${shown.text.slice(0, REPORT_CHARS)} …` : shown.text} />}
          {cut && <Text dimColor>{L.text_cut}</Text>}
          {shown.path && fileRow('report-file', L.open_file ?? '', shown.path)}
          {step && step.exports.filter(x => x.format !== 'word' || data?.word_ready).map(x => (
            <Button key={`report-export-${x.format}`} plain dimColor label={`${x.label} ↓`}
              onPress={() => { void exportReport($, step.step, x.format) }} />
          ))}
          {step && exportResult(step.step, 'report-export-result')}
        </Box>
      )
    } else if (current === 'chapters') {
      const ids = chapters.map(c => c.id)
      const shownId = ids.includes(chosenId) ? chosenId : ids[0] ?? ''
      const ch: PanelChapter | undefined = chapters.find(c => c.id === shownId)
      body = !ch ? <Text dimColor>{L.chapter_empty}</Text> : (
        <Box flexDirection="column" rowGap={1}>
          <Text dimColor>{L.chapter_flow}</Text>
          {chapterPicker(ids, shownId, 'chapters')}
          <Text weight="semibold">{ch.display}</Text>
          <Text>{toned(ch.tone, ch.stage)}<Text dimColor> · {ch.words} {L.words}</Text></Text>
          {(ch.check_ready || ch.check === 'done') && <Text color={ch.check_ready ? THEME.your_turn : undefined}>{ch.check_hint}</Text>}
          {ch.next && pair(suggestion('chapter-next', ch.next.fill, ch.next.text),
            ch.next_also && suggestion('chapter-next-also', ch.next_also.fill, ch.next_also.text))}
          {(ch.check_ready || ch.check === 'done') && pageRow('chapter-to-check', L.open_check ?? '', () => { void goTo($, 'check') })}
          {/* no chapter text here: it is read in its file (earlier: the texts flooded the panel) */}
          {ch.file ? fileRow('chapter-open', L.open_file ?? '', ch.file) : <Text dimColor>{L.none}</Text>}
        </Box>
      )
    } else if (current === 'check') {
      const items = data.check?.items ?? []
      // all chapters, not only those with recorded statements: an approved chapter is checked before it has any
      const ids = chapters.map(c => c.id)
      const fallback = chapters.find(c => c.check_ready)?.id ?? items[0]?.chapter ?? ids[0] ?? ''
      const shownId = ids.includes(chosenId) ? chosenId : fallback
      const ch = chapters.find(c => c.id === shownId)
      const shownItems = items.filter(c => c.chapter === shownId)
      const summary = data.check_summary ?? []
      const row = (c: PanelClaim) => (
        <Box flexDirection="column">
          <Text>{c.sentence}</Text>
          <Text dimColor>{c.key ? `[${c.key}${c.page ? `, ${L.page} ${c.page}` : ''}] · ` : ''}{toned(c.tone, c.label)}</Text>
          {c.evidence && (
            <Text italic dimColor>
              {L.evidence}{c.evidence_page ? ` (${L.page} ${c.evidence_page})` : ''}: {L.quote_open ?? '“'}{c.evidence}{L.quote_close ?? '”'}
            </Text>
          )}
        </Box>
      )
      body = ids.length === 0 ? <Text dimColor>{L.check_empty}</Text> : (
        <Box flexDirection="column" rowGap={1}>
          <Text dimColor>{L.check_what}</Text>
          {summary.length > 0 && items.length > 0 && (
            <Box flexDirection="column">
              {heading(L.check_summary ?? '')}
              {Svg && <Svg source={checkSvg(summary, titles)} alt={L.check_alt ?? ''} />}
              {summary.map(s => (
                <Text dimColor>{titles[s.chapter] ?? s.chapter}: <Text color={THEME.done}>{s.verified} {L.verified}</Text>
                  {' · '}<Text color={THEME.attention}>{s.open} {L.open}</Text>{' · '}{s.own} {L.own}</Text>
              ))}
            </Box>
          )}
          {chapterPicker(ids, shownId, 'check')}
          {ch && <Text weight="semibold">{ch.display}</Text>}
          {ch && <Text>{toned(ch.check_ready ? 'your_turn' : ch.check === 'done' ? 'done' : 'neutral', ch.stage)}</Text>}
          {ch && <Text dimColor>{ch.check_hint}</Text>}
          {ch?.fill_accept_all ? suggestion('accept-all', ch.fill_accept_all, L.accept_all)
            : ch?.check_ready && ch.next?.fill.startsWith('/paper:check') && suggestion('check-next', ch.next.fill, ch.next.text)}
          {ch && !ch.check_ready && ch.check !== 'done' && pageRow('check-open-chapter', L.open_chapter ?? '', () => { void goTo($, 'chapters') })}
          {shownItems.map(row)}
          {(data.check?.cut ?? 0) > 0 && <Text dimColor>{(L.claims_cut ?? '').replace('{n}', String(data.check?.cut))}</Text>}
          {items.length > 0 && fileRow('open-report', L.open_file ?? '', data.paths?.check_report ?? '05_check/check_report.md')}
        </Box>
      )
    } else if (current === 'data') {
      const analyses = data.data?.analyses ?? []
      body = analyses.length === 0 ? <Text dimColor>{L.data_empty}</Text> : (
        <Box flexDirection="column" rowGap={1}>
          {analyses.map(a => (
            <Box flexDirection="column" borderStyle="round" paddingX={1} borderColor={THEME[a.tone]}>
              <Text weight="semibold">{a.title || a.a_id}</Text>
              {toned(a.tone, a.label)}
              {a.results.length > 0 && heading(L.results ?? '')}
              {a.results.map(r => <Text>{r.label}: <Text weight="semibold" tabular>{r.value}</Text></Text>)}
              {a.report && heading(L.report ?? '')}
              {a.report && <Markdown text={a.report} />}
              {a.report_cut && <Text dimColor>{L.text_cut}</Text>}
              {[...a.tables, ...a.figures].map(f => fileRow(`file-${f}`, f.split('/').pop() ?? f, f))}
              {folderRow(`folder-${a.a_id}`, a.folder)}
            </Box>
          ))}
        </Box>
      )
    } else {
      const all = data.settings ?? []
      const showAdvanced = await read($, advanced)
      const groups = [...new Set(all.map(s => s.group))]
      const field = (s: PanelSetting) => {
        if (s.toggles && s.toggles.length > 0) {
          const toggles = s.toggles
          const flip = (value: string) => {
            const active = toggles.filter(o => (o.value === value ? !o.on : o.on)).map(o => o.value)
            if (active.length > 0) void changeSetting($, s.key, active.join(', '), L)   // at least one source stays on
          }
          return (
            <Box flexDirection="column">
              <Text>{s.label}</Text>
              <Box flexDirection="row" flexWrap="wrap" columnGap={1}>
                {toggles.map(o => (
                  <Button key={`set-${s.key}-${o.value}`} label={`${o.on ? '✓' : '○'} ${o.label}`}
                    variant={o.on ? 'primary' : 'secondary'} onPress={() => { flip(o.value) }} />
                ))}
              </Box>
            </Box>
          )
        }
        if (s.choices.length > 0 && Select) {
          return <Select key={`set-${s.key}`} label={s.label} value={s.value}
            options={s.choices.map(c => ({ value: c.value, label: c.label }))}
            onSelect={(value: string) => { if (value !== s.value) void changeSetting($, s.key, value, L) }} />
        }
        if (s.choices.length > 0) {
          return (
            <Box flexDirection="column">
              <Text>{s.label}</Text>
              <Box flexDirection="row" flexWrap="wrap" columnGap={1}>
                {s.choices.map(c => (
                  <Button key={`set-${s.key}-${c.value}`} label={c.label} variant={c.value === s.value ? 'primary' : 'secondary'}
                    onPress={() => { if (c.value !== s.value) void changeSetting($, s.key, c.value, L) }} />
                ))}
              </Box>
            </Box>
          )
        }
        if (Input) {
          return <Input key={`set-${s.key}`} label={s.label} value={s.value}
            onSubmit={(value: string) => { if (value !== s.value) void changeSetting($, s.key, value, L) }} />
        }
        return <Text>{s.label}: {s.value_label || '–'}</Text>
      }
      body = (
        <Box flexDirection="column" rowGap={1}>
          <Text dimColor>{L.settings_note}</Text>
          {groups.filter(g => g !== 'advanced' || showAdvanced).map(group => (
            <Box flexDirection="column" rowGap={1}>
              {heading(all.find(s => s.group === group)?.group_label ?? group)}
              {all.filter(s => s.group === group).map(s => (
                <Box flexDirection="column">
                  {field(s)}
                  <Text dimColor>{s.hint}</Text>
                  {s.note && <Text dimColor>{s.note}</Text>}
                  {s.problem && <Text color={THEME.problem}>✗ {s.problem}</Text>}
                </Box>
              ))}
            </Box>
          ))}
          <Box flexDirection="row">
            <Button key="toggle-advanced" label={showAdvanced ? L.hide_advanced : L.show_advanced} dimColor
              onPress={() => { void update($, advanced, v => !v) }} />
          </Box>
        </Box>
      )
    }

    return (
      <Box flexDirection="column" rowGap={1} width={width}>
        {titleRow(true, data.project)}
        {message && !lastExportFor && <Text color={THEME.your_turn}>{message}</Text>}
        {current === 'home' ? home : (
          <Box flexDirection="column" rowGap={1}>
            <Box flexDirection="row" justifyContent="space-between">
              <Button key="back" plain dimColor label={`‹ ${L.back}`} onPress={() => { void goTo($, 'home') }} />
              <Text weight="semibold">{L[`tab_${current}`] ?? current}</Text>
            </Box>
            {body}
          </Box>
        )}
      </Box>
    )
  })
}
