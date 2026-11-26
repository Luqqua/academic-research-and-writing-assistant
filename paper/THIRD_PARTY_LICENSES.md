# Third-party software and data

The plugin "paper" ships a few third-party files and, only after the user agrees, downloads further programs into
its own data folder on the user's computer. This file lists both. It is a careful summary, not legal advice; the
licence texts named here are what counts. Last checked: 3.11.2026.

## Shipped with the plugin

| Component | Version | Licence | Where | Notes |
|---|---|---|---|---|
| ScholarMCP (lstudlo) | 1.2.0 | MIT | `vendor/scholar-mcp/` (`LICENSE`) | Bundled into one file with esbuild. |
| npm packages inside that bundle | see list | MIT, ISC, BSD-2-Clause, BSD-3-Clause | `vendor/scholar-mcp/THIRD_PARTY.txt` | Every bundled package with its licence text, generated from esbuild's metafile. Two packages are replaced by stubs because only tools the plugin blocks use them: `pdf-parse` (PDF import) and `citeproc` (citeproc-js, CPAL-1.0 or AGPL-1.0, reference formatting). A check at build time makes sure no other licence enters the bundle. |
| Citation styles (CSL) | commit `bd78cc47` of citation-style-language/styles | CC BY-SA 3.0 | `csl/` (`csl/README.md`) | Unchanged; authors named in each file. |

## Downloaded on the user's computer, only after consent

These are not part of the plugin. `/paper:setup` names each one with size and source before it is installed, and
each download has a fixed version and is checked against a fixed checksum. Python packages come from PyPI with all
their dependencies in fixed versions and with the checksums of their files (`scripts/requirements/*.txt`, installed
with `pip --require-hashes`).

| Component | Version | Licence | Source | Used for |
|---|---|---|---|---|
| CPython (python-build-standalone, Astral) | 3.12.15, release 20261003 | PSF License; bundled libraries under their own licences (e.g. OpenSSL: Apache-2.0) | GitHub | the plugin's own Python |
| Node.js | 24.21.0 | MIT (bundled libraries under their own licences) | nodejs.org | running ScholarMCP |
| pypdfium2 (contains PDFium) | 5.9.0 | Apache-2.0 or BSD-3-Clause (pypdfium2); BSD-3-Clause (PDFium); bundled libraries under permissive licences (FreeType: FTL, libjpeg-turbo, OpenJPEG, Little CMS, zlib, ICU, …) | PyPI | reading PDFs |
| pypandoc_binary (contains Pandoc 3.9) | 1.17 | MIT (pypandoc); **GPL-2.0-or-later** (Pandoc) | PyPI | Word export |
| Tectonic | 0.17.0 | MIT | GitHub | PDF export |
| Biber | 2.17 | Artistic License 2.0 | SourceForge | PDF export (bibliography) |
| TeX Live 2022 files via Tectonic's bundle | – | various free licences (LPPL, GPL, …) | Tectonic's server | PDF export |
| pandas, numpy, scipy, statsmodels | 2.3.3, 2.3.5, 1.16.3, 0.14.5 | BSD-3-Clause | PyPI | own analyses (beta) |
| matplotlib | 3.10.0 | matplotlib licence (PSF-based) | PyPI | own analyses (beta) |
| openpyxl | 3.1.5 | MIT | PyPI | own analyses (beta) |
| dependencies of the packages above | contourpy 1.4.0, cycler 0.12.1, et_xmlfile 2.0.0, fonttools 4.67.0, kiwisolver 1.5.1, packaging 26.3, patsy 1.0.3, pillow 13.0.0, pyparsing 3.3.3, python-dateutil 3.0.0, pytz 2026.5, six 1.17.0, tzdata 2026.5 | BSD-3-Clause (contourpy, cycler, kiwisolver), BSD-2-Clause (patsy), MIT (et_xmlfile, fonttools, pyparsing, pytz, six), MIT-CMU (pillow), Apache-2.0 or BSD (packaging, python-dateutil), Apache-2.0 (tzdata) | PyPI | own analyses (beta) |

**What the copyleft licences mean here (assessment, to be confirmed legally before a public launch):**
- **Reading PDFs** uses pypdfium2 under permissive licences (since 1.0.0-rc.2). Until 1.0.0-rc.1 it was PyMuPDF
  (AGPL-3.0); because the plugin's code imports the PDF library, a public release under MIT would have raised the
  question whether the plugin counts as a work based on PyMuPDF. With pypdfium2 that question no longer arises.
  `/paper:setup` removes PyMuPDF from the plugin's environment where an older version installed it.
- **Pandoc (GPL-2.0+)** is not distributed with the plugin. The user downloads it from PyPI into their own
  environment and runs it unchanged on their own computer; the plugin calls it as a separate program. Running
  unchanged software privately does not trigger the GPL's obligation to pass on source code, and calling a
  separate program does not make the plugin a work based on it.
- **citeproc-js (CPAL-1.0 or AGPL-1.0)** is no longer part of the bundle (see above).

## Data the plugin fetches for the user

Not distributed with the plugin; the user fetches them and is asked to cite them (`<name>.source.json` holds the
citation note).

| Source | Terms |
|---|---|
| Eurostat (`paper data fetch eurostat`) | Eurostat copyright and reuse policy: reuse allowed with acknowledgement of the source |
| World Bank, World Development Indicators (`paper data fetch worldbank`) | CC BY 4.0 |
| Registers and search services (Crossref, OpenAlex, DNB, Open Library, EconBiz, CORE; Google Scholar and Semantic Scholar through ScholarMCP, only if switched on) | metadata looked up during the checks; their terms of use apply (see README, privacy) |

## The plugin itself

PolyForm Noncommercial License 1.0.0 (`LICENSE`, SPDX `PolyForm-Noncommercial-1.0.0` in
`.claude-plugin/plugin.json`), copyright holder Luqqua. `vendor/scholar-mcp/` and `csl/` are excluded there and keep
their own licences (above); both permit being shipped next to a non-commercial plugin.
