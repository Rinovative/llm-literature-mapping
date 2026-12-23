"""Self-contained offline literature-network page of a projection and its overview geometry (REFERENCE.md section 6).

Responsibilities:
  - Fill the owned template with the owned CSS and renderer JS beside this module, which carry the interface of
    the page, and with the payloads of `outputs_graph_payloads` as one strict JSON script element
    (`script_json`), the title as escaped text (`render_page`)
  - Show the architecture tab (German: «Architektur») of that page exactly when the project has an architecture extension: its payload member
    switches the tab on, and the renderer removes the tab's switch without it
  - Write the colours of the project's signal families into the page's style text (`_signal_rules`): one custom property
    `--arch-signal-<key>` per family in its light colour (`:root`) and in its dark colour (`html[data-theme="dark"]`), and
    the path colour rule of each family, so the theme switch needs no rebuild
  - Write the interface in the project's language: the assets as written for German, through `_ENGLISH` for English
  - Percent-encode the segments of the validated relative PDF folder before the payloads use it
  - Serialise a value as strict, script-safe JSON for an inline script (`script_json`)
  - Return the HTML with structured diagnostics: bytes of the payload and of the rest, the geometry hash, status counts
    and the projection's diagnostics

Design principles:
  - Pure: no project loading and no file writes; the same inputs give the same bytes
  - Fail closed: a geometry that does not hold exactly the projection's nodes, a PDF base that is not a relative folder
    path, an English table entry the assets no longer hold, or an asset that could close its own element is refused
  - Offline: every asset is inline and the page declares a content security policy without network sources, so it
    makes no request; links open only on a click
  - Dataset text reaches the DOM only escaped or through text APIs (the contract of the JS asset), the payload only
    through `JSON.parse`; the slots of the template are filled in one pass, so no inserted text is read as a slot
  - Only a validated signal key (`project_architecture.Signal`) and a validated colour (`project_schema.Colour`) reach the
    style text; no other project text does

This module does NOT:
  - Load a project, compute geometry or publish the file
  - Translate project texts of the architecture (they stay as authored) or render a large-project summary

Notes:
  Assets: `outputs_graph_page.html` (slots `@TITLE@`, `@LANG@`, `@THEME@` (the start theme without a stored choice),
  `@CSS@`, `@JS@`, `@PAYLOAD@`), `outputs_graph_page.css`
  and `outputs_graph_page.js`, package data of the distribution, written in
  German. For an English project every German interface text of the assets is replaced by its entry in `_ENGLISH` in
  one pass, the longest text first at each position; the status and item labels come with the payloads in the project
  language. The table holds visible text only.
  A PDF base is a plain relative folder path (segments without slash, backslash, '?', '#', ':' or control characters,
  each ending in '/'); its segments are percent-encoded.

"""

import html
import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from literature_evidence_map.project import project_architecture as architecture_module

from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout
from . import outputs_graph_payloads as graph_payloads

_SLOT = re.compile(r"@(TITLE|LANG|THEME|CSS|JS|PAYLOAD)@")
_PDF_BASE = re.compile(r"(?:[^/\\?#:\x00-\x1f\x7f]+/)*")  # relative folder segments, each ending in '/' (module notes)
_CLOSERS = ("</script", "</style", "<!--")
_ASSETS = ("outputs_graph_page.html", "outputs_graph_page.css", "outputs_graph_page.js")
# The visible interface text of the assets in English: German text as the assets write it -> its English text (module notes).
_ENGLISH: tuple[tuple[str, str], ...] = (
    # Template
    (">Wissensgraph", ">Knowledge graph"),
    (" · Wissensgraph", " · Knowledge graph"),
    ("Hellmodus aktivieren", "Switch to light mode"),
    ("Dunkelmodus aktivieren", "Switch to dark mode"),
    (
        "Karte ziehen zum Verschieben · Strg + Mausrad zum Zoomen · Legende anklicken zum Filtern",
        "Drag the map to pan · Ctrl + mouse wheel to zoom · Click the legend to filter",
    ),
    ("Leitfrage, Methodengruppe, Baustein, Arbeit oder Ressource suchen", "Search a guiding question, method group, block, paper or resource"),
    ("Suche: Leitfrage, Methode, Arbeit …", "Search: question, method, paper …"),
    (">Methoden<", ">Methods<"),
    ("Verfügbarkeit", "Availability"),
    ("Öffentlicher Code", "Public code"),
    ("Vortrainierte Gewichte", "Pretrained weights"),
    ("Ohne PDF", "Without PDF"),
    ("Gezeigt und gezählt werden Arbeiten und zugehörige Ressourcen.", "Shown and counted are papers and their resources."),
    ("Regel bei mehreren Häkchen", "Rule for several ticks"),
    ("'eine genügt'", "'one suffices'"),
    ("'alle nötig'", "'all required'"),
    ("'eine Zeile genügt'", "'one row suffices'"),
    ("'alle Zeilen nötig'", "'all rows required'"),
    (
        "Ohne belegten öffentlichen Link bleibt offen, ob es Code oder Gewichte gibt.",
        "Without a documented public link, it stays open whether there is code or weights.",
    ),
    (">Zurücksetzen<", ">Reset<"),
    ("Pro Zeile genügt einer der markierten Nachweise.", "Per row, one of the marked kinds of evidence suffices."),
    ("Schlagwörter durchsuchen", "Search keywords"),
    ("Schlagwörter", "Keywords"),
    ("Begriff suchen", "Search term"),
    ("Die Zahl am Begriff sagt, wie viele passende Arbeiten ihn haben.", "The number at a term says how many fitting papers have it."),
    ("Methodische Leitfrage im Netz auswählen", "Select a methodological guiding question in the network"),
    ("Methodische Leitfrage wählen", "Choose a methodological guiding question"),
    ("Methodische Leitfrage", "Methodological guiding question"),
    ("Leitfrage wählen …", "Choose a guiding question …"),
    ("Alle Arbeiten, Bausteine und Verbindungen zeigen", "Show all papers, blocks and connections"),
    (">Gesamtnetz<", ">Whole network<"),
    ('="Verkleinern"', '="Zoom out"'),
    ('="Vergrössern"', '="Zoom in"'),
    ('="Vollbild"', '="Full screen"'),
    ('="Einpassen"', '="Fit to view"'),
    ("Umgebung des ausgewählten Knotens", "Surroundings of the selected node"),
    ("Nur Knoten innerhalb der gewählten Anzahl von Verbindungsschritten zeigen", "Show only nodes within the chosen number of connection steps"),
    (">Nur Nachbarn<", ">Neighbours only<"),
    ("Reichweite in Verbindungsschritten", "Reach in connection steps"),
    ("Einen Verbindungsschritt weniger", "One connection step fewer"),
    ("Einen Verbindungsschritt weiter", "One connection step further"),
    ("Einen Verbindungsschritt mehr", "One connection step more"),
    ("Anzahl Verbindungsschritte im Gesamtnetz", "Number of connection steps in the whole network"),
    ("Anzahl Verbindungsschritte", "Number of connection steps"),
    ("Reichweite der Nachbarschaft in Schritten", "Reach of the neighbourhood in steps"),
    ("Nachbarn nach Entfernung zur Auswahl und Themencluster anordnen", "Arrange the neighbours by distance from the selection and by topic"),
    (">Kompakt<", ">Compact<"),
    ("Kartenansicht", "Map view"),
    (">Themencluster<", ">Topic clusters<"),
    (">Radiale Hierarchie<", ">Radial hierarchy<"),
    ("Themencluster isolieren", "Isolate a topic cluster"),
    ("Gruppen in der Nachbarschaft", "Groups in the neighbourhood"),
    ("Netz der methodischen Leitfragen, Bausteine, Arbeiten und Ressourcen", "Network of the guiding questions, blocks, papers and resources"),
    ("Karte horizontal verschieben", "Pan the map horizontally"),
    ("Keine Arbeit erfüllt diese Filter.", "No paper matches these filters."),
    ("Fachfilter löschen", "Clear filters"),
    ("Knotentypen", "Node types"),
    ("Verbindungstypen", "Connection types"),
    (
        "Kartenübersicht. Die Punkte sind nach Thema gefärbt. Klicken oder mit den Pfeiltasten den Ausschnitt verschieben.",
        "Map overview. The dots are coloured by topic. Click or use the arrow keys to move the view.",
    ),
    ("Eingabetaste passt das gesamte Netz ein.", "Enter fits the whole network."),
    (
        "Kartenübersicht · Punktfarbe nach Thema · zum Verschieben auf eine Stelle klicken",
        "Map overview · dot colour by topic · click a spot to move there",
    ),
    ("Netz bedienen", "Using the network"),
    (
        "Bei Arbeiten stehen Kurztitel, Autorinnen und Autoren, Jahr und bis zu drei Schlagwörter am Knoten.",
        "A paper shows its short title, authors, year and up to three keywords at its node.",
    ),
    ("Ein Plus mit Zahl verweist auf weitere Schlagwörter im Eintrag.", "A plus with a number points to further keywords of the entry."),
    ("Der Filter «Schlagwörter» gruppiert die Begriffe nach Sachgebiet.", "The filter «Keywords» groups the terms by subject."),
    ("Jede Arbeit steht im Themencluster ihres Eintrags.", "Every paper stands in the topic cluster of its entry."),
    (
        "Leitfragen, Methodengruppen, Bausteine und Ressourcen stehen in dem Thema, dem ihre verknüpften Arbeiten nach Verbindungsgewicht",
        "Guiding questions, method groups, blocks and resources stand in the topic to which their linked papers, by connection weight,",
    ),
    ("am stärksten angehören; bei Gleichstand entscheidet die Reihenfolge der Themen.", "belong most; on a tie, the order of the topics decides."),
    ("Knoten ohne solche Verbindung stehen im Bereich «Nicht zugeordnet».", "Nodes without such a connection stand in the area «Unassigned»."),
    ("Weitere Themen stehen beim ausgewählten Knoten unter der Karte.", "Further topics of the selected node appear below the map."),
    (
        "Knoten oder Hintergrund ziehen, um einen Knoten zu verschieben oder die Ansicht zu bewegen.",
        "Drag a node or the background to move the node or the view.",
    ),
    ("Das Mausrad scrollt die Seite.", "The mouse wheel scrolls the page."),
    (
        "Strg + Mausrad (auf dem Mac auch ⌘ + Mausrad) sowie + und \N{MINUS SIGN} ändern den Kartenmassstab.",
        "Ctrl + mouse wheel (on a Mac also ⌘ + mouse wheel) and + and \N{MINUS SIGN} change the scale.",
    ),
    (
        "Die Schaltflächen der Themenleiste isolieren jeweils einen Cluster mit seinen internen Verbindungen.",
        "Each button of the topic bar isolates one cluster with its internal connections.",
    ),
    ("«Alle» öffnet wieder das gesamte gefilterte Netz.", "«All» opens the whole filtered network again."),
    ("«Nur Nachbarn» folgt sichtbaren Verbindungen in beiden Richtungen.", "«Neighbours only» follows visible connections in both directions."),
    ("Mit der Zahl und den Tasten \N{MINUS SIGN} und + wählst du die Reichweite.", "The number and the keys \N{MINUS SIGN} and + choose the reach."),
    ("Ein Schritt erreicht die direkten Nachbarn.", "One step reaches the direct neighbours."),
    (
        "Ein typischer Weg von der Leitfrage über die Methodengruppe und den Baustein zur Arbeit umfasst drei Schritte.",
        "A typical path from the guiding question through the method group and the block to the paper takes three steps.",
    ),
    (
        "Im Detail sind die Nachbarn nach ihrem kürzesten Weg ab der Auswahl gruppiert.",
        "The details group the neighbours by their shortest path from the selection.",
    ),
    ("«Nur Nachbarn» öffnet die kompakte Ansicht.", "«Neighbours only» opens the compact view."),
    (
        "Links oder rechts, oberhalb oder unterhalb der Auswahl liegen die Themengruppen.",
        "The topic groups lie to the left or right of, above or below the selection.",
    ),
    ("Jedes Thema hat einen eigenen Sektor auf den beiden Ringen.", "Every topic has a sector of its own on the two rings."),
    (
        "Über «Kompakt» lässt sich zur räumlichen Anordnung der Hauptansicht wechseln.",
        "«Compact» switches to the spatial arrangement of the main view.",
    ),
    ("Bei mehreren gleich kurzen Wegen wird ein Knoten einmal gezählt.", "With several equally short paths, a node counts once."),
    (
        "Ein Klick auf die freie Kartenfläche oder erneut auf den gewählten Knoten zeigt das Netz mit den aktuellen Filtern wieder.",
        "A click on the free map area or again on the selected node shows the network with the current filters again.",
    ),
    ("Position und Zoom bleiben dabei erhalten.", "Position and zoom stay as they are."),
    (
        "Zeige auf einen Typ in der Legende oder wähle ihn mit der Tabulatortaste, um seine Treffer vorübergehend hervorzuheben.",
        "Point at a type in the legend or select it with the Tab key to highlight its matches for a moment.",
    ),
    ("Die Fachfilter gelten weiter.", "The subject filters stay in force."),
    ("Die kompakte Vorschau behält den Anker und die gewählte Reichweite bei.", "The compact preview keeps the anchor and the chosen reach."),
    ("Beim Verlassen kehrt die vorherige Anordnung zurück.", "On leaving, the previous arrangement returns."),
    (
        "Die Erläuterungen «Knoten und Farben lesen» und «Verbindungen lesen» stehen direkt unter der Legende.",
        "The explanations «Reading nodes and colours» and «Reading connections» stand right below the legend.",
    ),
    ("«Alle» und «Keine» schalten die Typen einer Legende gemeinsam.", "«All» and «None» switch the types of a legend together."),
    ("Mit Umschalt-Klick wählst du einen einzelnen Typ.", "Shift-click selects a single type."),
    (
        "«Prüfstand» blendet Knoten und Verbindungen ab, deren Belege nicht den gewählten Prüfstand haben.",
        "«Check status» dims the nodes and connections whose evidence does not have the chosen status.",
    ),
    # Style sheet
    ("Details der Arbeit · ", "Paper details · "),
    # Renderer texts of resource types, periods and connection types
    ("'Datensatz'", "'Dataset'"),
    ("'Datensätze'", "'Datasets'"),
    ("'Industrielösung'", "'Industrial solution'"),
    ("'Industrielösungen'", "'Industrial solutions'"),
    (
        "Vergleichsaufgaben mit festgelegten Daten, Metriken oder Auswertungsprotokollen.",
        "Comparison tasks with fixed data, metrics or evaluation protocols.",
    ),
    ("Datensammlungen zur Modellentwicklung oder Validierung.", "Data collections for model development or validation."),
    ("Der Knotendetailbereich verlinkt den Datenzugang.", "The node details link the data access."),
    ("Forschungssoftware und Frameworks.", "Research software and frameworks."),
    ("Die Links führen zum Projekt oder zur veröffentlichten Implementierung.", "The links lead to the project or the published implementation."),
    (
        "Angebote von Industrieanbietern. Die Details nennen Verfahren und Zugang.",
        "Offers of industrial providers. The details name the method and the access.",
    ),
    ("'Begleitpaper · '", "'Companion paper · '"),
    ("'Begleitpaper · PDF · Seite '", "'Companion paper · PDF · page '"),
    ("'bis '", "'up to '"),
    ("'ohne Jahr'", "'no year'"),
    ("'gliedert sich in'", "'branches into'"),
    (
        "Der Pfeil führt von der Leitfrage zu einer Methodengruppe, von einer Gruppe zu einer Untergruppe oder von einer Gruppe zu",
        "The arrow leads from the guiding question to a method group, from a group to a subgroup or from a group to",
    ),
    ("einem ihrer konkreten Bausteine.", "one of its concrete blocks."),
    ("'zeigt Baustein'", "'shows block'"),
    (
        "Die Arbeit beschreibt eine konkrete Anwendung, Entwicklung oder Prüfung dieses Bausteins.",
        "The paper describes a concrete application, development or test of this block.",
    ),
    ("Die Fundstelle zeigt, was genau gemacht wurde.", "The passage shows what exactly was done."),
    ("'baut auf'", "'builds on'"),
    (
        "Die Arbeit greift eine konkrete Methode, Datenbasis, Versuchsanordnung oder einen Trainingsschritt aus der Bezugsarbeit auf.",
        "The paper takes up a concrete method, data basis, experimental setup or training step from the reference paper.",
    ),
    ("Im Beleg steht, was sie übernimmt oder weiterentwickelt.", "The evidence states what it adopts or develops further."),
    ("'vergleicht mit'", "'compares with'"),
    (
        "Die Arbeit vergleicht eigene Ergebnisse mit einer Methode, Messung oder publizierten Vergleichszahl aus der Bezugsarbeit.",
        "The paper compares its own results with a method, measurement or published reference value from the reference paper.",
    ),
    ("'verweist auf'", "'refers to'"),
    (
        "Die Arbeit führt die Bezugsarbeit im Text an, etwa zur Einordnung des Forschungsstands.",
        "The paper cites the reference paper in its text, for instance to place the state of research.",
    ),
    (
        "Die Publikation beschreibt den verknüpften Datensatz, Benchmark oder die Software.",
        "The publication describes the linked dataset, benchmark or software.",
    ),
    ("'beschreibt'", "'describes'"),
    ("'bezieht sich auf'", "'relates to'"),
    (
        "Die Arbeit verwendet die Ressource, oder die Ressource bezieht sich auf eine Methodenpublikation.",
        "The paper uses the resource, or the resource relates to a method publication.",
    ),
    (
        "Die Beschriftung am Pfeil nennt die belegte Verwendung, Implementierung oder Referenz.",
        "The label at the arrow names the documented use, implementation or reference.",
    ),
    ("'Übernahme eines Bausteins'", "'Adoption of a block'"),
    ("'Verwendung in dieser Arbeit'", "'Use in this paper'"),
    ("'Methodische Weiterentwicklung'", "'Methodological extension'"),
    ("'Vergleich'", "'Comparison'"),
    ("'Literaturverweis'", "'Literature reference'"),
    ("'implementiert die Methode aus'", "'implements the method from'"),
    ("'verwendet'", "'uses'"),
    ("'übernimmt einen Baustein aus'", "'adopts a block from'"),
    ("'verwendet einen Ansatz aus'", "'uses an approach from'"),
    ("'erweitert einen Ansatz aus'", "'extends an approach from'"),
    # Renderer texts of details, panels and counts
    ("Zugeordnete Publikationen im Gesamtbestand", "Assigned publications in the whole collection"),
    ("Einordnung an konkreten Beispielen", "Classification by concrete examples"),
    ("'PDF · Seite '", "'PDF · page '"),
    ("' · PDF · Seite '", "' · PDF · page '"),
    ("?'passende Arbeit':'passende Arbeiten'", "?'matching paper':'matching papers'"),
    ("?'Arbeit':'Arbeiten'", "?'paper':'papers'"),
    ("?'Baustein':'Bausteine'", "?'block':'blocks'"),
    ("'Schlagwort filtern · '", "'Filter keyword · '"),
    ("Methoden und Schlagwörter", "Methods and keywords"),
    ("Kürzel erklären", "Explain the codes"),
    ("Methodische Einordnung", "Methodological classification"),
    ("<strong>Methodengruppen</strong>", "<strong>Method groups</strong>"),
    ('"topicCategory">Methodengruppe<', '"topicCategory">Method group<'),
    ("'Zugeordnet zu'", "'Assigned to'"),
    ("'Untergruppen'", "'Subgroups'"),
    ("parts('Bausteine'", "parts('Blocks'"),
    ("Belegte Umsetzungen (", "Documented implementations ("),
    ("'Verbindungsschritte · erreichbar bis '", "'Connection steps · reachable up to '"),
    ("'Zuerst einen Knoten wählen'", "'Choose a node first'"),
    ("'o. J.'", "'n. d.'"),
    ("'Publikationsseite'", "'Publication page'"),
    ("'Volltext über den Verlag'", "'Full text from the publisher'"),
    ("'Keine gesicherte Textstelle im Haupttext'", "'No confirmed passage in the main text'"),
    ("'Keine spezifische Originalstelle zugeordnet'", "'No specific original passage assigned'"),
    ("'Bezugnehmende Arbeit'", "'Citing paper'"),
    ("'Vorlage des Bausteins'", "'Source of the block'"),
    ("'Bezugsarbeit'", "'Reference paper'"),
    ("'Originalquelle'", "'Original source'"),
    ("Ressourcen zu dieser Arbeit", "Resources of this paper"),
    ("'Publikation · PDF · Seite '", "'Publication · PDF · page '"),
    ("'Publikation · PDF'", "'Publication · PDF'"),
    ("'Quellenbeleg'", "'Source evidence'"),
    ("'Gewichte'", "'Weights'"),
    ("'Dokumentation'", "'Documentation'"),
    ("'Literaturliste'", "'Paper list'"),
    ("Zugänge zur Arbeit", "Access to the paper"),
    ("<b>Ergebnis</b>", "<b>Result</b>"),
    ("<b>Geltungsbereich</b>", "<b>Scope</b>"),
    ("Publikationsdatum <time", "Publication date <time"),
    ("Methodisch verwendet", "Used as a method"),
    ("Arbeiten und Fundstellen", "Papers and passages"),
    ("In dieser Ansicht ist keine Arbeit direkt mit dem Baustein verbunden.", "In this view, no paper is linked directly to the block."),
    ('<th scope="col">Baustein</th><th scope="col">Arbeiten</th>', '<th scope="col">Block</th><th scope="col">Papers</th>'),
    ("In dieser Ansicht ist keine Untergliederung der Leitfrage sichtbar.", "In this view, no subdivision of the guiding question is visible."),
    ("<strong>Umsetzung in ", "<strong>Implementation in "),
    ("<strong>Vorlage aus ", "<strong>Source in "),
    ("Weitere Belege für dieses Paar (", "Further evidence for this pair ("),
    ('aria-label="Richtung"', 'aria-label="Direction"'),
    ("' direkter Nachbar':' direkte Nachbarn'", "' direct neighbour':' direct neighbours'"),
    ("' direktem Nachbarn':' direkten Nachbarn'", "' direct neighbour':' direct neighbours'"),
    ("' Verbindung':' Verbindungen'", "' connection':' connections'"),
    ("' von '", "' of '"),
    ("' sichtbar'", "' visible'"),
    ("Gezählt werden unmittelbar verbundene Knoten und die zugehörigen Linien.", "Counted are the directly linked nodes and their lines."),
    ("Ein Knoten mit mehreren Linien zählt als ein Nachbar.", "A node with several lines counts as one neighbour."),
    ("'Ausgehend'", "'Outgoing'"),
    ("'Eingehend'", "'Incoming'"),
    ("' Schritt':' Schritte'", "' step':' steps'"),
    ("Im Wissensgraphen ist kein direkter Nachbar belegt.", "The knowledge graph documents no direct neighbour."),
    ("Reichweite im Gesamtnetz", "Reach in the whole network"),
    ("'Nachbarn</h3>'", "'Neighbours</h3>'"),
    ("Nachbarschaft nach Verbindungsschritten", "Neighbourhood by connection steps"),
    ("Verbindungen und Nachbarschaft", "Connections and neighbourhood"),
    ("'Ausgehend · Pfeil beginnt hier'", "'Outgoing · the arrow starts here'"),
    ("'Eingehend · Pfeil endet hier'", "'Incoming · the arrow ends here'"),
    (
        "Die Auswahl liegt ausserhalb der aktiven Filter und zählt nicht als Treffer.",
        "The selection lies outside the active filters and does not count as a match.",
    ),
    ("Verbindungen im sichtbaren Netz", "Connections in the visible network"),
    ("Meistgenutzte Arbeiten", "Most used works"),
    (
        "So viele Arbeiten im sichtbaren Netz nutzen eine Arbeit, jede einmal in ihrer stärksten Rolle gezählt; neue sind womöglich noch "
        "nicht genutzt. «Eigene» haben eine Autorin oder einen Autor mit ihr gemeinsam und zählen für die Reihenfolge nicht.",
        "How many works of the visible network use a work, each counted once in its strongest role; new ones may not be used yet. "
        "“Own” ones share an author with it and do not count for the order.",
    ),
    ("label:'Arbeit'", "label:'Work'"),
    ("label:'Jahr'", "label:'Year'"),
    ("label:'Thema'", "label:'Topic'"),
    ("'bauen darauf auf'", "'build on it'"),
    ("'vergleichen sich'", "'compare with it'"),
    ("'zitieren'", "'cite it'"),
    ("' eigene</span>'", "' own</span>'"),
    ("'Weniger zeigen'", "'Show fewer'"),
    ("'Alle zeigen'", "'Show all'"),
    ("'Der Knoten hat keine erfasste Zuordnung.'", "'The node has no recorded assignment.'"),
    ("'Im Eintrag erfasster Themencluster'", "'Topic cluster recorded in the entry'"),
    ("'Schwerpunkt der verknüpften Arbeiten'", "'Focus of the linked papers'"),
    ("' · Weitere Themen: '", "' · Further topics: '"),
    ('title="Alle Themencluster einblenden">Alle<', 'title="Show all topic clusters">All<'),
    ("' Knoten dieses Clusters isolieren\">'", "' nodes · isolate this cluster\">'"),
    ("Die Auswahl steht in der Mitte.", "The selection stands in the centre."),
    (
        "Die Nachbarn verteilen sich nach Thema auf einen inneren und einen äusseren Ring.",
        "The neighbours spread by topic over an inner and an outer ring.",
    ),
    ("' · ausserhalb der Filter'", "' · outside the filters'"),
    (
        "[nt,'Leitfrage','Leitfragen'],[nm,'Methodengruppe','Methodengruppen'],[ng,'Baustein','Bausteine']",
        "[nt,'guiding question','guiding questions'],[nm,'method group','method groups'],[ng,'block','blocks']",
    ),
    (
        "[np,'Arbeit','Arbeiten'],[nr,'Ressource','Ressourcen'],[ne,'Literaturverbindung','Literaturverbindungen']",
        "[np,'paper','papers'],[nr,'resource','resources'],[ne,'literature link','literature links']",
    ),
    ("['Leitfragen','Methodengruppen','Bausteine','Arbeiten','Ressourcen']", "['Guiding questions','Method groups','Blocks','Papers','Resources']"),
    (
        "topic:'Leitfragen',methodGroup:'Methodengruppen',approach:'Bausteine'",
        "topic:'Guiding questions',methodGroup:'Method groups',approach:'Blocks'",
    ),
    ("'Methodengruppe · '", "'Method group · '"),
    ("m.name,'Methodengruppe']", "m.name,'Method group']"),
    ("name:'Methoden'", "name:'Methods'"),
    ("'Methoden auswählen'", "'Choose methods'"),
    ("'Methode filtern · '", "'Filter method · '"),
    # Renderer texts of the legend
    ("'Bündelt methodisch verwandte Bausteine einer Leitfrage.'", "'Bundles methodologically related blocks of a guiding question.'"),
    ("'Methodische Frage, die mehrere mögliche Lösungen zusammenfasst.'", "'Methodological question that gathers several possible solutions.'"),
    (
        "'Methodisches Prinzip oder konkrete Umsetzung, die in der Literatur behandelt wird.'",
        "'Methodological principle or concrete implementation treated in the literature.'",
    ),
    ("'Publikationen mit Erscheinungsjahr '", "'Publications with publication year '"),
    ("'Literaturstufe '", "'Literature tier '"),
    ("label:'Methodik'", "label:'Methods'"),
    ("label:'Literatur'", "label:'Literature'"),
    ("label:'Literaturstufe'", "label:'Literature tier'"),
    ("label:'Ressourcen'", "label:'Resources'"),
    ("<b>Leitfragen</b> sind gelbe Sechsecke.", "<b>Guiding questions</b> are yellow hexagons."),
    ("Beim Hineinzoomen erscheint darin ein Fragezeichen.", "Zoomed in, they show a question mark."),
    ("<b>Methodengruppen</b> bündeln mögliche Lösungswege.", "<b>Method groups</b> bundle possible solution paths."),
    ("<b>Bausteine</b> beschreiben einzelne Verfahren oder Entwurfsentscheidungen.", "<b>Blocks</b> describe single methods or design decisions."),
    ("Software trägt ein türkisfarbenes Achteck mit Codeklammern.", "Software has a turquoise octagon with code brackets."),
    (
        "Die Farben der Themenflächen, der Themenfilter und der kleinen Kartenübersicht bezeichnen dieselben Themen.",
        "The same colours identify the topics in the map areas, the topic filter and the small map overview.",
    ),
    ("<b>Arbeiten</b> erscheinen als Kreise. «Jahr» verwendet Grüntöne.", "<b>Papers</b> appear as circles. «Year» uses shades of green."),
    ("Je dunkler die grüne Füllung, desto neuer die Publikation.", "The darker the green fill, the newer the publication."),
    ("' hat einen durchgezogenen violetten Rand'", "' has a solid violet ring'"),
    ("' einen gestrichelten korallfarbenen Rand'", "' a dashed coral ring'"),
    (
        "«Literaturstufe» färbt die Kreise nach der Einordnung der Arbeit.",
        "«Literature tier» colours the circles by the classification of the paper.",
    ),
    ("Beim Hineinzoomen steht das Kürzel im Kreis: ", "Zoomed in, the circle shows the code: "),
    (
        "In der Architektur steht dieses Kürzel auch bei der Jahresfärbung im Kreis.",
        "In the architecture, the circle shows this code also in the year colouring.",
    ),
    (
        "Ein Klick auf die Zeilenbezeichnung wechselt die Einfärbung, ein Klick auf einen Eintrag der inaktiven Zeile zeigt direkt diese Auswahl.",
        "A click on a row name switches the colouring; a click on an entry of the inactive row shows this choice at once.",
    ),
    ("Ein bereits online erschienener Artikel kann ein späteres Heftjahr haben.", "An article already published online can have a later issue year."),
    ("Der goldene Ring markiert die Auswahl.", "The golden ring marks the selection."),
    (
        "Benchmarks, Datensätze, Software und Industrielösungen haben eigene Symbole.",
        "Benchmarks, datasets, software and industrial solutions have symbols of their own.",
    ),
    ("Lies jeden Pfeil vom Startknoten über das Verb zum Zielknoten.", "Read every arrow from its start node through the verb to its target node."),
    ("«Ausgehend» beginnt bei deiner Auswahl, «eingehend» endet dort.", "«Outgoing» starts at your selection, «incoming» ends there."),
    ("Halte den Mauszeiger über eine Linie, um beide Endpunkte zu sehen.", "Hold the pointer over a line to see both of its ends."),
    ("Im Detail findest du die Aussage und den Beleg.", "The details give the statement and its evidence."),
    (
        "Klicke auf eine Gruppenüberschrift wie «Ressourcen», um alle zugehörigen Typen aus- oder einzublenden.",
        "Click a group heading such as «Resources» to hide or show all of its types.",
    ),
    (
        "Ein waagrechter Strich im Kästchen steht für eine teilweise eingeblendete Gruppe.",
        "A horizontal bar in the box stands for a partly shown group.",
    ),
    ("hits.size+' Knoten'", "hits.size+' nodes'"),
    ("?'Verbindung':'Verbindungen'", "?'connection':'connections'"),
    ("' · Temporär eingeblendet'", "' · shown for now'"),
    ("'Vorschau · '", "'Preview · '"),
    ("title=isNode?'Knoten':'Verbindungen'", "title=isNode?'Nodes':'Connections'"),
    ("'literature'?'Jahr'", "'literature'?'Year'"),
    ("' · Zeigen für Vorschau, Umschalt-Klick für Einzelauswahl.'", "' · Point for a preview, shift-click to choose only this.'"),
    ("'Knoten und Farben lesen'", "'Reading nodes and colours'"),
    ("'Verbindungen lesen'", "'Reading connections'"),
    ("aria-label=\"Alle '+title+'typen einblenden\">Alle<", "aria-label=\"Show all '+(isNode?'node':'connection')+' types\">All<"),
    ("aria-label=\"Alle '+title+'typen ausblenden\">Keine<", "aria-label=\"Hide all '+(isNode?'node':'connection')+' types\">None<"),
    ('aria-label="Aktive Typen"', 'aria-label="Active types"'),
    ("'Ohne Stufe'", "'No tier'"),
    ("'Jahresrand'", "'Year ring'"),
    ("blasse Füllung", "pale fill"),
    ("' Typen aktiv'", "' types active'"),
    ("' aktiv · Gruppe '", "' active · group '"),
    ("?'ausblenden':'einblenden'", "?'hide':'show'"),
    ("' · aktuelle Einfärbung'", "' · current colouring'"),
    ("' · Einfärbung aktivieren'", "' · switch to this colouring'"),
    ("' · aktuelle Einfärbung · '", "' · current colouring · '"),
    ("' Gruppen aktiv'", "' groups active'"),
    ("' · Einfärbung und zugehörige Filter aktivieren'", "' · switch to this colouring and its filters'"),
    # Renderer texts of search, selection and full screen
    ("'Auswahl aufheben'", "'Clear the selection'"),
    ("'Umsetzung · '", "'Implementation · '"),
    (">Keine Treffer<", ">No matches<"),
    ("Zusätzlich belegt · ", "Also documented · "),
    ("Weitere Linie am Zeiger · ", "Further line at the pointer · "),
    ("'Vollbild schliessen'", "'Close full screen'"),
    ("'Vollbild'", "'Full screen'"),
    # Architecture tab: template
    (">Architektur<", ">Architecture<"),
    ("Blockrahmen", "Block frame"),
    ("Festes Grundgerüst", "Fixed core"),
    ("Optionale Ergänzung", "Optional addition"),
    ("Alternative je Versuch", "Alternative per experiment"),
    ("Neu in dieser Stufe", "New in this stage"),
    ("Farben und Richtung der Architekturpfade", "Colours and direction of the architecture paths"),
    ("Fachlicher Pfad", "Subject path"),
    ("Pfeiltyp", "Arrow type"),
    ("Zustand, Merkmal oder Beitrag", "State, feature or contribution"),
    ("Auswahlsignal, Maske oder Takt", "Selection signal, mask or clock"),
    ("Entwicklungsstufen und Bausteine", "Development stages and blocks"),
    (">Entwicklungsstufe<", ">Development stage<"),
    ('aria-label="Entwicklungsstufe"', 'aria-label="Development stage"'),
    ("Vorherige Entwicklungsstufe", "Previous development stage"),
    ("Nächste Entwicklungsstufe", "Next development stage"),
    ("Bausteine anpassen", "Adjust blocks"),
    ("Bausteine ohne Kontrollkästchen sind fest eingebunden.", "Blocks without a checkbox are fixed."),
    ("Ein Bereichsschalter ändert alle zugehörigen Optionen.", "A section switch changes all of its options."),
    ("Die Varianten zeigen alternative Verfahren zum Vergleich.", "The variants show alternative methods for comparison."),
    ("Architektur und zugehörige Publikationen", "Architecture and its publications"),
    ('aria-label="Architekturpfad"', 'aria-label="Architecture path"'),
    # Architecture tab: renderer
    ("Gesamtansicht", "Overall view"),
    ("Eigene Auswahl", "Custom selection"),
    (" · Basis '", " · base '"),
    ("Angepasst auf Basis von ", "Adjusted from "),
    ("Alternativen für ", "Alternatives for "),
    ("Architektur im Aufbau", "Architecture as it grows"),
    ("'Eingeblendet'", "'Shown'"),
    ("'Ausgeblendet'", "'Hidden'"),
    ("Weitere Signalwege (", "Further signal paths ("),
    ("'Zurück zu '", "'Back to '"),
    ("'Weiter zu '", "'On to '"),
    ("Erste Entwicklungsstufe", "First development stage"),
    ("Keine weitere Entwicklungsstufe", "No further development stage"),
    ("' von '+archStageIds.length+' Bausteinen sichtbar'", "' of '+archStageIds.length+' blocks shown'"),
    (": alle Optionen", ": all options"),
    ("'Mit eingeblendet: '", "'Also shown: '"),
    ("'Mit ausgeblendet: '", "'Also hidden: '"),
    ("Umsetzungsvorlagen", "Implementation templates"),
    ("Umsetzungsvorlage", "Implementation template"),
    ("Weitere Literatur", "Further literature"),
    ("Rolle im Baustein", "Role in the block"),
    ("<dt>Rolle</dt>", "<dt>Role</dt>"),
    ("Eingang und Abhängigkeit", "Input and dependency"),
    ("Konfiguration und Prüfung", "Configuration and check"),
    ("In der Architektur anzeigen", "Show in the architecture"),
    ("'Ausgewählt · '", "'Selected · '"),
    ("'Baut auf'", "'Builds on'"),
    ("'Vergleicht mit'", "'Compares with'"),
    ("'Verweist auf'", "'Refers to'"),
    (" · Literatur anzeigen", " · show literature"),
    ("Keine Architekturbausteine eingeblendet.", "No architecture blocks shown."),
    ("Zusammenarbeit der Architekturbausteine", "Interplay of the architecture blocks"),
    ("Zugeordnete Publikationen", "Assigned publications"),
    ("Keine Literatur für diese Filter", "No literature for these filters"),
    ("Zusätzlich gegenüber ", "In addition to "),
    ("'Neu in '", "'New in '"),
    (">NEU<", ">NEW<"),
    ("'Steuersignal'", "'Control signal'"),
    ("'Datenpfad'", "'Data path'"),
    ("' sichtbare Verbindung'", "' visible connection'"),
    ("' sichtbare Verbindungen'", "' visible connections'"),
    ("'Hauptblock'", "'Main block'"),
    ("' · Variante'", "' · variant'"),
    ("Baustein oder Paper suchen", "Search a block or paper"),
)
_TRANSLATE = re.compile("|".join(re.escape(german) for german, _ in sorted(_ENGLISH, key=lambda pair: -len(pair[0]))))


@dataclass(frozen=True, slots=True)
class PageDiagnostics:
    """Bytes of the payload and of the rest of the page, the geometry hash, status counts and the projection's diagnostics.

    `not_found` counts the works whose bibliography was not found in OpenAlex or Crossref, `evidence` the evidence items by status,
    `unshared` holds the labels of the clusters whose map shows no node shared by two sub-themes, as no arrangement was found.
    """

    data_bytes: int
    asset_bytes: int
    geometry_sha256: str
    not_found: int
    evidence: Mapping[str, int]
    self_references: tuple[str, ...]
    invalid_references: tuple[str, ...]
    unshared: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Page:
    """The HTML text of the page and its diagnostics."""

    html: str
    diagnostics: PageDiagnostics


def _assets(language: str) -> tuple[str, ...]:
    """Return the template, CSS and JS beside this module in the interface language (module notes).

    Raises
    ------
    RuntimeError
        If an English table entry occurs in no asset, or the CSS or JS holds text that would end its inline element.

    """
    texts = tuple(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in _ASSETS)
    if language == "en":
        english, found = dict(_ENGLISH), set[str]()

        def swap(match: re.Match[str]) -> str:
            found.add(match.group(0))
            return english[match.group(0)]

        texts = tuple(_TRANSLATE.sub(swap, text) for text in texts)
        if missing := sorted(set(english) - found):
            msg = f"{len(missing)} German texts of the English interface table no longer occur in the page assets, e.g. {missing[:3]}"
            raise RuntimeError(msg)
    for name, text in zip(_ASSETS[1:], texts[1:], strict=True):
        if any(closer in text.lower() for closer in _CLOSERS):
            msg = f"page asset {name} holds one of {_CLOSERS}, which would end its inline element"
            raise RuntimeError(msg)
    return texts


def _counts(values: list[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def _signal_rules(extension: architecture_module.Extension | None) -> str:
    """Return the style rules of the project's signal families (module notes); only validated keys and colours enter them."""
    if extension is None:
        return ""
    signals = extension.document.signals
    light = "".join(f"--arch-signal-{key}:{signal.colour.light};" for key, signal in signals.items())
    dark = "".join(f"--arch-signal-{key}:{signal.colour.dark};" for key, signal in signals.items())
    paths = "".join(f'[data-signal-family="{key}"]{{--arch-path-color:var(--arch-signal-{key})}}' for key in signals)
    return f':root{{{light}}}html[data-theme="dark"]{{{dark}}}{paths}'


def script_json(value: object, *, sort_keys: bool) -> str:
    """Return strict JSON for an inline <script>: every '<' is written as a Unicode escape, so no value can close the element or open a comment."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":"), allow_nan=False)
    return text.replace("<", "\\u003c")  # '<' occurs only inside JSON strings, where the escape is valid


def render_page(  # noqa: PLR0913 - the projection, its geometry, the PDF base and paths, the theme and the extension
    graph: graph_data.GraphData,
    geometry: graph_layout.OverviewGeometry,
    *,
    pdf_base: str | None = None,
    pdf_paths: Mapping[str, str],
    dark: bool,
    architecture: architecture_module.Extension | None = None,
) -> Page:
    """Render the offline page of a projection with its overview geometry and, when given, its architecture tab.

    Parameters
    ----------
    graph : GraphData
        The projection of a project (`outputs_graph_data.project_graph`).
    geometry : OverviewGeometry
        Its overview geometry (`outputs_graph_layout.compute_overview`), painted unchanged.
    pdf_base : str | None
        Relative folder path from the page to the project's PDFs, ending in '/' (empty: the page's folder), not
        percent-encoded (module notes); None renders no PDF links.
    pdf_paths : Mapping[str, str]
        Each filed PDF's path below `pdfs/` by its name (`project_pdfs.pdf_files`); a PDF without one gets no link.
    dark : bool
        Whether the page starts dark; a theme the viewer chose with the toggle and the browser stored wins.
    architecture : project_architecture.Extension | None
        The project's architecture extension, which adds the tab «Architektur»; None renders the page without it.

    Returns
    -------
    Page
        The HTML text and its diagnostics.

    Raises
    ------
    ValueError
        If the geometry's nodes differ from the projection's or the PDF base is not a relative folder path.
    RuntimeError
        If an owned asset holds text that would end its inline element, or the English interface table holds a text
        the assets no longer have.

    """
    ids = {node.id for node in graph.nodes}
    if set(geometry.nodes) != ids:
        extra, missing = sorted(set(geometry.nodes) - ids), sorted(ids - set(geometry.nodes))
        msg = f"the geometry does not belong to the projection: nodes without projection {extra[:5]}, without geometry {missing[:5]}"
        raise ValueError(msg)
    if pdf_base is not None and not _PDF_BASE.fullmatch(pdf_base):
        msg = f"pdf_base {pdf_base!r} must be a relative folder path ending in '/' (no '\\', '?', '#', ':', empty segment or root) or empty"
        raise ValueError(msg)
    base = None if pdf_base is None else "".join(f"{quote(segment, safe='')}/" for segment in pdf_base.split("/")[:-1])
    payloads = graph_payloads.page_payloads(graph, geometry, pdf_base=base, pdf_paths=pdf_paths, architecture=architecture)
    data = script_json(payloads, sort_keys=False)  # the adapter orders
    template, css, js = _assets(graph.language)
    css += _signal_rules(architecture)
    values = {"TITLE": html.escape(graph.title), "LANG": graph.language, "THEME": "dark" if dark else "light", "CSS": css, "JS": js, "PAYLOAD": data}
    text = _SLOT.sub(lambda match: values[match.group(1)], template)
    works = [node.work for node in graph.nodes if node.work is not None]
    data_bytes = len(data.encode())
    diagnostics = PageDiagnostics(
        data_bytes=data_bytes,
        asset_bytes=len(text.encode()) - data_bytes,
        geometry_sha256=geometry.sha256,
        not_found=sum(not work.bibliography_found for work in works),
        evidence=_counts([item.status for item in graph.evidence]),
        self_references=graph.diagnostics.self_references,
        invalid_references=graph.diagnostics.invalid_references,
        unshared=tuple(cluster.label for cluster in graph.clusters if cluster.key in geometry.unshared),
    )
    return Page(text, diagnostics)
