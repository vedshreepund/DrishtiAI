"""Build the validated prepared worksheet graph for local Phase 2 regressions."""

from hashlib import sha256

from .. import Pipeline
from ..config import PREPARED_ANALYSIS_VERSION
from ..contracts import Evidence, PdfLocation, RequestContext
from ..providers import ROOT
from .build import make_edge, manifest_from_lesson, mint_node
from .schema import Alias, ClaimEvidence, Edge, GraphError, GraphIntegrityError, GraphRef, LiteralValue, Node, RevisionSpec, SearchChunk
from .store import GraphStore

_FIXTURE_VERSION = "worksheet-fixture-2"
_FIXTURE_SOURCE = "prepared_fixture"


def build_prepared_worksheet(store: GraphStore, context: RequestContext, lesson_id: str) -> GraphRef:
    """Persist a prepared, validated graph of the bundled worksheet with explicit logical anchors."""
    data = (ROOT / "examples/curves.pdf").read_bytes()
    spec = RevisionSpec(sha256(data).hexdigest(), "pdf", "prepared", context.language,
                        PREPARED_ANALYSIS_VERSION, "pdfium-native", _FIXTURE_VERSION, "none", "graph-rules-2", page_count=1)
    if context.language != "en":
        raise GraphIntegrityError("The prepared worksheet fixture is English.")
    build = store.begin_revision(context, lesson_id, spec)
    if build.reused:
        return store.publish_revision(context, build)
    scope = build.scope
    try:
        lesson = Pipeline().pdf(data)
        blocks = {block["id"]: block for page in lesson["pages"] for block in page["blocks"]}
        if lesson["page_count"] != 1 or set(blocks) != {"p1_text", "p1_curve_1", "p1_curve_5"}:
            raise GraphIntegrityError("Prepared worksheet navigation does not match the graph fixture.")
        source_text = blocks["p1_text"]["text"]
        if "f(x) = (x - 2)^2 - 3" not in source_text or "g(x) = 5(x - 2)^2 - 3" not in source_text:
            raise GraphIntegrityError("Prepared worksheet equations do not match the validated fixture.")
        store.set_manifest(context, build, manifest_from_lesson(lesson, coverage=1,
                           warnings=("Prepared worksheet graph; figure anchors are logical, not measured coordinates.",)))

        def node(kind: str, anchor: str, name: str, *, parent: Node | None = None,
                 item_id: str | None = None, visual_id: str | None = None, attrs: dict | None = None) -> Node:
            candidate = mint_node(scope, kind, anchor, attrs or {}, name=name,
                                  parent_id=parent.id if parent else None, item_id=item_id, visual_id=visual_id)
            return store.add_node(context, build, candidate)

        def source(evidence_id: str, anchor: str, raw: str) -> str:
            candidate = Evidence(evidence_id, PdfLocation(1, anchor), scope.revision, "prepared_fixture", _FIXTURE_VERSION,
                                 "proposed", raw_text=raw)
            store.add_evidence(context, build, candidate)
            store.set_evidence_state(context, build, evidence_id, "accepted", _FIXTURE_SOURCE)
            return evidence_id

        def claim(subject: Node, predicate: str, evidence_ids: tuple[str, ...], *, target: Node | None = None,
                  literal: LiteralValue | None = None, qualifiers: tuple[str, ...] = ()) -> Edge:
            edge = make_edge(scope, subject, predicate, object_node=target, literal=literal, polarity=True,
                             qualifiers=qualifiers, evidence=tuple(ClaimEvidence(item) for item in evidence_ids),
                             extraction_version=_FIXTURE_VERSION)
            store.add_claim(context, build, edge)
            validated = store.set_claim_state(context, build, edge.id, "accepted", _FIXTURE_SOURCE)
            if validated.status != "accepted":
                raise GraphIntegrityError("Prepared fixture contains conflicting validated claims.")
            return validated

        text_evidence = source("worksheet_text", "p1_text", source_text)
        document = node("document", "worksheet", "A shared minimum")
        page = node("page", "page_1", "Page 1", parent=document, attrs={"physical_page": 1})
        text_node = node("block", "p1_text", "Worksheet text", parent=page, item_id="p1_text")
        figure = node("figure", "comparison_figure", "Comparison figure", parent=page, attrs={"logical_anchor": True})
        vertex = node("point", "shared_vertex", "Shared vertex", parent=figure, attrs={"x": 2, "y": -3, "derivation": "vertex form"})
        unit = node("unit", "mathematical_units", "unitless", parent=figure)
        claim(document, "CONTAINS", (text_evidence,), target=page)
        claim(page, "CONTAINS", (text_evidence,), target=text_node)
        chunks = [SearchChunk("worksheet_text", source_text, ("A shared minimum",), ("p1_text",),
                              (text_node.id,), (text_evidence,))]
        figure_evidence = []
        visuals = {visual["id"]: visual for visual in lesson["visuals"]}
        for symbol, coefficient, style, raw_equation in (
            ("f", 1, "solid", "f(x) = (x - 2)^2 - 3"),
            ("g", 5, "dashed", "g(x) = 5(x - 2)^2 - 3"),
        ):
            item_id, visual_id = f"p1_curve_{coefficient}", f"curve_{coefficient}"
            visual = visuals.get(visual_id, {})
            if (visual.get("coefficients") != {"a": coefficient, "h": 2, "k": -3}
                    or visual.get("source_block_id") != item_id or blocks[item_id].get("visual_id") != visual_id):
                raise GraphIntegrityError("Prepared fixture visual binding is inconsistent.")
            equation_source = source(f"equation_{symbol}", "p1_text", raw_equation)
            style_source = source(f"style_{symbol}", item_id, blocks[item_id]["description"])
            figure_evidence.append(style_source)
            curve = node("curve", item_id, symbol, parent=figure, item_id=item_id, visual_id=visual_id,
                         attrs={"plot_x_range": visual["x_range"], "style": style})
            equation = node("equation", f"equation_{symbol}", f"{symbol}(x)", parent=curve, item_id="p1_text",
                            attrs={"raw_expression": raw_equation, "normalized_expression": visual["expression"],
                                   "coefficients": visual["coefficients"]})
            label = node("label", f"style_{symbol}", style, parent=curve)
            for alias in (f"{style} curve", f"{style} line", symbol):
                store.add_alias(context, build, Alias(curve.id, alias))
            claim(figure, "HAS_SERIES", (style_source,), target=curve)
            claim(curve, "HAS_STYLE", (style_source,), target=label)
            claim(curve, "DEFINED_BY", (equation_source, style_source), target=equation)
            claim(curve, "PLOT_MIN", (text_evidence, style_source), literal=visual["x_range"][0])
            claim(curve, "PLOT_MAX", (text_evidence, style_source), literal=visual["x_range"][1])
            # The validated prepared worksheet is an abstract, unlabeled mathematical plot.
            claim(equation, "HAS_UNIT", (equation_source, text_evidence), target=unit)
            claim(equation, "EXPRESSION", (equation_source,), literal=raw_equation)
            for parameter, value in visual["coefficients"].items():
                claim(equation, f"COEFFICIENT_{parameter.upper()}", (equation_source,), literal=value)
            claim(equation, "DERIVED_VERTEX", (equation_source,), target=vertex, qualifiers=("vertex_form",))
            chunks.append(SearchChunk(f"curve_{symbol}", f"{raw_equation}\n{blocks[item_id]['description']}",
                                      ("A shared minimum", "Comparison figure"), ("p1_text", item_id),
                                      (figure.id, curve.id, equation.id, label.id), (equation_source, style_source)))
        claim(page, "CONTAINS", tuple(figure_evidence), target=figure)
        store.index_chunks(context, build, tuple(chunks))
        return store.publish_revision(context, build, store.validate_graph(context, build))
    except Exception as exc:
        try:
            store.fail_revision(context, build)
        except GraphError as cleanup_error:
            exc.add_note(f"Build cleanup failed: {type(cleanup_error).__name__}")
        raise
