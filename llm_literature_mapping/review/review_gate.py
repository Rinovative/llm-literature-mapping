"""The one gate of every review candidate and the materialization every stage and the apply share.

Responsibilities:
  - Apply a candidate to its owner record (`materialize`): the value, the locators built from its accepted quotes and
    the cleanup together, returning the new record and the audit entries it implies
  - Judge a candidate (`gate`): its form against the item, the vocabulary, the references and the endpoint ownership of
    relations, its quotes by destination and cardinality, the materialized owner against the schema and its selected
    readings against the effective value; return `Gated` or `Refused` with every reason
  - Judge and apply the bibliographic bundle of a metadata item (module notes): the quotes on one of the first two
    pages (a published version's on the first that prints its title), the attestation of title, byline and year (a
    byline the page's text refuses judged again on its layout view, module notes), the citation label, and one audit
    entry per changed field (`corrected`, a first bibliography no correction), the one rule the apply of an agreed
    image reading uses too
  - Clean and judge a bundle's names, title and year and give them the casing a bibliography is stored in (`cleaned`),
    the one bundle rule of the gate and of the image readers' agreed reading (`review_stages`)
  - Judge whether a byline shows the identified people in order, attested loosely (`shows_identified`), the one rule
    of `other_changes_publication` and of an image reading's agreed `wrong` byline
  - Give an item's value after a candidate (`result`): the value a gated candidate carries and the apply compares its
    applied value with
  - Judge a screening candidate against its candidate's frozen abstract and criteria (module notes, screening), the
    one validator of a screening decision for every stage and the apply's replay
  - Judge and apply a work's classification bundle (module notes, classification) and name its check outcome
    (`classification_outcome`)

Design principles:
  - Pure: the project and the page texts and page layouts by work key come in, nothing is read or written; a gated
    candidate carries the binding of the cited work's page texts (`project_checks.binding`), never one passed in; the
    layout, pinned with PDFium by the page texts' extractor, adds no binding
  - A quote counts only as `verified` or `verified_normalized` (`extraction_inputs.quote_locator`) on the page texts of
    the PDF the record of the work it cites names (same sha256); a quote-required item without an accepted primary
    quote, a refused quote or a surplus quote refuses the candidate, and so do missing page texts of the cited work
  - Every kept, corrected or added item gets its locators from the candidate's quotes, never from the record; a kept
    `cited` locator is located again by its own quote, page and place on the target's PDF
  - Only the closed vocabularies the store validates are judged, on the candidate's value: matrix codes combined with
    `+`, physics, transfer physics and assignment blocks; a kept value is store-validated, an implementation's question
    and families are free text
  - Ids are not final here: an addition takes the given id, else a provisional one (`project_ids` for a list, the owner
    key and the proposal id for an implementation); the apply allocates the final ids

This module does NOT:
  - Build manifests, write checks, allocate final ids, compose several items or write records
  - Look up a proposed DOI, arXiv id or title: the identification does that on its next run and judges a hit by its PDF
    check

Notes:
  Screening: a candidate of a screening manifest is gated with the binding None, its value the canonical
  `review_model.ScreeningValue`; it is refused for an action other than correct, any other field than item, action and
  value set, a value of another shape (an outcome other than include, exclude or insufficient_evidence, a criterion
  that is no non-negative integer (a bool none either), a blank reason text or quote), include or exclude without a
  reason, a criterion index outside the manifest's criteria, a criterion cited twice, or a quote that does not stand
  literally (`str.find`, exact characters) in the frozen abstract. insufficient_evidence may give no reason.
  Classification: a `classification` candidate is correct with the whole `review_model.ClassificationValue` or reject
  with a reason, which refuses it (`rejected: <reason>`) and writes nothing. It is refused for a group without models
  or whose worker and checker run the same model, a malformed bundle (a missing field, an unknown key, a value of
  another type), a bundle `project_store.classification_problems` refuses (with the work's stored bundle and the
  `new` marks with their descriptions), a `cited`, `premise`, `search` or `proposal` field, and quotes other than
  exactly one accepted quote on the work's pages in which the normalized `method_short` stands as whole words (not
  empty, no letter or digit right before or after it: `FNO` stands in `(FNO)`, `ontact` not in `contact`), or none
  when it is null. The bundle is stored with that quote's locator as `method_short_locator` (null without
  `method_short`), never one the candidate gives. Its audit is one `corrected` entry with the whole previous bundle,
  only when the bundle changed and was not the empty bundle of an import, `corrected by the review of
  classification` when a value changed, `evidence replaced by ...` when only the locator did
  (`classification_outcome`, which apply's check outcome takes too: then `confirmed`), each followed by `: <reason>`
  with the reason that decided (`materialize`).
  Quote destinations: a statement or setup takes its primary quote and any supporting ones; a cell with a positive code
  likewise into `matrix.locators` and `matrix.supporting`, a `?` or en-dash cell and an empty statement or cell kept
  take none but a `search`; an implementation's quotes go to `how`, its transfer takes exactly one `premise`; a relation
  takes exactly one `citing` quote and an optional `cited` quote on the target's pages; evidence takes one or more;
  described_by and a resource-work link exactly one.
  Identity (`review_model.IdentityValue`, its quotes in the value; surplus evidence refused): each quote is verified
  (`verified` or `verified_normalized`, no minimum length) on its stated page, any page of the PDF before the
  document's first line starting with a reference heading (as for Anchor): neither the rest of that page nor a later
  page counts, so a reference list never identifies the PDF. An identifier is a DOI or arXiv id of the lookup's kind
  (`sources_identify.identifier`, which takes no DOI holding an e-mail address, a URL or a marked phone number in its
  NFKC form, so no request ever carries one) that its quote prints as a whole token, as does its page's text before
  that heading at every occurrence of the quote, widened there to the whitespace around it
  (`sources_identify.identifiers`; never the cut start of a longer token). The title block, one for every branch
  (`_title_block`), is the text of the first page with text before its first line opening with an abstract or section
  heading (`_OPENING`: Abstract, Summary, Keywords, Introduction or 1 Introduction, Zusammenfassung, Kurzfassung,
  Einleitung, Schlüsselwörter), or before an earlier heading-like line (Title block, below); a page without such an
  opening line refuses `select` and `pdf`. Their byline quote stands in it (an occurrence ending before the block's
  end), after the title quote where that carries the identity (`pdf`, and `select`
  without a link: a byline occurrence starting at or after the end of a title occurrence there). `select` names the
  selector of a row of the item's frozen input; its byline quote names at least one of the row's author surnames
  (`sources_identify.named_surnames`), and either its identifier, quoted on page 1, names the row
  (`sources_identify.linked`: the row's DOI unless its pinned validation refused it, or the arXiv id's DOI or abstract
  or PDF location, the checked version link, of a row of a publication type only: a dataset, software, report, book
  or untyped row is selected by its title alone) where the page prints it right after its label at every occurrence of
  the quote, widened there to the whitespace around it (`sources_identify.stamped`: `doi:`, `DOI`, `https://doi.org/`,
  `http://dx.doi.org/` or `arXiv:`, the document's own stamp; label and whole token from one place of the page,
  never from the quote alone), or its title quote prints the row's title (`sources_identify.title_span_score` at
  least `sources_identify.PDF_TITLE_SIMILARITY`); a later page's title, a short alias, counts only beside that link,
  and an identifier that does not name the row refuses it. `lookup` takes its identifier as quoted, and a title lookup its
  title quote exactly as its query, refused when it holds an e-mail address, a URL or a phone number in its NFKC form
  (`sources_identify.holds_contact`). `pdf` takes its title quote, which prints the title, its byline quote, every
  occurrence of which before the `_OPENING` line shows all its names in order, attested loosely (`shows_identified`; the
  completeness of the author list is the next metadata pass's job), and its year quote on the title page, the first
  page with text. The year quote prints a four-digit year as a whole number, or year null; the year counts only where
  it dates the document at each of its places, the year as a whole number, in every occurrence of the quote on its
  page (`_dates`): outside every occurrence of the title and byline quotes, and on its own line in the title block or
  with a publication marker (`_PUBLICATION`: `©`, Copyright, Published, `arXiv:`, erschienen, veröffentlicht, any
  case), another line of a multi-line quote counting for no marker; never with a date of the review history
  (`_RECEIPT`: received, revised, accepted, submitted, eingegangen, eingereicht, angenommen, überarbeitet) on any line of the quote
  or on the line above the year, so a received date wrapped before its year stays null; otherwise (a dataset's
  year in the abstract, a year inside the title) the evidence keeps no year locator and the identification writes
  year null. A gated `select` or `pdf` proposal keeps its evidence in the work's `metadata.identity` (the verified
  locators, the link, the run, the proposal's ref and the binding of the page texts); its value is the proposal with
  that evidence, which the identification writes (apply never does).
  Title block: the block ends at the start of the `_OPENING` line or, where one comes first, of the page's first
  heading-like line (`_loose`): a line whose letters alone, every other character dropped, spell in any case abstract,
  summary, keywords, introduction, highlights, graphicalabstract, articleinfo, zusammenfassung, kurzfassung, einleitung
  or schlüsselwörter (`A.B.S.T.R.A.C.T.:`, Elsevier's letter-spaced `A B S T R A C T`, a whole line Highlights,
  Graphical abstract or Article info), or that opens with one of these words or with graphical abstract or article info
  as a whole word, any case, also after a line number of one to three digits and whitespace (`10 Abstract`,
  `Highlights of the mill follow.`). Such a line only ends a block earlier and never makes one; only an `_OPENING` line
  does, so a first page without one has no block, also a thesis cover page, an upper-case author run (ACM's front
  matter) or a page whose only abstract heading follows a line number (`13 Abstract`). The earlier end bounds only
  where a quote stands (`_placed`, and a year's place in the block, `_dates`); a `pdf` byline quote, refused when one
  of its occurrences does not show the names, is judged at every occurrence before the `_OPENING` line
  (`_opening_block`), also one printed again below a heading-like line. Known residual: a title opening with such a word
  (`Highlights of …`), or with a line wrapped before one (`… that` / `highlights the role of …`), ends its block before
  itself or inside itself and is refused, as `_OPENING` refuses one opening with `Summary`.
  A relation's kept `cited` locator is cleared (audit `corrected`) when the target changes, when it lacks a quote, page
  or place, or when that quote is not accepted there; otherwise the fresh locator, citing the target's PDF, replaces it.
  Audit entries of `materialize`: `corrected` with the previous value (a cell's previous value is its code, label,
  locator and supporting quotes; any other item's the whole previous object), also on a `keep` whose materialized value
  differs (evidence replaced); `removed` with the removed value; `corrected` of a cleared `cited`; and one
  `alternative_resolved` with every alternative the item covers. A removal drops the checks of its path and below, and
  a reviewed cell is always written into `matrix.cells`, null when empty, so its path resolves.
  A metadata item (`review_model.BibliographyValue`, its quotes in the value) is refused with named reasons, checked in
  this order, the reasons of one step together: `item_out_of_scope` (a candidate for a work whose manifest has no
  metadata item); `invalid_bundle` (an action other than correct or reject, a malformed value) or
  `invalid_evidence_page` (a quote's page below 1, the value model's bound), with `item_out_of_scope` (no page texts
  of the work's declared PDF); `invalid_bundle` (surplus evidence); `insufficient_evidence` (a reject);
  `invalid_bundle` (a published version without a title that is not blank once cleaned and folded, a four-digit year
  and title and year quotes, another version with one; a name part blank once cleaned or holding a line break, a digit,
  a marker symbol or a separator, a middle dot between two letters being none (`Marcel·lí`); an all-capitals name or
  title; all but the quotes judged by `cleaned`, which the image readers' agreed reading takes too),
  `other_changes_publication` (another version with a title or year other than the record's) and
  `invalid_evidence_page` (the quotes not on one page among the first `sources_identify.TEXT_PAGES`);
  `quote_not_verified` (each quote checked on that page alone, `verified` or
  `verified_normalized` only, its locator restored to the physical page; the byline quote without the minimum length
  `evidence.quotes.MIN_QUOTE_CHARS`, since its every occurrence must be all the names), `title_not_attested` (a
  published title not this work's identified title, or the title span a byline is anchored to after a reference
  heading, Anchor, or a page before the quotes' page printing the title, Title block, or a title quote printing it only
  in a citation box, below; the folded title, accents folded
  (`typography.fold_accents`), no span of the folded text that starts
  and ends neither inside a word nor inside a number: after no word character and no digit with `.` or `,`, before no
  word character and no `.` or `,` with a digit; whitespace may differ only beside a character that is neither a letter
  nor a digit (`"Experiments"on`), while between two that are, a space of the title needs whitespace and no space
  needs none or a line break of the page, so `Now here` never attests `Nowhere`), `byline_not_attested` (the byline
  quote no whole author run right below the title, Title block, after a reference heading, Anchor, a name line
  continuing it, Name lines, or not the names) or
  `other_changes_publication` (replacing identified names the byline attests loosely), `year_not_attested` (the year
  no whole unsigned number of the text: after no word character, `.`, `,`, `+` or `-`, before no word character and no
  `.` or `,` with a digit),
  `invalid_citation_label` (`project_keys.citation_label` of the families and the effective year); `invalid_record`
  (the schema). Of these, `IMAGE_ROUTE` names the ones whose refusal alone admits the work to the image readers.
  Attestation reads the page's text at each quote: every bounded occurrence of the verified quote on its page, also
  one overlapping another (`Li Li` in `Li Li` above `Li`), the page's physical line breaks kept and its in-page wraps
  joined by the verifier's rule (`evidence.quotes.join_wraps`; a wrap the quote keeps as a hyphen and a space is found
  as well), quote-normalized line by line. Every occurrence must attest; the identified names refuse when any
  occurrence attests them. An occurrence that starts inside a citation box does not count, nor does a title quote's
  occurrence there count as a title block: a paragraph from a line starting `To cite this article:` (Taylor & Francis's
  cover page) to the first blank line or line starting `To link to this article:`, else to the page's end; a page whose
  byline quote stands only there refuses it. Nor does a title span on a line of a box count (starting or ending on one,
  or crossing one), also in an occurrence starting above the box (`Lattice Studies` quoted with a box below it printing
  the title): that occurrence attests no title and anchors no byline, other occurrences still may, and one occurrence
  that counts must so attest the title. A byline occurrence that counts but reaches into a box refuses the byline
  whatever the others attest (`Karl Kappa` quoted down to a `Lena Lambda` printed in a box below him). The byline must
  be the occurrence's text alone; title and year lie within it, their boundary rules seeing the page's characters next
  to it (the quote `2004 of …` where the page prints `.2004 of …` attests no year 2004). The year quote may stand
  anywhere on the page.
  Title block: a published version's quotes stand on the first of the page texts that prints the title span outside a
  citation box (searched as for `title_not_attested` in each run of an earlier page's folded text between its citation
  boxes, its wraps joined, so a cover printing the title only in its `To cite this article:` box is none, nor one
  printing `LATTICE MODELS OF` above such a box and `GRANULAR FLOW: A REVIEW` below it: a box is a barrier no title
  span crosses, the text outside it as printed), so a running head repeating title and names on a later page is no
  title block. Every occurrence of the byline quote stands right below the title span of an occurrence of the title
  quote, where the title stands (searched as for `title_not_attested`, on no line of a citation box) in that quote's
  text up to the byline, so a title quote reaching into or past the byline counts only where the title itself stands
  (`Graph U-Nets` quoted with the names below it). The byline starts on the span's last line or on one of the next two
  non-blank lines; from the span's end to it no separator (a separator character of Byline attestation or `and`) ends
  the text, its first line holds no letter before it but the span's or a leading `By` (`By`, `by` or `BY` alone at the
  line's start, as Osher prints it), and no line between is a name line. After it, its last line holds no letter but in
  annotations (Byline attestation, `Kamyar Azizzadenesheli kamyara@nvidia.com` quoted without the e-mail) and ends with
  no separator. Of the lines after it holding a letter but in annotations and `and` (lines of annotations, marks or
  separators alone skipped, as IEEE prints `, Senior Member, IEEE` and `,`), the first and the first that is no
  affiliation line (Affiliation lines; affiliation lines skipped, so `Seismological Laboratory` hides no left-out
  `Kamyar Azizzadenesheli` below it) open with no separator before a letter, annotations opening them skipped, and the
  latter is no name line. Another version takes no title quote and is held to the edges alone: no letter before it on
  its first line, a leading `By` included, and no `By` opening it (prose broken as `By Lena Lambda` / `we mean …` is no
  byline), no separator ending the text since the page's start, and the same after it.
  Anchor: a published title is this work's identified title, `fuzz.partial_ratio` of it and the record's title, both
  folded as titles with whitespace collapsed, at least `sources_identify.PDF_TITLE_SIMILARITY`, since the
  identification's PDF check found the record's title printed in this PDF (a subtitle added or other typography
  passes). No line of the page's text that starts before a byline occurrence is a reference heading (`References` or
  `Bibliography` at the line's start, optionally numbered, any case); one before every title span the byline is
  anchored to (also a line the span starts within) refuses the title as well. So a title and byline printed in a
  reference list (a reference, a self-citation `Part II`) never pass as the work's; other headings (an `Abstract` or
  `Keywords` column printed before the title block) and the title quote's other occurrences (a citation in the page's
  foot) do not count. Known residuals: a title starting with `References` or `Bibliography` refuses its byline; a
  title like the identified one whose byline stands before every reference heading (a citation in a page head or in
  the text, a list headed `Literatur`) passes, the checker remaining as a guard.
  Byline attestation: the text folded line by line (`typography.clean_name`, quote normalization, accents folded by
  `typography.fold_accents`) must be exactly the names in order (the printed name, not where its given names end: a
  printed `Ana Maria Kappa` attests family `Kappa` as well as `Maria Kappa` under any separator, the split being the
  candidate's and the checker's), never compared Unicode case-insensitively: an ASCII
  letter in either case, any other character case-folded on both sides (a dotless i never attests an i); each name on one
  line as `given family` or `family, given` (a hyphen also a space, or a hyphen at a line end: a compound name
  wrapped), or as `given family` wrapped once: a line break where a space stands between two of its words, nothing
  else, the person's only line break (no hyphen of it at a line end), after one printed word or after an initial (one
  letter, a period or not), and neither of its two lines on its own an identified author's name (`authors`, compared
  as names are; `_wrapped` reads the printed lines): `Thomas M.` above `Trusketta`, `Zhongqiang` above `Zhang`; never
  `family, given`, and none of `Lena Lambda` above `Mia Mu`, `Jean Pierre` above `Dupont`, `Jean-` above `Pierre`
  above `Dupont`, or `Prince` above `Mia Mu` where `Prince` or `Mia Mu` is identified; the person then holding both
  lines (Affiliation lines; known residual: where no line is an identified author's name alone, as without an
  identified list, a line ending in a one-word name or an initial reads as such a wrap where the candidate names its
  last person and the next as one, the checker remaining the guard); with markers at their
  boundaries, alone or in a run such as `a,b,*` or `* 1 2` (a letter only after a comma), a run also opened by a comma
  glued to the name and to a whole token of marker symbols not glued to a letter (`Alieva,1 Qing`, `Allen,1, 2`,
  `Zhou,‡`; `Smith,1Jones` and `Kappa,12Mia` hold no such run, only a mark leading the next name): digits, superscript
  digits and the marker symbols
  `*`, `†`, `‡`, U+2217 and U+204E (asterisk forms), `✱` (U+2731), `⋆` (U+22C6), `★`, `☆`, `§`, `¶`, `‖` (U+2016),
  `#`, `⇑` (U+21D1) and `✉` (U+2709); after a name also a single lowercase letter a-z, compared as printed before
  accent folding, so that a letter printed with an accent or beside one is no marker (`Wei Chenǵ,` never attests
  `Chen`): any such letter apart from the name, after whitespace or after a comma in a run, when after optional
  whitespace a separator character, a line end or a marker symbol follows it, or `and`, never a name word (`Gomes c`,
  `Mohseni n`, `Cuitino c,n`; the name is matched whole before it, so it hides no letter of it, and `Costa e Silva`
  or `Ortega y Gasset` keep their particle), while one glued to the name only when the page prints it as an
  affiliation mark (`typography.affiliation_letters` of the page's text, so `Wei Cheng,` never
  attests `Chen`) and before a comma, semicolon, `&`, a line end, `and` or, after optional whitespace, a digit, a
  superscript digit, `*`, `†`, `‡` or an asterisk form (U+2217, U+204E, `✱`; `Fadaia *,`, `Gordera` before U+2217),
  never before another marker symbol or separator character (so `Wei Cheng★,` and `Wei Cheng·` attest no `Chen`);
  such page-printed letters, alone or as a comma list of them, also right after a marker symbol (not a digit), before
  what may follow a letter apart from the name (`Winovich†a`, `Daneker†b,c`, `Lin*e,f,g`; `Lin*q` refuses where the
  page prints no `q`); and the annotations after a name, in a run like markers
  and tried before them (so `Kappa a@x.org` and `Kappa 123@x.org` hold an address, no mark): an e-mail address starting
  a token after whitespace on its line (`rahman79@purdue.edu`) and an IEEE grade (`Member`, `Senior Member`, `Fellow`,
  `Life Fellow`, `Life Senior Member`, `Student Member` or `Graduate Student Member`, then `, IEEE`, any case) after a
  comma or in parentheses, or after whitespace with the whole grade on the name's line (`Chen Senior Member, IEEE`; not
  on the next line, not `Chen Senior Member,` above `IEEE`, `Senior Member IEEE` is no grade, and one after whitespace
  counts only right after a name: on a line below the byline and in a name line, Title block and Name lines, `Senior
  Member, IEEE` alone is words), an academic degree or an ASCE grade after a comma on the name's line, exactly
  `Ph.D.`, `PhD`, `M.S.`, `MS`, `M.Sc.`, `MSc`, `B.S.`, `BS`, `B.Sc.`, `BSc`, `M.D.` or `MD`, or `S.M.ASCE`,
  `A.M.ASCE`, `M.ASCE`, `F.ASCE`, `Dist.M.ASCE` or `Aff.M.ASCE`, each period also followed by one space (`Kumar, M.S.,
  Ph.D.`, `Choi, S.M.ASCE1`, `Aff. M. ASCE2`; `Choi, M.ASME` and `P.E.` refuse, and a line of degrees alone binds to no
  person, Affiliation lines),
  and an ORCID after optional whitespace: four hyphenated groups of four ASCII digits 0-9 (the last character may be
  `X`) in matching parentheses or brackets, valid under ISO 7064 Mod 11-2, read by one parser (`_malformed`); any other
  ORCID-like span (four hyphenated groups of digits of any script with every bracket glued to them, bracketed or not: a
  wrong check character, another digit script, unmatched or doubled brackets as in `((0000-0002-1825-0097)`, a digit
  too many) is no annotation and refuses the byline, in its text and beside it on its first and last lines. The
  persons are separated by a
  separator character (a comma, semicolon, `&`, bullet `•` or middle dot `·`, the latter not between two letters, where
  it stands in a name: `Marcel·lí`), `and` as a word, a line break not right after a hyphen (a wrap), whitespace right
  after a marker symbol, a vertical bar with whitespace on both sides on one line (`Dimitris Dimitriou | Katerina
  Samara`, also after a mark: `Karl Kappa¹ | Lena Lambda`), one separator wherever these rules know separators: a
  letter mark may stand before it, no name part holds a bar (`invalid_bundle`), a bar without whitespace on both sides
  separates none (`Kappa|Lambda` refuses), one at an edge of the byline continues the author list (`Karl Kappa |`
  quoted as `Karl Kappa` refuses) and a name line splits at it (Name lines), or whitespace alone between two persons
  with a given name when the names are the record's author list (their displays equal to `authors`, a display also
  equal but for case to an identified name that is an all-capitals copy in its family or given part, `Karl Kappa` for
  `Karl KAPPA`, Stored values; `Michaël Defferrard Xavier Bresson`), whose whole names fix where
  each person starts and ends (family names alone fix only where one ends, so a left-out person would join the next
  one's given names: `Karl Kappa Lena Lambda Mia Mu` attests no `Karl Kappa` and `Lena Lambda Mia Mu` for a record of
  `Karl Kappa` and `Mia Mu`): so a single-word name never splits `Karl Kappa` into `Karl` and `Kappa`, `Ana Maria Kappa
  Lena Lambda` attests `Ana Maria` and `Kappa Lena Lambda` only for a record listing them so, and no name part holds a
  marker symbol or a separator. Its cost: a published version's byline with whitespace alone between persons attests
  only the record's display names, so one printing a given name otherwise (`Eric P. Xing` for the record's `Eric Poe
  Xing`, `John P. Zaniewski` for `John P Zaniewski`) refuses. A leading `By` may open the text below a title span
  (Title block).
  Only another version keeping the identified display names (its names the record's author list as above) is attested
  loosely, and the identified names it would replace are looked for loosely (`other_changes_publication`,
  `shows_identified`, which also keeps the identified names under an image reading's agreed `wrong` byline): the family
  exact (accents folded) and the given part printed as the given words (each part of a given word, apart at a hyphen
  or after a period, also as its initial, and an initial for any whole word it starts) or in a wider form: the first
  given word so read followed only by initials (single letters, a period or not, also joined by a hyphen), so that
  middle names may be missing and only initials added (`Andrew Stuart` for `Andrew M. Stuart`, `Nathaniel A. Trask`
  for `Nathaniel Trask`, `John Melrose` for `J. R. Melrose`), or a single name word (Name lines: letters, apart at an
  apostrophe or a period) starting with the first given word's letter (`Mikhail` and `M'Barek` for `Michael`,
  `Seungjae` for `Seung Jae`), wrapped once at most as above, before the family or before an initial. A name without
  a given name is its family alone, and one whose given part folds to no word (an accent alone) has no wider form. A
  wider form holds only for a person set apart by separators: none by whitespace alone before it (the text's start, a
  separator or a line break), and after it, past its markers and annotations, a separator or the text's end; so
  `Karl A. B. Kappa Mia Mu`, parted by whitespace alone (also readable as `Karl A.`, `B. Kappa` and `Mia Mu`),
  attests no `Karl Kappa` and `Mia Mu`, while `Karl A. B. Kappa, Mia Mu` does. A person tries its wider forms so
  bounded before the given words, so `Müller, Nathaniel A.` and `Müller,
  Mikhail` commit to no shorter reading of their given part. Refused: another first letter, an added whole given word
  (`Andrew Gordon Wilson` for `Andrew Wilson`), a first word spelled otherwise with initials after it (`Max L. Mu` for
  `Mia Mu`), a byline in another script, and, the persons matched whole in order, a left-out person between two
  (`Karl Kappa, Max Lambda Mia Mu` for `Karl Kappa` and `Mia Mu`). Known residual: a different person with the same
  family name and the same first letter at the same position of another version (`Max Mu` for `Mia Mu`) is taken as
  the identified one, the checker remaining as the guard.
  Affiliation lines: a text that is not the names as a whole has each line classified once: a line holding a person of
  the byline (also a line of a person wrapped over it and the next) is kept, an affiliation line is dropped and any
  other line refuses. An affiliation line is no section heading (`Abstract`, `Introduction`, `Keywords`, `Summary`,
  `References`, `Bibliography`, and Elsevier's `Article info`, `Highlights` and `Graphical abstract` at the line's
  start, optionally numbered, any case), no line of academic degrees alone (a degree binds to its person's
  line: `Karl Kappa,` / `M.S.` / `Mia Mu` refuses) and, accents folded and its e-mail addresses removed (no sign, so
  a left-out coauthor's line `Lena Lambda lambda@x.org` refuses), is a single word or none, holds no letter, holds a
  number of at least three digits (a postal code or street number; a marker digit is none, so a left-out coauthor's
  line `John Roe2` refuses), `@` or a whole UK postcode (an outward code
  of one or two capitals, a digit and an optional capital or digit, then an inward code of a digit and two capitals as
  in `SW7 2AZ`, `OX26ED`; so `London, SW7 2AZ, UK` drops, while the left-out `Lena Lambda2`, `Lena Lambda 12`, `Wei LI2`
  and `Hazime MORI2` hold none and refuse), holds one of the case-sensitive signs `Univ`, `Institut`, `Depart`, `Dept`,
  `Laborat`, `Lab`, `School`, `College`, `Center`, `Centre`, `Facult`, `Research`, `Polytechn`, `Politecn`, `Hochschule`, `Academ`,
  `Akadem`, `Hospital`, `Clinic`, `GmbH`, `Inc.`, `Ltd`, `Corporation`, `Company`, `ETH`, `Ecole`, or is a place line,
  whose last comma-separated part (the whole line without a comma), a final period aside, is a country of `_COUNTRIES`,
  the closed list of the countries in the cutover's refusal census and those among the 50 largest research outputs,
  in their printed spellings (`USA`, `U.S.A.`, `United States`, `UK`, `United Kingdom`, `Korea`, `Republic of Korea`,
  also Hong Kong and Taiwan; Jordan is none), and whose other parts are a single word each (none when the line is the
  country alone). So `Shanghai, China`, `Hangzhou, Zhejiang, China` and `Cranfield, United Kingdom` drop, while a
  country elsewhere on the line (`China Road 5`, a left-out `Jordan Lee`) is no sign, nor is one after a part of two
  words or more (a left-out `Lena Lambda, Shanghai, China`). A dropped line
  stays an empty line, a boundary no name crosses (not even a compound name wrapped at its hyphen); the text attests
  when its first and last lines are kept and the kept lines alone are the names in order. Known residuals: a coauthor
  the candidate leaves out whose line holds a sign (a surname containing `Lab`, a name beside a postal code), who is
  printed `family, given` with a listed country as given name (`Cohen, Israel`) or whose line is one word (a mononym
  such as `Prince`, a single word) is dropped as an affiliation line and is no name line, so it is detected neither
  between the names nor after the byline; the title block, the edges of the occurrence and the checker remain as
  guards. A place line with a part of two words and no sign (`New York, USA`) refuses its byline.
  Name lines: a line continues an author run when it is no affiliation line and no section heading and, accents
  folded, its annotations (no IEEE grade after whitespace alone, Byline attestation) and markers dropped (not a marker
  glued before a letter, an affiliation's leading mark as in `1Caltech`) and split
  at its separators and bars, holds name words alone, two of them in a row at least. A name word is, in each part apart at a
  hyphen, a particle (`van`, `von`, `der`, `den`, `de`, `del`, `della`, `da`, `di`, `du`, `la`, `le`, `y`, `bin`,
  `ibn`, `al`) or letters apart at an apostrophe or a period starting with a capital followed by a lowercase letter or
  an apostrophe (`Lena`, `McDonald`, `O'Neil`) or capitals of two characters at least (`MORI`, the initials `A.` and
  `J.-P.`). So `Munich, Germany` (single words between separators), `Physics-based Simulation Group` and lowercase text
  are none. Known residuals: an organisation, place, heading or figure label printed like a person on the first line
  after the byline that is no affiliation line, also below its affiliation lines (`Google Brain`, `KU Leuven, Belgium`,
  `Morgantown, West Virginia, USA`, Elsevier's `ARTICLE INFO`), refuses it, and so does a line opening with a bullet
  there (JOSS's `• Review`); a left-out coauthor's line with a lone letter mark and no separator opening it
  (`Sônia M. Gomes c`) is no name line, nor is a left-out one-word coauthor's line (a mononym such as `Prince`), which
  holds no two name words in a row and is an affiliation line (Affiliation lines), the checker remaining as the guard;
  names after the title on its own line (`A REVIEW Karl Kappa` above a quoted `Lena Lambda`) are not seen, since that
  line's rest is compared folded, where a subtitle the title leaves out looks alike; another version's line above its
  byline is not checked, having no title span.
  Layout view: only when the rules above refuse the byline with `byline_not_attested` alone (a title a reference
  heading refuses with it, or `other_changes_publication`, keeps the page's reasons) and the quotes' page has a layout
  (`evidence.layout`; none for an OCR entry, a page after the first `sources_identify.TEXT_PAGES`, a page whose
  characters do not rebuild its text, a work without layouts given), the byline is judged again by the same rules on
  a view: T(page), the page's joined text (`_lines`) with the edits below at every byline occurrence that must attest.
  Each such occurrence and each title occurrence maps to its image in T(page), its own text with the edits inside it,
  which must be nonempty and meet no edit across its edges, so the view loses no occurrence and joins nothing the
  edits did not join (no wrap is joined a second time); the title and year checks and the stored locators stay those
  of the page itself. The view counts only when it refuses no byline; else the page's reasons stand. A line of the
  joined text has a layout only when it is one line of the page with as many words. The name font is the font of the
  occurrence's first letter after a leading `By` and markers that (c) leaves as printed (an envelope, found first on
  the occurrence's lines, is no person's letter), the first quoted person's: the dominant font of its word, or, where
  that is an envelope font (an envelope glued to the letter won the word's tie), the font of that character itself,
  placed in its word as (c) places characters, so scaled small capitals keep the font of most letters, not their larger
  initial's; without a layout of that word there is no view. The
  author region runs from the occurrence's first line through its lines and the annotation lines right after them: lines
  whose font is at least 0.5 pt smaller than the name font, or of its
  size and lighter by a factor of 1.3 where the name font is so much heavier (bold names over regular affiliations),
  and none of whose words holding a letter is set in the name font (its size and font name); a line as large as the
  name font or larger is never one, nor is a reference heading or a `To cite this article:` or `To link to this
  article:` line, which T never edits. T only (a) drops each annotation line of the region after its first line,
  (b) writes `, ` for the space between two words of the occurrence on a name-font line at a gutter, a gap of at least
  1 em and 3 times every other gap of those words (none with a negative gap or no ordinary one, none beside a
  separator or bar already printed), and (c) writes `✉` for the corresponding author's envelope that IEEE and
  Springer set as the letter `B` in a symbol font: on each line of the occurrence from the first person's that has a
  layout and that (a) keeps, each upper-case `B` whose font name is in the closed set `_ENVELOPE_FONTS` (`MarVoSym`),
  with `(` right before it and `)` right after it the three characters together (`Rui FanB`, `Cheng1,2(B)`), placed
  by its word's characters and only where the word's token in the joined text is its printed text, so the rules
  above judge it as the marker symbol `✉`; a `B` in any other font, a lower-case `b` and other characters stay as
  printed, and the view is entered only as above. There is no view when a line T would drop holds an ORCID-like span other than a
  valid ORCID (Byline attestation), or when the occurrence's kept lines holding a letter cannot be read in text order,
  since one has no layout, baseline or box, or two stand on one baseline (within 0.5 pt) with the later starting left
  of the earlier's right edge (columns read out of order). T never edits a line where a title occurrence's title stands
  (a title quote reaching into the byline protects only the title's own lines), a line before the occurrence or a
  page without layout. The calibration: the cutover's name lines hold words 0.27 to 0.5 em apart and gutters of 1.9
  to 4.3 em; affiliations stand 2 pt smaller or in the regular cut of the bold names (pdfium's weights CMBX10 570 /
  CMR10 345, Helvetica-Bold 740 / Helvetica 520). Residuals: a person printed on a line of their own in a smaller or
  lighter font than the other authors is dropped like an affiliation, and every smaller line below the byline falls
  into its region, so the line that follows it there is the next one in the name font's size or larger, the checker
  remaining the guard; an envelope on a line of its own above the first person's is no person's letter but stays as
  printed, so that byline refuses.
  Cost: persons, separators and marker runs are matched whole (atomic groups, possessive quantifiers; an annotation is
  closed words or one e-mail token taken possessively from a token's start, so a scan of a line stays linear), so no
  match backtracks over the ways to read the text before it, and lines are classified once, never tried as slices (a
  person wrapped over a line break is looked for once at each start of the text, its wrap among a bounded set, the
  lines before each counted in one pass over the starts). A
  title or year is searched once in an occurrence, the title once more per byline and title occurrence in the title
  quote's text up to the byline and once per run of a page before the quotes' page between its citation boxes: its
  pattern is characters with only whitespace between them, whose leftmost match ends first. An ORCID-like span takes
  a run of glued brackets whole from its start. A byline occurrence has as name lines the first line after it holding
  a letter but in annotations and `and` that is no affiliation line, each line up to it classified once, and, per
  title occurrence, at most one line between.
  A reference heading is looked for once per byline occurrence and title span it is anchored to, in the lines before.
  Stored values: names after `clean_name`, a published title after `clean_title`; a title or name equal to the
  identified one but for case takes the identified casing, a name only when the identified one is no all-capitals copy
  in its family or given part (an identified `Yaxin LI` leaves the candidate's `Yaxin Li`, which still counts as the
  identified name, Byline attestation). Another version keeps title and year; the label is derived
  from the families and the effective year. Audit: one `corrected` per changed field of title, authors, year and
  citation label, and of a bibliography that existed, with its previous value and the PDF and page in the reason.

"""

import functools
import itertools
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python
from rapidfuzz import fuzz

from llm_literature_mapping import evidence
from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_ids
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_identify as identify
from llm_literature_mapping.sources import sources_typography as typography

from . import review_manifest
from . import review_model as model

_VERIFIED = frozenset({"verified", "verified_normalized"})
_GLUING = "*†‡\N{ASTERISK OPERATOR}\N{LOW ASTERISK}✱"  # *, †, ‡ and the asterisk forms: the marker symbols a glued letter mark may precede
_SYMBOLS = f"{_GLUING}⋆★☆§¶‖#⇑✉"  # the marker symbols (module notes)
_MARK = f"[0-9¹²³⁰⁴-⁹{_SYMBOLS}]"  # a digit, a superscript digit or a marker symbol
_MARKERS = rf"(?:\s*{_MARK}+(?:\s*,\s*{_MARK}+)*)?+"  # affiliation markers before an author span, taken whole: "1,2", "*", "†"
_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyz")  # the letters a-z that can be affiliation markers
_APART = ",;&·•"  # the separator characters between two authors: comma, semicolon, &, middle dot, bullet
_INSIDE = r"(?<=[^\W\d_])·(?=[^\W\d_])"  # a middle dot between two letters stands in a name (Marcel·lí), separating no persons
_BAR = r"[^\S\n]+\|[^\S\n]+"  # a vertical bar with whitespace on both sides on one line, a separator (`Kappa | Lambda`)
# between two authors, taken whole: a separator character (an "and" or & may follow), "and" as a word, a line break
# (not after a hyphen, a wrap), a spaced bar, whitespace after a marker symbol (tried last, so `Kappa¹ | Lambda` holds a bar)
_BETWEEN = rf"\s*(?!{_INSIDE})[{_APART}]\s*(?:(?i:and|&)\s+)?|\s+(?i:and)\s+|(?<!-)\s*\n\s*|{_BAR}|(?<={_MARK})\s+"
_SEPARATOR = rf"(?>{_BETWEEN})"  # taken whole; whitespace alone also separates the record's persons (`_attested`)
_BY = re.compile(r"\s*(?:By|by|BY)\s+")  # a leading "By" before the first name, at the start of the byline's first line
_EMAIL = r"(?<![\w.+-])[\w.+-]++@[\w-]++(?:\.[\w-]++)++"  # an e-mail address token, from a token's start: a scan stays linear
_GRADES = r"(?:Member|Senior Member|Fellow|Life Fellow|Life Senior Member|Student Member|Graduate Student Member)"  # IEEE's grades
_GRADE = rf"(?i:{_GRADES},\s*IEEE)"
_DEGREE = r"(?:Ph\.D\.|PhD|M\.S\.|MS|M\.Sc\.|MSc|B\.S\.|BS|B\.Sc\.|BSc|M\.D\.|MD)(?![^\W\d_])"  # an academic degree, exactly these
_ASCE = r"(?:(?:(?:S|A|Dist|Aff)\. ?)?M|F)\. ?ASCE(?![^\W\d_])"  # an ASCE grade, exactly these, a period also followed by a space
_DIGITS = r"[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]"  # an ORCID: four hyphenated groups of four ASCII digits, the last may be X
_ORCID = rf"\({_DIGITS}\)|\[{_DIGITS}\]"  # an ORCID in matching brackets, the one form admitted (`_malformed` judges its check)
# four hyphenated digit groups, any script, with every bracket glued to them (`((0000-…)` holds two), bracketed or not; a
# run of brackets is taken whole from its start, so a scan stays linear
_ORCID_LIKE = re.compile(r"(?<![(\[{])[(\[{]*+(?<!\d)\d++(?:-\d++){3}[Xx]?[)\]}]*+")
# after a name, like a marker run: an IEEE grade after a comma or in parentheses, a degree or an ASCE grade after a comma on
# the name's line, an e-mail address, an ORCID; the annotations a line may open with, also below the byline (module notes)
_NOTES = rf"\s*,\s*(?:{_GRADE}|\({_GRADE}\))|[^\S\n]*,[^\S\n]*(?:{_DEGREE}|{_ASCE})|\s*\({_GRADE}\)|[^\S\n]+{_EMAIL}|\s*(?:{_ORCID})"
_ANNOTATION = rf"{_NOTES}|[^\S\n]+(?i:{_GRADES},[^\S\n]*IEEE)"  # and right after a name, an IEEE grade after whitespace on its line
_DEGREES = re.compile(rf"[\s,]*{_DEGREE}(?:[\s,]+{_DEGREE})*[\s,]*")  # a line of degrees alone, no affiliation line: they bind to a name's line
_GAP = r"(?: |(?<=\.))"  # between the words of a name, on one line: a space, or none after an initial's period
_UNNAMED = re.compile(rf"\d|{_MARK}|(?!{_INSIDE})[{_APART}|]|\band\b", re.IGNORECASE)  # what no name part holds: a marker or a separator
_LETTER = re.compile(r"[^\W\d_]")
_SIGN = re.compile(  # an affiliation sign of a line with its accents folded (module notes, Affiliation lines)
    r"\d{3}|@|Univ|Institut|Depart|Dept|Laborat|Lab|School|College|Center|Centre|Facult|Research|Polytechn|Politecn"
    r"|Hochschule|Academ|Akadem|Hospital|Clinic|GmbH|Inc\.|Ltd|Corporation|Company|ETH|Ecole"
    r"|\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b"  # a whole UK postcode (SW7 2AZ, OX26ED, EC1A 1BB), never a capitals family with a marker
)
_COUNTRIES = frozenset(  # a place line's last part (module notes, Affiliation lines): the census's and the 50 largest research outputs'
    {"China", "PR China", "P.R. China", "USA", "U.S.A.", "United States", "United States of America", "UK", "U.K.", "United Kingdom"}
    | {"Germany", "Japan", "India", "Italy", "France", "Canada", "Australia", "Spain", "Korea", "South Korea", "Republic of Korea"}
    | {"Brazil", "Russia", "Russian Federation", "Iran", "Netherlands", "The Netherlands", "Switzerland", "Turkey", "Turkiye", "Poland"}
    | {"Sweden", "Taiwan", "Belgium", "Denmark", "Saudi Arabia", "Egypt", "Pakistan", "Portugal", "Austria", "Malaysia", "Mexico"}
    | {"Israel", "Czech Republic", "Czechia", "Singapore", "Norway", "Indonesia", "Finland", "South Africa", "Greece", "Hong Kong"}
    | {"Thailand", "New Zealand", "Ireland", "Argentina", "Chile", "Romania", "Nigeria", "Hungary", "Colombia", "Vietnam", "Ukraine"}
    | {"Bangladesh", "Iraq", "Luxembourg"}
)
_HEADING = re.compile(  # a section heading at a line's start (module notes, Affiliation lines)
    r"(?:[\divx]+[.)]?\s*)?(?:abstract|introduction|keywords|summary|references|bibliography|article\s+info|highlights|graphical\s+abstract)\b",
    re.IGNORECASE,
)
_REFERENCES = re.compile(r"(?:[\divx]+[.)]?\s*)?(?:references|bibliography)\b", re.IGNORECASE)  # a reference heading (module notes, Anchor)
_REFERENCE_LINE = re.compile(rf"^[^\S\n]*{_REFERENCES.pattern}", re.IGNORECASE | re.MULTILINE)  # one at a line's start (module notes, identity)
_OPENING = re.compile(  # an abstract or section heading opening a line, the end of a title block (module notes, identity)
    r"^[^\S\n]*(?:abstract|summary|keywords|(?:1\.?[^\S\n]*)?introduction|zusammenfassung|kurzfassung|einleitung|schlüsselwörter)(?![^\W\d_])",
    re.IGNORECASE | re.MULTILINE,
)
_HEADING_WORDS = frozenset(  # the words a heading-like line spells with its letters alone or opens with (module notes, Title block)
    {"abstract", "summary", "keywords", "introduction", "highlights", "graphicalabstract", "articleinfo"}
    | {"zusammenfassung", "kurzfassung", "einleitung", "schlüsselwörter"}
)
# a heading-like line after an optional gutter number: one opening with a heading word, a whole word (module notes, Title block)
_LOOSE = re.compile(rf"(?:[0-9]{{1,3}}\s+)?(?:graphical abstract|article info|{'|'.join(sorted(_HEADING_WORDS))})(?![^\W\d_])", re.IGNORECASE)
_RECEIPT = re.compile(  # a date of the review history, which dates no document (module notes, identity)
    r"(?<![^\W\d_])(?:received|revised|accepted|submitted|eingegangen|eingereicht|angenommen|überarbeitet)(?![^\W\d_])", re.IGNORECASE
)
_PUBLICATION = re.compile(  # a publication marker, which dates the document on its line (module notes, identity)
    r"©|(?<![^\W\d_])(?:(?:copyright|published|erschienen|veröffentlicht)(?![^\W\d_])|arxiv:)", re.IGNORECASE
)
_CONTINUED = re.compile(rf"(?:[{_APART}|]|\band)\s*$", re.IGNORECASE)  # a text ending with a separator or a bar: the author list goes on
# a next line opening with a separator or a bar before a name, after the annotations opening it
_OPENS = re.compile(rf"(?:{_NOTES})*+\s*(?:[{_APART}|]|and\b)[^\S\n]*[^\W\d_]", re.IGNORECASE)
_BREAK = re.compile(rf"[{_APART}|]|\band\b", re.IGNORECASE)  # a separator or a bar, which ends a run of name words (module notes, Name lines)
_SHAPED = re.compile(r"[^\W\d_]+(?:['.][^\W\d_]*)*")  # letters, apart at an apostrophe or a period: O'Neil, J., J.P., Jr.
_PARTICLES = frozenset({"van", "von", "der", "den", "de", "del", "della", "da", "di", "du", "la", "le", "y", "bin", "ibn", "al"})
_TO_CITE = re.compile(r"To cite this article:")  # at a line's start, opening Taylor & Francis's citation box (module notes)
_TO_LINK = re.compile(r"To link to this article:")  # at a line's start, the line after that box
_LEAD = re.compile(rf"\s*(?:{_BY.pattern})?{_MARKERS}\s*")  # what may stand before the first person: a leading "By" and markers
# Layout view (module notes), calibrated on the cutover's title pages: an annotation line is at least 0.5 pt smaller than
# the name font, or as large and the name font at least 1.3 times as heavy (CMBX10 570 / CMR10 345, Helvetica-Bold 740 /
# Helvetica 520, NimbusRomNo9L-Medi 816 / -Regu 555); a gutter is a word gap of at least 1 em and 3 times every other gap
# of the line (names 0.27-0.5 em apart, gutters 1.9-4.3 em); two rows within 0.5 pt of one baseline stand on one
_SMALLER, _BOLDER, _GUTTER, _BIMODAL, _BASELINE = 0.5, 1.3, 1.0, 3.0, 0.5
_ENVELOPE_FONTS = frozenset({"MarVoSym"})  # the symbol fonts whose `B` is the corresponding author's envelope (module notes, Layout view)
_ENVELOPE = "✉"  # the marker symbol the layout view writes for that envelope
_FIELDS = ("title", "authors", "year", "citation_label")  # the bibliographic fields a metadata item decides together
# The reasons of a metadata refusal that leave the title page to the image readers (`review_stages`, image route): the
# text could not attest a bundle, or the reader found no valid quote; every other reason names a fault of the answer
IMAGE_ROUTE = frozenset({"quote_not_verified", "title_not_attested", "byline_not_attested", "year_not_attested", "insufficient_evidence"})
_YEARS = range(1000, 10000)  # the four-digit years a published version takes
_PUBLISHED = "invalid_bundle: a published version needs its title (not blank once cleaned and folded), a four-digit year and both quotes"
_FILLED = frozenset({"keep", "correct", "add", "remove"})
_EXISTING = frozenset({"keep", "correct", "remove"})
_ACTIONS: Mapping[str, frozenset[str]] = {
    "statement": _FILLED,
    "setup": _EXISTING - {"remove"},
    "cell": frozenset({"keep", "correct", "add"}),
    "implementation": _EXISTING,
    "relation": _EXISTING,
    "evidence": _EXISTING,
    "resource_link": _EXISTING,
    "described_by": _EXISTING,
    "proposal": frozenset({"add", "reject"}),
    "completeness": frozenset({"keep", "add"}),
    "identity": frozenset({"propose_identity", "reject"}),
    "metadata": frozenset({"correct", "reject"}),
    "classification": frozenset({"correct", "reject"}),
}
_EMPTY_CLASSIFICATION = schema.Classification(core=False).model_dump(mode="json")  # an imported work's bundle (`sources_import`)
_LOCATOR = "method_short_locator"  # the evidence of a classification's method_short, which the gate stores with it

type _Data = dict[str, Any]
type _Owner = schema.Work | schema.Resource
type _Layouts = Mapping[str, Sequence[evidence.layout.PageLayout | None]]
type _Seen = Mapping[str, Sequence[re.Match[str]]]  # the occurrences of the title and byline quotes in a page's text


class _RefusalError(ValueError):
    """A candidate that cannot be applied, with every reason."""

    def __init__(self, reasons: Sequence[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = list(reasons)


def _filed(project: store.Project, texts: Mapping[str, evidence.text.PageTexts], work: str) -> tuple[evidence.text.PageTexts, str] | str:
    """Return the page texts of the work's filed PDF with the PDF's name, or why there are none: not given, or another PDF's."""
    record, found = project.works.get(work), texts.get(work)
    pdf = record.metadata.pdf if record is not None else None
    if found is None or pdf is None:
        return f"no page texts of a filed PDF of {work!r}"
    if found.sha256 != pdf.sha256:
        return f"the page texts given for {work!r} are of PDF {found.sha256}, its record names {pdf.sha256}"
    return found, pdf.name


class _Quotes:
    """The candidate's quotes turned into locator data on the pages of the works they cite, collecting every refusal."""

    def __init__(
        self, project: store.Project, texts: Mapping[str, evidence.text.PageTexts], layouts: _Layouts, candidate: model.Candidate, cites: str
    ) -> None:
        self.project, self.texts, self.layouts, self.candidate, self.cites = project, texts, layouts, candidate, cites
        self.reasons: list[str] = []
        self.used: set[str] = set()

    def located(self, quote: model.Quote, work: str) -> tuple[_Data | None, str]:
        """Return the locator data of the quote on the pages of the work's filed PDF, or None and why it is not accepted."""
        filed = _filed(self.project, self.texts, work)
        if isinstance(filed, str):
            return None, filed
        try:
            check, locator = inputs.quote_locator(quote.quote, quote.page, quote.place, filed[0].pages, filed[1])
        except ValueError as error:  # the stated page lies outside the PDF
            return None, str(error)
        if locator is None or locator.status not in _VERIFIED:
            return None, f"quote not accepted, {check.status}: {check.reason}"
        return locator.model_dump(mode="json"), ""

    def locate(self, quote: model.Quote, work: str, what: str) -> _Data | None:
        located, reason = self.located(quote, work)
        if located is None:
            self.reasons.append(f"{what}: {reason}")
        return located

    def statement(self, what: str) -> tuple[_Data | None, list[_Data | None]]:
        """Return the primary locator and the supporting ones; a missing primary quote is refused."""
        quotes = self.candidate.quotes
        if not quotes:
            self.reasons.append(f"{what}: no primary quote")
            return None, []
        return self.locate(quotes[0], self.cites, what), [self.locate(quote, self.cites, what) for quote in quotes[1:]]

    def one(self, what: str) -> _Data | None:
        quotes = self.candidate.quotes
        if len(quotes) != 1:
            self.reasons.append(f"{what}: exactly one quote, {len(quotes)} given" + (" (surplus)" if quotes else ""))
            return None
        return self.locate(quotes[0], self.cites, what)

    def many(self, what: str) -> list[_Data | None]:
        if not self.candidate.quotes:
            self.reasons.append(f"{what}: no quote")
        return [self.locate(quote, self.cites, what) for quote in self.candidate.quotes]

    def none(self, what: str, *, search: bool = False) -> None:
        """Refuse any quote; with `search`, require the note of what was searched."""
        if self.candidate.quotes:
            self.reasons.append(f"{what}: surplus quotes, none belongs here")
        if search and self.candidate.search is None:
            self.reasons.append(f"{what}: an absence needs search, what was searched")

    def cited(self, target: str, what: str) -> _Data | None:
        """Return the locator of the `cited` quote on the target's pages, None without one; a target without PDF refuses it."""
        self.used.add("cited")
        return None if self.candidate.cited is None else self.locate(self.candidate.cited, target, what)

    def premise(self, what: str) -> _Data | None:
        self.used.add("premise")
        if self.candidate.premise is None:
            self.reasons.append(f"{what}: a transfer needs exactly one premise quote")
            return None
        return self.locate(self.candidate.premise, self.cites, what)

    def finish(self) -> None:
        """Refuse a `cited` or `premise` quote no destination took."""
        given = {"cited": self.candidate.cited, "premise": self.candidate.premise}
        self.reasons += [f"surplus {name} quote" for name, quote in given.items() if quote is not None and name not in self.used]


def _kind(item: model.Item, candidate: model.Candidate) -> str:
    """Return the value-model key of the candidate: the list name of an addition, else the item kind."""
    return item.path if item.kind in {"proposal", "completeness"} and candidate.action == "add" else item.kind


def _value(item: model.Item, candidate: model.Candidate) -> BaseModel | None:
    """Return the candidate's value validated by its kind's model, None for an action without value."""
    if candidate.action not in {"correct", "add", "propose_identity"}:
        if candidate.value is not None:
            raise _RefusalError([f"action {candidate.action} carries no value"])
        return None
    try:
        return model.VALUE_MODELS[_kind(item, candidate)].model_validate(candidate.value)
    except ValidationError as error:
        raise _RefusalError([_invalid(item, entry) for entry in error.errors(include_url=False)]) from error


def _invalid(item: model.Item, entry: Mapping[str, Any]) -> str:
    """Return the reason of a value error; a metadata quote's page below 1 is named `invalid_evidence_page` (module notes)."""
    page = item.kind == "metadata" and entry["loc"][-1:] == ("page",) and entry["type"] == "greater_than_equal"
    return f"{'invalid_evidence_page: ' if page else ''}value {_location(entry)}{entry['msg']}"


def _location(entry: Mapping[str, Any]) -> str:
    loc = ".".join(str(part) for part in entry["loc"])
    return f"{loc}: " if loc else ""


def _select(data: _Data, path: str) -> tuple[list[_Data], int]:
    """Return the list and the index of the item a `<list>[<id>]` path selects."""
    name, _, selector = path.removesuffix("]").partition("[")
    entries: list[_Data] = data[name]
    key = "legacy_id" if name == "implementations" else "id"
    return entries, next(index for index, entry in enumerate(entries) if entry[key] == selector)


def _parent(data: _Data, path: str) -> tuple[_Data, str]:
    """Return the mapping that holds the last segment of a dotted path without selectors, and that segment."""
    *parents, name = path.split(".")
    node = data
    for segment in parents:
        node = node[segment]
    return node, name


def _cell_value(matrix: _Data, column: str) -> _Data:
    """Return the cell of a column with its evidence: code, label, primary locator and supporting quotes."""
    return {
        "code": matrix["cells"].get(column),
        "label": matrix["labels"].get(column),
        "locator": matrix["locators"].get(column),
        "supporting": matrix["supporting"].get(column, []),
    }


def _at(data: _Data, item: model.Item) -> object:
    """Return the item's value in the record data: a cell with its evidence, a list entry or the value at a dotted path."""
    if item.kind == "cell":
        return _cell_value(data["matrix"], item.path.removeprefix(review_manifest.CELL_PREFIX))
    if item.path.endswith("]"):
        entries, index = _select(data, item.path)
        return entries[index]
    parent, name = _parent(data, item.path)
    return parent[name]


def _state(item: model.Item, action: str, filled: object) -> None:
    if action in {"correct", "remove"} and not filled:
        raise _RefusalError([f"{item.id} is empty: {action} needs a value to change, add fills it"])
    if action == "add" and filled:
        raise _RefusalError([f"{item.id} holds a value: add fills only an empty item, correct changes it"])


def _statement(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    parent, name = _parent(data, item.path)
    previous = parent[name]
    _state(item, candidate.action, previous)
    if candidate.action == "remove" or (candidate.action == "keep" and previous is None):
        parent[name] = None
        quotes.none(item.id, search=candidate.action == "keep")
        return previous
    locator, supporting = quotes.statement(item.id)
    parent[name] = {"text": previous["text"] if candidate.action == "keep" else value["text"], "locator": locator, "supporting": supporting}
    return previous


def _cell(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    column, matrix = item.path.removeprefix(review_manifest.CELL_PREFIX), data["matrix"]
    previous = _cell_value(matrix, column)
    _state(item, candidate.action, previous["code"])
    code, label = (previous["code"], previous["label"]) if candidate.action == "keep" else (value["code"], value.get("label"))
    for name in ("labels", "locators", "supporting"):
        matrix[name].pop(column, None)
    matrix["cells"][column] = code  # null when empty: a reviewed cell's path always resolves for its check
    if label:
        matrix["labels"][column] = label
    if code and not set(code.split("+")) <= checks.NO_EVIDENCE_CODES:
        matrix["locators"][column], supporting = quotes.statement(item.id)
        if supporting:
            matrix["supporting"][column] = supporting
    else:
        quotes.none(item.id, search=True)
    return previous


def _implementation_entry(legacy_id: str, fields: _Data, quotes: _Quotes, what: str) -> _Data:
    how, transfer = fields.pop("how"), fields.pop("transfer")
    locator, supporting = quotes.statement(f"{what}.how")
    premise = quotes.premise(f"{what}.transfer") if transfer is not None else None
    stated = None if transfer is None else {"text": transfer, "locator": premise, "supporting": []}
    return {**fields, "legacy_id": legacy_id, "how": {"text": how, "locator": locator, "supporting": supporting}, "transfer": stated}


def _relocated(quotes: _Quotes, previous: _Data, target: str) -> tuple[_Data | None, str]:
    """Return a kept `cited` locator located again by its quote, page and place on the unchanged target's PDF, or None and why it is cleared."""
    if target != previous["target"]:
        return None, "cited quote cleared: the target changed"
    try:
        quote = model.Quote.model_validate({name: previous["cited"][name] for name in ("page", "place", "quote")})
    except ValidationError:
        return None, "cited quote cleared: it lacks a quote, page or place"
    located, reason = quotes.located(quote, target)
    return located, "" if located is not None else f"cited quote cleared: {reason}"


def _listed(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> tuple[object, list[tuple[str, object, str]]]:
    """Apply a candidate to an implementation, relation, evidence or resource-work link; return the previous value and cleared fields."""
    entries, index = _select(data, item.path)
    previous = entries[index]
    if candidate.action == "remove":
        del entries[index]
        quotes.none(item.id)
        return previous, []
    entry = dict(previous)
    cleared: list[tuple[str, object, str]] = []
    if item.kind == "implementation":
        fields = {**{name: previous[name] for name in model.ImplementationValue.model_fields}, "how": previous["how"]["text"]}
        fields["transfer"] = previous["transfer"]["text"] if previous["transfer"] else None
        entry = _implementation_entry(previous["legacy_id"], value or fields, quotes, item.id)
    else:
        entry |= value or {}
        destination = {"relation": "citing", "evidence": "locators", "resource_link": "locator"}[item.kind]
        entry[destination] = quotes.many(item.id) if item.kind == "evidence" else quotes.one(item.id)
    if item.kind == "relation":
        if entry["target"] != previous["target"] and entry["legacy"]:
            entry["legacy"] = {**entry["legacy"], "from_implementation": None}  # a retarget clears its own cited endpoint
        if quotes.candidate.cited is not None:
            entry["cited"] = quotes.cited(entry["target"], f"{item.id}.cited")
        elif previous["cited"] is not None:
            entry["cited"], reason = _relocated(quotes, previous, entry["target"])
            if entry["cited"] is None:
                cleared.append((f"{item.path}.cited", previous["cited"], reason))
    entries[index] = entry
    return previous, cleared


def _described_by(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    previous = data["described_by"]
    if candidate.action == "remove":
        data["described_by"] = None
        quotes.none(item.id)
    else:
        data["described_by"] = {**previous, **(value or {}), "locator": quotes.one(item.id)}
    return previous


def _spans(item: model.Item, value: _Data, quotes: _Quotes) -> tuple[dict[str, _Data], list[str], evidence.text.PageTexts | None]:
    """Return the locator data of the verified identity quotes, each page's text before the document's references, and the page texts.

    Nothing from the document's first line starting with a reference heading on counts: neither the rest of that page nor
    any later page (module notes, identity).
    """
    candidate, what = quotes.candidate, item.id
    if candidate.quotes or candidate.cited or candidate.premise or candidate.search:
        quotes.reasons.append(f"{what}: surplus evidence, the quotes stand in the value")
    filed = _filed(quotes.project, quotes.texts, item.cites)
    if isinstance(filed, str):
        quotes.reasons.append(f"{what}: {filed}")
        return {}, [], None
    texts, pdf = filed
    heads: list[str] = []
    cut: int | None = None  # the page of the document's first reference heading
    for number, page in enumerate(texts.pages, 1):
        heads.append("" if cut else _REFERENCE_LINE.split(page, maxsplit=1)[0])
        cut = cut or (number if len(heads[-1]) < len(page) else None)
    located: dict[str, _Data] = {}
    for name in ("title", "byline", "identifier", "year"):
        if (quote := value[f"{name}_quote"]) is None:
            continue
        page = quote["page"]
        if page > len(texts.pages) or (cut is not None and page > cut):
            where = "is no page of the PDF" if page > len(texts.pages) else f"lies after the reference heading on page {cut}"
            quotes.reasons.append(f"{what}: the {name} quote's page {page} {where}")
            continue
        check, locator = inputs.quote_locator(quote["quote"], 1, quote["place"], [heads[page - 1]], pdf, minimum=1)
        if locator is None or locator.status not in _VERIFIED:
            refusal = f"{check.status}: {check.reason}"
            quotes.reasons.append(f"{what}: the {name} quote is not verified on page {page} before a reference heading, {refusal}")
        else:
            located[name] = locator.model_dump(mode="json") | {"page": page}
    return located, heads, texts


def _selection(
    item: model.Item, value: _Data, spans: Mapping[str, tuple[int, str]], token: str | None, *, stamp: bool
) -> tuple[schema.SourceCandidate | None, str | None, list[str]]:
    """Return the offered row a `select` names, its version link and the reasons against it (module notes, identity).

    The link is an identifier that names the row and that page 1 prints right after its label at each occurrence of its
    quote (`stamp`); without one, the title quote must print the row's title (its place judged by `_placed`), so a later
    page's title (a short alias) counts only beside such a link.
    """
    frozen = item.value.get("candidates") if isinstance(item.value, dict) else None
    rows = [row for row in frozen if isinstance(row, dict)] if isinstance(frozen, list) else []
    row = next((row for row in rows if row.get("selector") == value["candidate"]), None)
    if row is None:
        return None, None, [f"{item.id}: {value['candidate']!r} is no offered candidate of the frozen input"]
    offered = schema.SourceCandidate.model_validate({name: entry for name, entry in row.items() if name != "selector"})
    named = token is not None and identify.linked(token, offered)
    reasons = [f"{item.id}: the identifier {token} does not name the candidate {value['candidate']}"] if token is not None and not named else []
    link = f"{token} names {value['candidate']}" if named and stamp else None
    if link is None and identify.title_span_score(offered.title or "", spans.get("title", (0, ""))[1]) < identify.PDF_TITLE_SIMILARITY:
        reasons.append(f"{item.id}: no title quote prints the candidate's title, nor does an identifier quoted on page 1 with its label link it")
    return offered, link, reasons


def _unselected(  # noqa: PLR0913 - the item, its judged value and spans, the identifier's token, the pages and their title block
    item: model.Item, value: _Data, spans: Mapping[str, tuple[int, str]], token: str | None, heads: Sequence[str], block: tuple[int, int] | None
) -> list[str]:
    """Return the reasons against the own rules of a `lookup` or `pdf` proposal (module notes, identity).

    `block` runs to the `_OPENING` line (`_opening_block`): every byline occurrence before it must show the names.
    """
    branch, kind = value["branch"], value["lookup"]
    if branch == "lookup" and kind != "title":
        mismatch = token is not None and token.startswith("arxiv:") != (kind == "arxiv")
        return [f"{item.id}: a {kind} lookup names {token}"] if mismatch else []
    if branch == "lookup":  # the query is the verified title quote, which sends no contact information
        sent = value["title"] == value["title_quote"]["quote"] and not identify.holds_contact(value["title"])
        return [] if sent else [f"{item.id}: a title lookup queries its title quote exactly, which holds no e-mail address, URL or phone number"]
    if block is None or "byline" not in spans:  # refused by its title block (`_placed`) or by its byline quote
        return []
    page = block[0]
    reasons = [f"{item.id}: the year quote does not stand on the title page {page}"] if "year" in spans and spans["year"][0] != page else []
    displays, letters = [_display(name) for name in value["names"]], typography.affiliation_letters(heads[page - 1])
    if not all(shows_identified(byline[0], displays, letters=letters) for byline in _blocked(spans["byline"][1], heads, block)):
        reasons.append(f"{item.id}: the byline quote does not show the names {displays} in order, attested loosely")
    return reasons


def _opening_block(heads: Sequence[str]) -> tuple[int, int] | None:
    """Return the first page with text and the start of its first `_OPENING` line in its joined text (`_lines`), None without one.

    The block up to that line, before any earlier end, is the scope of a check that refuses when one occurrence of a quote
    in it fails (module notes, Title block).
    """
    first = next((number for number, text in enumerate(heads, 1) if text.strip()), 0)
    opening = _OPENING.search(_lines(heads[first - 1])) if first else None
    return None if opening is None else (first, opening.start())


def _title_block(heads: Sequence[str]) -> tuple[int, int] | None:
    """Return the first page with text and the end of its title block in its joined text (`_lines`), None without one.

    The title block ends at the page's first line opening with an abstract or section heading (`_opening_block`), or
    earlier at the page's first heading-like line (`_loose`), which alone makes no block (module notes, identity, Title
    block).
    """
    if (opened := _opening_block(heads)) is None:
        return None
    page, end = opened
    rows = _lines(heads[page - 1]).split("\n")
    starts = list(itertools.accumulate((len(row) + 1 for row in rows), initial=0))  # each line's offset in the joined text
    return page, min(end, next((starts[index] for index, row in enumerate(rows) if _loose(row)), end))


def _loose(row: str) -> bool:
    """Whether a line is heading-like (module notes, Title block): its letters alone spell a heading word, or it opens with one."""
    return "".join(filter(str.isalpha, row)).lower() in _HEADING_WORDS or _LOOSE.match(row) is not None


def _blocked(quote: str, heads: Sequence[str], block: tuple[int, int]) -> list[re.Match[str]]:
    """Return the occurrences of a quote in a block (`_title_block`, `_opening_block`), in its page's joined text."""
    page, end = block
    return [found for found in _occurrences(quote, heads[page - 1]) if found.end() <= end]


def _placed(
    item: model.Item, spans: Mapping[str, tuple[int, str]], heads: Sequence[str], block: tuple[int, int] | None, *, titled: bool
) -> list[str]:
    """Return the reasons against the place of a byline quote, after the title quote where that carries the identity (`titled`).

    Both stand in the title block (`_title_block`), the byline at or after the end of a title occurrence (module notes,
    identity).
    """
    if block is None:
        return [f"{item.id}: the first page with text prints no abstract or section heading that ends its title block"]
    page = block[0]
    names = [name for name in ("title", "byline") if name in spans and (titled or name == "byline")]
    if off := [f"the {name} quote stands on page {spans[name][0]}" for name in names if spans[name][0] != page]:
        return [f"{item.id}: {' and '.join(off)}, not on the title page {page}, the first with text"]
    starts = [found.end() for found in _blocked(spans["title"][1], heads, block)] if "title" in names else [0]
    bylines = _blocked(spans["byline"][1], heads, block) if "byline" in names else []
    if any(byline.start() >= start for start in starts for byline in bylines):
        return []
    what = "the title quote and after it the byline quote" if "title" in names else "the byline quote"
    return [f"{item.id}: {what} must stand in the title block of page {page}, before its heading"]


def _dates(spans: Mapping[str, tuple[int, str]], number: str, heads: Sequence[str], block: tuple[int, int] | None) -> bool:
    """Whether the year dates the document at each of its places in each occurrence of its quote on its page (module notes, identity).

    A place is a match of the year as a whole number (`number`) within an occurrence. It dates the document outside every
    occurrence of the title and byline quotes, and in the title block or with a publication marker (`_PUBLICATION`) on its
    own line, another line of the quote counting for no marker. A date of the review history (`_RECEIPT`) on any line the
    occurrence touches or on the line above a place dates nothing, so a received date wrapped before its year stays null.
    """
    page, quote = spans["year"]
    named = [found for name in ("title", "byline") if name in spans for found in _occurrences(spans[name][1], heads[page - 1])]
    end = block[1] if block is not None and block[0] == page else -1

    def lines(found: re.Match[str], *, above: bool = False) -> str:  # the whole lines a match touches, with the line above
        text, start = found.string, found.string.rfind("\n", 0, found.start())
        start = text.rfind("\n", 0, start) if above and start > 0 else start
        return text[start + 1 : (text + "\n").index("\n", found.end())]

    def dates(place: re.Match[str]) -> bool:
        free = all(place.end() <= other.start() or other.end() <= place.start() for other in named)
        marked = place.end() <= end or _PUBLICATION.search(lines(place)) is not None
        return free and marked and not _RECEIPT.search(lines(place, above=True))

    def places(found: re.Match[str]) -> list[re.Match[str]]:  # the year's matches within the occurrence, judged in the page's text
        return [place for place in re.finditer(number, found.string) if found.start() <= place.start() and place.end() <= found.end()]

    return _each(_occurrences(quote, heads[page - 1]), lambda found: not _RECEIPT.search(lines(found)) and _each(places(found), dates))


def _widened(found: re.Match[str]) -> str:
    """Return an occurrence in its text widened to the whitespace around it: the whole tokens it starts and ends in."""
    text = found.string
    return re.split(r"\s", text[: found.start()])[-1] + found[0] + re.split(r"\s", text[found.end() :], maxsplit=1)[0]


def _identity(  # noqa: PLR0913 - the work data, the item with its judged value and quotes, the run and ref its evidence names
    data: _Data, item: model.Item, value: _Data, quotes: _Quotes, run: str, ref: str | None
) -> None:
    """Judge an identity proposal (module notes, identity); keep the evidence of a select or pdf proposal in the work data."""
    located, heads, texts = _spans(item, value, quotes)
    spans = {name: (value[f"{name}_quote"]["page"], value[f"{name}_quote"]["quote"]) for name in located}
    branch, reasons, link, title, block = value["branch"], quotes.reasons, None, value["title"], _title_block(heads)
    token = identify.identifier(value["identifier"]) if value["identifier"] else None
    page, quote = spans.get("identifier", (0, ""))  # its token whole, and for a link stamped, at each occurrence of its quote on its page
    found = _occurrences(quote, heads[page - 1]) if page else []
    whole = token in identify.identifiers(quote) and _each(found, lambda match: token in identify.identifiers(_widened(match)))
    if value["identifier"] and token is None:
        reasons.append(f"{item.id}: the identifier {value['identifier']!r} is no DOI or arXiv id, or one holding an e-mail address or a URL")
    elif token is not None and page and not whole:
        reasons.append(f"{item.id}: the identifier {token} is not printed as a whole token in its quote and its page at each of its occurrences")
    if branch == "select":
        stamp = page == 1 and _each(found, lambda match: token in identify.stamped(_widened(match)))
        offered, link, refused = _selection(item, value, spans, token, stamp=stamp)
        reasons += refused
        if offered is None:
            return
        title = offered.title or ""
        if "byline" in spans and not identify.named_surnames(offered.authors, spans["byline"][1]):
            reasons.append(f"{item.id}: the byline quote names none of the authors {offered.authors}")
    else:
        reasons += _unselected(item, value, spans, token, heads, _opening_block(heads))
    if branch != "lookup":
        reasons += _placed(item, spans, heads, block, titled=link is None)
    if "title" in spans and title and identify.title_span_score(title, spans["title"][1]) < identify.PDF_TITLE_SIMILARITY and branch != "select":
        reasons.append(f"{item.id}: the title quote does not print the title {title!r}")
    year = value["year"]
    number = rf"(?<![\w.,+-]){year}(?!\w|[.,]\d)"  # the year as a whole unsigned number, in its quote and at its places on the page
    if year is not None and (year not in _YEARS or ("year" in spans and not re.search(number, spans["year"][1]))):
        reasons.append(f"{item.id}: {year} is no four-digit year printed as a whole number in the year quote")
    if "year" in located and not _dates(spans, number, heads, block):  # without evidence at each place the year stays null (module notes)
        del located["year"]
    if not reasons and branch != "lookup" and texts is not None:
        fields = {name: located.get(name) for name in ("title", "byline", "identifier", "year")}
        data["metadata"]["identity"] = {
            "branch": branch,
            "run": run,
            "ref": ref,
            **fields,
            "link": link,
            "binding": checks.binding(texts).model_dump(mode="json"),
        }


def _add(data: _Data, item: model.Item, value: _Data, quotes: _Quotes, new_id: str | None) -> None:
    """Append the addition of a completeness slot or proposal to its list."""
    name, proposal = item.path, quotes.candidate.proposal
    if name == "implementations":
        data[name].append(_implementation_entry(new_id or f"{item.owner}-{proposal}", dict(value), quotes, f"{name}+{proposal}"))
        return
    entry = {"id": new_id or project_ids.next_id(name, project_ids.taken_ids(data, name)), **value}
    if name == "relations":
        entry |= {"citing": quotes.one(item.id), "legacy": None, "cited": quotes.cited(entry["target"], f"{item.id}.cited")}
    elif name == "application_evidence":
        entry["locators"] = quotes.many(item.id)
    else:
        entry |= {"work": item.cites, "locator": quotes.one(item.id), "origin_url": None}
    data[name].append(entry)


def _fold(text: str, *, title: bool = False, accents: bool = False) -> str:
    """Return a name (a title) cleaned as stored, quote-normalized and case-folded line by line; with `accents`, also without accents."""
    clean = typography.clean_title if title else typography.clean_name
    folded = "\n".join(evidence.quotes.normalize(clean(line)) for line in text.split("\n"))
    return (typography.fold_accents(folded) if accents else folded).casefold()


def _printed(line: str) -> str:
    """Return a byline line folded as a name without accents, a lowercase letter printed with or beside an accent upper case."""
    text = evidence.quotes.normalize(typography.clean_name(line))
    parts = [typography.fold_accents(char) for char in text]  # an accented letter folds to its base, an accent to nothing
    shown = "".join(
        char.upper() if char.islower() and (part != char or (char.isascii() and "" in parts[max(index - 1, 0) : index + 2])) else char
        for index, (char, part) in enumerate(zip(text, parts, strict=True))
    )
    return "".join(char if char.isascii() else char.casefold() for char in typography.fold_accents(shown))


def _literal(text: str) -> str:
    """Return the pattern of a folded name part: an ASCII letter in either case, else as folded, a hyphen also wrapped or a space."""
    return "".join(r"(?:-\n?| )" if char == "-" else f"[{char}{char.upper()}]" if char in _LETTERS else re.escape(char) for char in text)


def _given(word: str, *, loose: bool) -> str:
    """Return the pattern of a folded given word; `loose` lets each part stand as its initial and an initial for any word it starts."""
    if not loose:
        return _literal(word)
    rest = r"(?:[^\W\d_]*(?![^\W\d_]))?\.?"  # after an initial's letter: the rest of a whole word or nothing, then a period or not
    patterns = [
        rf"{_literal(part[0])}{rest}" if re.fullmatch(r"[^\W\d_]\.?", part) else rf"(?:{_literal(part)}|{_literal(part[0])}\.?)"
        for part in re.split(r"-|(?<=\.)(?!$)", word)  # parts apart at a hyphen or after a period: "Jean-Pierre", "J.-P.", "J.P."
        if part
    ]
    return "(?:-\n?| )?".join(patterns)  # the parts printed apart by a hyphen (also wrapped at a line end) or a space, or joined


def _person(family: str, given: str | None, *, loose: bool) -> str:
    """Return the alternatives of a name printed `given family`, also wrapped once (module notes), or `family, given` (`loose` as for `_given`)."""
    surname = _literal(_fold(family, accents=True))
    if given is None:
        return surname
    words = [_given(word, loose=loose) for word in _fold(given, accents=True).split()]
    # a line break between two of its words, the printed lines judged by `_wrapped`
    wraps = (f"{_GAP.join(words[:index])}\n{_GAP.join([*words[index:], surname])}" for index in range(1, len(words) + 1))
    return "|".join([_GAP.join([*words, surname]), *wraps, rf"{surname} ?, ?{_GAP.join(words)}"])


def _wider(family: str, given: str | None) -> str:
    """Return the wider loose alternatives of a name, also wrapped once, "" without a given word once folded (module notes).

    The printed given part is the first given word (as for loose `_given`) followed only by initials, or a single name word
    (`_SHAPED`, `M'Barek`) starting with that word's letter; `given family` or `family, given` as for `_person`.
    """
    words = _fold(given or "", accents=True).split()
    if not words:  # no given name, or one of accents alone
        return ""
    initial = r"[^\W\d_]\.?(?![^\W\d_])"
    initials, word = rf"(?:(?:-\n?|{_GAP}){initial})*", _given(words[0], loose=True)
    first = rf"(?:{word}{initials}|(?={_literal(words[0][0])})(?>{_SHAPED.pattern}))"
    surname = _literal(_fold(family, accents=True))
    # wrapped before the family or before an initial, the printed lines judged by `_wrapped`
    return rf"{first}(?:{_GAP}|\n){surname}|{word}{initials}\n{initial}{initials}{_GAP}{surname}|{surname} ?, ?{first}"


def _trailing(letters: frozenset[str]) -> str:
    """Return the pattern of the markers after an author span, taken whole: annotations, symbols and letter marks (module notes)."""
    evidenced = "".join(sorted(letters & _LETTERS))
    # apart from the name it follows, any lowercase letter (no letter of the name) before a separator, a spaced bar, a line
    # end, a marker symbol or "and", never before a name word ("Costa e Silva")
    before = rf"(?=\s*(?:[{_APART}\n]|$|{_MARK})|\s+(?i:and)\s|{_BAR})"
    spaced = f"[a-z]{before}"
    # glued to it, a letter the page prints as a mark before a comma, ;, &, a line end, a (superscript) digit, *, †, ‡, an asterisk
    # form or "and"
    glued = rf"[{evidenced}](?=\s*(?:[,;&\n0-9¹²³⁰⁴-⁹{_GLUING}]|$)|\s+(?i:and)\s)" if evidenced else "(?!)"
    # right after a marker symbol, such letters alone or as a comma list, before what may follow a letter apart ("†b,c")
    labels = rf"(?<=[{_SYMBOLS}])[{evidenced}](?:,[{evidenced}])*+{before}" if evidenced else "(?!)"
    mark = rf"{_MARK}+(?![^\W\d_])"  # marker symbols glued to a letter start the next name
    # an annotation first, since a letter or digit mark could take the start of an address ("Kappa a@x.org"); a comma glued
    # to marker symbols opens a run too ("Allen,1, 2"), their token taken whole, so "Kappa,12Mia" leaves "12" leading "Mia"
    first = rf"{_ANNOTATION}|\s*{_MARK}+|,{_MARK}++(?![^\W\d_])|\s+{spaced}|{glued}"
    return rf"(?:(?:{first})(?:{_ANNOTATION}|\s*,\s*(?:{mark}|{spaced})|\s*{mark}|{labels})*+)?+"


def _wrapped(person: str, whole: str) -> bool:
    """Whether a person's printed text holds no name wrap or one as admitted (module notes, Byline attestation).

    A name wrap, a line break not after a hyphen, is the person's only line break, after one printed word or an initial,
    and neither of its two lines is on its own the name of an identified author (`whole`, the pattern of such a name).
    """
    if not re.search(r"(?<!-)\n", person):  # no name wrap: at most a compound wrapped at its hyphen
        return True
    above, _, below = person.partition("\n")
    alone = len(above.split()) == 1 or re.search(r"(?<![^\W\d_])[^\W\d_]\.?$", above) is not None  # one word, or ending with an initial
    return "\n" not in below and alone and not any(re.fullmatch(whole, line) for line in (above, below))


def _affiliation(line: str) -> bool:
    """Whether a byline line that holds no person of the byline is an affiliation line (module notes): a sign, no heading."""
    folded = re.sub(_EMAIL, " ", typography.fold_accents(line))  # an e-mail address is no sign: "Lena Lambda lambda@x.org" is a person
    *parts, place = (part.strip() for part in folded.split(","))  # a place line: single words before a country, or the country alone
    placed = bool({place, place.removesuffix(".")} & _COUNTRIES) and all(len(part.split()) == 1 for part in parts)
    signed = _SIGN.search(folded) is not None or placed
    return not (_HEADING.match(folded) or _DEGREES.fullmatch(folded)) and (len(folded.split()) <= 1 or not _LETTER.search(folded) or signed)


def _word(token: str) -> bool:
    """Whether a token is a name word (module notes, Name lines): each part apart at a hyphen a particle or capitalized."""
    parts = [part for part in token.split("-") if part]
    return bool(parts) and all(
        part in _PARTICLES
        or (_SHAPED.fullmatch(part) and part[0].isupper() and (part[1:2].islower() or part[1:2] == "'" or (len(part) > 1 and part.isupper())))
        for part in parts
    )


def _named(line: str) -> bool:
    """Whether a line continues an author run, a name line (module notes, Name lines): name words alone, two of them in a row."""
    folded = typography.fold_accents(line)
    dropped = re.sub(rf"{_NOTES}|{_MARK}(?![^\W\d_])", " ", folded)  # annotations and markers, not one before a letter
    runs = [run.split() for run in _BREAK.split(dropped)]
    named = all(map(_word, itertools.chain.from_iterable(runs))) and any(len(run) > 1 for run in runs)
    return named and not (_affiliation(line) or _HEADING.match(folded))


def _attested(  # noqa: PLR0913 - the people, the text and what reads them
    people: Sequence[Sequence[tuple[str, str | None]]], text: str, *, loose: bool, letters: frozenset[str], spaced: bool, authors: Sequence[str]
) -> bool:
    """Whether a byline text is exactly the people in order, each one of its (family, given) splits, with separators and markers.

    `letters` are the page's affiliation letters (`typography.affiliation_letters`), the only letters taken as markers
    glued to a name; `spaced` says the people are the record's author list (their displays equal to its `authors`), whose
    whole names fix where each person starts and ends, which lets whitespace alone separate two persons with a given name.
    With `loose`, a person tries its wider forms (`_wider`) first, bounded by a lookahead over its markers to a separator
    or the end and refused after whitespace alone (a captured group the person's guard reads), then its given words.
    A person's printed text is judged by `_wrapped` against `authors`, the record's display names.
    A text that is not the names as a whole has each line classified once (module notes): a line holding a person of the
    byline is kept, an affiliation line dropped as an empty line, which no name crosses, and any other line refuses; the
    text must start and end with a kept line, and the kept lines alone must be the people in order. Persons, separators
    and marker runs are matched whole, so no match backtracks into the ways of reading the text before it.
    """
    if _malformed(text):  # an ORCID-like span other than a valid bracketed ORCID is no annotation: text no person nor mark consumes
        return False
    trailing = _trailing(letters)
    bound = rf"(?={trailing}(?:{_BETWEEN}|\s*$))"  # after a person its markers, then a separator (not whitespace alone) or the end
    whole = "|".join(_GAP.join(map(_literal, _fold(name, accents=True).split())) for name in authors) or "(?!)"  # an identified author's name

    def person(splits: Sequence[tuple[str, str | None]], guard: str = "") -> str:  # one split whole, a bounded wider form tried first
        wider = "|".join(filter(None, (_wider(family, given) for family, given in splits))) if loose else ""
        today = "|".join(_person(family, given, loose=loose) for family, given in splits)
        return f"(?>{guard}(?:{wider}){bound}|{today})" if wider else f"(?>{today})"

    given = [spaced and any(name is not None for _, name in splits) for splits in people]  # whitespace alone separates two such persons
    body = "".join(  # whitespace alone captured, so the guard refuses a wider form of the person after it; each person captured
        rf"(?>{_BETWEEN}|(?P<alone{index}>[^\S\n]+)){_MARKERS}\s*(?P<person{index}>{person(splits, f'(?(alone{index})(?!))')}){trailing}"
        if index and given[index - 1] and given[index]
        else rf"{_SEPARATOR if index else ''}{_MARKERS}\s*(?P<person{index}>{person(splits)}){trailing}"
        for index, splits in enumerate(people)
    )
    names = re.compile(rf"\s*(?:{_BY.pattern})?{body}\s*")  # a leading "By" may open the text

    def exactly(byline: str) -> bool:  # the people in order, each wrapped as admitted if at all
        found = names.fullmatch(byline)
        return found is not None and all(_wrapped(found[f"person{index}"], whole) for index in range(len(people)))

    raw = text.split("\n")
    lines = [_printed(line) for line in raw]  # line by line: a line break separates
    joined = "\n".join(lines)
    if exactly(joined):
        return True
    persons = "|".join(map(person, people))
    named = re.compile(rf"(?<![^\W\d_])(?:{persons}){trailing}(?![^\W\d_])")  # a person of the byline on the line
    # a person wrapped at a line break not after a hyphen as admitted holds both of its lines, looked for at every start, the
    # lines counted in one pass over the starts in order
    wrapped, row, offset = set[int](), 0, 0
    for found in re.finditer(rf"(?=(?<![^\W\d_])({persons}){trailing}(?![^\W\d_]))", joined):
        if re.search(r"(?<!-)\n", found[1]) and _wrapped(found[1], whole):
            row, offset = row + joined.count("\n", offset, found.start()), found.start()
            wrapped |= {row, row + 1}
    kept = [line if index in wrapped or named.search(line) else "" for index, line in enumerate(lines)]
    if any(not line and not _affiliation(original) for original, line in zip(raw, kept, strict=True)):
        return False
    return bool(kept[0] and kept[-1]) and exactly("\n".join(kept))


def _malformed(text: str) -> bool:
    """Whether the text holds an ORCID-like span that is no bracketed ASCII ORCID valid under ISO 7064 Mod 11-2 (module notes)."""
    for found in _ORCID_LIKE.finditer(text):
        if not re.fullmatch(_ORCID, found[0]):  # unmatched, doubled or no brackets, another digit script, a digit too many or too few
            return True
        digits, total = found[0][1:-1].replace("-", ""), 0
        for digit in digits[:-1]:
            total = (total + int(digit)) * 2
        if digits[-1] != "0123456789X"[(12 - total % 11) % 11]:  # the check character, 10 written as X
            return True
    return False


def _lines(text: str) -> str:
    """Return a raw text with its in-page wraps joined (`evidence.quotes.join_wraps`), quote-normalized line by line."""
    return "\n".join(evidence.quotes.normalize(line) for line in evidence.quotes.join_wraps(text).splitlines())


def _occurrences(quote: str, page: str) -> list[re.Match[str]]:
    """Return every bounded occurrence of a verified quote in the page's text, overlapping ones too (module notes)."""
    text = _lines(page)
    found: dict[tuple[int, int], re.Match[str]] = {}
    for form in (quote, quote.replace("- ", "-\n")):  # a page's wrap the quote keeps as a hyphen and a space joins too
        words = r"\s+".join(map(re.escape, _lines(form).split()))
        bounded, starts = re.compile(rf"(?<!\w){words}(?!\w)"), re.finditer(rf"(?=(?<!\w){words}(?!\w))", text)  # at every start
        found |= {match.span(): match for start in starts if (match := bounded.match(text, start.start()))}
    return list(found.values())


def _referenced(text: str, end: int) -> bool:
    """Whether a line of the text that starts before `end` is a reference heading, accents folded (module notes, Anchor)."""
    return any(_REFERENCES.match(typography.fold_accents(line)) for line in text[:end].split("\n"))


def _outside(found: re.Match[str], titles: Sequence[re.Match[str]] | None, span: str) -> list[str]:
    """Return the reasons a byline occurrence is no whole author run right below a title span after no reference heading.

    `titles` are the occurrences of the title quote, None for another version; `span` is the title's pattern. An
    occurrence reaching into a citation box is none (counted, it refuses and is never uncounted), a title span on a line
    of a box anchors nothing, and a reference heading before every title span the byline is anchored to refuses the
    title as well (module notes, Title block, Anchor, Name lines).
    """
    text, start, end = found.string, found.start(), found.end()
    rows, row, last = text.split("\n"), text.count("\n", 0, start), (text + "\n").index("\n", end)
    led = text.rfind("\n", 0, start) + 1  # the start of the byline's first line, where a leading "By" may stand alone before it
    by, boxed = _BY.fullmatch(text, led, start) is not None, _boxed(text)
    if _in_box(found, boxed):  # its first line outside every box (`_counted`), a later one inside; the view never edits a box's first line
        return ["byline_not_attested: the byline quote reaches into a citation box"]

    def between(title: re.Match[str]) -> tuple[list[str], bool] | None:  # the non-blank lines between a title span above the byline and it
        cut = text[title.start() : start].rstrip(" ")  # the title quote's text up to the byline, none for one after it; spaces stay the page's
        folded = _fold(cut, title=True, accents=True)
        stop = _inside(span, text, title.start(), title.start() + len(cut), folded)
        tail = "" if stop is None else folded[stop.end() - title.start() :]  # from the title span's end to the byline
        lines = [line for line in rows[row - tail.count("\n") + 1 : row] if line.strip()]
        edge = not ((_LETTER.search(tail.rpartition("\n")[2]) and not by) or _CONTINUED.search(tail))  # no letter before it on its line
        if stop is None or _in_box(stop, boxed) or len(lines) > 1 or not edge:  # in a box, or not on its last line or one of the next two
            return None
        return lines, _referenced(stop.string, stop.start())  # and whether a reference heading precedes the span

    spans: list[tuple[list[str], bool]]  # per title span the byline is anchored to: the non-blank lines between them, a reference heading before it
    if titles is None:  # another version, no title quote: no letter before it on its line nor "By" opening it, no separator ending the text before it
        spans = [] if _LETTER.search(text, led, start) or _BY.match(text, start) or _CONTINUED.search(text, 0, start) else [([], False)]
    else:
        spans = [anchor for anchor in map(between, titles) if anchor is not None]
    rest = re.sub(_ANNOTATION, "", text[end:last])  # the rest of its last line, after its last name an annotation like a marker run
    # the first line after it holding a letter but in annotations and "and" (lines of annotations, marks or separators alone
    # skipped), and the first such line that is no affiliation line, the line the checks judge (module notes, Title block)
    below = (line for line in rows[text.count("\n", 0, end) + 1 :] if _LETTER.search(_BREAK.sub("", re.sub(_NOTES, "", line))))
    first = next(below, "")
    after = next((line for line in itertools.chain([first], below) if not _affiliation(line)), "")
    malformed = _malformed(text[led:start]) or _malformed(text[end:last])  # an ORCID-like span beside it on its first or last line
    edges = _LETTER.search(rest) or malformed or _CONTINUED.search(text, start, last) or _OPENS.match(first) or _OPENS.match(after)
    if not spans or edges:
        return ["byline_not_attested: the byline quote is no whole author run right below the title"]
    if _referenced(text, start):  # also before the title spans it is anchored to, which stand above it
        title = ["title_not_attested: a section heading precedes the title block"] if all(headed for _, headed in spans) else []
        return [*title, "byline_not_attested: a section heading precedes the title block"]
    continued = _named(after) or all(any(map(_named, lines)) for lines, _ in spans)
    return ["byline_not_attested: a name line continues the author run"] if continued else []


def _inside(pattern: str, text: str, start: int, end: int, folded: str) -> re.Match[str] | None:
    """Return a pattern's match within `folded`, the folded text[start:end], its lookarounds seeing the text around it.

    The match is on the text with `folded` in place of text[start:end]; None without such a match. The pattern is
    characters with only whitespace between them, so its leftmost match ends first and one search decides.
    """
    found = re.compile(pattern).search(text[:start] + folded + text[end:], start)
    return found if found is not None and found.end() <= start + len(folded) else None


def _title(title: str, identified: str, occurrences: Sequence[re.Match[str]] | None, span: str, earlier: Sequence[str]) -> str:
    """Return why a published title is not attested at its quote, or "" (module notes, `title_not_attested`, Anchor, Title block).

    `title` is folded as a title, `identified` is the record's title, `occurrences` are those of the verified title quote
    (None when it is not verified, refused as such), each of which must hold the title span, one that counts (`_free`)
    on no line of a citation box (`_in_box`), `span` is the title's pattern and `earlier` are the page texts before the
    quotes' page, none of which may print the title outside a citation box (a span across one prints none).
    """
    if fuzz.partial_ratio(" ".join(title.split()), " ".join(_fold(identified, title=True, accents=True).split())) < identify.PDF_TITLE_SIMILARITY:
        return "the title is not this work's identified title"
    if occurrences is not None:
        stops = [_inside(span, found.string, *found.span(), _fold(found[0], title=True, accents=True)) for found in occurrences]
        if not stops or None in stops:
            return "the whole title is no bounded span of the page's text at the title quote"
        boxed = _boxed(occurrences[0].string)
        if not any(stop is not None and _free(found, boxed) and not _in_box(stop, boxed) for found, stop in zip(occurrences, stops, strict=True)):
            return "the title stands only in a citation box at the title quote"
    runs = ((number, run) for number, page in enumerate(earlier, 1) for run in _unboxed(_lines(page)))  # each searched alone
    printed = next((number for number, run in runs if re.search(span, _fold(run, title=True, accents=True))), 0)
    return f"page {printed} before it prints the title; the title block is on the first page that prints it" if printed else ""


def _spaced(title: str) -> str:
    """Return the pattern of a folded title, its whitespace as the module notes say (`title_not_attested`)."""
    chars = [("", False)] + [(char, title[index - 1 : index].isspace()) for index, char in enumerate(title) if not char.isspace()]
    return "".join(  # each character after the gap from the one before: none before the first
        ("" if not before else r"\s*" if not (before.isalnum() and char.isalnum()) else r"\s+" if spaced else r"(?:\s*\n\s*)?") + re.escape(char)
        for (before, _), (char, spaced) in itertools.pairwise(chars)
    )


def _each(occurrences: Sequence[re.Match[str]], holds: Callable[[re.Match[str]], bool]) -> bool:
    """Whether a test holds at every occurrence of a quote in the page's text, of which there is at least one."""
    return bool(occurrences) and all(holds(occurrence) for occurrence in occurrences)


def _boxed(text: str) -> set[int]:
    """Return the indices of the lines of a page's joined text that stand in a citation box (module notes).

    A `To cite this article:` paragraph runs from such a line to the first blank line or `To link to this article:`
    line, else to the page's end.
    """
    rows, boxed, opened = text.split("\n"), set[int](), None
    for index, line in enumerate(rows):
        if opened is not None and (not line.strip() or _TO_LINK.match(line)):
            boxed.update(range(opened, index))
            opened = None
        if opened is None and _TO_CITE.match(line):
            opened = index
    return boxed | set(range(len(rows) if opened is None else opened, len(rows)))


def _unboxed(text: str) -> list[str]:
    """Return the runs of a page's joined text outside its citation boxes, each box a barrier no title span crosses (module notes, Title block)."""
    boxed = _boxed(text)
    runs = itertools.groupby(enumerate(text.split("\n")), lambda row: row[0] in boxed)
    return ["\n".join(line for _, line in run) for inside, run in runs if not inside]


def _free(found: re.Match[str], boxed: set[int]) -> bool:
    """Whether an occurrence of a quote in the page's text counts: its first line stands in no citation box (`_boxed`)."""
    return found.string.count("\n", 0, found.start()) not in boxed


def _in_box(found: re.Match[str], boxed: set[int]) -> bool:
    """Whether a span of a text with the page's lines starts or ends on a line of a citation box (`_boxed`) or crosses one."""
    first = found.string.count("\n", 0, found.start())
    return not boxed.isdisjoint(range(first, first + found[0].count("\n") + 1))


def _counted(seen: _Seen) -> tuple[list[re.Match[str]], list[re.Match[str]] | None]:
    """Return the byline occurrences that must attest and the title occurrences that may anchor them: none in a citation box.

    An occurrence counts when its first line stands in no citation box (`_free`), a title occurrence anchoring only
    through a title span on none of its lines (`_outside`); the title occurrences are None for another version.
    """
    bylines, titles = seen.get("byline", []), seen.get("title")
    boxed = _boxed(next((found.string for found in [*bylines, *(titles or [])]), ""))
    return [found for found in bylines if _free(found, boxed)], None if titles is None else [found for found in titles if _free(found, boxed)]


def _boundary(row: str) -> bool:
    """Whether a line of the page's joined text bounds the layout view: a reference heading or a citation box's first or last line."""
    return bool(_REFERENCES.match(typography.fold_accents(row)) or _TO_CITE.match(row) or _TO_LINK.match(row))


def _annotation(row: str, line: evidence.layout.Line | None, name: evidence.layout.Font) -> bool:
    """Whether a line of the page's joined text is an annotation line beside the name font (module notes, Layout view).

    Its font is smaller by `_SMALLER` pt at least, or as large and lighter than a bold name font, and none of its words
    with a letter is set in the name font (its size and font name); a line without layout and a boundary line are none.
    """
    if line is None or line.font is None or _boundary(row):
        return False
    font, words = line.font, zip(line.words, row.split(), strict=True)
    lighter = font.size == name.size and font.weight > 0 and name.weight >= _BOLDER * font.weight
    named = any((word.font.size, word.font.name) == (name.size, name.name) for word, token in words if _LETTER.search(token))
    return (font.size <= name.size - _SMALLER or lighter) and not named


def _gutters(words: Sequence[evidence.layout.Word], size: float) -> list[int]:
    """Return the indices of the words a gutter follows: gaps of at least `_GUTTER` em and `_BIMODAL` times every other one, else none."""
    gaps = [right.box[0] - left.box[2] for left, right in itertools.pairwise(words)]
    wide = [index for index, gap in enumerate(gaps) if gap >= _GUTTER * size]
    ordinary = [gap for index, gap in enumerate(gaps) if index not in wide]
    if not wide or not ordinary or min(gaps) < 0 or min(gaps[index] for index in wide) < _BIMODAL * max(ordinary):
        return []
    return wide


def _laid(layout: evidence.layout.PageLayout, rows: Sequence[str]) -> list[evidence.layout.Line | None]:
    """Return the layout line of each line of the page's joined text (`_lines`), None for one joined from several or reworded."""
    raw = layout.text.splitlines()
    groups: list[list[int]] = []
    for index, line in enumerate(raw):  # a raw line joins the one before it where `_lines` joins a wrap
        if groups and "\n" not in evidence.quotes.join_wraps(f"{raw[index - 1]}\n{line}"):
            groups[-1].append(index)
        else:
            groups.append([index])
    if len(groups) != len(rows) or len(raw) != len(layout.lines):
        return [None] * len(rows)
    found = [layout.lines[group[0]] if len(group) == 1 else None for group in groups]
    return [line if line is not None and len(line.words) == len(row.split()) else None for line, row in zip(found, rows, strict=True)]


def _crossed(lines: Sequence[evidence.layout.Line | None]) -> bool:
    """Whether lines in text order cannot be read in that order (module notes, Layout view).

    So when one has no layout or baseline, or two stand on one baseline (within `_BASELINE` pt) with the later starting
    left of the earlier's right edge.
    """
    placed = [(line.baseline, line.box) for line in lines if line is not None and line.baseline is not None and line.box is not None]
    pairs = itertools.combinations(placed, 2)  # each earlier line with each later one
    return len(placed) != len(lines) or any(abs(one - other) <= _BASELINE and later[0] < earlier[2] for (one, earlier), (other, later) in pairs)


def _envelopes(row: str, at: int, line: evidence.layout.Line, printed: str) -> dict[range, str]:
    """Return the edits (c) of the layout view on one line of the page's joined text starting at `at` (module notes).

    Each `B` set in a font of `_ENVELOPE_FONTS` is written `✉`, with `(` right before it and `)` right after it the three
    together. The line's tokens are those `_laid` counts against its words (`str.split`, none on a line of whitespace
    alone); `_lines` normalizes each line, so a nonempty one holds them apart by single spaces and each token starts one
    after the one before. `printed` is the page's text the layout maps: a word whose token in the line is not its printed
    text (the joined text normalized it) is left as it is, so a position is never guessed.
    """
    edits: dict[range, str] = {}
    start = at
    for word, token in zip(line.words, row.split(), strict=True):
        if token == printed[word.start : word.end]:  # so the token's characters are the word's, one font each
            for index, font in enumerate(word.fonts):
                if font.name in _ENVELOPE_FONTS and token[index] == "B":
                    wrapped = int(index > 0 and token[index - 1 : index + 2] == "(B)")
                    edits[range(start + index - wrapped, start + index + 1 + wrapped)] = _ENVELOPE
        start += len(token) + 1
    return edits


def _region(
    found: re.Match[str], lines: Sequence[evidence.layout.Line | None], offsets: Sequence[int], titled: set[int], printed: str
) -> dict[range, str] | None:
    """Return the edits of the layout view at a byline occurrence, by the span of the page's text they replace (module notes).

    The name font is the dominant font of the word holding the occurrence's first letter after the leading markers, `By`
    and the envelopes (c) writes; where that is an envelope font (an envelope glued to the letter won the word), the
    letter's own font, placed in its word as `_envelopes` places characters. So scaled small capitals keep the font of
    most letters, not their larger initial's. None when it cannot be established (no such letter, or no layout of its
    word), when a line the view would drop holds an ORCID-like span other than a valid ORCID (`_malformed`), or when the
    rows of the occurrence it keeps holding a letter cannot be read in text order (`_crossed`). `lines` are the layout
    lines of the text's lines, `offsets` their starts in it, `titled` the lines a title occurrence touches, never edited,
    and `printed` the page's text the layout maps (`_envelopes`).
    """
    text, (start, end) = found.string, found.span()
    rows = text.split("\n")
    first, last = text.count("\n", 0, start), text.count("\n", 0, end)
    envelopes = {  # (c) found first on the occurrence's lines, by their original offsets: a character it rewrites is no person's letter
        row: _envelopes(rows[row], offsets[row], line, printed)
        for row, line in enumerate(lines[first : last + 1], first)
        if line is not None and row not in titled and not _boundary(rows[row])
    }
    opened, marks = _LEAD.match(found[0]), [span for made in envelopes.values() for span in made]
    letters = _LETTER.finditer(text, start + (opened.end() if opened else 0), end)
    letter = next((one for one in letters if not any(one.start() in span for span in marks)), None)  # the first quoted person's first letter
    if letter is None:
        return None
    head = text.count("\n", 0, letter.start())
    at = letter.start() - offsets[head]  # its position on its line
    lead, line = rows[head].count(" ", 0, at), lines[head]  # its word on its line
    if line is None or lead >= len(line.words):
        return None
    word, token = line.words[lead], rows[head].split()[lead]
    within = at - rows[head].rfind(" ", 0, at) - 1  # its position in its word, placed as `_envelopes` places characters
    envelope = word.font.name in _ENVELOPE_FONTS and token == printed[word.start : word.end]  # a glued envelope won the word
    name = word.fonts[within] if envelope else word.font  # the name font: the word's, the letter's own where an envelope won it

    def droppable(row: int) -> bool:  # an annotation line no title occurrence touches
        return row not in titled and _annotation(rows[row], lines[row], name)

    region = list(range(first, last + 1))  # the occurrence's lines and the annotation lines right after it
    while region[-1] + 1 < len(rows) and droppable(region[-1] + 1):
        region.append(region[-1] + 1)
    dropped = [row for row in region[1:] if droppable(row)]
    kept = [lines[row] for row in range(first, last + 1) if row not in dropped and _LETTER.search(rows[row])]
    if any(_malformed(rows[row]) for row in dropped) or _crossed(kept):
        return None
    edits = {range(offsets[row] - 1, offsets[row] + len(rows[row])): "" for row in dropped}
    for row in range(head, last + 1):  # (b) a gutter between two words of the occurrence on a name-font line
        line = lines[row]
        if line is None or line.font != name or row in titled or _boundary(rows[row]):
            continue
        tokens = rows[row].split(" ")
        low = lead if row == head else 0
        high = rows[row].count(" ", 0, end - offsets[row] - 1) if row == last else len(tokens) - 1
        for index in (low + gap for gap in _gutters(line.words[low : high + 1], name.size)):
            if tokens[index][-1] in f"{_APART}|" or tokens[index + 1][0] in f"{_APART}|" or tokens[index + 1].casefold() == "and":
                continue  # a separator already stands there
            spot = offsets[row] + sum(len(token) + 1 for token in tokens[: index + 1]) - 1
            edits[range(spot, spot + 1)] = ", "
    for row in range(head, last + 1):  # (c) the envelope in a symbol font on a kept line of the occurrence from the first person's
        if row not in dropped:
            edits |= envelopes.get(row, {})
    return edits


def _edited(text: str, start: int, end: int, edits: Sequence[tuple[range, str]]) -> str | None:
    """Return text[start:end] with the edits inside it made, None when one reaches over its edge."""
    parts, at = [], start
    for span, replacement in edits:
        if span.start < end and span.stop > start:
            if span.start <= start and span.stop >= end and not replacement:  # removed whole
                return ""
            if span.start < start or span.stop > end:
                return None
            parts += [text[at : span.start], replacement]
            at = span.stop
    return "".join([*parts, text[at:end]])


def _titled(found: re.Match[str], span: str) -> range:
    """Return the lines of the page's text where the title stands in a title quote's occurrence, all its lines without it."""
    first, folded = found.string.count("\n", 0, found.start()), _fold(found[0], title=True, accents=True)
    stop = _inside(span, found.string, *found.span(), folded)  # folding keeps the lines, so its line breaks count them
    return range(first, first + (folded if stop is None else folded[: stop.end() - found.start()]).count("\n") + 1)


def _view(layout: evidence.layout.PageLayout | None, page: str, seen: _Seen, span: str) -> dict[str, list[re.Match[str]]] | None:
    """Return the occurrences of the title and byline quotes on the layout view of the page, None without one (module notes).

    The view is T(page), the page's joined text with the edits of every byline occurrence that must attest. Each byline
    occurrence that must attest and each title occurrence maps to its image in T(page): its own text with the edits
    inside it, which must be nonempty and meet no edit across its edges, so no occurrence is lost and nothing is joined
    that the edits did not join. `span` is the title's pattern: T never edits a line where the title stands.
    """
    bylines, _ = _counted(seen)
    if layout is None or layout.text != page or not bylines:
        return None
    text = bylines[0].string
    rows = text.split("\n")
    offsets = list(itertools.accumulate((len(row) + 1 for row in rows[:-1]), initial=0))
    titled = {row for found in seen.get("title", []) for row in _titled(found, span)}
    lines, edits = _laid(layout, rows), dict[range, str]()
    for found in bylines:
        made = _region(found, lines, offsets, titled, layout.text)
        if made is None:
            return None
        edits |= made
    ordered = sorted(edits.items(), key=lambda edit: (edit[0].start, edit[0].stop))
    if any(before.stop > after.start for (before, _), (after, _) in itertools.pairwise(ordered)):
        return None
    viewed = _edited(text, 0, len(text), ordered) or ""
    views: dict[str, list[re.Match[str]]] = {}
    for name in [name for name in ("title", "byline") if name in seen]:
        views[name] = []
        for found in bylines if name == "byline" else seen[name]:
            image = _edited(text, *found.span(), ordered)  # None for an edit across its edge, "" for an occurrence removed whole
            moved = found.start() + sum(len(replacement) - len(edit) for edit, replacement in ordered if edit.stop <= found.start())
            mapped = re.compile(re.escape(image)).match(viewed, moved) if image else None
            if mapped is None:
                return None
            views[name].append(mapped)
    return views


def _byline(  # noqa: PLR0913 - the occurrences and what the byline is judged against
    seen: _Seen,
    *,
    span: str,
    people: Sequence[Sequence[tuple[str, str | None]]],
    letters: frozenset[str],
    kept: bool,
    listed: bool,
    identified: bool,
    authors: Sequence[str],
) -> list[str]:
    """Return the byline's reasons at the occurrences of the title and byline quotes (module notes).

    `identified` says whether the record's names refuse being replaced where the byline shows them (`shows_identified`);
    `authors` are the record's display names, which no line of a name wrap is on its own (`_wrapped`).
    """
    bylines, titles = _counted(seen)  # titles None for another version, which takes no title quote (or an unverified one)
    if outside := next(filter(None, (_outside(occurrence, titles, span) for occurrence in bylines)), []):
        return outside
    attested = functools.partial(_attested, letters=letters, authors=authors)
    if not _each(bylines, lambda occurrence: attested(people, occurrence[0], loose=kept, spaced=listed)):
        return ["byline_not_attested: the page's text at the byline quote is not exactly these names in order, with separators and markers"]
    if identified and any(shows_identified(occurrence[0], authors, letters=letters) for occurrence in bylines):
        return ["other_changes_publication: the byline shows the identified people in order; another version keeps their names"]
    return []


def _splits(display: str) -> list[tuple[str, str | None]]:
    """Return every split of a display name into family (its last words) and given names."""
    words = display.split()
    return [(" ".join(words[index:]), " ".join(words[:index]) or None) for index in range(len(words))]


def shows_identified(text: str, authors: Sequence[str], *, letters: frozenset[str] = frozenset()) -> bool:
    """Whether a byline text shows the identified people in order, attested loosely (module notes): another version keeps their names.

    The one rule of `other_changes_publication`, of a `pdf` identity proposal's byline (module notes, identity) and of an
    agreed `wrong` byline of the image readers (`review_stages`);
    `authors` are the identified display names, `letters` the page's affiliation letters (none for names read off images).
    """
    return _attested([_splits(name) for name in authors], text, loose=True, letters=letters, spaced=True, authors=authors)


def _shouting(text: str | None) -> bool:
    """Whether a text is an all-capitals copy: upper case with a word of two letters or more."""
    return text is not None and text.isupper() and any(len(word) > 1 for word in re.findall(r"[^\W\d_]+", text))


def _display(name: _Data) -> str:
    """Return the display name of a name's data, as `project_schema.AuthorName.display` gives it."""
    return name["family"] if name["given"] is None else f"{name['given']} {name['family']}"


def _cased(names: list[_Data], identified: Sequence[str]) -> list[str]:
    """Give a name equal to an identified display name but for case that name's casing, in place, unless it is an all-capitals copy.

    Return per name the identified display name it so equals, also an all-capitals copy, else its own display name.
    """
    equal: list[str] = []
    for name in names:
        display = _display(name)
        kept = next((entry for entry in identified if entry.casefold() == display.casefold() and len(entry) == len(display)), display)
        family, given = kept[len(kept) - len(name["family"]) :], None if name["given"] is None else kept[: len(name["given"])]
        if not (_shouting(family) or _shouting(given)):  # an identified `Yaxin LI` leaves the worker's `Yaxin Li`
            name["family"], name["given"] = family, given
        equal.append(kept)
    return equal


def cleaned(  # noqa: PLR0913 - a bundle's names, title and year, the identified authors and title, and its version
    names: Sequence[Mapping[str, Any]], title: str | None, year: int | None, authors: Sequence[str], identified: str, *, published: bool
) -> tuple[list[_Data], str, list[str], list[str]]:
    """Return a bundle's names and title as a bibliography stores them, with why they refuse: the one bundle rule of the gate and the image readers.

    Parameters
    ----------
    names, title, year : Sequence[Mapping[str, Any]], str | None, int | None
        The names (`family` and `given`, None or text), title and year as given, by a code bundle or an agreed reading.
    authors, identified : Sequence[str], str
        The identified authors' display names and the identified title.
    published : bool
        Whether the version is the published one; another version keeps the identified title.

    Returns
    -------
    tuple[list[dict[str, Any]], str, list[str], list[str]]
        The names cleaned (`typography.clean_name`), each equal to an identified author but for case in that author's
        casing unless it is an all-capitals copy; the title cleaned (`typography.clean_title`), the identified one when
        equal once folded (`_fold`); per name the identified display name it so equals, else its own (`_cased`); and
        the `invalid_bundle` reasons, empty when none: a published version's title blank once cleaned and folded or its
        year of other than four digits, a name part blank once cleaned or holding a line break, a digit, a marker or a
        separator, a name or a published version's title still an all-capitals copy.

    """
    clean = typography.clean_name
    stored = [{"family": clean(entry["family"]), "given": entry["given"] and clean(entry["given"])} for entry in names]
    equal = _cased(stored, authors)
    title = typography.clean_title(title or "") if published else identified
    title = identified if _fold(title, title=True) == _fold(identified, title=True) else title
    parts = [(entry[part], name[part]) for entry, name in zip(names, stored, strict=True) for part in ("family", "given") if entry[part]]
    reasons: list[str] = []
    if published and not (_fold(title, title=True, accents=True).strip() and year in _YEARS):
        reasons.append(_PUBLISHED)
    if any(raw.splitlines() != [raw] or not part or _UNNAMED.search(part) for raw, part in parts):
        reasons.append("invalid_bundle: a name part is blank once cleaned or holds a line break, a digit, a marker or a separator")
    if (published and _shouting(title)) or any(_shouting(name["family"]) or _shouting(name["given"]) for name in stored):
        reasons.append("invalid_bundle: names and title take their conventional casing, never an all-capitals copy")
    return stored, title, equal, reasons


def corrected(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """Return the metadata fields a bibliographic decision corrects: each of the four fields that changed and a changed bibliography.

    A first bibliography is no correction; `before` and `after` are the work's metadata in JSON mode.
    """
    changed = (name for name in (*_FIELDS, "bibliography") if model.canonical_json(before[name]) != model.canonical_json(after[name]))
    return [name for name in changed if name in _FIELDS or before[name] is not None]


def _bibliography(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> tuple[_Data, str]:
    """Write the bibliographic decision into the work data; return the metadata before it and the provenance (module notes)."""
    if candidate.quotes or candidate.cited or candidate.premise or candidate.search:
        raise _RefusalError(["invalid_bundle: surplus evidence, the quotes stand in the value"])
    if candidate.action == "reject":
        raise _RefusalError([f"insufficient_evidence: {candidate.reason}"])
    filed = _filed(quotes.project, quotes.texts, item.cites)
    if isinstance(filed, str):
        raise _RefusalError([f"item_out_of_scope: {filed}"])
    (texts, pdf), metadata = filed, data["metadata"]
    published, given = value["version"] == "published", {name: value[f"{name}_quote"] for name in ("title", "byline", "year")}
    names, title, equal, reasons = cleaned(value["names"], value["title"], value["year"], metadata["authors"], metadata["title"], published=published)
    if published and not (given["title"] and given["year"]) and _PUBLISHED not in reasons:  # the reason names both quotes as well
        reasons.insert(0, _PUBLISHED)
    if not published and (given["title"] or given["year"]):
        reasons.insert(0, "invalid_bundle: another version takes no title or year quote")
    folded = _fold(title, title=True, accents=True)
    if not published and model.canonical_json([value["title"], value["year"]]) != model.canonical_json([metadata["title"], metadata["year"]]):
        reasons.append("other_changes_publication: another version keeps the identified title and year exactly")
    supplied = {name: quote for name, quote in given.items() if quote is not None}
    page = given["byline"]["page"]
    if {quote["page"] for quote in supplied.values()} != {page} or page > min(identify.TEXT_PAGES, len(texts.pages)):
        reasons.append(f"invalid_evidence_page: every quote on one of the first {identify.TEXT_PAGES} pages, the same for all")
    if reasons:
        raise _RefusalError(reasons)
    locators: dict[str, _Data] = {}
    for name, quote in supplied.items():  # on the selected page alone: no hit on another page, no word joined across pages
        minimum = 1 if name == "byline" else evidence.quotes.MIN_QUOTE_CHARS  # a byline's every occurrence must be all the names
        check, locator = inputs.quote_locator(quote["quote"], 1, quote["place"], [texts.pages[page - 1]], pdf, minimum=minimum)
        if locator is None or locator.status not in _VERIFIED:
            reasons.append(f"quote_not_verified: the {name} quote, {check.status}: {check.reason}")
        else:
            locators[name] = locator.model_dump(mode="json") | {"page": page}
    seen = {name: _occurrences(locator["quote"], texts.pages[page - 1]) for name, locator in locators.items()}  # the page's text there
    span = rf"(?<!\w)(?<!\d[.,]){_spaced(folded)}(?!\w)(?![.,]\d)"  # neither inside a word nor inside a number
    if published and (cause := _title(folded, metadata["title"], seen.get("title"), span, texts.pages[: page - 1])):
        reasons.append(f"title_not_attested: {cause}")
    displays = [_display(name) for name in names]
    # the record's author list, whose whole names fix where each person starts and ends, a name in all capitals there case aside
    listed = equal == metadata["authors"]
    kept = not published and listed  # another version naming the identified people keeps their names
    people, letters = [[(name["family"], name["given"])] for name in names], typography.affiliation_letters(texts.pages[page - 1])
    if "byline" in seen:  # the layout view only where the flat check refuses the byline (module notes, Layout view)
        identified = not (published or kept)  # another version replacing the identified names, whose byline must not show them
        judge = functools.partial(
            _byline, span=span, people=people, letters=letters, kept=kept, listed=listed, identified=identified, authors=metadata["authors"]
        )
        flat, laid = judge(seen), quotes.layouts.get(item.cites, ())
        refused = bool(flat) and all(reason.startswith("byline_not_attested") for reason in flat)  # a refused title keeps its reasons
        view = _view(laid[page - 1] if refused and page <= len(laid) else None, texts.pages[page - 1], seen, span)
        viewed = judge(view) if view is not None else flat
        reasons += flat if any(reason.startswith("byline_not_attested") for reason in viewed) else viewed
    year = value["year"] if published else metadata["year"]
    token = rf"(?<![\w.,+-]){year}(?!\w|[.,]\d)"  # a whole unsigned number (normalized, a minus sign or dash reads as -)
    if "year" in seen and not _each(
        seen["year"], lambda found: _inside(token, found.string, *found.span(), evidence.quotes.normalize(found[0])) is not None
    ):
        reasons.append(f"year_not_attested: {year} is no whole unsigned four-digit number of the page's text at the year quote")
    try:
        label = keys.citation_label([name["family"] for name in names], year)
    except ValueError as error:
        reasons.append(f"invalid_citation_label: {error}")
    if reasons:
        raise _RefusalError(reasons)
    previous = dict(metadata)
    bibliography = {
        "version": value["version"],
        "names": names,
        "byline": locators["byline"],
        **{name: locators.get(name) for name in ("title", "year")},
    }
    metadata |= {"title": title, "authors": displays, "year": year, "citation_label": label, "bibliography": bibliography}
    return previous, f"{pdf} page {page}"


def classification_outcome(before: Mapping[str, Any], after: Mapping[str, Any]) -> Literal["confirmed", "added", "corrected"]:
    """Return the check outcome of a decided classification bundle (JSON mode): the same values, a first one for an empty bundle, else a correction.

    The `method_short` locator is the values' evidence, not a value: a bundle that only gains or replaces it is confirmed.
    """
    previous, decided, empty = (
        model.canonical_json({name: entry for name, entry in bundle.items() if name != _LOCATOR}) for bundle in (before, after, _EMPTY_CLASSIFICATION)
    )
    if previous == decided:
        return "confirmed"
    return "added" if previous == empty else "corrected"


def _stands(name: str, quote: str) -> bool:
    """Whether the normalized name is not empty and stands in the normalized quote as whole words: no letter or digit beside it."""
    name, quote = evidence.quotes.normalize(name), evidence.quotes.normalize(quote)
    return bool(name) and re.search(rf"(?<![^\W_]){re.escape(name)}(?![^\W_])", quote) is not None


def _classification(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> _Data:
    """Write a classification bundle and its verified `method_short` locator into the work data; return the bundle before it (module notes)."""
    if surplus := [name for name in ("cited", "premise", "search", "proposal") if getattr(candidate, name) is not None]:
        raise _RefusalError([f"surplus {', '.join(surplus)}: a classification carries only its value and a method_short quote"])
    if candidate.action == "reject":
        raise _RefusalError([f"rejected: {candidate.reason}"])
    bundle = schema.Classification.model_validate({name: entry for name, entry in value.items() if name != "new"})
    stored = schema.Classification.model_validate(data["classification"])
    project = quotes.project
    quotes.reasons += store.classification_problems(bundle, project.settings, project.taxonomy, stored=stored, new=value["new"])
    located: _Data | None = None
    if bundle.method_short is None:
        quotes.none(item.id)
    elif (located := quotes.one(f"{item.id}.method_short")) is not None and not _stands(bundle.method_short, located["quote"]):
        quotes.reasons.append(f"{item.id}.method_short: {bundle.method_short!r} does not stand in its quote as whole words")
    previous = data["classification"]
    data["classification"] = bundle.model_dump(mode="json") | {_LOCATOR: located}
    return previous


def materialize(  # noqa: PLR0913 - the one application of a candidate: its sources, item, owner, decision and id
    project: store.Project,
    item: model.Item,
    record: _Owner,
    candidate: model.Candidate,
    texts: Mapping[str, evidence.text.PageTexts],
    *,
    layouts: _Layouts,
    run: str,
    decided_by: str,
    reason: str = "",
    new_id: str | None = None,
    ref: str | None = None,
) -> tuple[_Owner, list[schema.AuditEntry]]:
    """Return the owner record with the candidate applied and the audit entries the change implies.

    Parameters
    ----------
    project : store.Project
        The loaded project (PDF names and sha256, relation targets).
    item : model.Item
        The manifest item the candidate answers.
    record : schema.Work | schema.Resource
        The owner record to apply it to; apply passes the record with the earlier accepted items applied.
    candidate : model.Candidate
        The candidate; its form is judged by `gate`.
    texts : Mapping[str, evidence.text.PageTexts]
        Page texts by work key: the cited work's and those of relation targets; a quote is checked only on the page
        texts of the PDF its work's record names (same sha256).
    layouts : Mapping[str, Sequence[evidence.layout.PageLayout | None]]
        Page layouts by work key (`evidence.layout.read_layouts`), read only for the byline of a metadata item (module
        notes, Layout view); a work or page without one is judged on its text alone.
    run, decided_by : str
        The run and the role or model the audit entries name.
    reason : str
        The reason that decided the unit (the arbiter's, else the checker's), which a classification's audit entry
        names after its text; empty for none.
    new_id : str | None
        The id of an addition; None gives a provisional one.
    ref : str | None
        The candidate's reference (`model.candidate_ref`), which the evidence of an identity proposal names; the gate
        passes it.

    Returns
    -------
    tuple[schema.Work | schema.Resource, list[schema.AuditEntry]]
        The validated new record and its audit entries (module notes); the record's own audit list is unchanged.

    Raises
    ------
    ValueError
        If the candidate cannot be applied (one reason per problem: a value, a state, a quote), or the new record breaks
        the schema (pydantic's ValidationError).

    """
    data, audit = record.model_dump(mode="json"), []
    quotes = _Quotes(project, texts, layouts, candidate, item.cites)
    validated = _value(item, candidate)
    value = validated.model_dump(mode="json") if validated is not None else {}
    previous: object = None
    cleared: list[tuple[str, object, str]] = []
    action = candidate.action
    if item.kind == "metadata":
        before, provenance = _bibliography(data, item, candidate, value, quotes)
        reason = f"corrected by the review of {item.id} from {provenance}"
        cleared = [(f"metadata.{name}", before[name], reason) for name in corrected(before, data["metadata"])]
    elif item.kind == "classification":  # the whole previous bundle, once: corrected, or confirmed with its evidence replaced
        bundle = _classification(data, item, candidate, value, quotes)
        outcome = classification_outcome(bundle, data["classification"])
        if outcome != "added" and model.canonical_json(bundle) != model.canonical_json(data["classification"]):
            what = "corrected" if outcome == "corrected" else "evidence replaced"
            cleared = [(item.path, bundle, f"{what} by the review of {item.id}" + (f": {reason}" if reason else ""))]
    elif action == "add" and item.kind in {"proposal", "completeness"}:
        _add(data, item, value, quotes, new_id)
    elif action == "propose_identity":
        _identity(data, item, value, quotes, run, ref)
    elif action == "reject" or item.kind == "completeness":
        quotes.none(item.id)
    elif item.kind in {"statement", "setup"}:
        previous = _statement(data, item, candidate, value, quotes)
    elif item.kind == "cell":
        previous = _cell(data, item, candidate, value, quotes)
    elif item.kind == "described_by":
        previous = _described_by(data, item, candidate, value, quotes)
    else:
        previous, cleared = _listed(data, item, candidate, value, quotes)
    quotes.finish()
    for reading in item.readings:
        wanted = model.canonical_json(reading.alternative.model_dump(mode="json"))  # type-exact: true is not 1
        found = next((index for index, entry in enumerate(data["alternatives"]) if model.canonical_json(entry) == wanted), None)
        if found is None:
            quotes.reasons.append(f"reading {reading.index} is no longer an alternative of {item.owner}")
        else:
            del data["alternatives"][found]
    if quotes.reasons:
        raise _RefusalError(quotes.reasons)

    def entry(field: str, kind: str, reason: str, before: object = None, readings: Sequence[schema.Alternative] = ()) -> None:
        audit.append(
            schema.AuditEntry.model_validate(
                {"run": run, "field": field, "action": kind, "previous": to_jsonable_python(before), "readings": list(readings)}
                | {"reason": reason, "decided_by": decided_by},
            ),
        )

    if item.readings:
        selected = f", readings {candidate.readings} selected" if candidate.readings else ""
        entry(item.path, "alternative_resolved", f"{action} of {item.id}{selected}", readings=[reading.alternative for reading in item.readings])
    if action == "correct" and item.kind not in {"metadata", "classification"}:  # those audit only what changed (`cleared`)
        entry(item.path, "corrected", f"corrected by the review of {item.id}", previous)
    elif action == "keep" and item.kind != "completeness" and model.canonical_json(previous) != model.canonical_json(_at(data, item)):
        entry(item.path, "corrected", f"evidence replaced by the review of {item.id}", previous)
    if action == "remove":
        entry(item.path, "removed", f"removed by the review of {item.id}", previous)
        data["checks"] = [check for check in data["checks"] if not review_manifest.covers(item.path, check["field"])]
    for field, value_before, reason in cleared:
        entry(field, "corrected", reason, value_before)
    return type(record).model_validate(data), audit


# ---------------------------------------------------------------- gate
def _vocabulary(project: store.Project, kind: str, value: _Data) -> list[str]:
    """Return a reason per value of a closed vocabulary the store validates (matrix codes, physics, blocks) the project lacks."""
    taxonomy, matrix = project.taxonomy, project.settings.matrix
    judged: list[tuple[str, Sequence[str], set[str]]]
    if kind == "cell":
        judged = [("matrix codes", value["code"].split("+"), {code.code for code in matrix.codes} if matrix else set())]
    elif kind in {"implementation", "implementations"}:
        physics = {entry.code for entry in taxonomy.physics}
        judged = [(f"physics codes in {name}", value[name], physics) for name in ("physics", "transfer_physics")]
        judged.append(("blocks", [entry["block"] for entry in value["assignments"]], {block.id for block in taxonomy.building_blocks}))
    else:
        return []
    return [f"unknown {what} {unknown}" for what, given, known in judged if (unknown := [entry for entry in given if entry not in known])]


def _form(project: store.Project, item: model.Item, candidate: model.Candidate) -> list[str]:
    """Return the reasons the candidate's form does not fit the item, each named for a metadata item (`invalid_bundle` unless named)."""
    reasons = _shape(project, item, candidate)
    if item.kind != "metadata":
        return reasons
    return [reason if reason.startswith("invalid_evidence_page: ") else f"invalid_bundle: {reason}" for reason in reasons]


def _shape(project: store.Project, item: model.Item, candidate: model.Candidate) -> list[str]:
    """Return the reasons the candidate's form does not fit the item; an action the kind does not take is the only one."""
    if candidate.action not in _ACTIONS[item.kind]:
        return [f"action {candidate.action} does not fit an item of kind {item.kind}"]
    reasons: list[str] = []
    addition = candidate.action == "add" and item.kind == "completeness"
    if addition != (candidate.proposal is not None):
        reasons.append("an addition to a completeness slot needs a proposal id, nothing else takes one")
    if (candidate.action == "reject") != (candidate.reason is not None):
        reasons.append("reject needs a reason, nothing else takes one")
    offered = {reading.index for reading in item.readings}
    unknown = [index for index in candidate.readings if index not in offered]
    if unknown or len(set(candidate.readings)) != len(candidate.readings) or (candidate.readings and item.kind == "proposal"):
        reasons.append(f"readings {candidate.readings} must be distinct readings of the item {sorted(offered)}; a proposal selects none")
    try:
        value = _value(item, candidate)
    except _RefusalError as refusal:
        return reasons + refusal.reasons
    return reasons + (_vocabulary(project, _kind(item, candidate), value.model_dump(mode="json")) if value is not None else [])


def endpoints(project: store.Project, owner: _Owner, relation: schema.Relation) -> list[str]:
    """Return the reference problems of a relation: its target and the ownership of its legacy endpoints [P7]."""
    blocks = {block.id for block in project.taxonomy.building_blocks}
    if relation.role == "uses_block":
        reasons = [] if relation.target in blocks else [f"relation {relation.id}: target {relation.target!r} is no building block"]
    else:
        valid = relation.target in project.works and relation.target != owner.key
        reasons = [] if valid else [f"relation {relation.id}: target {relation.target!r} is no other work of the project"]
    legacy, target = relation.legacy, project.works.get(relation.target)
    own = {entry.legacy_id for entry in owner.implementations} if isinstance(owner, schema.Work) else set()
    cited = {entry.legacy_id for entry in target.implementations} if target is not None else set()
    if legacy and legacy.from_implementation is not None and legacy.from_implementation not in cited:
        reasons.append(f"relation {relation.id}: from_implementation {legacy.from_implementation!r} is no implementation of the target")
    if legacy and legacy.to_implementation is not None and legacy.to_implementation not in own:
        reasons.append(f"relation {relation.id}: to_implementation {legacy.to_implementation!r} is no implementation of the owner")
    return reasons


def _references(project: store.Project, item: model.Item, old: _Owner, new: _Owner) -> list[str]:
    """Return the reference problems of the new owner record: changed relations and a removed implementation still named."""
    if not isinstance(old, schema.Work) or not isinstance(new, schema.Work):
        return []
    judged = [relation for relation in new.relations if relation not in old.relations or f"relations[{relation.id}]" == item.path]
    reasons = [reason for relation in judged for reason in endpoints(project, new, relation)]
    gone = {entry.legacy_id for entry in old.implementations} - {entry.legacy_id for entry in new.implementations}
    relations = [relation for key, work in project.works.items() if key != new.key for relation in work.relations] + list(new.relations)
    for relation in relations:
        named = gone & {relation.legacy.from_implementation, relation.legacy.to_implementation} if relation.legacy else set()
        reasons += [f"implementation {name} is an endpoint of relation {relation.id} and cannot be removed" for name in sorted(named)]
    evidenced = {name for block in project.taxonomy.building_blocks for step in block.hierarchy for name in step.evidence}
    reasons += [f"implementation {name} evidences a block hierarchy and cannot be removed" for name in sorted(gone & evidenced)]
    return reasons


def _selected(item: model.Item, reading: model.Reading, new: _Owner) -> bool:
    """Whether the reading's value is the new record's component of the item, compared as canonical JSON."""
    if reading.component == "value":
        try:
            found = schema.resolve_field(new, reading.alternative.field)
        except LookupError:
            return False
    else:
        matrix, column = getattr(new, "matrix", schema.WorkMatrix()), item.path.removeprefix(review_manifest.CELL_PREFIX)
        found = matrix.cells.get(column) if reading.component == "code" else {column: matrix.labels.get(column)}
    return model.canonical_json(found) == model.canonical_json(reading.alternative.value)


def _readings(item: model.Item, candidate: model.Candidate, new: _Owner) -> list[str]:
    """Return a reason per selected reading whose component differs from the effective value of the new record."""
    by_index = {reading.index: reading for reading in item.readings}
    return [
        f"reading {index} ({by_index[index].component}) differs from the effective value"
        for index in candidate.readings
        if not _selected(item, by_index[index], new)
    ]


def result(item: model.Item, candidate: model.Candidate, new: _Owner) -> object:
    """Return the item's value after the candidate: the addition, the cell, the identity proposal, the bibliography or the value at the path."""
    if item.kind == "metadata" and isinstance(new, schema.Work):  # the four fields and the evidence, so apply compares both
        return {name: getattr(new.metadata, name) for name in (*_FIELDS, "bibliography")}
    if candidate.action == "propose_identity" and isinstance(new, schema.Work):  # the proposal and the evidence the gate kept
        return {"proposal": candidate.value, "identity": new.metadata.identity}
    if candidate.action == "add" and item.kind in {"proposal", "completeness"}:
        return getattr(new, item.path)[-1]
    if candidate.action in {"reject", "remove"} or item.kind == "completeness":
        return item.value if candidate.action == "keep" else None
    if item.kind == "cell" and isinstance(new, schema.Work):
        column = item.path.removeprefix(review_manifest.CELL_PREFIX)
        return {"code": new.matrix.cells.get(column), "label": new.matrix.labels.get(column)}
    return schema.resolve_field(new, item.path)


def _screened(manifest: model.ScreeningManifest, item: model.Item, candidate: model.Candidate, ref: str) -> model.Gated | model.Refused:
    """Judge a screening candidate against its frozen abstract and criteria (module notes, screening); no PDF is bound."""
    reasons = [] if candidate.action == "correct" else [f"action {candidate.action}: a screening decision is only correct"]
    given = {name: getattr(candidate, name) for name in ("quotes", "cited", "premise", "search", "readings", "proposal", "reason")}
    reasons += [f"surplus {name}: a screening candidate carries only its value" for name, value in given.items() if value not in (None, [])]
    try:
        value = model.ScreeningValue.model_validate(candidate.value)
    except ValidationError as error:
        reasons += [f"value {_location(entry)}{entry['msg']}" for entry in error.errors(include_url=False)]
        return model.Refused(item=item.id, ref=ref, reasons=reasons)
    if value.outcome != "insufficient_evidence" and not value.reasons:
        reasons.append(f"{value.outcome} needs at least one reason")
    cited = [reason.criterion for reason in value.reasons]
    for index, reason in enumerate(value.reasons):
        if reason.criterion >= len(manifest.criteria):
            reasons.append(f"reasons[{index}]: criterion {reason.criterion} is no index of the {len(manifest.criteria)} criteria")
        if manifest.abstract.find(reason.quote) < 0:
            reasons.append(f"reasons[{index}]: the quote does not stand literally in the abstract")
    if repeated := sorted({criterion for criterion in cited if cited.count(criterion) > 1}):
        reasons.append(f"criteria cited more than once: {repeated}")
    if reasons:
        return model.Refused(item=item.id, ref=ref, reasons=reasons)
    return model.Gated(item=item.id, ref=ref, candidate=candidate, value=value.model_dump(mode="json"), binding=None)


def gate(  # noqa: PLR0913 - the one gate of every stage: project, manifest, candidate, page texts and its reference
    project: store.Project,
    manifest: model.Manifest,
    candidate: model.Candidate,
    texts: Mapping[str, evidence.text.PageTexts],
    *,
    layouts: _Layouts,
    run: str,
    group: str,
    models: model.Models | None = None,
) -> model.Gated | model.Refused:
    """Judge one candidate of a work's manifest and return it gated with its resulting value, or refused with every reason.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    manifest : model.Manifest
        The manifest of the work the candidate answers (`review_manifest.build_manifest`), or in the screening pass of
        the candidate (`review_manifest.build_screening_manifest`), whose candidates only `_screened` judges.
    candidate : model.Candidate
        The candidate of a worker, checker or arbiter.
    texts : Mapping[str, evidence.text.PageTexts]
        Page texts by work key: the cited work's, needed but for a screening candidate, which cites no PDF (the
        screening pass gives none), and the relation targets a `cited` quote or a kept `cited` locator needs; each must
        be of the PDF its work's record names (same sha256).
    layouts : Mapping[str, Sequence[evidence.layout.PageLayout | None]]
        Page layouts by work key, as `materialize` reads them: only a metadata item's byline uses them.
    run, group : str
        The run and group the reference names (`model.candidate_ref`).
    models : model.Models | None
        The group's models; a classification candidate is refused without them or when worker and checker run the same
        model.

    Returns
    -------
    model.Gated | model.Refused
        Gated with the item's new value and the binding of the cited work's page texts (`project_checks.binding`; None
        for a screening candidate), or refused: an unknown item, missing page texts of the cited work, a form,
        vocabulary, quote, schema, reference or reading problem (module notes).

    """
    item = next((entry for entry in manifest.items if entry.id == candidate.item), None)
    ref = model.candidate_ref(run, group, item.owner if item else manifest.key, candidate.item, candidate)
    if item is None:
        scope = "item_out_of_scope: " if candidate.item == review_manifest.BIBLIOGRAPHY else ""  # a work the metadata pass excludes
        return model.Refused(item=candidate.item, ref=ref, reasons=[f"{scope}{candidate.item!r} is no item of the manifest of {manifest.key}"])
    if isinstance(manifest, model.ScreeningManifest):
        return _screened(manifest, item, candidate, ref)
    reasons = _form(project, item, candidate)
    if item.kind == "classification" and (models is None or models.worker.model == models.checker.model):
        reasons.append(f"same model: worker and checker of a classification run two models, given {models and models.worker.model}")
    named = "invalid_record: " if item.kind == "metadata" else ""
    cited = _filed(project, texts, item.cites)
    if isinstance(cited, str):
        reasons.append(f"{'item_out_of_scope: ' if named else ''}{item.id}: {cited}")
    if not reasons:
        record: _Owner = project.works[item.owner] if item.owner_kind == "work" else project.resources[item.owner]
        try:
            new, _ = materialize(project, item, record, candidate, texts, layouts=layouts, run=run, decided_by="gate", ref=ref)
        except _RefusalError as refusal:
            reasons = refusal.reasons
        except ValidationError as error:
            reasons = [f"{named}schema: {_location(entry)}{entry['msg']}" for entry in error.errors(include_url=False)]
        else:
            reasons = _references(project, item, record, new) + _readings(item, candidate, new)
    if reasons or isinstance(cited, str):
        return model.Refused(item=item.id, ref=ref, reasons=list(dict.fromkeys(reasons)))
    value = to_jsonable_python(result(item, candidate, new))
    return model.Gated(item=item.id, ref=ref, candidate=candidate, value=value, binding=checks.binding(cited[0]))
