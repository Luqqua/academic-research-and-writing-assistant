# Search profiles

A search profile describes how a server delivers literature. The plugin uses it to turn every answer into
the same candidate list. Which profiles a project uses is set in `project.md` under `search_profiles`.

Bundled: `scholarmcp` (Google Scholar), `econbiz` (EconBiz), `openalex` (OpenAlex; also the snowball search),
`core` (CORE, open access full texts; key optional).
Your own profiles live in the plugin's data folder under `profiles/<name>.json` and survive updates.
An own profile with the same name replaces the bundled one.

## Fields

- `name`: as in `project.md`
- `description` (and optionally `description_de`): shown in `paper profiles`
- `tool_prefix`: start of the tool names, e.g. `mcp__plugin_paper_scholar__` (plugin server)
  or `mcp__<server>__` (added yourself via `/mcp`)
- `tools`: per tool the role `search`, `register` or `author`, optionally `filters`
  (which search settings the tool understands itself)
  and `cli: true` for results the plugin writes itself (`paper openalex`), not offered by the server
- `blocked`: tools that must not be called in a project
- `results_path`: where the hit list is in the answer
- `fields`: path per field in a hit. Dots for sub-fields, `[0]` for the first element, `[]` for all elements of a
  list; a list of paths is merged; `null` = not available.
  Known fields: `title`, `authors`, `year`, `doi`, `url`, `pdf_url`, `versions_url`, `cited_by`, `source`,
  `series`, `publisher`, `type`, `type_genre`, `language`, `access`, `links`, `snippet`, `id`

Every server only delivers candidates. A hit is used only after full text and citation have been checked and
you selected it.

## Checking a profile

- Bundled servers: `paper setup probe <profile>` starts the server and compares its tools with the profile;
  `--query <words>` additionally runs one search and shows which fields are filled (this sends a real query).
- Own servers: run one search in a project (the plugin stores the answer in `02_literature/raw/`), then
  `paper profiles check <name>` shows per field in how many hits it was found. A field that is never filled
  usually has a wrong path.
- After changing the active profiles, `paper set search_profiles ...` also updates the permission rules of the
  project (`paper permissions` does it by hand).
