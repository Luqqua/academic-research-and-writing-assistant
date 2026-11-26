# Privacy: where data goes

[Deutsch](PRIVACY.de.md)

The plugin has no server of its own and no account. Everything stays in your project folder and in the plugin's
data folder. Data leaves your computer only here:

| To | What | When |
|---|---|---|
| Anthropic (Claude) | your messages and the files Claude reads (topic, outline, full texts in `sources/`, chapters) | always while you work with Claude |
| Google Scholar | your search words | only during a literature search, and only if you switched it on (off by default) |
| EconBiz (ZBW) | your search words | only during a literature search |
| Crossref, OpenAlex, DNB, Open Library | title, author, year, DOI or ISBN of a hit; for an own PDF without citation file the DOI or ISBN printed on its first pages (the pages themselves stay on your computer) | when hits and own sources are checked |
| OpenAlex | your search terms; your OpenAlex key, only if you entered one | during a literature search when OpenAlex is switched on as a search source (default), as fallback and for the snowball search; `paper setup check` sends the key alone to OpenAlex to see whether it is accepted |
| CORE (core.ac.uk; Open University/Jisc, United Kingdom) | your search terms; your CORE key, only if you entered one | only during a literature search when CORE is switched on as a search source (default for new projects once a key is set) |
| publishers and repositories | download of a freely available PDF | when hits are checked |
| Crossref | your e-mail address, **only if you entered it** in the plugin settings | with Crossref requests |
| Semantic Scholar, OpenAlex, Crossref (via ScholarMCP) | search words | only if ScholarMCP's tool `search_literature_graph` is called; the skills do not use it |
| Eurostat, World Bank | the dataset or indicator code and your filters (countries, years) | only when you fetch public statistics for own analyses |
| GitHub (python-build-standalone) | download of the plugin's own Python | only during `/paper:setup`, after you agree |
| PyPI, nodejs.org | download of pypdfium2, Pandoc, Node.js and the statistics packages | only during `/paper:setup`, after you agree |
| GitHub, SourceForge | download of Tectonic and Biber (PDF export) | only during `/paper:setup`, after you agree |
| Tectonic's server (relay.fullyjustified.net) | names of the TeX files a PDF needs (not your text) | on PDF runs, until all files are cached |
| the address named | one request to see whether a link is reachable | only with the check tool `paper check-url <address>`, which the skills do not use |

- **Your own data** (`07_data/raw_data/`) are never read by Claude; it sees column names and summarised values
  only, never a row, never a free text answer and no group under 5 answers by name. An analysis script that tries
  to report a row or a single answer as a result or a table is stopped by the plugin.
  **Switched off only on your word:** for a data source you record as holding **no details about persons** (public
  statistics, a database of land deals such as the Land Matrix), the rule on groups under 5 and on repeated rows
  does not apply: Claude then sees every category of it summarised, and a table may show single records (e.g. the
  five largest deals). Claude still never reads the file itself. Statistics fetched from Eurostat or the World Bank
  count as holding no details about persons; a file changed after you recorded it falls under the rule again.
- **Your e-mail address** goes only to Crossref, and only if you entered it. OpenAlex, Google Scholar, EconBiz and
  CORE never get it; a test makes sure of that.
- **Your other files stay yours:** of your own folders the plugin reads only `own_sources/`, what you put there yourself. It never looks into your Downloads folder.
- **Switched off on purpose:** ScholarMCP's cloud language model (`RESEARCH_SEMANTIC_ENGINE`, default `cloud-llm`
  with an OpenAI model) is set to `none` by the plugin, and so is ScholarMCP's own PDF import; a test keeps it so.
- Keys (OpenAlex, CORE, Semantic Scholar) are stored by Claude Code as sensitive settings, never in project files. The CORE key only goes to CORE (never along a redirect to another server); CORE's answers carry whole full texts, which the plugin's server removes at once.
- **Kept from Claude:** the OpenAlex key and your e-mail address reach the plugin's own commands through a file in
  its data folder (`.paper_secrets.json`, readable only by your user), not through the environment of Claude's
  commands; the protection rules keep Claude from reading that file, and the plugin's cache never holds a key or
  the address.
- **No requests inside your network:** downloads and checks go only to public addresses, never to this computer or
  your local network, also not after a redirect.
- **Not used in a paper project:** Claude's own web tools (WebSearch, WebFetch); literature is searched only with
  the search profiles above. The bundled ScholarMCP starts outside your project folder, so a `.env` file there
  cannot send its searches to another server.
- This text is honest and complete to the best of our knowledge, but **not legally reviewed**. With company data or
  a confidentiality agreement, weigh yourself what you hand to Claude.
