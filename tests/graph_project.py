"""Shared synthetic literature project of the literature-network page tests.

Responsibilities:
  - Build the small project both page test modules start from: two works of one topic cluster, an implementation with a
    verified and a verified-normalised statement, four relations of different roles and statuses, a resource with two
    work links and a description, and a matrix of two columns with combined codes
  - Build the locators and relations it needs in the status a test asks for

Design principles:
  - Everything is synthetic and built in code; a test changes the project through copies of its records
  - No `test_` prefix, so pytest does not collect the module; the tests import it as a sibling

This module does NOT:
  - Hold an assertion or a test, or read a file
"""

from literature_evidence_map.evidence import evidence_quotes as quotes
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

KEYS = ("2020_Alpha_First", "2021_Beta_Second")


def locator(status: quotes.QuoteStatus = "unverified") -> schema.Locator:
    """Return a locator of the status: a verified one quotes page 2, any other has no quote."""
    source = schema.SourceRef(artifact="graph", ref="test")
    if status in ("verified", "verified_normalized"):
        return schema.Locator(page=2, place="Sec. 1", quote="a quote", status=status, source=source)
    return schema.Locator(page=3, place="Sec. 2", status=status, source=source)


def _relation(role: schema.RelationRole, target: str, status: quotes.QuoteStatus, number: int) -> schema.Relation:
    """Return relation `r<number>` of the role whose detail is `<role> it`."""
    return schema.Relation(id=f"r{number}", role=role, target=target, detail=f"{role} it", citing=locator(status))


def project(language: schema.Language = "de") -> store.Project:
    """Return the project in the language: works `KEYS`, the guiding question `T1`, the block `A001`, the resource `r1`."""
    matrix = schema.MatrixSpec(
        key="m",
        label="Matrix",
        columns=[schema.MatrixColumn(key="count", label="Count"), schema.MatrixColumn(key="mass", label="Mass")],
        codes=[schema.MatrixCode(code="B", meaning="Balance: closed"), schema.MatrixCode(code="V", meaning="Checked")],
    )
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=1, refers=1)
    settings = schema.ProjectSettings(
        schema_version=3, name="t", title="T", language=language, search_allowed=False, edge_type_weights=weights, matrices=[matrix]
    )
    taxonomy = store.Taxonomy(
        guiding_questions=(schema.GuidingQuestion(id="T1", name="Guide", task="Task", description="Guide text"),),
        topic_clusters=(schema.TopicCluster(key="c1", label="Cluster", short="C"),),
        method_groups=(),
        building_blocks=(schema.BuildingBlock(id="A001", name="Block", description="Block text"),),
        method_families=(),
        aspects=(schema.CodeLabel(code="K", label="Kernel"),),
        keywords=(),
    )
    implementation = schema.Implementation(
        legacy_id="B1",
        name="Idea",
        question="Q",
        task="Task",
        how=schema.Statement(text="How text", locator=locator("verified_normalized")),
        transfer=schema.Statement(text="Transfer text", locator=locator("verified")),
        assignments=[schema.Assignment(block="A001", question="T1")],
    )
    relations = [  # one per shown relation text: unverified, verified, verified_normalized, unverified
        _relation("cites", KEYS[1], "unverified", 1),
        _relation("compares", KEYS[1], "verified", 2),
        _relation("extends", KEYS[1], "verified_normalized", 3),
        _relation("uses_block", "A001", "unverified", 4),
    ]
    first = schema.Work(
        key=KEYS[0],
        legacy_id="P1",
        metadata=schema.Metadata(title="First", citation_label="Alpha (2020)", year=2020, pdf=schema.PdfFile(name=f"{KEYS[0]}.pdf")),
        classification=schema.Classification(core=True, cluster="c1"),
        display=schema.Display(title="First label"),
        matrix=schema.WorkMatrix(cells={"count": "B+V", "mass": None}),
        implementations=[implementation],
        relations=relations,
    )
    second = schema.Work(
        key=KEYS[1],
        legacy_id="P2",
        metadata=schema.Metadata(title="Second", citation_label="Beta (2021)", year=2021),
        classification=schema.Classification(core=False, cluster="c1"),
        display=schema.Display(title="Second label"),
    )
    links = [  # unverified, verified
        schema.ResourceWorkLink(id="l1", work=KEYS[0], role="uses", reason="uses it", locator=locator()),
        schema.ResourceWorkLink(
            id="l2", work=KEYS[1], role="uses", reason="checked", locator=locator("verified"), origin_url="https://example.org/c"
        ),
    ]
    described = schema.DescribedBy(work=KEYS[0], reason="describes it", locator=locator())
    resource = schema.Resource(
        key="r1",
        legacy_id="R1",
        kind="dataset",
        name="Data",
        description="Data",
        origin_url="https://example.org/r",
        described_by=described,
        work_links=links,
    )
    return store.Project(settings, taxonomy, {work.key: work for work in (first, second)}, {resource.key: resource})
