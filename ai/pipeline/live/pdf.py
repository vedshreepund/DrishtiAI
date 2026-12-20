"""Bounded live PDF extraction and validation, backed by the scoped graph store."""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import math
import re
from typing import Protocol

import pypdfium2 as pdfium

from ..config import PipelineConfig
from ..contracts import Evidence, Lesson, PdfBlock, PdfLocation, PdfPage, Visual
from ..errors import ConfigurationError, InputValidationError, OutputValidationError, PipelineError
from ..graph.build import make_edge, mint_node
from ..graph.schema import Alias, ClaimEvidence, GraphManifest, GraphRef, ManifestItem, RevisionSpec, SearchChunk
from ..graph.store import GraphStore
from ..ports import ProgressCallback, SourceRequest
from ..reasoning.rules import parse_decimal, parse_vertex_expression
from ..reasoning.plans import _spoken_source
from ..sources import _pdf_lock, read_pdf_source
from ..validation import validate_live_lesson

Box = tuple[float, float, float, float]
FULL_PAGE: Box = (0., 0., 1., 1.)
VERSION = "pdf-layout-6"
MAX_OBJECTS = 10_000
MAX_RENDER_PIXELS = 4_000_000
MAX_REGION_CANDIDATES = 128
MAX_PROVIDER_REGIONS = 16


def _box(value: Box) -> Box:
    PdfLocation(1, "region", value)
    return value


def _union(boxes: tuple[Box, ...]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _overlap(left: Box, right: Box) -> float:
    return max(0., min(left[2], right[2]) - max(left[0], right[0])) * max(
        0., min(left[3], right[3]) - max(left[1], right[1]))


def _near(left: Box, right: Box, gap: float = .012) -> bool:
    return (left[0] <= right[2]+gap and right[0] <= left[2]+gap
            and left[1] <= right[3]+gap and right[1] <= left[3]+gap)


def _vector_regions(boxes: tuple[Box, ...]) -> tuple[Region, ...]:
    """Group nearby vector objects; repeated intersecting straight lines suggest a table grid."""
    groups: list[tuple[Box,list[Box]]] = []
    for box in boxes:
        matching=[index for index,(bounds,_) in enumerate(groups) if _near(box,bounds)]
        collected=[box]
        for index in reversed(matching):
            _, members=groups.pop(index)
            collected.extend(members)
        groups.append((_union(tuple(collected)),collected))
        if len(groups)>MAX_REGION_CANDIDATES:
            return (Region("unknown",FULL_PAGE),)
    regions=[]
    for bounds,members in groups:
        if _area(bounds)<.01:
            continue
        horizontal=[b for b in members if b[2]-b[0] >= .08 and b[3]-b[1] <= .006]
        vertical=[b for b in members if b[3]-b[1] >= .08 and b[2]-b[0] <= .006]
        has_grid=(len(horizontal)>=3 and len(vertical)>=3
                  and sum(sum(_near(h,v,.002) for v in vertical)>=3 for h in horizontal)>=3)
        regions.append(Region("table" if has_grid else "figure",bounds))
    return tuple(regions)


@dataclass(frozen=True, slots=True)
class DocumentRef:
    data: bytes
    digest: str
    page_count: int


@dataclass(frozen=True, slots=True)
class PageMeta:
    page: int
    width: float
    height: float
    rotation: int
    bounds: tuple[float, float, float, float]
    native_chars: int
    image_boxes: tuple[Box, ...]
    vector_boxes: tuple[Box, ...]


@dataclass(frozen=True, slots=True)
class Glyph:
    text: str
    box: Box
    offset: int
    font_size: float | None


@dataclass(frozen=True, slots=True)
class Span:
    text: str
    box: Box
    method: str = "native"
    start_offset: int | None = None
    end_offset: int | None = None
    font_size: float | None = None
    confidence: float | None = None
    review: str = "accepted"
    glyphs: tuple[Glyph, ...] = ()

    def __post_init__(self):
        _box(self.box)
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 50_000:
            raise InputValidationError("PDF span requires bounded readable text.")
        if self.method not in ("native", "ocr") or self.review not in ("accepted", "proposed", "disputed", "rejected"):
            raise InputValidationError("Invalid PDF text provenance.")
        if self.confidence is not None and (type(self.confidence) not in (float, int) or not 0 <= self.confidence <= 1):
            raise InputValidationError("Invalid OCR confidence.")


@dataclass(frozen=True, slots=True)
class Region:
    kind: str
    box: Box
    spans: tuple[Span, ...] = ()

    def __post_init__(self):
        _box(self.box)
        if self.kind not in ("text", "heading", "equation", "figure", "table", "caption", "footnote", "unknown"):
            raise InputValidationError("Unknown PDF region type.")


@dataclass(frozen=True, slots=True)
class CropRef:
    """A bounded RGB bitmap, row stride, and exact upright normalized pixel transform."""
    page: int
    box: Box
    width: int
    height: int
    stride: int
    pixels: bytes

    def to_page_box(self, box: Box) -> Box:
        left, top, right, bottom = _box(box)
        x, y, end_x, end_y = self.box
        return (x + left * (end_x - x), y + top * (end_y - y),
                x + right * (end_x - x), y + bottom * (end_y - y))


def read_pdf(source, limits: PipelineConfig) -> DocumentRef:
    """Read validated bytes and check parseability, encryption and page bounds."""
    data = read_pdf_source(source, limits.max_pdf_bytes)
    with _pdf_lock:
        try:
            with pdfium.PdfDocument(data) as doc:
                count = len(doc)
                if not 1 <= count <= limits.max_pdf_pages:
                    raise InputValidationError("PDF page count exceeds the configured limit.")
                if pdfium.raw.FPDF_GetSecurityHandlerRevision(doc) != -1:
                    raise InputValidationError("Use an unencrypted PDF.")
        except pdfium.PdfiumError as exc:
            raise InputValidationError("Cannot parse PDF; use an unencrypted copy.") from exc
    return DocumentRef(data, sha256(data).hexdigest(), count)


def _upright(bounds, rotation: int, native_box) -> Box | None:
    """Convert PDF bottom-left geometry to upright page coordinates, clipping to the actual page."""
    x0, y0, x1, y1 = bounds
    left, bottom, right, top = native_box
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0 or not all(math.isfinite(v) for v in native_box):
        return None
    points = [((x - x0) / w, (y - y0) / h) for x in (left, right) for y in (bottom, top)]
    transforms = {0: lambda x, y: (x, 1-y), 90: lambda x, y: (y, x),
                  180: lambda x, y: (1-x, y), 270: lambda x, y: (1-y, 1-x)}
    result = [transforms[rotation](*p) for p in points]
    clamp = lambda v: min(1., max(0., v))
    box = (clamp(min(x for x, _ in result)), clamp(min(y for _, y in result)),
           clamp(max(x for x, _ in result)), clamp(max(y for _, y in result)))
    return box if _area(box) > 0 else None


def inspect_page(doc: DocumentRef, page_no: int, limits: PipelineConfig) -> PageMeta:
    if type(page_no) is not int or not 1 <= page_no <= doc.page_count:
        raise InputValidationError("PDF page number is outside document bounds.")
    with _pdf_lock, pdfium.PdfDocument(doc.data) as pdf:
        with closing(pdf[page_no - 1]) as page, closing(page.get_textpage()) as text:
            count = text.count_chars()
            if count > limits.max_page_chars:
                raise InputValidationError("PDF native page exceeds the configured text limit.")
            bounds, rotation = page.get_bbox(), page.get_rotation()
            image_boxes, vector_boxes = [], []
            for i, obj in enumerate(page.get_objects(max_depth=1)):
                if i >= MAX_OBJECTS:
                    raise InputValidationError("PDF page exceeds the object budget.")
                if obj.type not in (pdfium.raw.FPDF_PAGEOBJ_IMAGE, pdfium.raw.FPDF_PAGEOBJ_PATH,
                                    pdfium.raw.FPDF_PAGEOBJ_FORM, pdfium.raw.FPDF_PAGEOBJ_SHADING):
                    continue
                box = _upright(bounds, rotation, obj.get_bounds())
                if box:
                    target = image_boxes if obj.type in (pdfium.raw.FPDF_PAGEOBJ_IMAGE, pdfium.raw.FPDF_PAGEOBJ_FORM) else vector_boxes
                    target.append(box)
            return PageMeta(page_no, *page.get_size(), rotation, bounds, count, tuple(image_boxes), tuple(vector_boxes))


def extract_spans(doc: DocumentRef, meta: PageMeta) -> tuple[Span, ...]:
    """Extract original glyph strings and measured coordinates; split PDF-generated line breaks."""
    spans = []
    with _pdf_lock, pdfium.PdfDocument(doc.data) as pdf:
        with closing(pdf[meta.page - 1]) as page, closing(page.get_textpage()) as text:
            boxes, chars, sizes, glyphs = [], [], [], []
            start = 0

            def flush(end):
                if boxes and "".join(chars).strip():
                    spans.append(Span("".join(chars).strip(), _union(tuple(boxes)), start_offset=start,
                                      end_offset=end, font_size=max(sizes) if sizes else None, glyphs=tuple(glyphs)))
                boxes.clear()
                chars.clear()
                sizes.clear()
                glyphs.clear()

            for i in range(meta.native_chars):
                code = pdfium.raw.FPDFText_GetUnicode(text, i)
                if code == 0 or code in (10, 13) or not 0 <= code <= 0x10FFFF or 0xD800 <= code <= 0xDFFF:
                    flush(i)
                    continue
                glyph = chr(code)
                box = _upright(meta.bounds, meta.rotation, text.get_charbox(i))
                if box is None:
                    if chars and glyph.isspace():
                        chars.append(glyph)
                    continue
                if not chars:
                    start = i
                # Native traversal can switch columns without introducing LF.
                if not glyph.isspace() and glyphs:
                    previous=next((g.box for g in reversed(glyphs) if not g.text.isspace()),None)
                    baseline={0:3,90:0,180:1,270:2}[meta.rotation]
                    cross=0 if meta.rotation in (90,270) else 1
                    if previous and abs(box[baseline]-previous[baseline])>max(
                        .035,.8*max(box[cross+2]-box[cross],previous[cross+2]-previous[cross])
                    ):
                        flush(i)
                        start = i
                chars.append(glyph)
                boxes.append(box)
                size = pdfium.raw.FPDFText_GetFontSize(text, i)
                if math.isfinite(size) and size > 0:
                    sizes.append(size)
                glyphs.append(Glyph(glyph,box,i,size if math.isfinite(size) and size>0 else None))
            flush(meta.native_chars)
    return tuple(spans)


def render_region(doc: DocumentRef, meta: PageMeta, box: Box, scale: float = 2.) -> CropRef:
    """Render with bounded resolution and return exact integer-pixel crop geometry."""
    _box(box)
    if type(scale) not in (float, int) or not math.isfinite(scale) or scale <= 0:
        raise InputValidationError("PDF render scale must be positive and finite.")
    scale = min(scale, math.sqrt(MAX_RENDER_PIXELS / (meta.width * meta.height)), 4.)
    while math.ceil(meta.width * scale) * math.ceil(meta.height * scale) > MAX_RENDER_PIXELS:
        scale *= .99
    with _pdf_lock, pdfium.PdfDocument(doc.data) as pdf, closing(pdf[meta.page - 1]) as page:
        with closing(page.render(scale=scale, rev_byteorder=True)) as bitmap:
            width, height = bitmap.width, bitmap.height
            x0, y0 = math.floor(box[0]*width), math.floor(box[1]*height)
            x1, y1 = math.ceil(box[2]*width), math.ceil(box[3]*height)
            data = bytes(bitmap.buffer)
            stride = (x1-x0)*3
            pixels = b"".join(data[y*bitmap.stride+x0*3:y*bitmap.stride+x1*3] for y in range(y0,y1))
            return CropRef(meta.page, (x0/width, y0/height, x1/width, y1/height),
                           x1-x0, y1-y0, stride, pixels)


def detect_regions(spans: tuple[Span, ...], meta: PageMeta) -> tuple[Region, ...]:
    """Keep readable spans and measured raster/vector extents, with a scanned-page fallback."""
    regions = []
    median = sorted(span.font_size for span in spans if span.font_size)
    median_font = median[len(median)//2] if median else 12
    for span in spans:
        text = span.text.strip()
        if re.match(r"(?i)^(?:fig(?:ure)?\.?|table)\s+\d+", text):
            kind = "caption"
        elif "=" in text and re.search(r"\b[xyfg]\b|\^|²", text) and len(re.findall(r"[A-Za-z]{3,}", text)) <= 2:
            # A line with ordinary words ("horizontal except when x = 1.") is prose that mentions a value.
            kind = "equation"
        elif re.match(r"(?i)^(?:note:|\*\s)", text):
            kind = "footnote"
        elif span.font_size and span.font_size >= 1.25 * median_font:
            kind = "heading"
        else:
            kind = "text"
        regions.append(Region(kind, span.box, (span,)))
    visuals = [Region("figure", box) for box in meta.image_boxes if _area(box) >= .002]
    visuals.extend(_vector_regions(meta.vector_boxes))
    regions = _group_paragraphs(regions, tuple(v.box for v in visuals))
    regions.extend(visuals)
    if not regions:
        regions.append(Region("unknown", FULL_PAGE))
    return tuple(regions)


def _group_paragraphs(regions: list[Region], visual_boxes: tuple[Box, ...]) -> list[Region]:
    """Join consecutive prose lines of one paragraph into a single region.

    Lines join when they are both plain text, outside any figure, in the same column, of similar font size and
    separated by normal line spacing. Headings, captions, equations, footnotes, figure labels and larger
    paragraph gaps keep their own regions.
    """
    def in_visual(region: Region) -> bool:
        return any(_overlap(region.box, box) >= .5 * _area(region.box) for box in visual_boxes)

    def continues(previous: Region, line: Region) -> bool:
        last = previous.spans[-1]
        height = last.box[3] - last.box[1]
        gap = line.box[1] - last.box[3]
        sizes = (last.font_size, line.spans[0].font_size)
        same_size = None in sizes or abs(sizes[0] - sizes[1]) <= .15 * max(sizes)
        same_column = abs(line.box[0] - previous.box[0]) <= .03 and min(line.box[2], previous.box[2]) > max(line.box[0], previous.box[0])
        return same_size and same_column and -.25 * height <= gap <= .8 * height

    result, paragraph = [], None
    for region in sorted(regions, key=lambda r: (r.box[1], r.box[0])):
        if region.kind == "text" and len(region.spans) == 1 and not in_visual(region):
            if paragraph is not None and continues(paragraph, region):
                paragraph = Region("text", _union((paragraph.box, region.box)), paragraph.spans + region.spans)
                continue
            if paragraph is not None:
                result.append(paragraph)
            paragraph = region
            continue
        if paragraph is not None:
            result.append(paragraph)
            paragraph = None
        result.append(region)
    if paragraph is not None:
        result.append(paragraph)
    return result


def route_ocr(region: Region, spans: tuple[Span, ...]) -> str:
    current = tuple(s for s in spans if _overlap(s.box, region.box) > 0)
    if not current:
        return "ocr"
    if region.kind in ("figure", "table", "unknown") or any("�" in s.text for s in current):
        return "mixed"
    return "native"


class OCRPort(Protocol):
    def extract(self, crop: CropRef, request: SourceRequest) -> tuple[Span, ...]: ...


class FigurePort(Protocol):
    def inspect(self, crop: CropRef, caption: str, nearby_text: tuple[str, ...], request: SourceRequest) -> "FigureCandidate": ...


def ocr_region(crop: CropRef, request: SourceRequest, provider: OCRPort) -> tuple[Span, ...]:
    raw = provider.extract(crop, request)
    if type(raw) is not tuple or len(raw) > MAX_REGION_CANDIDATES or any(not isinstance(s, Span) for s in raw):
        raise OutputValidationError("OCR must return bounded typed spans in crop coordinates.")
    if sum(len(s.text) for s in raw) > request.config.max_page_chars:
        raise OutputValidationError("OCR candidate text exceeds the page budget.")
    return tuple(replace(s, box=crop.to_page_box(s.box), method="ocr", start_offset=None, end_offset=None,
                         glyphs=(),
                         review="accepted")
                 for s in raw)


def merge_spans(native: tuple[Span, ...], ocr: tuple[Span, ...]) -> tuple[Span, ...]:
    """Deduplicate matching nearby ink and retain conflicting OCR/native readings for diagnostics."""
    merged = list(native)
    for span in ocr:
        overlaps = [i for i, prior in enumerate(merged) if _overlap(prior.box,span.box) >= .6*min(_area(prior.box),_area(span.box))]
        matches = [i for i in overlaps if " ".join(merged[i].text.split()) == " ".join(span.text.split())]
        if matches:
            for i in matches:
                if merged[i].review=="proposed" and span.review=="accepted":
                    merged[i]=replace(merged[i],review="accepted")
            continue
        if overlaps:
            # A partial OCR label can be contained inside a native line without contradiction.
            if any(_area(span.box)<.5*_area(merged[i].box) and
                   re.search(r"(?<![\w+\-−])"+re.escape(span.text)+r"(?!\w)",merged[i].text)
                   for i in overlaps):
                continue
            for i in overlaps:
                merged[i] = replace(merged[i], review="disputed")
            span = replace(span, review="disputed")
        merged.append(span)
    return tuple(merged)


def order_blocks(regions: tuple[Region, ...]) -> tuple[Region, ...]:
    """Apply a conservative two-column reading order where a clear vertical gutter is present."""
    left = tuple(r for r in regions if r.box[2] <= .49)
    right = tuple(r for r in regions if r.box[0] >= .51)
    broad = tuple(r for r in regions if r not in left and r not in right)
    by_y = lambda r: (r.box[1], r.box[0], r.box[2], r.kind)
    if len(left) >= 2 and len(right) >= 2:
        # Full-width headings above the two columns are emitted first.
        top = min(min(r.box[1] for r in left), min(r.box[1] for r in right))
        bottom = max(max(r.box[3] for r in left), max(r.box[3] for r in right))
        between = tuple(r for r in broad if r.box[3] > top and r.box[1] < bottom)
        if not between:
            return (*sorted((r for r in broad if r.box[3] <= top), key=by_y),
                    *sorted(left, key=by_y), *sorted(right, key=by_y),
                    *sorted((r for r in broad if r.box[1] >= bottom), key=by_y))
    return tuple(sorted(regions, key=by_y))


@dataclass(frozen=True, slots=True)
class EquationCandidate:
    raw: str
    normalized: str
    spoken: str
    coefficients: tuple[float, float, float] | None


def parse_equation(raw: str, geometry: tuple[Glyph, ...] = ()) -> EquationCandidate:
    normalized = raw.replace("−", "-").replace("²", "^2")
    if geometry:
        visible = tuple(glyph for glyph in geometry if not glyph.text.isspace())
        visible_text = "".join(g.text for g in visible)
        if visible_text == "".join(raw.split()):
            for previous, current in zip(visible,visible[1:]):
                if previous.text==")" and current.text=="2" and current.font_size and previous.font_size and (
                        current.font_size < .9*previous.font_size and current.box[3] < previous.box[3] - .2*(previous.box[3]-previous.box[1])):
                    normalized=normalized.replace(")2",")^2",1)
                    break
    try:
        coeffs = tuple(float(value) for value in parse_vertex_expression(normalized))
    except PipelineError:
        coeffs = None
    return EquationCandidate(raw, normalized, _spoken_source(normalized), coeffs)


@dataclass(frozen=True, slots=True)
class TableCell:
    row: int
    column: int
    box: Box
    text: str
    row_span: int = 1
    column_span: int = 1
    unit: str | None = None
    row_header: bool = False
    column_header: bool = False

    def __post_init__(self):
        _box(self.box)
        if any(type(index) is not int or not 0 <= index < 100 for index in (self.row, self.column)):
            raise InputValidationError("Table row and column must be bounded nonnegative indices.")
        if any(type(size) is not int or not 1 <= size <= 100 for size in (self.row_span, self.column_span)):
            raise InputValidationError("Invalid merged-cell extent.")
        if not isinstance(self.text, str) or len(self.text) > 2000 or (self.unit is not None and (not isinstance(self.unit, str) or not self.unit.strip())):
            raise InputValidationError("Invalid table cell text or unit.")
        if type(self.row_header) is not bool or type(self.column_header) is not bool:
            raise InputValidationError("Table header flags must be Boolean.")


def extract_table(cells: tuple[TableCell, ...], crop: CropRef) -> tuple[TableCell, ...]:
    if type(cells) is not tuple or len(cells) > 500 or any(not isinstance(c, TableCell) for c in cells):
        raise OutputValidationError("Expected bounded table cell candidates.")
    seen = set()
    header_rows = set()
    header_columns = {}
    result = []
    for cell in sorted(cells, key=lambda item: (item.row, item.column)):
        covered = {(r, c) for r in range(cell.row, cell.row+cell.row_span)
                   for c in range(cell.column, cell.column+cell.column_span)}
        if seen & covered:
            raise OutputValidationError("Table cells overlap in the logical grid.")
        seen.update(covered)
        row_range=set(range(cell.row,cell.row+cell.row_span))
        column_range=set(range(cell.column,cell.column+cell.column_span))
        if cell.row_header and header_rows & row_range:
            raise OutputValidationError("Competing table header candidates are ambiguous.")
        if cell.row_header:
            header_rows.update(row_range)
        if cell.column_header:
            for column in column_range:
                previous = header_columns.get(column)
                # A later section can reuse a column only after a data row, with a
                # separate row label and a physically distinct, aligned heading.
                if previous and (cell.row <= previous.row + previous.row_span
                                 or cell.row not in header_rows
                                 or previous.box[3] > cell.box[1]
                                 or min(previous.box[2], cell.box[2]) <= max(previous.box[0], cell.box[0])):
                    raise OutputValidationError("Ambiguous column header positions.")
                header_columns[column] = cell
        result.append(replace(cell, box=crop.to_page_box(cell.box)))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class FigureCandidate:
    description: str
    labels: tuple[str, ...] = ()
    axes: tuple[str, ...] = ()
    series: tuple[tuple[str, str], ...] = ()
    arrows: tuple[tuple[str, str], ...] = ()
    cells: tuple[TableCell, ...] = ()
    series_units: tuple[tuple[str,str], ...] = ()

    def __post_init__(self):
        if not isinstance(self.description, str) or not self.description.strip() or len(self.description) > 4000:
            raise InputValidationError("Figure candidate requires bounded description.")
        for values in (self.labels, self.axes):
            if type(values) is not tuple or len(values) > 100 or any(not isinstance(v,str) or not v.strip() or len(v)>200 for v in values):
                raise InputValidationError("Invalid figure labels or axes.")
        for pairs in (self.series, self.arrows, self.series_units):
            if type(pairs) is not tuple or len(pairs) > 100 or any(type(p) is not tuple or len(p)!=2 or any(not isinstance(v,str) or not v.strip() or len(v)>200 for v in p) for p in pairs):
                raise InputValidationError("Invalid figure relation.")
        if type(self.cells) is not tuple or len(self.cells)>500 or any(not isinstance(c, TableCell) for c in self.cells):
            raise InputValidationError("Invalid figure table cells.")


def inspect_figure(crop: CropRef, caption: str, nearby_blocks: tuple[str, ...],
                   request: SourceRequest, provider: FigurePort) -> FigureCandidate:
    candidate = provider.inspect(crop, caption, nearby_blocks, request)
    if not isinstance(candidate, FigureCandidate):
        raise OutputValidationError("Figure port must return typed candidates.")
    return replace(candidate, cells=extract_table(candidate.cells, crop))


def link_mentions(regions: tuple[Region, ...]) -> tuple[tuple[int, int], ...]:
    """Find adjacent caption and visual pairs without asserting their semantic relationship."""
    pairs = []
    for i, region in enumerate(regions):
        if region.kind != "caption":
            continue
        matches = [j for j,r in enumerate(regions) if r.kind in ("figure","table")
                   and min(abs(r.box[3]-region.box[1]), abs(region.box[3]-r.box[1])) <= .08
                   and min(r.box[2], region.box[2]) > max(r.box[0], region.box[0])]
        if len(matches)==1:
            pairs.append((i,matches[0]))
    return tuple(pairs)


def reconcile_claims(candidate: FigureCandidate) -> bool:
    """Check internal references after typed crop and geometry validation."""
    if len({label for label, _ in candidate.series}) != len(candidate.series):
        return False
    if any(source not in candidate.labels or target not in candidate.labels for source,target in candidate.arrows):
        return False
    series_labels={label for label,_ in candidate.series}
    if (len({label for label,_ in candidate.series_units})!=len(candidate.series_units)
            or any(label not in series_labels for label,_ in candidate.series_units)):
        return False
    return True


def describe_block(region: Region, candidate: FigureCandidate | None = None, accepted: bool = False) -> str:
    if candidate is not None and accepted:
        axes = ("Axes: " + "; ".join(candidate.axes) + ". ") if candidate.axes else ""
        headers=tuple(dict.fromkeys((cell.text+(f" ({cell.unit})" if cell.unit and f"({cell.unit})" not in cell.text else ""))
                                   for cell in candidate.cells if cell.column_header and cell.text))
        table = ("Table columns: " + "; ".join(headers) + ". ") if headers else ""
        return axes + table + candidate.description
    if region.kind in ("figure", "table", "unknown"):
        return "Visual details unavailable."
    if any(s.review != "accepted" for s in region.spans):
        return "Text reading is uncertain and is withheld."
    text = " ".join(s.text for s in region.spans)
    return parse_equation(text,tuple(g for s in region.spans for g in s.glyphs)).spoken if region.kind == "equation" else text


def _bracket_unit(text: str) -> str | None:
    match = re.search(r"\(([^()]{1,24})\)\s*$", text or "")
    return match.group(1).strip() or None if match else None


def _cell_grid(candidate: FigureCandidate) -> tuple:
    return tuple(sorted((c.row, c.column, " ".join(c.text.split())) for c in candidate.cells))


def _drop_contained_duplicate_tables(blocks: tuple["_Block", ...]) -> tuple["_Block", ...]:
    """A visual crop that encloses another visual region can read the same table twice. When a larger region
    contains a smaller one with an identical cell grid, keep the cells only on the smaller, tighter region and
    keep the larger region as a figure with its own description."""
    result = list(blocks)
    for i, outer in enumerate(blocks):
        if outer.figure is None or not outer.figure.cells:
            continue
        for inner in blocks:
            if (inner is outer or inner.figure is None or not inner.figure.cells
                    or _area(inner.region.box) >= _area(outer.region.box)
                    or _overlap(inner.region.box, outer.region.box) < .9 * _area(inner.region.box)):
                continue
            if _cell_grid(inner.figure) == _cell_grid(outer.figure):
                result[i] = replace(outer, figure=replace(outer.figure, cells=()),
                                    region=replace(outer.region, kind="figure"))
                break
    return tuple(result)


def _figure_evidence(candidate: FigureCandidate) -> str:
    parts = [candidate.description]
    parts.extend("Axis: " + axis for axis in candidate.axes)
    parts.extend("Label: " + label for label in candidate.labels)
    parts.extend(f"Series {label}: {style}" for label,style in candidate.series)
    parts.extend(f"Series {label} unit: {unit}" for label,unit in candidate.series_units)
    parts.extend(f"Arrow: {source} to {target}" for source,target in candidate.arrows)
    return "\n".join(parts)


@dataclass(frozen=True, slots=True)
class _Block:
    page: int
    id: str
    region: Region
    figure: FigureCandidate | None = None
    eligible: bool = False
    meta: PageMeta | None = None


class LivePdfAnalysis:
    """Source adapter that publishes real PDF geometry and validated candidate facts."""

    def __init__(self, store: GraphStore, *, ocr: OCRPort | None = None, vision: FigurePort | None = None,
                 provider_version: str = "none", retry_tag: str = ""):
        self.store = store
        self.ocr = ocr
        self.vision = vision
        self.provider_version = provider_version
        self.retry_tag = retry_tag
        for adapter,method in ((ocr,"extract"),(vision,"inspect")):
            if adapter is not None and not callable(getattr(adapter,method,None)):
                raise InputValidationError(f"Invalid PDF {method} adapter.")
        if (not isinstance(provider_version,str) or not provider_version.strip()
                or not isinstance(retry_tag,str) or len(retry_tag)>128):
            raise InputValidationError("Invalid PDF analysis version identifiers.")
        if (ocr is not None or vision is not None) and provider_version == "none":
            raise InputValidationError("PDF provider version is required when enabling OCR or vision.")

    def _extract_page(self, doc: DocumentRef, number: int, request: SourceRequest,
                      warnings: list[str]) -> tuple[_Block, ...]:
        meta = inspect_page(doc, number, request.config)
        native = extract_spans(doc, meta)
        proposed = []
        initial = detect_regions(native, meta)
        attempted_ocr = 0
        for region in initial:
            if route_ocr(region,native) == "native":
                continue
            # On a page with a native text layer, figures and tables are read structurally by the vision port;
            # OCR fragments of their labels and cells would duplicate that reading and cannot be interpreted in
            # isolation. Image-only pages and unclassified regions still go to OCR.
            if self.vision is not None and meta.native_chars > 0 and region.kind in ("figure", "table"):
                continue
            if self.ocr is None:
                warnings.append(f"Page {number}: region needs OCR.")
                continue
            if attempted_ocr >= MAX_PROVIDER_REGIONS:
                warnings.append(f"Page {number}: OCR region budget exceeded.")
                break
            attempted_ocr += 1
            try:
                crop = render_region(doc, meta, region.box)
                proposed.extend(ocr_region(crop, request, self.ocr))
            except ConfigurationError:
                raise
            except Exception as exc:
                warnings.append(f"Page {number}: OCR unavailable ({type(exc).__name__}).")
        reconciled = merge_spans(native, tuple(proposed))
        if any(span.review=="disputed" for span in reconciled):
            warnings.append(f"Page {number}: competing text readings withheld.")
        if any(span.review=="proposed" for span in reconciled):
            warnings.append(f"Page {number}: Uncertain OCR text withheld.")
        if sum(len(span.text) for span in reconciled) > request.config.max_page_chars:
            raise InputValidationError("Reconciled PDF text exceeds configured page budget.")
        regions = order_blocks(detect_regions(reconciled, meta))
        captions = {visual: " ".join(s.text for s in regions[caption].spans)
                    for caption,visual in link_mentions(regions)}
        blocks = []
        attempted_vision = 0
        for i, region in enumerate(regions):
            candidate, eligible = None, False
            if region.kind in ("figure","table","unknown") and self.vision is not None and attempted_vision < MAX_PROVIDER_REGIONS:
                attempted_vision += 1
                try:
                    crop = render_region(doc, meta, region.box)
                    candidate = inspect_figure(crop, captions.get(i,""), tuple(s.text for s in reconciled)[:128],
                                               request, self.vision)
                    eligible = reconcile_claims(candidate)
                    if not eligible:
                        warnings.append(f"Page {number}: visual claims inconsistent.")
                    # The structured reading, not grid-like layout, decides the visual type: a plot's grid lines
                    # can look like table rules, and a table has no curves or arrows.
                    if candidate.cells:
                        region = replace(region, kind="table")
                    elif candidate.series or candidate.arrows:
                        region = replace(region, kind="figure")
                except ConfigurationError:
                    raise
                except Exception as exc:
                    warnings.append(f"Page {number}: visual extraction unavailable ({type(exc).__name__}).")
                    candidate, eligible = None, False
            elif region.kind in ("figure","table","unknown"):
                warnings.append(f"Page {number}: visual description unavailable.")
            blocks.append(_Block(number, f"p{number}_b{i+1}", region, candidate, eligible, meta))
        return _drop_contained_duplicate_tables(tuple(blocks))

    def analyze_pdf(self, data: bytes, request: SourceRequest, progress: ProgressCallback) -> Lesson:
        """Analyse bounded, authorised source bytes and publish graph+manifest atomically."""
        ctx, config = request.context, request.config
        ctx.require_lesson(request.lesson_id, ctx.owner_scope)
        progress("read_pdf")
        doc = read_pdf(data, config)
        spec = RevisionSpec(doc.digest, "pdf", "live", ctx.language, config.analysis_version,
                            f"{VERSION}:chars={config.max_page_chars}",
                            f"{self.provider_version}:{config.pdf_model or 'none'}",
                            f"automatic-pdf-v2:retry={self.retry_tag}", VERSION, page_count=doc.page_count)
        build = self.store.begin_revision(ctx, request.lesson_id, spec)
        if build.reused:
            snapshot = self.store.snapshot(ctx, GraphRef(build.scope))
            if snapshot.manifest is None or snapshot.manifest.lesson is None:
                raise OutputValidationError("Reused PDF revision lacks its published lesson.")
            return snapshot.manifest.lesson
        try:
            pages, warnings = [], []
            for number in range(1,doc.page_count+1):
                progress("inspect_page")
                try:
                    pages.append(self._extract_page(doc, number, request, warnings))
                except (pdfium.PdfiumError, InputValidationError) as exc:
                    warnings.append(f"Page {number}: extraction failed ({type(exc).__name__}); retry required.")
                    pages.append((_Block(number, f"p{number}_unavailable", Region("unknown", FULL_PAGE)),))
            progress("build_pdf_graph")
            lesson = assemble_document(tuple(pages), tuple(dict.fromkeys(warnings)), self.store, build, request,
                                       self.provider_version,"automatic-pdf-v2")
            validate_live_lesson(lesson, request, "pdf")
            report = self.store.validate_graph(ctx, build)
            progress("publish_revision")
            self.store.publish_revision(ctx, build, report)
            return lesson
        except BaseException as exc:
            try:
                self.store.fail_revision(ctx, build)
            except Exception as cleanup:
                exc.add_note(f"PDF build cleanup failed: {type(cleanup).__name__}")
            raise


def assemble_document(pages: tuple[tuple[_Block, ...], ...], warnings: tuple[str, ...],
                      store: GraphStore, build, request: SourceRequest,
                      provider_version: str = "none", validation_version: str = "none") -> Lesson:
    """Publish navigable PDF records and evidence-linked graph facts from bounded page results."""
    ctx, scope = request.context, build.scope
    notices=list(warnings)
    result_pages, visuals, items, chunks = [], [], [], []
    total, validated = 0, 0

    def node(kind, anchor, name, parent=None, item=None, visual=None, attrs=None):
        return store.add_node(ctx, build, mint_node(scope, kind, anchor, attrs or {},
                                                   name=name, parent_id=parent.id if parent else None,
                                                   item_id=item, visual_id=visual))

    def evidence(block, suffix, raw, box, method, review):
        eid = f"{block.id}_{suffix}"
        version=VERSION if method in ("native","layout_geometry") else provider_version
        value = Evidence(eid, PdfLocation(block.page,block.id,box),scope.revision,method,version,
                         "proposed",raw_text=raw)
        store.add_evidence(ctx,build,value)
        if review != "proposed":
            store.set_evidence_state(ctx,build,eid,review,
                                  "pdfium_native" if method=="native" else validation_version)
        return eid

    def relation(subject, predicate, ids, *, target=None, literal=None, validated=False, conditions=(), qualifiers=()):
        if not ids:
            return
        edge = make_edge(scope,subject,predicate,object_node=target,literal=literal,polarity=True,
                         condition_ids=tuple(conditions),qualifiers=tuple(qualifiers),
                         evidence=tuple(ClaimEvidence(eid) for eid in ids),extraction_version=VERSION)
        store.add_claim(ctx,build,edge)
        if validated:
            store.set_claim_state(ctx,build,edge.id,"accepted","automatic-pdf-v2")

    root = node("document","document","PDF document")
    prior_captions = {}
    for page_blocks in pages:
        page_num = page_blocks[0].page
        meta=page_blocks[0].meta
        attrs={"physical_page":page_num}
        if meta is not None:
            attrs.update({"width":meta.width,"height":meta.height,"rotation":meta.rotation,"native_bounds":meta.bounds})
        page_node = node("page", f"page_{page_num}", f"Page {page_num}", root, attrs=attrs)
        rendered, page_graph, page_ids = [], [], []
        expressions = {}
        for block in page_blocks:
            total += 1
            region = block.region
            ids, accepted_ids = [], []
            for i,span in enumerate(region.spans):
                eid = evidence(block,f"span_{i}",span.text,span.box,span.method,span.review)
                ids.append(eid)
                if span.review=="accepted":
                    accepted_ids.append(eid)
            text = "\n".join(s.text for s in region.spans if s.review=="accepted") or None
            is_visual = region.kind in ("figure","table","unknown")
            visual_id = f"visual_{block.id}" if is_visual else None
            if block.figure:
                eid = evidence(block,"figure",_figure_evidence(block.figure),region.box,"ai_vision",
                               "accepted" if block.eligible else "proposed")
                ids.append(eid)
                if block.eligible:
                    accepted_ids.append(eid)
            if not ids and is_visual:
                ids.append(evidence(block,"unavailable","Visual reading unavailable.",region.box,"layout_geometry","proposed"))
            if accepted_ids:
                validated += 1
            description = describe_block(region,block.figure,block.eligible)
            if is_visual:
                visuals.append(Visual(visual_id,region.kind,"automatic" if block.eligible else "unclear",
                                      tuple(accepted_ids if block.eligible else ids)))
            rendered.append(PdfBlock(block.id,region.kind,tuple(ids),text,description,visual_id))
            items.append(ManifestItem(block.id,PdfLocation(page_num,block.id,region.box),visual_id))
            graph_kind = region.kind if region.kind in ("caption","figure","table","footnote","equation") else "block"
            if region.kind == "unknown":
                graph_kind = "figure"
            name = (text or description)[:200]
            attrs={"bbox":region.box,"spans":[{key:value for key,value in asdict(s).items() if key!="glyphs"}
                                             for s in region.spans]}
            if region.kind=="equation":
                attrs["glyphs"]=[asdict(g) for s in region.spans for g in s.glyphs]
            graph_node = node(graph_kind,block.id,name,page_node,block.id,visual_id,attrs)
            page_graph.append(graph_node)
            page_ids.append(tuple(accepted_ids))
            relation(page_node,"CONTAINS",tuple(accepted_ids),target=graph_node,validated=True)
            if text and accepted_ids:
                # Paragraphs span several lines: search the flattened text and stop at the end of the sentence.
                exception=re.search(r"(?i)\bexcept when\s+(.+?)(?:[.;](?:\s|$)|$)"," ".join(text.split()))
                if exception:
                    condition=node("condition",block.id+"_exception",exception.group(1),graph_node,block.id,
                                   attrs={"raw_condition":exception.group(1)})
                    relation(graph_node,"EXCEPT_WHEN",tuple(accepted_ids),target=condition,validated=True)
            if region.kind == "equation" and text and accepted_ids and len(accepted_ids)==len(region.spans):
                eq = parse_equation(text,tuple(g for s in region.spans for g in s.glyphs))
                relation(graph_node,"EXPRESSION",tuple(accepted_ids),literal=eq.normalized,validated=True)
                if eq.coefficients is not None:
                    for suffix,value in zip(("A","H","K"),eq.coefficients):
                        relation(graph_node,"COEFFICIENT_"+suffix,tuple(accepted_ids),literal=value,validated=True)
                    symbol = re.match(r"([A-Za-z][A-Za-z0-9_]*)\(x\)\s*=",text)
                    if symbol:
                        expressions.setdefault(symbol.group(1),[]).append((graph_node,tuple(accepted_ids)))
                        # The equation is referred to by its symbol ("r") or call form ("r(x)"), not its full text.
                        store.add_alias(ctx,build,Alias(graph_node.id,symbol.group(1)))
                        store.add_alias(ctx,build,Alias(graph_node.id,symbol.group(1)+"(x)"))
            if accepted_ids:
                chunks.append(SearchChunk(block.id,text or description,(),(block.id,),(graph_node.id,),
                                          tuple(accepted_ids)))
        footnotes = {}
        for i,block in enumerate(page_blocks):
            note = " ".join(span.text for span in block.region.spans if span.review=="accepted")
            lead = re.match(r"\s*([*†‡§]+)\s*(.+)", note) if block.region.kind=="footnote" else None
            if lead and page_ids[i]:
                footnotes.setdefault(lead.group(1), (lead.group(2).strip(), page_ids[i]))
        for i,block in enumerate(page_blocks):
            candidate = block.figure
            if not candidate or not block.eligible:
                continue
            graph_node, source_ids = page_graph[i], page_ids[i]
            visual_id = f"visual_{block.id}"
            if graph_node.kind=="figure":
                for j,(label,style) in enumerate(candidate.series):
                    logical_id=f"{block.id}_curve_{j+1}"
                    logical_visual=f"visual_{logical_id}"
                    logical=_Block(block.page,logical_id,block.region)
                    style_text=f"Series {label}: {style} curve in shared figure."
                    style_evidence=evidence(logical,"style",style_text,block.region.box,"ai_vision","accepted")
                    rendered.append(PdfBlock(logical_id,"figure",(style_evidence,),description=style_text,visual_id=logical_visual))
                    visuals.append(Visual(logical_visual,"curve","automatic",(style_evidence,)))
                    items.append(ManifestItem(logical_id,PdfLocation(page_num,logical_id,block.region.box),logical_visual))
                    total += 1
                    validated += 1
                    curve = node("curve",logical_id,label,graph_node,logical_id,logical_visual,
                                 {"logical_anchor":True,"shared_figure":block.id,"bbox":block.region.box})
                    style_node = node("label",f"{block.id}_style_{j}",style,curve)
                    store.add_alias(ctx,build,Alias(curve.id,label))
                    bare = re.sub(r"\s*\(\s*[A-Za-z]\s*\)$","",label)
                    if bare and bare != label:
                        store.add_alias(ctx,build,Alias(curve.id,bare))  # "p(x)" is also referred to as "p"
                    store.add_alias(ctx,build,Alias(curve.id,style+" curve"))
                    curve_ids=source_ids+(style_evidence,)
                    relation(graph_node,"HAS_SERIES",curve_ids,target=curve,validated=True)
                    relation(curve,"HAS_STYLE",(style_evidence,),target=style_node,validated=True)
                    chunks.append(SearchChunk(logical_id,style_text,(),(logical_id,),(curve.id,style_node.id),(style_evidence,)))
                    # A legend may print the function name with its argument ("p(x)") while the equation
                    # defines the symbol "p": match either form, never a different symbol.
                    symbol_label = re.sub(r"\s*\(\s*[A-Za-z]\s*\)$","",label)
                    matching = expressions.get(label,[]) or expressions.get(symbol_label,[])
                    if len(matching)==1:
                        equation, eq_ids = matching[0]
                        relation(curve,"DEFINED_BY",curve_ids+eq_ids,target=equation,validated=True)
                        units=dict(candidate.series_units)
                        if label in units:
                            unit=node("unit",f"{block.id}_unit_{j}",units[label],curve)
                            relation(curve,"HAS_UNIT",curve_ids,target=unit,validated=True)
                components = {}
                for j,label in enumerate(dict.fromkeys(candidate.labels)):
                    # Diagram boxes often carry a title line plus explanation; learners name the title.
                    title = label.split("\n")[0].strip() or label
                    components[label] = node("diagram_component",f"{block.id}_component_{j}",title,graph_node,block.id,visual_id)
                    flat = " ".join(label.split())
                    if flat != title:
                        store.add_alias(ctx,build,Alias(components[label].id,flat))
                    relation(graph_node,"CONTAINS",source_ids,target=components[label],validated=True)
                for source,target in candidate.arrows:
                    relation(components[source],"FLOWS_TO",source_ids,target=components[target],validated=True)
            elif graph_node.kind=="table":
                # A header that prints its unit in brackets ("Height (m)") states that unit even if the reader
                # left the unit field empty; derive it from the validated header text, never from knowledge.
                candidate = replace(candidate, cells=tuple(
                    replace(cell, unit=_bracket_unit(cell.text)) if cell.column_header and not cell.unit and _bracket_unit(cell.text)
                    else cell for cell in candidate.cells))
                rows,columns = {},{}
                row_headers={row:cell for cell in candidate.cells if cell.row_header
                             for row in range(cell.row,cell.row+cell.row_span)}
                # Apply headings in reading order. A later section must never
                # rename an earlier column or supply units for earlier cells.
                column_headers = {}
                for cell in candidate.cells:
                    if cell.column_header:
                        for col in range(cell.column, cell.column + cell.column_span):
                            column_headers[col] = cell
                            columns.pop(col, None)
                    heading = column_headers.get(cell.column)
                    inherited_unit = heading.unit if heading else None
                    column_anchor = f"{cell.column}_{heading.row if heading else 'plain'}"
                    conflict=bool(cell.unit and inherited_unit and cell.unit!=inherited_unit)
                    if conflict:
                        notices.append(f"Page {page_num}: conflicting table units withheld.")
                    raw_cell=cell.text or "[blank cell]"
                    if cell.unit:
                        raw_cell += f" (unit: {cell.unit})"
                    eid = evidence(block,f"cell_{cell.row}_{cell.column}",raw_cell,cell.box,
                                   "ai_table","disputed" if conflict else "accepted")
                    if cell.row not in rows:
                        header=row_headers.get(cell.row)
                        rows[cell.row] = node("row",f"{block.id}_row_{cell.row}",header.text if header and header.text else f"Row {cell.row+1}",graph_node)
                        if header is None and not cell.column_header and cell.text.strip():
                            # Without explicit row headers, the first column is the row key ("Time 2 s" row).
                            store.add_alias(ctx,build,Alias(rows[cell.row].id,cell.text.strip()))
                        relation(graph_node,"CONTAINS",(eid,),target=rows[cell.row],validated=not conflict)
                    if cell.column not in columns:
                        header=column_headers.get(cell.column)
                        columns[cell.column] = node("column",f"{block.id}_column_{column_anchor}",header.text if header and header.text else f"Column {cell.column+1}",graph_node)
                        if header and header.text:
                            bare_header = re.sub(r"\s*\([^)]*\)\s*$","",header.text).strip()
                            if bare_header and bare_header != header.text:
                                store.add_alias(ctx,build,Alias(columns[cell.column].id,bare_header))  # "Height (m)" -> "Height"
                        relation(graph_node,"CONTAINS",(eid,),target=columns[cell.column],validated=not conflict)
                        if header and header.unit:
                            header_id=f"{block.id}_cell_{header.row}_{header.column}"
                            # Cell evidence may follow its covered columns, but sorted table rows put headers first.
                            if header_id==eid or (header.row,header.column)<(cell.row,cell.column):
                                unit=node("unit",f"{block.id}_column_unit_{column_anchor}",header.unit,columns[cell.column])
                                relation(columns[cell.column],"HAS_UNIT",(header_id,),target=unit,validated=True)
                    cell_node = node("cell",f"{block.id}_cell_{cell.row}_{cell.column}",cell.text or "Blank cell",
                                     rows[cell.row],block.id,visual_id,{"row_span":cell.row_span,"column_span":cell.column_span,
                                                                  "raw_text":cell.text,"unit":cell.unit,"unit_conflict":conflict})
                    relation(rows[cell.row],"CONTAINS",(eid,),target=cell_node,validated=not conflict)
                    relation(cell_node,"HAS_COLUMN_HEADER",(eid,),target=columns[cell.column],validated=not conflict)
                    relation(cell_node,"HAS_ROW_HEADER",(eid,),target=rows[cell.row],validated=not conflict)
                    if cell.unit and cell.unit!=inherited_unit:
                        unit=node("unit",f"{block.id}_unit_{cell.row}_{cell.column}",cell.unit,cell_node)
                        relation(cell_node,"HAS_UNIT",(eid,),target=unit,validated=not conflict)
                    if cell.text:
                        value=cell.text
                        value_ids,conditions,notes=(eid,),(),()
                        marked=re.fullmatch(r"\s*([+\-−]?\d*\.?\d+)\s*([*†‡§]+)\s*",cell.text)
                        if marked:
                            # "0*" is the number 0 qualified by the footnote marked "*" (design §6 QUALIFIES).
                            value=marked.group(1)
                            note=footnotes.get(marked.group(2))
                            if note is not None:
                                note_text,note_ids=note
                                condition=node("condition",f"{block.id}_note_{cell.row}_{cell.column}",note_text[:200],cell_node,block.id)
                                conditions,value_ids=(condition.id,),(eid,)+note_ids
                            else:
                                notes=(f"marked {marked.group(2)}; matching footnote not found",)
                        if cell.unit or inherited_unit:
                            try:
                                numeric=parse_decimal(value)
                                if not (cell.unit and inherited_unit and cell.unit!=inherited_unit):
                                    value=int(numeric) if numeric==numeric.to_integral_value() else float(numeric)
                            except PipelineError:
                                pass
                        relation(cell_node,"VALUE",value_ids,literal=value,validated=not conflict,
                                 conditions=conditions,qualifiers=notes)
                    if not conflict:
                        chunks.append(SearchChunk(eid,cell.text or "[blank cell]",(),(block.id,),(cell_node.id,),(eid,)))
        for i,j in link_mentions(tuple(b.region for b in page_blocks)):
            combined=tuple(dict.fromkeys(page_ids[i]+page_ids[j]))
            if combined:
                relation(page_graph[i],"CAPTION_OF",combined,target=page_graph[j],validated=False)
        # Explicit continued figure/table captions can propose a cross-page relationship,
        # retaining both exact source texts and keeping duplicate labels ambiguous.
        page_captions={}
        for i,block in enumerate(page_blocks):
            if block.region.kind!="caption" or not page_ids[i]:
                continue
            text=" ".join(s.text for s in block.region.spans)
            match=re.match(r"(?i)^(fig(?:ure)?\.?|table)\s+(\d+)[.:\s]",text+" ")
            if match:
                key=("table" if match[1].lower()=="table" else "figure",match[2])
                if "continued" in text.casefold() and len(prior_captions.get(key,()))==1:
                    prior, prior_ids=prior_captions[key][0]
                    relation(prior,"CONTINUES_ON",prior_ids+page_ids[i],target=page_graph[i],validated=False)
                page_captions.setdefault(key,[]).append((page_graph[i],page_ids[i]))
        prior_captions=page_captions
        for i in range(len(page_graph)-1):
            if page_graph[i].kind!="equation" and page_graph[i+1].kind!="equation":
                ids=tuple(dict.fromkeys(page_ids[i]+page_ids[i+1]))
                if ids:
                    relation(page_graph[i],"READING_ORDER",ids,target=page_graph[i+1],validated=True)
        flattened=tuple(dict.fromkeys(eid for ids in page_ids for eid in ids))
        relation(root,"CONTAINS",flattened,target=page_node,validated=True)
        result_pages.append(PdfPage(page_num,tuple(rendered)))
    coverage=validated/total if total else 0.
    warnings=tuple(dict.fromkeys(notices))
    lesson=Lesson(lesson_id=request.lesson_id,owner_scope=ctx.owner_scope,revision=scope.revision,
                  graph_revision=scope.revision,analysis_version=request.config.analysis_version,
                  language=ctx.language,source_type="pdf",visuals=tuple(visuals),
                  capabilities=("native_pdf","geometry","graph","validated_evidence"),
                  warnings=warnings,coverage=coverage,pages=tuple(result_pages))
    store.set_manifest(ctx,build,GraphManifest(tuple(items),coverage,warnings,lesson=lesson))
    store.index_chunks(ctx,build,tuple(chunks))
    return lesson
