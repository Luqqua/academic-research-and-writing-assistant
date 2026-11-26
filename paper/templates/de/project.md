# Projekt: {name}

<!-- Diese Datei kannst du jederzeit von Hand ändern. Schritt 1 (/paper:topic) füllt die Abschnitte aus.
     Einstellungen änderst du am sichersten mit "paper set <schluessel> <wert>" (prüft den Wert und protokolliert die Änderung).
     Die Forschungsfrage steht NICHT hier, sondern in 01_topic/topic.md (Entwurf) und nach Schritt 3 in 03_outline/research_question.md. -->

## Thema

(noch offen)

## Art der Arbeit

<!-- Gehört zum Inhalt: Eine Änderung nach Schritt 1 macht Schritt 1 "veraltet". -->
- work_type: open <!-- term_paper (Hausarbeit) | seminar_paper (Seminararbeit) | bachelor_thesis | master_thesis -->
- approach: open <!-- literature_review | empirical_quantitative | empirical_qualitative | theoretical | case_study | conceptual -->
- guiding_question: research_question <!-- research_question (Forschungsfrage) | guiding_question (Leitfrage) | hypotheses (Thesen) | objective (Zielsetzung) -->

## Fach

(BWL oder VWL, Teilgebiet)

## Vorgaben des Lehrstuhls

(Formalia, Methodenerwartung, ob Working Papers oder Manuskriptfassungen zitiert werden dürfen)

## Regeln zum KI-Einsatz

(z.B. Kennzeichnungspflicht laut Prüfungsordnung, oder: keine besonderen Regeln bekannt)

## Einstellungen

<!-- Änderungen hier und unter "Suche" machen keinen Schritt "veraltet". -->
- title: <!-- Titel der Arbeit im Export; leer = das Thema oben -->
- ui_language: {ui_language} <!-- en | de: Sprache, in der das Plugin mit dir spricht -->
- thesis_language: {thesis_language} <!-- Sprache der Arbeit selbst, z.B. de, en -->
- chapter_format: {chapter_format} <!-- latex | markdown -->
- citation_style: open <!-- z.B. apa7, harvard, deutsche Zitierweise, Lehrstuhlvorgabe -->
- target_words: <!-- Zielumfang in Wörtern, z.B. 12000 -->
- writing_mode: draft <!-- draft (Fließtext) | outline_and_evidence (nur Gliederung und Belege) -->
- reapproval_threshold_percent: 30 <!-- ab diesem Anteil geänderter Sätze nennt die Prüfung ein Kapitel stark überarbeitet (eine neue Freigabe braucht jede Überarbeitung) -->
- data_module: off <!-- off | on: eigene Auswertungen (Beta) -->

## Suche

<!-- Verwendet wird immer nur, was einen lesbaren Volltext und eine passende Zitation hat.
     Diese Werte steuern, wo und wie gesucht wird und was du über nicht verwendbare Treffer erfährst. -->
- search_profiles: {search_profiles} <!-- scholarmcp, econbiz, openalex, core (eine oder mehrere) -->
- without_fulltext: list <!-- list (auflisten) | count_only (nur Anzahl) -->
- min_readability: good <!-- good | medium -->
- allowed_versions: working_papers <!-- published_only | working_papers | manuscripts -->
- source_review: on <!-- on | off: Grenzfälle selbst prüfen -->
- source_types: article, working_paper, book, book_chapter, report <!-- auch: data, law, other -->
- year_from: <!-- leer = keine Grenze -->
- year_to: <!-- leer = keine Grenze -->
- languages: en, de
- min_relevance: 2 <!-- 0 bis 3 -->
- max_queries_per_run: 15 <!-- je Suchprofil -->
- results_per_query: <!-- 1 bis 20; leer = die Plugin-Einstellung (Standard 20) -->
