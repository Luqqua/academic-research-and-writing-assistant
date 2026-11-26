# Own sources

Put papers, book chapters or reports here that you got yourself (library, publisher PDF via your university access, scan).

**How it works:** put the PDF here, the file name does not matter, and tell Claude "import" (or `/paper:import`). You do not have to give the citation:

- If the PDF belongs to a hit of your search, the plugin takes the citation it checked for that hit.
- If a DOI or ISBN is on the first pages, it fetches the citation from the register (Crossref, national library).
- The plugin shows what it recognised and how. If something is wrong, tell Claude in your own words ("the second author is called Bürgi Bonanomi"); Claude enters it, checked.
- Only if none of this works (a report without DOI, say), Claude asks you for what is missing.

**Get the original PDF** with the download button, not through printing or "Export as PDF". A printout from the browser often loses columns and letters (the plugin warns you then).

**Important:** the citation must describe exactly the version you have as a PDF (e.g. the journal article with pages 345–367, not the working paper before it). The plugin checks that against the PDF.

**For advanced users:** you can bring your own citation file with the same name as the PDF (`Mueller2021.pdf` and `Mueller2021.bib` or `.ris`; from Zotero, Citavi or Google Scholar → "Cite" → "BibTeX"). Your entries then count; only the journal name and the written-out first names are set from the register if you wrote short forms. A template is `_template.bib`.

A PDF you decided not to use: put an underscore in front of the file name (`_Falltrick2012.pdf`); the plugin skips files that start with `_` and stops reminding you of them.
