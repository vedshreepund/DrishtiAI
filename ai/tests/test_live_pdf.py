import io
from dataclasses import replace
from contextlib import closing
from pathlib import Path
import unittest
from unittest.mock import Mock

import pypdfium2 as pdfium

from pipeline import Pipeline
from pipeline.config import PipelineConfig
from pipeline.contracts import Focus, PdfLocation, RequestContext
from pipeline.errors import AccessDeniedError, InputValidationError, OutputValidationError
from pipeline.graph.access import LiveGraphAccess
from pipeline.graph.store import SQLiteGraphStore
from pipeline.live.pdf import (
    CropRef, FigureCandidate, Glyph, LivePdfAnalysis, PageMeta, Region, Span, TableCell,
    describe_block, detect_regions, extract_spans, extract_table, inspect_figure, inspect_page,
    link_mentions, merge_spans, ocr_region, order_blocks, parse_equation, read_pdf,
    reconcile_claims, render_region, route_ocr,
)
from pipeline.ports import LivePorts, SourceRequest
from pipeline.reasoning.engine import ReasoningEngine
from pipeline.reasoning.intent import RuleIntentProvider

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "curves.pdf"


def image_pdf():
    """Generate a bounded image-only PDF without OCR or an external dependency."""
    output = io.BytesIO()
    with pdfium.PdfDocument.new() as doc, closing(doc.new_page(100,100)) as page:
        with closing(pdfium.PdfBitmap.new_native(10,10,pdfium.raw.FPDFBitmap_BGR)) as bmp:
            bmp.fill_rect((255,255,255,255),0,0,10,10)
            bmp.fill_rect((0,0,0,255),1,1,8,8)
            image = pdfium.PdfImage.new(doc)
            image.set_bitmap(bmp)
            image.set_matrix(pdfium.PdfMatrix(90,0,0,90,5,5))
            page.insert_obj(image)
            page.gen_content()
            doc.save(output)
    return output.getvalue()


def text_pdf(pages):
    """Create a small deterministic PDF containing independently specified native page strings."""
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"",b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids=[]
    for lines in pages:
        page_index=len(objects)+1
        kids.append(f"{page_index} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 3 0 R >> >> /Contents {page_index+1} 0 R >>".encode())
        stream="BT /F1 12 Tf 15 180 Td " + " ".join(
            f"({line}) Tj 0 -20 Td" for line in lines) + " ET"
        raw=stream.encode()
        objects.append(f"<< /Length {len(raw)} >>\nstream\n".encode()+raw+b"\nendstream")
    objects[1]=f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>".encode()
    output=bytearray(b"%PDF-1.4\n")
    offsets=[0]
    for index,obj in enumerate(objects,1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


class ReviewedWorksheetVision:
    """Controlled candidate for the actual bundled worksheet's visible line styles."""
    def inspect(self, crop, caption, nearby, request):
        if not crop.pixels or not any("g(x)" in line for line in nearby):
            raise AssertionError("Expected measured worksheet crop and native equation context")
        return FigureCandidate("Solid f and dashed g share a minimum.",
                               labels=("f","g"),series=(("f","solid"),("g","dashed")),
                               series_units=(("f","unitless"),("g","unitless")))


class LivePdfGeometryTests(unittest.TestCase):
    def setUp(self):
        self.config=PipelineConfig(mode="live")
        self.ctx=RequestContext("owner","session",("lesson",),"en","request")
        self.request=SourceRequest("lesson",self.ctx,self.config)

    def test_read_pdf_rejects_invalid_and_resource_bounds(self):
        doc=read_pdf(SAMPLE,self.config)
        self.assertEqual(doc.page_count,1)
        self.assertEqual(len(doc.digest),64)
        for payload in (b"not pdf",b"%PDF-broken"):
            with self.assertRaises(InputValidationError):
                read_pdf(payload,self.config)
        with self.assertRaises(InputValidationError):
            read_pdf(SAMPLE,PipelineConfig(mode="live",max_pdf_bytes=100))
        with self.assertRaises(InputValidationError):
            inspect_page(doc,0,self.config)
        with self.assertRaises(InputValidationError):
            inspect_page(doc,1,PipelineConfig(mode="live",max_page_chars=10))

    def test_native_geometry_and_visual_region(self):
        doc=read_pdf(SAMPLE,self.config)
        meta=inspect_page(doc,1,self.config)
        spans=extract_spans(doc,meta)
        equation=next(s for s in spans if s.text.startswith("f(x)"))
        self.assertEqual(equation.text,"f(x) = (x - 2)^2 - 3")
        self.assertTrue(equation.glyphs)
        self.assertLess(equation.start_offset,equation.end_offset)
        self.assertEqual(parse_equation(equation.text).coefficients,(1.,2.,-3.))
        regions=detect_regions(spans,meta)
        figure=next(region for region in regions if region.kind=="figure")
        self.assertEqual(route_ocr(figure,spans),"mixed")
        self.assertEqual(route_ocr(Region("text",equation.box,(equation,)),spans),"native")
        self.assertIn("Visual details unavailable",describe_block(figure))

    def test_rotated_geometry_matches_render_and_crop_transform(self):
        original=read_pdf(SAMPLE,self.config)
        native=extract_spans(original,inspect_page(original,1,self.config))[0]
        output=io.BytesIO()
        with pdfium.PdfDocument(SAMPLE) as pdf, closing(pdf[0]) as page:
            page.set_rotation(90)
            pdf.save(output)
        rotated=read_pdf(output.getvalue(),self.config)
        meta=inspect_page(rotated,1,self.config)
        self.assertEqual(meta.rotation,90)
        self.assertEqual((meta.width,meta.height),(740.,600.))
        spans=extract_spans(rotated,meta)
        self.assertTrue(spans)
        # Glyph coordinates, rather than rotation-sensitive text line grouping.
        original_glyph=native.glyphs[0]
        glyph=next(g for span in spans for g in span.glyphs if g.text==original_glyph.text)
        l,t,r,b=original_glyph.box
        for actual,expected in zip(glyph.box,(1-b,l,1-t,r)):
            self.assertAlmostEqual(actual,expected,places=6)
        crop=render_region(rotated,meta,(.1,.2,.4,.6),scale=1)
        self.assertEqual(len(crop.pixels),crop.stride*crop.height)
        self.assertEqual(crop.to_page_box((0.,0.,1.,1.)),crop.box)
        self.assertLessEqual(abs(crop.width/.3-meta.width),4)
        ink_crop=render_region(rotated,meta,glyph.box,scale=2)
        self.assertLess(min(ink_crop.pixels),100)

    def test_ocr_candidate_does_not_self_approve_and_conflicts_retained(self):
        crop=CropRef(1,(.2,.2,.8,.8),10,10,30,b"x"*300)
        port=Mock()
        port.extract.return_value=(Span("-3",(0.,0.,.5,.5),review="accepted"),)
        first=ocr_region(crop,self.request,port)
        self.assertEqual(first[0].review,"accepted")
        self.assertEqual(first[0].box,(.2,.2,.5,.5))
        port.extract.return_value=(Span("3",(0.,0.,.5,.5)),)
        second=ocr_region(crop,self.request,port)
        merged=merge_spans(first,second)
        self.assertEqual({s.text for s in merged},{"-3","3"})
        self.assertEqual({s.review for s in merged},{"disputed"})
        duplicate=merge_spans(first,first)
        self.assertEqual(len(duplicate),1)
        port.extract.return_value="invalid"
        with self.assertRaises(OutputValidationError):
            ocr_region(crop,self.request,port)

    def test_reading_order_caption_and_math_geometry(self):
        left1=Region("text",(.1,.2,.4,.3))
        left2=Region("text",(.1,.4,.4,.5))
        right1=Region("text",(.6,.2,.9,.3))
        right2=Region("text",(.6,.4,.9,.5))
        title=Region("heading",(.1,.05,.9,.1))
        self.assertEqual(order_blocks((right1,left2,title,right2,left1)),(title,left1,left2,right1,right2))
        figure=Region("figure",(.1,.1,.9,.7))
        caption=Region("caption",(.1,.72,.8,.75))
        self.assertEqual(link_mentions((figure,caption)),((1,0),))
        raw="f(x)=(x-2)2-3"
        glyphs=tuple(Glyph(c,(.01*i,.1,.01*i+.009,.2),i,12) if i!=10 else
                     Glyph(c,(.01*i,.05,.01*i+.009,.13),i,6) for i,c in enumerate(raw))
        # Unsupported or conflicting expression stays raw and gets no symbolic coefficients.
        self.assertEqual(parse_equation(raw,glyphs).coefficients,(1.,2.,-3.))
        self.assertIsNone(parse_equation("x ** arbitrary()").coefficients)
        self.assertEqual(parse_equation(raw.replace(")2",")²")).coefficients,(1.,2.,-3.))

    def test_separate_table_sections_and_ambiguous_headers(self):
        crop = CropRef(1, (0.,0.,1.,1.), 10, 10, 30, b"x"*300)
        first = TableCell(0,1,(.2,0.,1.,.1),"Height",column_header=True)
        value = TableCell(1,1,(.2,.1,1.,.4),"12")
        label = TableCell(2,0,(0.,.4,.2,.5),"B",row_header=True)
        later = TableCell(2,1,(.2,.4,1.,.5),"Speed",column_header=True)
        self.assertEqual(extract_table((later,label,value,first),crop), (first,value,label,later))
        with self.assertRaises(OutputValidationError):
            extract_table((first,value,later),crop)
        with self.assertRaises(OutputValidationError):
            extract_table((first,value,label,replace(later, box=(.2,0.,1.,.5))),crop)

    def test_table_geometry_and_validation(self):
        crop=CropRef(1,(.1,.1,.9,.9),10,10,30,b"x"*300)
        cells=(TableCell(0,0,(0.,0.,1.,.4),"Mass (kg)",column_span=2,unit="kg",column_header=True),
               TableCell(1,0,(0.,.4,.5,1.),"0"),TableCell(1,1,(.5,.4,1.,1.),""))
        transformed=extract_table(cells,crop)
        self.assertEqual(transformed[0].column_span,2)
        self.assertEqual(transformed[-1].text,"")
        self.assertEqual(transformed[0].box[0],.1)
        with self.assertRaises(OutputValidationError):
            extract_table(cells+(TableCell(0,1,(.5,0.,1.,.4),"overlap"),),crop)
        port=Mock()
        candidate=FigureCandidate("Table",cells=cells)
        port.inspect.return_value=candidate
        observed=inspect_figure(crop,"caption",(),self.request,port)
        self.assertTrue(reconcile_claims(observed))
        self.assertFalse(reconcile_claims(FigureCandidate("Bad",series=(("f","solid"),("f","dashed")))))

    def test_grid_layout_detection(self):
        horizontal=tuple((.1,y,.9,y+.002) for y in (.1,.4,.7))
        vertical=tuple((x,.1,x+.002,.702) for x in (.1,.5,.898))
        meta=PageMeta(1,200,200,0,(0,0,200,200),0,(),horizontal+vertical)
        self.assertEqual(detect_regions((),meta)[0].kind,"table")


class LivePdfPipelineTests(unittest.TestCase):
    def setUp(self):
        self.config=PipelineConfig(mode="live")
        self.ctx=RequestContext("owner","session",("lesson",),"en","request")
        self.store=SQLiteGraphStore()
        self.addCleanup(self.store.close)
        self.access=LiveGraphAccess(self.store)

    def pipeline(self, adapter):
        engine=ReasoningEngine(self.store,RuleIntentProvider(),self.config)
        return Pipeline.live(self.config,self.ctx,LivePorts(adapter,Mock(),reasoning=engine,
                                                           retrieval=self.access,evidence=self.access))

    def test_native_public_pipeline_and_persistent_reuse(self):
        adapter=LivePdfAnalysis(self.store)
        ai=self.pipeline(adapter)
        first=ai.pdf(SAMPLE,lesson_id="lesson")
        again=ai.pdf(SAMPLE,lesson_id="lesson")
        self.assertEqual(first,again)
        self.assertEqual(first["mode"],"live")
        self.assertLess(first["coverage"],1)
        ref=self.store.active_ref(self.ctx,"lesson")
        snapshot=self.store.snapshot(self.ctx,ref)
        self.assertTrue(any(e.raw_text=="g(x) = 5(x - 2)^2 - 3" and e.review_state=="accepted"
                            for e in snapshot.evidence))
        self.assertTrue(any(e.location.bbox for e in snapshot.evidence))
        with self.assertRaises(AccessDeniedError):
            ai.pdf(SAMPLE,lesson_id="outside-scope")

    def test_reviewed_real_pdf_comparison_and_citations(self):
        adapter=LivePdfAnalysis(self.store,vision=ReviewedWorksheetVision(),
                                provider_version="fixture-vision")
        ai=self.pipeline(adapter)
        lesson=ai.pdf(SAMPLE,lesson_id="lesson")
        block=next(b for b in lesson["pages"][0]["blocks"] if "dashed curve in shared figure" in (b.get("description") or ""))
        focus=Focus("lesson",lesson["revision"],block["id"],PdfLocation(1,block["id"]),0,block["visual_id"],3)
        answer=ai.ask_detailed(focus,"How much higher is this one than the solid one?",
                               "session","turn")
        self.assertEqual(answer.status,"answered")
        self.assertIn("4 units higher",answer.answer)
        cited=ai.get_evidence("lesson",lesson["revision"],tuple(c.evidence_id for c in answer.citations))
        self.assertTrue(all(item.review_state=="accepted" and item.location.bbox for item in cited))
        self.assertTrue(any("f(x)" in item.raw_text for item in cited))
        self.assertTrue(any("g(x)" in item.raw_text for item in cited))
        self.assertTrue(any("dashed curve" in item.raw_text for item in cited))
        follow=ai.ask_detailed(focus,"And at one?","session","follow")
        self.assertEqual(follow.status,"answered")
        self.assertIn("4 units higher",follow.answer)

    def test_image_only_ocr_review_boundary(self):
        data=image_pdf()
        doc=read_pdf(data,self.config)
        meta=inspect_page(doc,1,self.config)
        self.assertEqual(meta.native_chars,0)
        self.assertTrue(meta.image_boxes)
        port=Mock()
        port.extract.return_value=(Span("OCR saw 0",(.1,.1,.9,.2),review="accepted"),)
        ai=self.pipeline(LivePdfAnalysis(self.store,ocr=port,provider_version="ocr-test"))
        lesson=ai.pdf(data,lesson_id="lesson")
        self.assertGreater(lesson["coverage"],0.)
        self.assertTrue(any("OCR saw 0" in (b.get("text") or "") for b in lesson["pages"][0]["blocks"]))
        snapshot=self.store.snapshot(self.ctx,self.store.active_ref(self.ctx,"lesson"))
        self.assertTrue(any(e.raw_text=="OCR saw 0" and e.review_state=="accepted" for e in snapshot.evidence))
        self.assertTrue(any(e.status=="accepted" for e in snapshot.edges))
        self.assertTrue(snapshot.chunks)

    def test_reviewed_table_publishes_blank_zero_and_header(self):
        vision=Mock()
        vision.inspect.return_value=FigureCandidate("Controlled table",cells=(
            TableCell(0,0,(0.,0.,1.,.3),"Mass kg",column_span=2,unit="kg",column_header=True),
            TableCell(1,0,(0.,.3,.5,1.),"0"),TableCell(1,1,(.5,.3,1.,1.),"")))
        adapter=LivePdfAnalysis(self.store,vision=vision,provider_version="table-test")
        lesson=self.pipeline(adapter).pdf(image_pdf(),lesson_id="lesson")
        snapshot=self.store.snapshot(self.ctx,self.store.active_ref(self.ctx,"lesson"))
        self.assertEqual(lesson["visuals"][0]["kind"],"table")
        values=[e.literal for e in snapshot.edges if e.predicate=="VALUE" and e.status=="accepted"]
        self.assertIn(0,values)
        self.assertNotIn("",values)
        self.assertTrue(any(n.kind=="column" and n.name=="Mass kg" for n in snapshot.nodes))
        self.assertTrue(any(e.raw_text=="[blank cell]" for e in snapshot.evidence))

    def test_provider_failure_partial_page_is_published(self):
        vision=Mock()
        vision.inspect.side_effect=TimeoutError()
        ai=self.pipeline(LivePdfAnalysis(self.store,vision=vision,provider_version="bad-test"))
        lesson=ai.pdf(SAMPLE,lesson_id="lesson")
        self.assertLess(lesson["coverage"],1)
        self.assertTrue(any("visual extraction unavailable" in warning for warning in lesson["warnings"]))
        self.assertTrue(self.store.active_ref(self.ctx,"lesson"))

    def test_retry_new_revision_and_provider_validation(self):
        bad=Mock()
        bad.inspect.side_effect=TimeoutError()
        first=self.pipeline(LivePdfAnalysis(self.store,vision=bad,provider_version="test")).pdf(SAMPLE,lesson_id="lesson")
        later=self.pipeline(LivePdfAnalysis(self.store,vision=ReviewedWorksheetVision(),
                                            provider_version="test",retry_tag="attempt-2")).pdf(SAMPLE,lesson_id="lesson")
        self.assertNotEqual(first["revision"],later["revision"])
        self.assertEqual(self.store.active_ref(self.ctx,"lesson").scope.revision,later["revision"])
        with self.assertRaises(InputValidationError):
            LivePdfAnalysis(self.store,vision=object(),provider_version="test")

    def test_cross_page_continuation_and_exception_preserved(self):
        pdf=text_pdf((("Figure 2. Diagram","Rule except when x = 0"),("Figure 2 continued.",)))
        lesson=self.pipeline(LivePdfAnalysis(self.store)).pdf(pdf,lesson_id="lesson")
        self.assertEqual(lesson["page_count"],2)
        snapshot=self.store.snapshot(self.ctx,self.store.active_ref(self.ctx,"lesson"))
        continuation=next(edge for edge in snapshot.edges if edge.predicate=="CONTINUES_ON")
        self.assertEqual(continuation.status,"proposed")
        evidence={e.id:e for e in snapshot.evidence}
        self.assertEqual({evidence[link.evidence_id].location.page for link in continuation.evidence},{1,2})
        self.assertTrue(any(e.predicate=="EXCEPT_WHEN" and e.status=="accepted" for e in snapshot.edges))
