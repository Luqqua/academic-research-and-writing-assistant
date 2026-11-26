# Eigene Quellen

Hier legst du Paper, Buchkapitel oder Berichte ab, die du selbst beschafft hast (Bibliothek, Verlags-PDF über den Uni-Zugang, Scan).

**So geht es:** Lege die PDF hierher, der Dateiname ist egal, und sag in Claude „importiere“ (oder `/paper:import`). Die Zitation musst du nicht angeben:

- Gehört die PDF zu einem Treffer deiner Suche, nimmt das Plugin dessen geprüfte Zitation.
- Steht eine DOI oder ISBN auf den ersten Seiten, holt es die Zitation beim Register (Crossref, Nationalbibliothek).
- Das Plugin zeigt dir, was es erkannt hat, und wie. Stimmt etwas nicht, sag es in Claude in deinen Worten („der zweite Autor heißt Bürgi Bonanomi“); Claude trägt es geprüft ein.
- Nur wenn nichts davon klappt (etwa ein Bericht ohne DOI), fragt Claude dich nach dem, was fehlt.

**Lade die Original-PDF** über den Download-Knopf, nicht über Drucken oder „Als PDF exportieren“. Ein Ausdruck aus dem Browser verliert oft Spalten und Buchstaben (das Plugin warnt dann).

**Wichtig:** Die Zitation muss genau die Fassung beschreiben, die als PDF vorliegt (z.B. Zeitschriftenartikel mit Seiten 345–367, nicht das Working Paper davor). Das Plugin prüft das an der PDF.

**Für Fortgeschrittene:** Du kannst eine eigene Zitationsdatei mitbringen, mit gleichem Namen wie die PDF (`Mueller2021.pdf` und `Mueller2021.bib` oder `.ris`; aus Zotero, Citavi oder Google Scholar → „Zitieren“ → „BibTeX“). Deine Angaben gelten dann, nur Zeitschriftenname und ausgeschriebene Vornamen setzt das Plugin nach dem Register, wenn du Kurzformen geschrieben hast. Eine Vorlage ist `_template.bib`.

Eine PDF, die du doch nicht verwenden willst: setze einen Unterstrich vor den Dateinamen (`_Falltrick2012.pdf`); Dateien, die mit `_` beginnen, überspringt das Plugin und erinnert nicht mehr daran.
