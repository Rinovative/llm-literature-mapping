"""
Bibliographic sources of a literature project: OpenAlex and Crossref lookups and the identification of works (docs/PLAN.md section 4.3).

Provides:
- http: cached, paced JSON GET client of `api.openalex.org` and `api.crossref.org` (`JsonClient`, `fetch`, `read_env_file`)
- openalex: `SourceWork`, lookup by DOI, title search and `normalize_doi`
- crossref: lookup by DOI, the fallback for a DOI that OpenAlex does not know
- identify: identification of a project's works with fields, citation edges, PDF identity and report (`identify_works`)
- importer: import of PDFs that no work names, attached to their work or, after the staged identification and title-page
  check, filed as a new work named from its checked bibliography (`import_pdfs`)
- typography: typographic cleaning of source titles and author names (`clean_title`, `clean_name`)
"""

from . import sources_crossref as crossref
from . import sources_http as http
from . import sources_identify as identify
from . import sources_import as importer
from . import sources_openalex as openalex
from . import sources_typography as typography

__all__ = ["crossref", "http", "identify", "importer", "openalex", "typography"]
