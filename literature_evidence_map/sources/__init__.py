"""
Bibliographic sources of a literature project: OpenAlex and Crossref lookups, search, fetch and import of PDFs (REFERENCE.md section 3).

Provides:
- http: cached, paced JSON GET client of `api.openalex.org` and `api.crossref.org` (`JsonClient`, `fetch`, `request_url`,
  `read_env_file`)
- openalex: `SourceWork`, lookup by DOI and by id
- crossref: lookup by DOI, the fallback for a DOI that OpenAlex does not know
- fetch: download of open-access PDFs of named candidates or works, or of every work without PDF, from their OpenAlex
  locations, checked and published under `records/fetched/` with a receipt, and the report with the import command and the
  manual list (`run_fetch`, `Downloader`)
- identify: identification of a PDF by its own DOI, the metadata of a first identification, the cache client, page
  texts and title similarity, and the report tables (`identify_by_pdf_doi`, `identified_metadata`, `cache_client`,
  `load_texts`, `pdf_title_score`, `table`, `literal`)
- importer: import of PDFs, each attached to the work its own DOI or its title identifies or filed as a new work with the
  provider's metadata (`import_pdfs`)
- publication: the publication data of a work from Crossref, supplemented or on a miss replaced by OpenAlex (`lookup`,
  `enrich`)
- search: OpenAlex search of a project as a tool, query pages or a snowball over the references and citations of given
  works, every hit recorded in the candidate ledger, and the builder of a candidate from an OpenAlex work object, which
  the fetch's lookup uses too (`run_queries`, `run_snowball`, `run_client`, `remove_run_cache`, `openalex_candidate`)
- rank: the open candidates of a project ranked by their links to its key works, the queries that found them and the texts of
  the judged ones, and the report of the first ones (`rank`, `write_report`, `run_candidates`)
- recall: the author's internal recall test, a reference project's works exported and a search project's works and candidates scored
  against them per tier and pooled over the core tiers (`export_reference`, `score`, `render_markdown`, `verdict`)
- citations: the citation links between a project's works, proposed from the reference lists of their PDFs with a verified
  quote each and set beside the references OpenAlex gives (`match`, `propose`)
- typography: typographic cleaning of source titles and author names (`clean_title`, `clean_name`)
- collect: existing literature (reference lists, PDF folders, other literature projects, Zotero collections) gathered into
  one update file for `store` (`collect`)
- keys: the user's API keys, checked with their service and kept in the workspace's key file (`check`, `save`)
- zotero: client of the user's Zotero library: collections, items, PDFs, new and deleted items (`open_library`, `Library`)
- zotero_find: one round of finding PDFs through that library: found ones filed and their entries deleted, further works put in (`find`)
"""

from . import sources_citations as citations
from . import sources_collect as collect
from . import sources_crossref as crossref
from . import sources_fetch as fetch
from . import sources_http as http
from . import sources_identify as identify
from . import sources_import as importer
from . import sources_keys as keys
from . import sources_openalex as openalex
from . import sources_publication as publication
from . import sources_rank as rank
from . import sources_recall as recall
from . import sources_search as search
from . import sources_typography as typography
from . import sources_zotero as zotero
from . import sources_zotero_find as zotero_find

__all__ = [
    "citations",
    "collect",
    "crossref",
    "fetch",
    "http",
    "identify",
    "importer",
    "keys",
    "openalex",
    "publication",
    "rank",
    "recall",
    "search",
    "typography",
    "zotero",
    "zotero_find",
]
