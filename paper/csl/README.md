# Citation styles (CSL) for the Word export

From the official repository of the Citation Style Language, https://github.com/citation-style-language/styles,
commit bd78cc4765c64679ea17892b26724ca410d9e5ea (2026-10-23), unchanged. Each file is licensed under the Creative
Commons Attribution-ShareAlike 3.0 License (http://creativecommons.org/licenses/by-sa/3.0/); authors and
contributors are named in each file.

| `citation_style` in project.md (words) | file | biblatex (LaTeX, PDF, Overleaf) |
|---|---|---|
| apa | `apa.csl` | `style=apa` |
| harvard | `harvard-cite-them-right.csl` | `style=authoryear` |
| footnote, german, deutsch | `chicago-shortened-notes-bibliography.csl` | `style=verbose-ibid,autocite=footnote` |
| numeric, ieee, vancouver | `ieee.csl` | `style=numeric` |
| anything else | `chicago-author-date.csl` | `style=authoryear` |

Your own style: put a `.csl` file into `06_export/` of the project (e.g. from https://www.zotero.org/styles);
the Word export then uses it instead.
