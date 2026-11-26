# Datenschutz: wohin Daten gehen

[English](PRIVACY.md)

Das Plugin hat keinen eigenen Server und kein Konto. Alles bleibt in deinem Projektordner und im Datenordner des
Plugins. Daten verlassen deinen Rechner nur hier:

| An | Was | Wann |
|---|---|---|
| Anthropic (Claude) | deine Nachrichten und die Dateien, die Claude liest (Thema, Gliederung, Volltexte in `sources/`, Kapitel) | immer, während du mit Claude arbeitest |
| Google Scholar | deine Suchbegriffe | nur während einer Literatursuche, und nur wenn du es eingeschaltet hast (standardmäßig aus) |
| EconBiz (ZBW) | deine Suchbegriffe | nur während einer Literatursuche |
| Crossref, OpenAlex, DNB, Open Library | Titel, Autor, Jahr, DOI oder ISBN eines Treffers; bei einer eigenen PDF ohne Zitationsdatei die auf den ersten Seiten gedruckte DOI oder ISBN (die Seiten selbst bleiben auf deinem Rechner) | beim Prüfen von Treffern und eigenen Quellen |
| OpenAlex | deine Suchbegriffe; dein OpenAlex-Schlüssel, nur wenn du einen eingetragen hast | während einer Literatursuche, wenn OpenAlex als Suchdienst eingeschaltet ist (Vorgabe), als Ersatzweg und bei der Schneeballsuche; `paper setup check` schickt den Schlüssel allein an OpenAlex, um zu sehen, ob er akzeptiert wird |
| CORE (core.ac.uk; Open University/Jisc, Vereinigtes Königreich) | deine Suchbegriffe; dein CORE-Schlüssel, nur wenn du einen eingetragen hast | nur während einer Literatursuche, wenn CORE als Suchdienst eingeschaltet ist (mit Schlüssel Vorgabe für neue Projekte) |
| Verlage und Repositorien | Abruf eines frei verfügbaren PDFs | beim Prüfen von Treffern |
| Crossref | deine E-Mail-Adresse, **nur wenn du sie** in den Plugin-Einstellungen eingetragen hast | bei Anfragen an Crossref |
| Semantic Scholar, OpenAlex, Crossref (über ScholarMCP) | Suchbegriffe | nur wenn das ScholarMCP-Werkzeug `search_literature_graph` aufgerufen wird; die Skills nutzen es nicht |
| Eurostat, Weltbank | Code des Datensatzes bzw. Indikators und deine Filter (Länder, Jahre) | nur wenn du öffentliche Statistiken für eigene Auswertungen abrufst |
| GitHub (python-build-standalone) | Download des eigenen Pythons des Plugins | nur bei `/paper:setup`, nach deiner Zustimmung |
| PyPI, nodejs.org | Download von pypdfium2, Pandoc, Node.js und den Statistikpaketen | nur bei `/paper:setup`, nach deiner Zustimmung |
| GitHub, SourceForge | Download von Tectonic und Biber (PDF-Export) | nur bei `/paper:setup`, nach deiner Zustimmung |
| Server von Tectonic (relay.fullyjustified.net) | Namen der TeX-Dateien, die ein PDF braucht (nicht dein Text) | bei PDF-Läufen, bis alle Dateien zwischengespeichert sind |
| die genannte Adresse | eine Anfrage, ob ein Link erreichbar ist | nur mit dem Prüfwerkzeug `paper check-url <Adresse>`, das die Skills nicht benutzen |

- **Deine eigenen Daten** (`07_data/raw_data/`) liest Claude nie; es sieht nur Spaltennamen und zusammengefasste
  Werte, nie eine Zeile, nie eine Freitextantwort und keine Gruppe unter 5 Antworten mit Namen. Ein
  Analyseskript, das eine Zeile oder eine einzelne Antwort als Ergebnis oder Tabelle ausgeben will, hält das Plugin
  an. **Nur auf dein Wort abgeschaltet:** Für eine Datenquelle, die du als **ohne Angaben über Personen** festhältst
  (öffentliche Statistiken, eine Datenbank von Landgeschäften wie die Land Matrix), gilt die Regel zu Gruppen unter
  5 und zu wiederholten Zeilen nicht: Claude sieht dann jede ihrer Kategorien zusammengefasst, und eine Tabelle darf
  einzelne Einträge zeigen (z. B. die fünf größten Geschäfte). Die Datei selbst liest Claude weiterhin nie.
  Statistiken von Eurostat oder der Weltbank gelten als ohne Angaben über Personen; eine Datei, die sich nach dem
  Festhalten geändert hat, fällt wieder unter die Regel.
- **Deine E-Mail-Adresse** geht nur an Crossref, und nur wenn du sie eingetragen hast. OpenAlex, Google Scholar,
  EconBiz und CORE bekommen sie nie; ein Test sorgt dafür.
- **Deine übrigen Dateien bleiben deine:** Von deinen eigenen Ordnern liest das Plugin nur `own_sources/`, was du selbst dort ablegst. In deinen Download-Ordner schaut es nie.
- **Bewusst abgeschaltet:** Das Cloud-Sprachmodell von ScholarMCP (`RESEARCH_SEMANTIC_ENGINE`, Standard
  `cloud-llm` mit einem Modell von OpenAI) setzt das Plugin auf `none`, ebenso das eigene PDF-Einlesen von
  ScholarMCP; ein Test sorgt dafür, dass das so bleibt.
- Schlüssel (OpenAlex, CORE, Semantic Scholar) speichert Claude Code als vertrauliche Einstellungen, nie in Projektdateien. Der CORE-Schlüssel geht nur an CORE (auch nicht über eine Weiterleitung an einen anderen Server); die Antwort von CORE enthält ganze Volltexte, die der Server des Plugins sofort entfernt.
- **Vor Claude verborgen:** Der OpenAlex-Schlüssel und deine E-Mail-Adresse erreichen die Befehle des Plugins über
  eine Datei in dessen Datenordner (`.paper_secrets.json`, nur für deinen Benutzer lesbar), nicht über die Umgebung
  von Claudes Befehlen; die Schutzregeln sperren diese Datei für Claude, und der Zwischenspeicher des Plugins enthält
  nie einen Schlüssel oder die Adresse.
- **Keine Anfragen in dein Netz:** Downloads und Prüfungen gehen nur an öffentliche Adressen, nie an diesen Rechner
  oder dein lokales Netz, auch nicht nach einer Weiterleitung.
- **In einem Arbeitsprojekt nicht benutzt:** Claudes eigene Web-Werkzeuge (WebSearch, WebFetch); Literatur wird nur
  mit den Suchprofilen oben gesucht. Das mitgelieferte ScholarMCP startet außerhalb deines Projektordners, damit eine
  `.env`-Datei dort seine Suchen nicht an einen anderen Server lenken kann.
- Dieser Text ist ehrlich und vollständig nach bestem Wissen, aber **nicht rechtlich geprüft**. Bei
  Unternehmensdaten oder Sperrvermerk wägst du selbst ab, was du Claude gibst.
