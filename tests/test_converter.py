import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/bilingual-markdown/scripts"))
import convert as converter


class ConversionTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)
        self.settings = SimpleNamespace(mode="text", lang="eng+ben", start=1, end=None, dpi=300)

    def test_legacy_and_unicode(self):
        self.assertTrue(converter.suspicious("ABCDEF", ["ABCDEF+SutonnyMJ"]))
        self.assertTrue(converter.suspicious("বাংলা\ufffd"))
        self.assertFalse(converter.suspicious("১। ধারা ৬(৫) — Section 6(5)"))

    def test_tesseract_confidence_and_order(self):
        header = "block_num\tpar_num\tline_num\tconf\ttext\n"
        rows = "1\t1\t1\t99\tবাংলা\n1\t1\t1\t43\tAct\n1\t2\t1\t100\t2(1)\n"
        response = subprocess.CompletedProcess([], 0, (header + rows).encode("utf-8"), b"")
        with patch.object(converter, "tesseract", return_value=["tesseract"]), \
                patch.object(converter.subprocess, "run", return_value=response):
            self.assertEqual(converter.ocr_image("scan.png", "eng+ben"),
                             "বাংলা [uncertain: Act]\n\n2(1)")

    def test_pdf_coverage_range_folios_and_resume(self):
        import pymupdf

        source = self.directory / "input.pdf"
        with pymupdf.open() as document:
            for text in ("Section 1", "Section 2", "Section 2"):
                document.new_page().insert_text((40, 40), text)
            document.save(source)
        output = self.directory / "output.md"
        self.settings.start = 2
        self.settings.folios = self.directory / "folios.json"
        self.settings.folios.write_text('{"2":{"printed":"৯","paperbook":"110"}}', encoding="utf-8")
        first = converter.convert(source, output, self.settings)
        with patch.object(converter, "process_page", side_effect=AssertionError("Resume must use checkpoints")):
            self.assertEqual(first, converter.convert(source, output, self.settings))
        self.assertEqual([p["pdf_page"] for p in first["pages"]], [2, 3])
        self.assertTrue(first["coverage_complete"])
        self.assertIn("Normalized text duplicates PDF page 2.", first["pages"][1]["warnings"])
        markdown = output.read_text(encoding="utf-8")
        self.assertIn("## PDF page 002\nPrinted page: ৯\nPaperbook page: 110", markdown)
        self.assertNotIn("## PDF page 001", markdown)

    def test_missing_ocr_is_flagged(self):
        with patch.object(converter, "digital", return_value=("", [], 1, False)), \
                patch.object(converter, "tesseract", side_effect=RuntimeError("missing")):
            self.settings.mode = "auto"
            item = converter.process_page(None, "mock", self.settings, self.directory, 1)
        self.assertEqual(item["method"], "unprocessed")
        self.assertEqual(item["text"], "[illegible]")

    def test_word_unicode_and_table(self):
        from docx import Document

        source = self.directory / "source.docx"
        doc = Document()
        doc.add_heading("অর্থ ঋণ আদালত", level=1)
        doc.add_paragraph("Section 6(5) — ধারা ৬(৫)")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Exhibit"
        table.cell(0, 1).text = "তারিখ"
        table.cell(1, 0).text = "A-2"
        table.cell(1, 1).text = "০১/০২/২০০৩"
        doc.save(source)
        output = self.directory / "word.md"
        report = converter.convert(source, output, self.settings)
        text = output.read_text(encoding="utf-8")
        self.assertEqual(report["method"], "markitdown")
        for expected in ["অর্থ ঋণ আদালত", "Section 6(5) — ধারা ৬(৫)", "Exhibit", "০১/০২/২০০৩", "|"]:
            self.assertIn(expected, text)

    def test_ui_converts_and_saves_edits(self):
        from streamlit.testing.v1 import AppTest

        app = Path(__file__).resolve().parents[1] / "app.py"
        import io
        import pymupdf
        import streamlit

        with pymupdf.open() as document:
            document.new_page().insert_text((40, 40), "Section 6(5)")
            upload = io.BytesIO(document.tobytes())
        upload.name = "uploaded.pdf"
        with patch.dict(os.environ, {"BMC_DATA_DIR": str(self.directory)}), \
                patch.object(streamlit, "file_uploader", return_value=upload):
            run = AppTest.from_file(str(app), default_timeout=90).run()
            self.assertFalse(run.exception)
            self.assertEqual(run.title[0].value, "Bilingual Markdown Converter")
            run.selectbox[0].set_value("Digital text")
            run.button[0].click().run()
            self.assertFalse(run.exception)
            self.assertIn("Section 6(5)", run.text_area[0].value)
            run.text_area[0].set_value("ধারা ৬(৫)").run()
            run.button[1].click().run()
            self.assertFalse(run.exception)
            self.assertEqual(len(run.get("download_button")), 2)
            saved = next(self.directory.rglob("edited.md"))
            self.assertIn("ধারা ৬(৫)", saved.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

