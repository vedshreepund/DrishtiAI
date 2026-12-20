"""Gemini vision adapters for PDF regions: OCR (OCRPort) and figure/table/equation reading (FigurePort).

Design §4 ocr_region and inspect_figure. Only rendered crops of the authorised PDF and nearby page
text are sent. The graph builder validates typed proposals before use.

Boxes: Gemini returns box_2d as [ymin, xmin, ymax, xmax] on a 0-1000 grid relative to the crop.
These are model estimates, not measured glyph geometry; they are validated, converted to the
pipeline's [left, top, right, bottom] 0-1 crop convention and labelled by the provider version.
"""

from __future__ import annotations

import json
import logging
import time
from hashlib import sha256
from pathlib import Path
from dataclasses import dataclass

from ..errors import ConfigurationError, OutputValidationError, ProviderError
from ..live.pdf import CropRef, FigureCandidate, Span, TableCell
from ..ports import SourceRequest
from .credentials import require_secret
from .png import encode_rgb_png

logger = logging.getLogger("pipeline.adapters.gemini_vision")
_TRANSIENT = {429, 500, 502, 503, 504}
# No length or range constraints in response schemas: Gemini rejects schemas whose constraint automaton
# has "too many states". All bounds are enforced in code after parsing (crop_box, slicing, TableCell).
_BOX = {"type": "array", "items": {"type": "integer"}}

OCR_INSTRUCTION = """You transcribe the text visible in one cropped region of a document page.
Return every line of text exactly as printed, top to bottom, left to right, with its box.
Rules:
- Copy characters exactly. Keep minus signs, decimal points, brackets and variable names.
- Write superscript exponents with ^ (x^2), subscripts with _ (x_1). Use the Unicode minus only if printed.
- Plain text only: never use LaTeX commands such as \\frac or \\rightarrow. Write symbols as Unicode
  (→, °, λ, ±) and fractions inline, e.g. 0.0591/n.
- Never correct, complete or guess text from subject knowledge. If part of a line is unreadable,
  write [?] for that part.
- box_2d is [ymin, xmin, ymax, xmax] on a 0-1000 grid relative to this crop.
- If the crop contains no readable text, return an empty list."""

OCR_SCHEMA = {"type": "object", "properties": {"lines": {"type": "array", "items": {
    "type": "object", "properties": {"text": {"type": "string"}, "box_2d": _BOX}, "required": ["text", "box_2d"]}}},
    "required": ["lines"]}

FIGURE_INSTRUCTION = """You read one cropped visual region of a document page: a graph, chart, table or diagram.
Report only what is visibly in the crop. Nearby page text is given for context (for example to know which
symbols exist); never copy a fact from it unless the same text is visible in the crop.
Rules:
- description: 1-3 plain sentences a blind student could use. State what kind of visual it is and its key
  visible content. Do not compute values that are not printed.
- labels: visible text labels (curve names, component names, legend entries), copied exactly.
- axes: one entry per visible axis, e.g. "x axis: time (s), 0 to 10". Include units only if printed.
- series: for a graph, one entry per curve/line with its visible label and line style
  (solid, dashed, dotted, or a colour word). Only include a curve whose label is visible in the crop or legend.
- series_units: the unit of each series' y value when printed (axis title, legend or label). If the visual is a
  pure mathematical plot with no unit printed anywhere, give "unitless" for each series. Never infer a physical
  unit that is not printed.
- arrows: directed connections in a diagram as source and target labels; both must appear in labels.
- cells: for a table, every cell with 0-based row and column, exact text ("" for blank), header flags,
  spans for merged cells, and box_2d. unit: only if printed in that cell or its header; when a header prints
  its unit in brackets, e.g. "Time (s)", keep the full header text and also set that header cell's unit to "s".
- If something is unreadable, leave it out and say so in the description. Never fill it in from knowledge.
- box_2d is [ymin, xmin, ymax, xmax] on a 0-1000 grid relative to this crop."""

_PAIR = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a", "b"]}
FIGURE_SCHEMA = {"type": "object", "properties": {
    "description": {"type": "string"},
    "labels": {"type": "array", "items": {"type": "string"}},
    "axes": {"type": "array", "items": {"type": "string"}},
    "series": {"type": "array", "items": {"type": "object", "properties": {
        "label": {"type": "string"}, "style": {"type": "string"}}, "required": ["label", "style"]}},
    "series_units": {"type": "array", "items": {"type": "object", "properties": {
        "label": {"type": "string"}, "unit": {"type": "string"}}, "required": ["label", "unit"]}},
    "arrows": {"type": "array", "items": {"type": "object", "properties": {
        "source": {"type": "string"}, "target": {"type": "string"}}, "required": ["source", "target"]}},
    "cells": {"type": "array", "items": {"type": "object", "properties": {
        "row": {"type": "integer"}, "column": {"type": "integer"}, "text": {"type": "string"},
        "row_span": {"type": "integer"}, "column_span": {"type": "integer"}, "unit": {"type": "string"},
        "row_header": {"type": "boolean"}, "column_header": {"type": "boolean"}, "box_2d": _BOX},
        "required": ["row", "column", "text", "row_header", "column_header", "box_2d"]}},
}, "required": ["description", "labels", "axes", "series", "series_units", "arrows", "cells"]}


@dataclass(frozen=True, slots=True)
class VisionCallRecord:
    """Operational metadata only: no image, text or model output."""

    kind: str
    model: str
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    attempts: int
    ok: bool


def crop_box(box_2d: object) -> tuple[float, float, float, float]:
    """Convert Gemini [ymin, xmin, ymax, xmax] (0-1000) into a validated [left, top, right, bottom] crop box."""
    if not isinstance(box_2d, (list, tuple)) or len(box_2d) != 4 or any(type(v) not in (int, float) for v in box_2d):
        raise OutputValidationError("Vision model returned an invalid box.")
    ymin, xmin, ymax, xmax = (min(1000.0, max(0.0, float(v))) / 1000.0 for v in box_2d)
    if xmax <= xmin or ymax <= ymin:
        raise OutputValidationError("Vision model returned a degenerate box.")
    return (xmin, ymin, xmax, ymax)


def _clean(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


class GeminiPdfVision:
    """OCRPort and FigurePort backed by a Gemini vision model."""

    def __init__(self, model: str, *, api_key: str | None = None, client: object | None = None,
                 timeout_seconds: int = 60, max_calls: int = 200, cache_only: bool = False, cache_dir: str | Path | None = None) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ConfigurationError("Set DRISHTIAI_PDF_MODEL to a Gemini vision model identifier.")
        if type(max_calls) is not int or max_calls <= 0:
            raise ConfigurationError("max_calls must be a positive integer.")
        self.model = model.strip()
        self.max_calls = max_calls
        self.calls: list[VisionCallRecord] = []
        self.errors: list[str] = []  # provider error status/messages (no image or document text)
        self.skipped_lines = 0  # OCR lines dropped because their box or text failed validation
        # Cache successful readings by version and crop.
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.cache_hits = 0
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_only = cache_only
        if cache_only:
            return
        if client is None:
            key = api_key or require_secret("GEMINI_API_KEY")
            try:
                from google import genai
            except ImportError as exc:
                raise ConfigurationError("Install google-genai to use the Gemini vision adapter.") from exc
            client = genai.Client(api_key=key, http_options={"timeout": timeout_seconds * 1000})
        if not callable(getattr(getattr(client, "models", None), "generate_content", None)):
            raise ConfigurationError("Gemini client must expose models.generate_content.")
        self._client = client

    @property
    def version(self) -> str:
        """Provider version recorded on every evidence item this adapter produces."""
        # Any prompt or schema change must invalidate cached analyses (design §10 failure policy).
        recipe = json.dumps([OCR_INSTRUCTION, OCR_SCHEMA, FIGURE_INSTRUCTION, FIGURE_SCHEMA], sort_keys=True)
        return f"gemini-vision-{sha256(recipe.encode()).hexdigest()[:10]}:{self.model}"

    def _cache_path(self, kind: str, crop: CropRef, text: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = sha256(json.dumps([self.version, kind, text, crop.page, list(crop.box), crop.width, crop.height,
                                    crop.stride]).encode())
        digest.update(sha256(crop.pixels).digest())
        return self.cache_dir / f"{kind}-{digest.hexdigest()[:32]}.json"

    def _request(self, kind: str, crop: CropRef, text: str, instruction: str, schema: dict) -> dict:
        cached = self._cache_path(kind, crop, text)
        if cached is not None and cached.is_file():
            payload = json.loads(cached.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                self.cache_hits += 1
                return payload
        if self.cache_only:
            raise ConfigurationError("Missing cached lesson reading.")
        if len(self.calls) >= self.max_calls:
            raise ProviderError("Vision adapter call budget for this process is exhausted.")
        image = encode_rgb_png(crop.width, crop.height, crop.stride, crop.pixels)
        try:
            from google.genai import types
            contents = [types.Part.from_bytes(data=image, mime_type="image/png"), text]
        except ImportError:  # fake clients in provider-independent tests
            contents = [{"role": "user", "parts": [{"inline_data": {"mime_type": "image/png", "data": image}}, {"text": text}]}]
        config = {"system_instruction": instruction, "response_mime_type": "application/json",
                  "response_json_schema": schema, "temperature": 0, "max_output_tokens": 8192}
        started, attempts, response = time.monotonic(), 0, None
        try:
            while True:
                attempts += 1
                try:
                    response = self._client.models.generate_content(model=self.model, contents=contents, config=config)
                    break
                except Exception as exc:
                    status = getattr(exc, "code", None)
                    self.errors.append(f"{kind}: {type(exc).__name__} {status} {getattr(exc, 'status', '')} "
                                       f"{str(getattr(exc, 'message', '') or '')[:300]}".strip())
                    if attempts == 1 and status in _TRANSIENT:
                        time.sleep(1.0)
                        continue
                    if status in (401, 403):
                        raise ProviderError("Gemini rejected the API key or model access.") from exc
                    if "timeout" in type(exc).__name__.lower():
                        raise TimeoutError("Gemini vision request timed out.") from exc
                    raise
            try:
                payload = json.loads(response.text or "")
            except (TypeError, ValueError) as exc:
                raise OutputValidationError("Vision model returned malformed JSON.") from exc
            if not isinstance(payload, dict):
                raise OutputValidationError("Vision model returned a non-object result.")
            if cached is not None:  # only successful, parseable readings are stored; failures are always retried
                cached.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            return payload
        finally:
            usage = getattr(response, "usage_metadata", None)
            self.calls.append(VisionCallRecord(kind, self.model, int((time.monotonic() - started) * 1000),
                                               getattr(usage, "prompt_token_count", None),
                                               None if usage is None else (getattr(usage, "candidates_token_count", None) or 0)
                                               + (getattr(usage, "thoughts_token_count", None) or 0),
                                               attempts, response is not None))
            logger.info("vision kind=%s model=%s attempts=%d ok=%s", kind, self.model, attempts, response is not None)

    def extract(self, crop: CropRef, request: SourceRequest) -> tuple[Span, ...]:
        """OCRPort: transcribe crop lines as proposed spans in crop coordinates."""
        payload = self._request("ocr", crop, "Transcribe this region.", OCR_INSTRUCTION, OCR_SCHEMA)
        lines = payload.get("lines")
        if not isinstance(lines, list):
            raise OutputValidationError("OCR result has no line list.")
        spans = []
        for line in lines[:128]:
            text = _clean(line.get("text") if isinstance(line, dict) else None)
            if not text:
                continue
            try:
                spans.append(Span(text, crop_box(line.get("box_2d")), method="ocr", review="proposed"))
            except Exception:  # one malformed line must not discard the rest of the page
                self.skipped_lines += 1
                logger.warning("vision ocr skipped a line with an invalid box or text")
        return tuple(spans)

    def inspect(self, crop: CropRef, caption: str, nearby_text: tuple[str, ...], request: SourceRequest) -> FigureCandidate:
        """FigurePort: read a visual region into a typed FigureCandidate."""
        context = {"caption": caption or None, "nearby_page_text": list(nearby_text[:128])}
        payload = self._request("figure", crop, "Read this visual region. Context: " + json.dumps(context, ensure_ascii=False),
                                FIGURE_INSTRUCTION, FIGURE_SCHEMA)
        description = _clean(payload.get("description"))
        if not description:
            raise OutputValidationError("Missing visual description.")
        labels = tuple(dict.fromkeys(v for v in map(_clean, (payload.get("labels") or [])[:100]) if v))
        axes = tuple(v for v in map(_clean, (payload.get("axes") or [])[:10]) if v)
        series = tuple((_clean(item.get("label")), _clean(item.get("style"))) for item in (payload.get("series") or [])[:50]
                       if isinstance(item, dict) and _clean(item.get("label")) and _clean(item.get("style")))
        units = tuple((_clean(item.get("label")), _clean(item.get("unit"))) for item in (payload.get("series_units") or [])[:50]
                      if isinstance(item, dict) and _clean(item.get("label")) and _clean(item.get("unit")))
        arrows = tuple((_clean(item.get("source")), _clean(item.get("target"))) for item in (payload.get("arrows") or [])[:100]
                       if isinstance(item, dict) and _clean(item.get("source")) and _clean(item.get("target")))
        cells = []
        for item in (payload.get("cells") or [])[:500]:
            if not isinstance(item, dict):
                raise OutputValidationError("Vision model returned an invalid table cell.")
            cells.append(TableCell(int(item.get("row", -1)), int(item.get("column", -1)), crop_box(item.get("box_2d")),
                                   item.get("text") if isinstance(item.get("text"), str) else "",
                                   int(item.get("row_span") or 1), int(item.get("column_span") or 1),
                                   _clean(item.get("unit")) or None, bool(item.get("row_header")),
                                   bool(item.get("column_header"))))
        return FigureCandidate(description, labels, axes, series, arrows, tuple(cells), units)
