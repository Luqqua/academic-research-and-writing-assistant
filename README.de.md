# Academic Research and Writing Assistant – ein Claude-Code-Plugin

**Ein Plugin für Claude Code (Claude-Plugin) für wissenschaftliches Recherchieren und Schreiben:** „paper“ begleitet
deine Hausarbeit oder Abschlussarbeit vom Thema über die Literatursuche bis zum fertigen Text und prüft jede
Quellenangabe an ihrer Quelle.

[English](README.md) | **Deutsch**

Version 1.0.0-rc.3, Beta · macOS (Apple Silicon und Intel) · Linux ungetestet · Windows folgt

[Was es ist](#was-es-ist) · [So läuft es ab](#so-läuft-es-ab) · [Wie Quellen und Aussagen geprüft werden](#wie-quellen-und-aussagen-geprüft-werden) ·
[Voraussetzungen](#voraussetzungen) · [Einrichtung](#einrichtung) · [Schlüssel und Einstellungen](#schlüssel-und-einstellungen) · [Experimentell: eigene Auswertungen](#experimentell-eigene-auswertungen) ·
[Datenschutz](#datenschutz) · [Grenzen](#grenzen) · [Hilfe](#hilfe)

## Was es ist

„paper“ ist ein Plugin für Claude Code. Es begleitet eine Hausarbeit, Seminararbeit, Bachelor- oder Masterarbeit in
BWL oder VWL in fünf Schritten, vom Thema bis zur Word-Datei, PDF oder zum Paket für Overleaf.

- **Du entscheidest:** Forschungsfrage, Quellen, wann ein Kapitel fertig ist. Claude schlägt vor, du gibst frei.
- **Jede Quellenangabe wird geprüft:** Jede Aussage aus einer Quelle wird auf der Seite nachgeschlagen, die sie zitiert.
- **Nur Quellen, die es prüfen konnte:** ein lesbarer Volltext und Zitationsdaten, die ein Verzeichnis bestätigt.
- **Aufhören, wann du willst:** Jeder Schritt endet mit einem Bericht; Schritt 2 allein gibt dir z.B. eine geprüfte
  Literaturliste.

## So läuft es ab

Nach jedem Schritt siehst du dir das Ergebnis an und gibst es frei oder lässt es neu machen. Ein Panel neben dem Chat
zeigt, wo du stehst und was als Nächstes kommt; `/paper:next` sagt dasselbe im Chat.

<img src="docs/diagrams/flow.de.png" width="684" alt="Ablauf: Thema, Literatur, Gliederung, Schreiben, Prüfen, Export">

Thema, Literatursuche, Gliederung, Export und Einrichtung starten nur mit ihrem Befehl (`/paper:topic`,
`/paper:literature`, …). Kapitel schreiben und prüfen und eine eigene PDF übernehmen startet Claude auch, wenn du
einfach im Chat darum bittest. Deine Freigaben zählen nur, wenn du sie selbst schreibst, und nur für das, was
du gesehen hast: Eine Antwort von vor einer Überarbeitung gibt die Überarbeitung nicht frei.

## Wie Quellen und Aussagen geprüft werden

Zuerst prüfen Skripte, ohne KI. Claude bewertet und schlägt nur vor. Entscheiden tust nur du. Grau: Skript ·
blau: Claude oder einer seiner Assistenten · gelb: du.

### Eine Quelle

<img src="docs/diagrams/source-check.de.png" width="316" alt="Prüfung einer Quelle: Skript 1–7, Claude 8, du 9–10, Lese-Assistent 11">

| # | Wer | Was genau | Wenn es nicht passt |
|---|---|---|---|
| 1 | Skript | **Einstellungen:** Art der Quelle (Artikel, Buch, Kapitel, Working Paper, Bericht; keine Abschlussarbeiten), Jahr, Sprache | aussortiert |
| 2 | Skript | **Zitationsdaten:** Titel, Erstautor und Jahr müssen zu einem Eintrag in Crossref, OpenAlex, DNB oder EconBiz passen; fehlende Angaben wie Band oder Seiten werden daraus ergänzt | kein Treffer: aussortiert (Liste B, wenn relevant); mehrere: du wählst, oder „keiner davon“ |
| 3 | Skript | **Zurückgezogen?** Abgleich mit den Rückzugsdaten von Crossref und OpenAlex | aussortiert; eine später als zurückgezogen erkannte Quelle (`paper recheck-sources`) kann nicht mehr zitiert werden, und eine Endfassung gibt es erst, wenn sie ersetzt ist |
| 4 | Skript | **Freier Volltext:** Die PDF wird geladen, bevorzugt die veröffentlichte Fassung; Bezahlschranken, Logins und Sperren werden nie umgangen | keine freie PDF: Liste B, wenn die Quelle wichtig ist; nur im Browser frei: Liste B mit Link; du legst die PDF in `own_sources/` |
| 5 | Skript | **Lesbarkeit:** Textebene vorhanden (kein Scan), keine kaputten Zeichen, Spalten in richtiger Reihenfolge; einzelne schlechte Seiten werden gesperrt | aussortiert (Liste B, wenn relevant), oder du entscheidest bei einzelnen schwer lesbaren Seiten |
| 6 | Skript | **Fassung:** veröffentlichter Artikel, Working Paper oder Manuskript, an Hinweisen in der PDF und im Verzeichnis erkannt; erlaubt ist, was deine Einstellung zulässt. Ein Deckblatt des Verlags oder eines Archivs vor dem Artikel zählt nicht mit | Grenzfall für dich, oder aussortiert (Liste B, wenn relevant) |
| 7 | Skript | **Seitenzahlen:** gedruckte Seitenzahlen erkannt, den PDF-Seiten zugeordnet und passend zum Seitenbereich der Zitation | du bestätigst die Zählung mit einem Blick in die PDF (das Plugin nennt die Seiten und nimmt nur an, was zu dem passt, was es gelesen hat), oder die Quelle bleibt draußen |
| 8 | Claude | **Relevanz 0–3** zu Forschungsfrage und Kapiteln, nur aus Titel, Zeitschrift bzw. Verlag und Kurzfassung, mit einem Satz Begründung: 3 zentral, 2 klar nützlich, 1 am Rand, 0 nicht zum Thema | unter 2 aussortiert (einstellbar) |
| 9 | Du | **Grenzfälle** (unklare Fassung, mehrere Registereinträge, fehlende Angaben, einzelne schwer lesbare Seiten), entschieden mit der in der Frage genannten PDF und, wo es einen gibt, einem Ausschnitt daraus | du entscheidest, was mit der Quelle passiert |
| 10 | Du | **Deine Auswahl** aus Liste A | nicht gewählt: nicht verwendet |
| 11 | Lese-Assistent | **Stichprobe:** Sind einige Seiten jeder gewählten Quelle sauber lesbar? | unlesbare Seiten für Zitate gesperrt; mehr als die Hälfte der Stichprobe beschädigt: du entscheidest; ganz unlesbar: nicht übernommen |

Eine eigene PDF durchläuft die Prüfungen 2 bis 7 und 11. Du legst sie in `own_sources/` und sagst „importiere“; ihre
Zitation musst du nicht angeben: Das Plugin nimmt sie von dem Treffer deiner Suche, der die PDF ist, oder vom
Registereintrag der DOI oder ISBN auf den ersten Seiten (nur wenn auch Titel und Erstautor dort stehen), und zeigt
sie dir. Bei einer DOI kommen Zeitschriftenname und Vornamen vom Register, nicht aus einer Kurzform. Eine Zitation,
die du selbst angibst, gilt weiterhin. Hole die Original-PDF über den Download-Knopf: Ein Ausdruck aus dem Browser („Als
PDF exportieren“) verliert oft Spalten und Buchstaben, das Plugin warnt dann.

Eine Quelle, die du nicht mehr willst, oder einen anderen Zitierschlüssel kannst du später einfach im Chat nennen. Eine
Quelle lässt sich entfernen, solange kein Kapitel sie zitiert; ein neuer Schlüssel wird auch in den Kapiteln geändert,
und geprüfte Aussagen bleiben geprüft.

### Eine Aussage im Kapitel

<img src="docs/diagrams/statement-check.de.png" width="646" alt="Prüfung einer Aussage: Skript 1–3; ein wörtliches Zitat, das Skript 4 findet, gilt sofort als belegt, eine Umschreibung oder Zahl geht an Prüf-Assistent und Skript 5–6, dann bestätigst du in 7">

| # | Wer | Was genau | Wenn es nicht passt |
|---|---|---|---|
| 1 | Skript | **Auszug je Quelle:** Jede wörtliche Stelle, auf die Claude sich stützt, muss genau so im Volltext stehen | Stelle wird als „nicht verwenden“ markiert |
| 2 | Skript, beim Schreiben | Zitate in einem Inhaltskapitel nur aus den **ihm zugeordneten Quellen**; in jedem Kapitel nicht von gesperrten Seiten, nicht aus zurückgezogenen Quellen und nicht aus einem außerhalb des Plugins geänderten Volltext. Claude ändert ein Kapitel nur mit seinen Bearbeitungswerkzeugen, damit diese Prüfungen immer laufen; eine Änderung per Skript wird gesperrt | das Kapitel wird nicht gespeichert; eine Aussage aus einer Quelle ohne Seite bekommt beim Schreiben nur einen Hinweis, Schritt 5 zählt sie als nicht belegt |
| 3 | Skript | **Nähe zum Original:** zu wörtlich übernommene Passagen ohne Anführungszeichen; auch Sätze, die fast wörtlich in einem anderen Kapitel stehen | Claude formuliert um oder zitiert wörtlich; ein wiederholter Satz wird neu geschrieben |
| 4 | Skript | **Wörtliche Zitate** Zeichen für Zeichen auf der zitierten Seite gesucht | andere Seite: nicht belegt; nur ähnlich: Prüfung von Hand |
| 5 | Prüf-Assistent | **Umschreibungen und Zahlen:** schlägt die Belegstelle wörtlich vor und urteilt „passt“, „teilweise“, „passt nicht“ oder „nicht gefunden“ | „teilweise“: unklar; keine Stelle oder „passt nicht“: nicht belegt |
| 6 | Skript | sucht diese **Stelle auf der zitierten Seite** | auf anderer Seite: nicht belegt (falsche Seite) |
| 7 | Du | **bestätigst** jede Umschreibung oder Zahl, deren Stelle gefunden wurde, einzeln oder alle auf einmal (ein wörtliches Zitat, das auf seiner Seite steht, gilt sofort als belegt) | erst dann gilt die Aussage als belegt |

**Nicht geprüft:** eigene Gedanken (markiert mit `[OWN: …]`) sowie Tabellen, Formeln und Abbildungen in den Quellen;
die prüfst du von Hand. Die Relevanz bewertet Claude aus Titel und Kurzfassung, nicht aus dem ganzen Text. Solange
`[MISSING SOURCE]` in einem Kapitel steht, gibt es keine Endfassung.

## Voraussetzungen

**Kurz gesagt:** Du brauchst die Claude-App und einen Mac. Alles andere kann das Plugin mit einem Befehl für dich
installieren, `/paper:setup`, und erst, nachdem du jedem Punkt zugestimmt hast. Nichts wird auf deinem ganzen
Rechner installiert: Alles landet im eigenen Datenordner des Plugins (auf dem Mac unter `~/.claude/plugins/data/`, er
überlebt Plugin-Updates). Löschst du diesen Ordner, ist alles wieder weg. Kein Konto, keine Administratorrechte, kein
Server des Plugins.

### Was du selbst mitbringst

| Was | Einzelheiten |
|---|---|
| Claude | die Desktop-App (Tab „Code“) oder VS Code mit der Erweiterung Claude Code, Version 2.1.299 oder neuer, dazu ein Claude-Abo oder API-Zugang |
| Rechner | macOS (Linux ist ungetestet, Windows folgt) |
| Internet | für die Suche, die Prüfung der Zitationsdaten und die Downloads der Einrichtung |

### Was das Plugin braucht und wie es dahin kommt

Nur die ersten beiden braucht jede Arbeit. Der Rest hängt davon ab, was du tun willst.

| Baustein | Wofür | Von `/paper:setup` für dich installiert | Wenn du es selbst installierst |
|---|---|---|---|
| **Python** 3.9 oder neuer | führt die Prüfungen und die Schutzregeln aus; ohne Python sperren die Schutzregeln in einem Arbeitsordner alles und verweisen auf `/paper:setup` | die eigene Kopie des Plugins: Python 3.12.15 von GitHub (python-build-standalone), etwa 25 MB, Prüfsumme geprüft | jedes Python 3.9+ wird von selbst gefunden (`python3` im PATH, Homebrew, python.org). Auf dem Mac zählt `/usr/bin/python3` erst, wenn die Xcode-Kommandozeilenwerkzeuge installiert sind (`xcode-select --install`) |
| **PDF-Leser** (`pypdfium2` 5.9.0) | macht aus den Volltexten deiner Quellen Text mit Seitenzahlen; für jede Quelle nötig | in die eigene Umgebung `.venv` des Plugins, etwa 4 MB von PyPI | `python3 -m pip install pypdfium2==5.9.0` in das Python, das das Plugin benutzt, oder die Variable `PAPER_VENV_PYTHON` auf ein Python setzen, das es hat. Genau diese Version nehmen: neuere brauchen macOS 12 oder neuer |
| **Node.js** 20.19+, 22.14+ oder 23+ | nur für die Suche in Google Scholar, die standardmäßig aus ist. Die Suche in EconBiz, OpenAlex und CORE und die Prüfungen bei Crossref, OpenAlex und der Nationalbibliothek laufen allein mit Python | portables Node.js 24.21.0 von nodejs.org, etwa 55 MB, Prüfsumme geprüft, nur wenn kein passendes Node da ist | ein passendes Node auf deinem Rechner wird von selbst gefunden (Homebrew, nvm, `/usr/local/bin`) |
| **Pandoc** | Word-Export | Pandoc 3.9 als Python-Paket `pypandoc_binary` 1.17, etwa 25 MB von PyPI, in die `.venv` | `brew install pandoc`; ein `pandoc` im PATH wird gefunden |
| **TeX** (`latexmk` und `biber`) | PDF-Export auf diesem Rechner; nicht nötig, wenn du Overleaf nutzt (der Overleaf-Export braucht nichts) | Tectonic 0.17.0 und Biber 2.17, 50–110 MB (das erste PDF lädt weitere 40 MB), Prüfsummen geprüft, nur wenn keine TeX-Installation mit `latexmk` und `biber` da ist | MacTeX oder BasicTeX mit `latexmk` und `biber` installieren; sie werden von selbst gefunden |
| **Statistik-Pakete** (Beta) | nur für die experimentellen eigenen Auswertungen, standardmäßig aus | `pandas`, `numpy`, `scipy`, `statsmodels`, `matplotlib`, `openpyxl` in festen Versionen, etwa 330 MB von PyPI, in die `.venv` | `<Datenordner>/.venv/bin/python -m pip install pandas==2.3.3 numpy==2.3.5 scipy==1.16.3 statsmodels==0.14.5 matplotlib==3.10.0 openpyxl==3.1.5` (diese Versionen wurden zusammen getestet) |

**So läuft die automatische Installation:** `/paper:setup` zeigt, was fehlt, mit Größe und Quelle, und Claude fragt bei
jedem Punkt, bevor etwas geladen wird. Heruntergeladene Programme werden gegen eine feste Prüfsumme geprüft;
Python-Pakete werden mit allen Abhängigkeiten in einer festen Version installiert und gegen die Prüfsummen ihrer
Dateien geprüft (`pip --require-hashes`). Du kannst jeden Punkt ablehnen und `/paper:setup` später
noch einmal aufrufen.

**So prüfst du, was da ist:** Bitte Claude, `paper setup check` auszuführen. Ein Haken (✓) heißt bereit, ein Punkt (•)
empfohlen und fehlt, ein Kreis (○) optional. Die erste Zeile zeigt außerdem, ob dein OpenAlex-Schlüssel angekommen ist
(siehe Schlüssel und Einstellungen). Nach einer eigenen Installation noch einmal ausführen, um zu sehen, dass das
Plugin es gefunden hat.

### Wenn die automatische Einrichtung nicht klappt

Das Mindeste, was wirklich da sein muss, sind **Python und der PDF-Leser**. Node.js gehört nicht dazu: Du brauchst es
nur, wenn du die Suche in Google Scholar einschaltest. Pandoc und TeX sind nur für den Word- und den PDF-Export.

1. **Python 3.9 oder neuer selbst installieren** (der Installer von python.org oder `brew install python`). Im
   Terminal prüfen: `python3 --version`.
2. **Die Umgebung des Plugins anlegen und den PDF-Leser installieren** (Terminal; genau das tut auch die Einrichtung):
   ```
   python3 -m venv ~/.claude/plugins/data/paper-academic-research-and-writing-assistant/.venv
   ~/.claude/plugins/data/paper-academic-research-and-writing-assistant/.venv/bin/python -m pip install pypdfium2==5.9.0
   ```
   Der Ordner `~/.claude/plugins/data/paper-academic-research-and-writing-assistant` ist der Datenordner des Plugins, wenn du es aus dem
   Marketplace `academic-research-and-writing-assistant` installiert hast; `paper setup check --json` zeigt den echten als `data_folder`.
3. **Nur wenn du sie willst:** Node.js, Pandoc oder TeX wie in der Tabelle oben.
4. **Neuen Chat starten** und Claude bitten, `paper setup check` auszuführen. „PDFs lesen“ sollte einen Haken zeigen.

## Einrichtung

**Du brauchst:** das, was unter [Voraussetzungen](#voraussetzungen) steht.

**Installieren in der Desktop-App:** neben dem Eingabefeld **+** → **Plugins** → **Marketplace hinzufügen** →
`Luqqua/academic-research-and-writing-assistant` → das Plugin **paper** für dein Benutzerkonto hinzufügen.

**Installieren in VS Code:** `/plugins` eingeben → Reiter **Marketplaces** → `Luqqua/academic-research-and-writing-assistant` hinzufügen →
Reiter **Plugins** → **Install** bei **paper** → **Install for you**. Direkt danach fragt ein Formular nach den
Einstellungen des Plugins (siehe unten); alle dürfen leer bleiben.

Im Terminal ist es eine Zeile: `/plugin install paper --marketplace Luqqua/academic-research-and-writing-assistant`.

**Erster Start:**
1. Einmal **`/paper:setup`** eingeben, in einem beliebigen Ordner. Es zeigt, was fehlt (das eigene Python des
   Plugins, den PDF-Leser, auf Wunsch Word- und PDF-Export), mit Größe und Quelle, und richtet nur ein, was du
   ankreuzt, im eigenen Datenordner des Plugins.
2. Einen **leeren Ordner** für deine Arbeit anlegen und öffnen (VS Code: Datei → Ordner öffnen; Desktop-App: den
   Ordner für die Sitzung wählen). Auf die Frage, ob du dem Ordner vertraust: **ja**, sonst fragt Claude vor jeder
   Suche.
3. **`/paper:init`** eingeben. Das Panel öffnet sich neben dem Chat und schlägt jeden nächsten Schritt vor.

### Schlüssel und Einstellungen

Alle dürfen leer bleiben; das Plugin funktioniert ohne sie.

| Einstellung | Wofür | Empfehlung |
|---|---|---|
| OpenAlex API key | eigenes Tageskontingent für Suche und Prüfung bei OpenAlex; ohne teilst du dir ein kleines freies, das oft aufgebraucht ist. Nach dem Eintragen einen neuen Chat starten; `paper setup check` zeigt dann, ob er angekommen ist | **ja**, kostenlos bei openalex.org |
| CORE API key | schaltet die Suche in CORE frei (frei zugängliche Arbeiten aus Uni-Repositorien); deren PDFs öffnen meist nur im Browser und landen deshalb in Liste B | optional, kostenlos bei core.ac.uk |
| E-mail for Crossref | zuverlässigere Prüfung der Zitationsdaten; geht nur an Crossref | optional |
| Hits per search | Treffer je Suche, 1 bis 20 | 20 |
| Language / Sprache | en oder de; leer = Sprache deines Computers | nach Wunsch |
| Semantic Scholar API key, Delay between Google Scholar queries | nur für Google Scholar, das standardmäßig aus ist | so lassen |

Schlüssel speichert Claude Code als vertrauliche Einstellungen, nie in deinem Projekt. **Später ändern:** in VS Code
`/plugins` → das Zahnrad neben **paper**; im Terminal `/plugin` → **Installed** → **paper** → **Configure options**.
Terminal, Desktop-App und VS Code auf einem Computer teilen sich diese Einstellungen.

Einstellungen einer einzelnen Arbeit (Titel, Art der Arbeit, Zitierstil, Suchdienste, Jahre, erlaubte Fassungen) stehen im
Panel unter **Einstellungen**; die Vorgaben passen für die meisten Arbeiten.

## Experimentell: eigene Auswertungen

**Experimentell und standardmäßig ausgeschaltet.** Neben der Literatur kann eine Arbeit eigene Daten nutzen: eine
Umfrage (Exporte aus LimeSurvey, Google Forms oder Microsoft Forms) oder öffentliche Statistiken (Eurostat,
Weltbank).

- **Einschalten:** Panel → **Einstellungen** → **Auswertungen**, dann `/paper:data`. Wieder ausgeschaltet, geht die
  Arbeit ohne sie weiter; Kapitel, die noch ihre Ergebnisse verwenden, werden genannt, bis sie überarbeitet sind.
- **So funktioniert es:** Claude sieht deine Rohdaten nie, nur Spaltennamen und zusammengefasste Werte. Claude
  entwirft einen Auswertungsplan, den du freigibst; ein Skript rechnet dann auf deinem Computer, nachdem es dich
  gefragt hat. Ergebnisse und Bericht gibst du frei, und ein Kapitel darf nur auf freigegebene Ergebnisse verweisen,
  nie selbst eine Zahl hinschreiben.
- **Woher die Daten kommen:** Jede Datendatei wird mit Quelle, Downloaddatum, Auswahl und Prüfsumme festgehalten;
  die Datenquelle wird wie Literatur zitiert und in einem Anhang der Arbeit aufgeführt.
- **Ergebnisse, die der Literatur widersprechen oder nichts bringen:** Der Schritt Gliederung sagt zu jeder
  Auswertung, ob ihre Ergebnisse die Literatur stützen oder ihr widersprechen; ein Widerspruch wird im Kapitel als
  Befund diskutiert, nie weggelassen. Eine Auswertung, die nichts bringt, lässt sich jederzeit mit Begründung
  herausnehmen; Kapitel, die sie noch verwenden, werden genannt, bis sie überarbeitet sind.
- **Datenschutzregel:** Gruppen unter 5 Antworten bleiben verborgen, und eine Tabelle darf keine Zeile deiner Daten
  wiederholen. Nur für eine Datenquelle, die du als **ohne Angaben über Personen** festhältst (öffentliche
  Statistiken, eine Datenbank von Landgeschäften), ist diese Regel aus, auf dein Wort.

**Was sich bei eingeschaltetem Modul in den einzelnen Schritten ändert** (ausgeschaltet passiert nichts davon, und
Claude fragt auch nicht nach Auswertungen):

| Schritt | Mit eigenen Auswertungen |
|---|---|
| 1 Thema | Claude schlägt Auswertungen vor, wo sie die Arbeit tragen; du entscheidest. |
| 2 Literatur | unverändert |
| 2b Daten | ein eigener Schritt zwischen Literatur und Gliederung: Auswertungsplan, deine Freigabe, das Skript, Ergebnisse und Bericht, Herkunft jeder Datendatei. |
| 3 Gliederung | jede Auswertung wird wie eine Quelle der Literatur bewertet: Kapiteln zugewiesen oder herausgenommen, und mit der Literatur verglichen (stützt, stützt teils, widerspricht). |
| 4 Schreiben | ein Kapitel mit Ergebnissen zitiert die Datenquelle mindestens einmal, sonst wird es gesperrt; Tabellen und Abbildungen bekommen die Zeile „Quelle: eigene Berechnung auf Basis von ...“. |
| 5 Prüfen | Ergebniszahlen werden gegen die freigegebene Berechnung geprüft. |
| Export | Anhang „Datenquellen“ (lässt sich weglassen) und die Erklärung zum eigenen Beitrag, die herausgenommene Auswertungen mit Begründung nennt. |

**Wenn Ergebnisse nicht zur Gliederung passen:** Claude bietet vier Wege an und empfiehlt den ersten: (1) die
Auswertung behalten und den Widerspruch im Kapitel diskutieren, (2) die Gliederung anpassen, (3) die Auswertung in
`/paper:data` überarbeiten und neu bewerten, (4) sie herausnehmen. Claude schlägt nie vor, eine Auswertung nur
herauszunehmen, weil ihre Ergebnisse der Literatur oder deiner Erwartung widersprechen. Nichts ändert sich von
selbst: Die Gliederung bleibt, wie du sie freigegeben hast, bis du sie änderst; wird eine Auswertung nach dem
Schreiben herausgenommen, werden die Kapitel genannt, die sie noch verwenden, aber nicht als veraltet markiert.

## Datenschutz

Das Plugin hat keinen eigenen Server und kein Konto; alles bleibt in deinem Projektordner. Die wichtigsten
Datenflüsse:

| An | Was | Wann |
|---|---|---|
| Anthropic (Claude) | deine Nachrichten und die Dateien, die Claude liest (Thema, Gliederung, Volltexte, Kapitel) | während du mit Claude arbeitest |
| EconBiz, OpenAlex, CORE (core.ac.uk); Google Scholar nur, wenn eingeschaltet | deine Suchbegriffe; dein OpenAlex- oder CORE-Schlüssel, falls eingetragen | während einer Literatursuche |
| Crossref, OpenAlex, DNB, Open Library | Titel, Autor, Jahr, DOI oder ISBN eines Treffers; deine E-Mail nur an Crossref und nur, wenn eingetragen | wenn Quellen geprüft werden |
| Verlage und Repositorien | der Download einer frei verfügbaren PDF | wenn Quellen geprüft werden |
| Eurostat, Weltbank | der Code des Datensatzes und deine Filter | nur bei eigenen Auswertungen (experimentell) |
| GitHub, PyPI, nodejs.org, SourceForge | Downloads der Werkzeuge des Plugins | nur bei `/paper:setup`, nach deiner Zustimmung |

- **Deine übrigen Dateien bleiben deine:** Von deinen eigenen Ordnern liest das Plugin nur `own_sources/`, was du selbst dort ablegst. In deinen Download-Ordner schaut es nie.
- **Deine eigenen Daten** liest Claude nie: nur Spaltennamen und zusammengefasste Werte, keine Zeile, keine
  Freitextantwort.
- **Bewusst abgeschaltet:** das Cloud-Sprachmodell des mitgelieferten Google-Scholar-Werkzeugs ScholarMCP und dessen
  eigener PDF-Import; ein Test hält beides aus. Claudes eigene Web-Werkzeuge (WebSearch, WebFetch) werden in einem
  Arbeitsprojekt nicht benutzt.
- **Schlüssel und deine E-Mail-Adresse** bekommt Claude nicht: Das Plugin hält sie in einer Datei seines
  Datenordners, die die Schutzregeln für Claude sperren, und schreibt sie nie in seinen Zwischenspeicher.

Jeder einzelne Datenfluss: [paper/docs/PRIVACY.de.md](paper/docs/PRIVACY.de.md). Nach bestem Wissen ehrlich, nicht
rechtlich geprüft.

## Grenzen

- Bezahlschranken, Logins und Sperren werden nie umgangen, und der Zugang über deine Uni-Bibliothek wird nicht
  genutzt. Was das Plugin nicht frei bekommt, empfiehlt es dir zum Selberholen (Liste B), am Ende jeder Suche mit einem Link zum Anklicken für jede Quelle.
- Es ersetzt nicht, dass du deine Arbeit liest und für sie einstehst.
- Tabellen, Formeln und Abbildungen in Quellen prüfst du, kein Skript.
- Die Schutzregeln sind gründlich, aber keine Sandbox des Betriebssystems.
- Bisher nur macOS; Linux ist ungetestet, Windows folgt.

**Kosten:** Das Plugin ist kostenlos; die Arbeit mit Claude kostet Nutzung deines Claude-Abos bzw. API-Guthabens.
Eine ganze Arbeit liest viel Text, deshalb jeden Schritt in einem neuen Chat beginnen: Alles ist in den
Projektdateien gespeichert.

## Hilfe

| Was passiert | Was hilft |
|---|---|
| Claude fragt vor jeder Suche | dem Projektordner vertrauen; `/paper:next` bringt die Regeln auf Stand |
| Das Panel erscheint nicht | `/paper-panel`; nach einem Update eine neue Sitzung starten |
| „Python fehlt“ | `/paper:setup` |
| OpenAlex ist gesperrt, obwohl du einen Schlüssel eingetragen hast | Claude `paper setup check` ausführen lassen: Die erste Zeile sagt, ob der Schlüssel angekommen ist und ob OpenAlex ihn akzeptiert; wenn nicht, die Einstellung prüfen und einen neuen Chat starten |
| Eine Quelle hat seltsame Umbrüche oder Wörter wie „diIerent“ | Vermutlich ein Ausdruck aus dem Browser: Hole die Original-PDF über den Download-Knopf und importiere sie |
| Du weißt nicht, wie es weitergeht | `/paper:next`, oder einfach im Chat fragen |

## Lizenz

Das Plugin ist für nicht-kommerzielle Nutzung frei, unter der [PolyForm Noncommercial License 1.0.0](LICENSE): für dich
selbst, für Studium und Forschung und an Hochschulen und anderen gemeinnützigen Einrichtungen. Kommerzielle Nutzung
braucht eine eigene Lizenz. Was du mit dem Plugin schreibst, gehört dir; die Lizenz gilt nur für das Plugin. Teile von
Dritten behalten ihre eigenen Lizenzen ([THIRD_PARTY_LICENSES.md](paper/THIRD_PARTY_LICENSES.md)).
