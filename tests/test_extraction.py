"""Extraction checks with independently generated documents."""

import io
import unittest
from dataclasses import replace
from unittest.mock import patch

import pymupdf
from PIL import Image

from backend.extract import extract, ocr_engine, ocr_words, render_page


def invoice_pdf(printed_total="39.75"):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=570, height=730)
        page.insert_text((52, 42), "Invoice SK-7053", fontsize=21)
        page.insert_text((52, 69), "Issue date: 2026-04-17 | Currency: EUR", fontsize=11)
        page.insert_text((52, 116), "Seller: Kingfisher Equipment", fontsize=11)
        page.insert_text((52, 138), "Buyer: Astrid Labs", fontsize=11)
        lines = [
            ("Description", "Qty", "Unit price", "Amount"),
            ("Inspection cable", "2", "16.50", "33.00"),
            ("Wiring label", "0", "1.15", "0.00"),
            ("Adapter", "1", "5.75", "5.75"),
        ]
        for y, row in zip((224, 254, 284, 314), lines):
            for x, text in zip((52, 292, 352, 458), row):
                page.insert_text((x, y), text, fontsize=12)
        page.insert_text((346, 385), f"Amount due: EUR {printed_total}", fontsize=12)
        return pdf.tobytes()


class ExtractionTests(unittest.TestCase):
    def test_native_borderless_invoice_preserves_zero_and_reports_reconciliation(self):
        result = extract(invoice_pdf(), "application/pdf", "invoice", lambda _: None)
        self.assertEqual(result["document_kind"], "invoice")
        self.assertEqual(result["fields"]["vendor"]["value"], "Kingfisher Equipment")
        self.assertEqual(result["fields"]["buyer"]["value"], "Astrid Labs")
        self.assertEqual(result["fields"]["invoice_date"]["value"], "2026-04-17")
        self.assertEqual(result["fields"]["currency"]["value"], "EUR")
        self.assertEqual(
            [row["description"] for row in result["line_items"]],
            ["Inspection cable", "Wiring label", "Adapter"],
        )
        self.assertEqual(result["line_items"][1]["quantity"], "0")
        self.assertEqual(result["line_items"][1]["amount"], "0.00")
        self.assertEqual(result["fields"]["computed_total"]["value"], "38.75")
        self.assertTrue(any("Difference: 1.00" in warning["message"] for warning in result["warnings"]))
        source = result["line_items"][0]["evidence"]
        self.assertEqual((source["document_id"], source["page"]), ("invoice", 1))
        self.assertTrue(all(0 <= coord <= 1 for coord in source["bbox"]))

    @unittest.skipUnless(ocr_engine(), "Tesseract is required for scan checks")
    def test_rotated_jpeg_preserves_citation_coordinates(self):
        page_image = Image.open(io.BytesIO(render_page(invoice_pdf("38.75"), "application/pdf", 1)))
        buffer = io.BytesIO()
        original = page_image.rotate(90, expand=True)
        original.save(buffer, format="JPEG", quality=92)
        jpeg = buffer.getvalue()
        result = extract(jpeg, "image/jpeg", "scan", lambda _: None)
        invoice_number = result["fields"]["invoice_number"]
        self.assertEqual(invoice_number["value"], "SK-7053")
        self.assertEqual(result["pages"][0]["method"], "ocr")
        self.assertEqual(result["fields"]["computed_total"]["value"], "38.75")
        rendered_image = Image.open(io.BytesIO(render_page(jpeg, "image/jpeg", 1)))
        self.assertGreater(rendered_image.width, rendered_image.height)
        box = invoice_number["evidence"]["bbox"]
        # The portrait title is near the left edge when rotated counterclockwise.
        self.assertLess(box[0], 0.10)
        self.assertGreater(box[1], 0.45)

    @unittest.skipUnless(ocr_engine(), "Tesseract is required for scan checks")
    def test_scan_recovers_missing_description_header_with_alternate_segmentation(self):
        source = render_page(invoice_pdf("38.75"), "application/pdf", 1)
        with Image.open(io.BytesIO(source)) as image:
            words = ocr_words(image, ocr_engine(), "3")
        self.assertTrue(any(word.text == "Description" for word in words))
        incomplete = [
            replace(word, text="Desrption") if word.text == "Description" else word for word in words
        ]
        # Simulate a read error in the first pass. The recovery pass still
        # transcribes the actual independent image with the local OCR engine.
        with patch("backend.extract.ocr_orientation", return_value=(0, incomplete)):
            result = extract(source, "image/png", "partial-scan", lambda _: None)
        self.assertIn("Description", result["tables"][0]["headers"])
        self.assertEqual(len(result["line_items"]), 3)
        self.assertEqual(result["fields"]["computed_total"]["value"], "38.75")

    def test_unreadable_pdf_has_clear_error(self):
        with self.assertRaisesRegex(ValueError, "damaged or unreadable"):
            extract(b"%PDF-1.5\ntruncated synthetic source", "application/pdf", "broken", lambda _: None)

    def test_clause_chunk_keeps_source_page_and_parent_heading(self):
        with pymupdf.open() as pdf:
            for number in range(1, 9):
                page = pdf.new_page()
                page.insert_text((44, 52), "Transport terms", fontsize=17)
                page.insert_text((44, 93), f"{number}. Shipment class {number}", fontsize=15)
                page.insert_text((44, 130), f"{number}.1 Evidence and reporting", fontsize=12)
                text = (
                    "Hazardous cargo incident reports are due within 9 working days."
                    if number == 6
                    else "Standard cargo incident reports are due within 12 working days."
                )
                page.insert_text((44, 150), text, fontsize=10)
            result = extract(pdf.tobytes(), "application/pdf", "contract", lambda _: None)
        clause = next(chunk for chunk in result["chunks"] if "9 working days" in chunk["text"])
        self.assertEqual(clause["page"], 6)
        self.assertEqual(clause["context"], "6. Shipment class 6")
        self.assertTrue(clause["text"].startswith("6.1 Evidence and reporting"))
