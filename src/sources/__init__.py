"""
Bibliographic sources of a literature project: OpenAlex and Crossref lookups and the identification of works (docs/PLAN.md section 4.3).

Provides:
- http: cached, paced JSON GET client of `api.openalex.org` and `api.crossref.org` (`JsonClient`, `fetch`, `request_url`,
  `read_env_file`)
- openalex: `SourceWork`, lookup by DOI and title search
- crossref: lookup by DOI, the fallback for a DOI that OpenAlex does not know
- fetch: download of open-access PDFs of the included candidates from their OpenAlex locations, checked and published
  under `fetched/` with a receipt, and the report with the import command and the manual list (`run_fetch`, `Downloader`)
- identify: identification of a project's works with fields, citation edges, PDF identity and report (`identify_works`)
- importer: import of PDFs that no work names, attached to their work or, after the staged identification and title-page
  check, filed as a new work named from its checked bibliography (`import_pdfs`)
- search: OpenAlex search of a project in rounds, a query run from an accepted plan and snowball rounds over the
  references and citations of screened includes, every hit recorded in the candidate ledger (`load_plan`, `run_search`,
  `run_round`, `run_client`)
- recall: the D1 recall test, a reference project's works exported and a complete chain of search runs scored against
  them per tier and snowball level (`export_reference`, `score`, `render_markdown`, `verdict`)
- typography: typographic cleaning of source titles and author names (`clean_title`, `clean_name`)
"""

from . import sources_crossref as crossref
from . import sources_fetch as fetch
from . import sources_http as http
from . import sources_identify as identify
from . import sources_import as importer
from . import sources_openalex as openalex
from . import sources_recall as recall
from . import sources_search as search
from . import sources_typography as typography

__all__ = ["crossref", "fetch", "http", "identify", "importer", "openalex", "recall", "search", "typography"]
