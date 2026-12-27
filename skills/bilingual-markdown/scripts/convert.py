"""Offline document conversion and page-level review checkpoints."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from statistics import median
import tempfile
import unicodedata
from difflib import SequenceMatcher


IMAGES = {".png", ".jpeg", ".jpg", ".tiff", ".tif", ".bmp", ".webp"}
FOLIO = re.compile(r"[0-9০-৯]{1,5}")
LEGACY = re.compile(r"(?i)bijoy|sutonny|sutonni|sutonnyomj")
ARTIFACTS = re.compile(r"\\[!%:)~$]|[~¥½¾]{1,}|\(cid:\d+\)")


def suspicious(text, fonts=()):
    return (any(LEGACY.search(font) for font in fonts)
            or any(c == "\ufffd" or unicodedata.category(c) in ("Co", "Cs") for c in text)
            or len(ARTIFACTS.findall(text)) >= 3)


def digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content.encode("utf-8"))
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def tesseract():
    if script := os.getenv("BMC_TESSERACT_JS"):
        return ["node", script]
    command = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if not command:
        raise RuntimeError("Tesseract executable is unavailable")
    return [command]


def models():
    result = subprocess.run([*tesseract(), "--list-langs"], check=True,
                            capture_output=True, text=True, timeout=20)
    return result.stdout.splitlines()[1:]


def ocr_image(path, lang, minimum=75):
    command = [*tesseract(), str(path), "stdout", "-l", lang, "--psm", "3", "tsv"]
    result = subprocess.run(command, capture_output=True, check=False, timeout=240)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    lines = defaultdict(list)
    for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t",
                              quoting=csv.QUOTE_NONE):
        word = row["text"].strip()
        if not word:
            continue
        key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        lines[key].append(word if float(row["conf"]) >= minimum else f"[uncertain: {word}]")
    blocks = defaultdict(list)
    for key, words in lines.items():
        blocks[key[:2]].append(" ".join(words))
    return "\n\n".join("\n".join(lines) for lines in blocks.values())


@contextmanager
def open_pdf(source):
    try:
        import pymupdf
    except ImportError:
        import pdfplumber

        with pdfplumber.open(source) as doc:
            yield doc.pages, "pdfplumber"
    else:
        with pymupdf.open(source) as doc:
            if doc.needs_pass:
                raise ValueError("PDF requires an authorized decrypted copy")
            yield doc, "pymupdf"


def render(page, engine, path, dpi):
    if engine == "pymupdf":
        page.get_pixmap(dpi=dpi, alpha=False).save(str(path))
    else:
        page.to_image(resolution=dpi).original.save(path)


def native_markdown(page):
    """Keep reliably bounded native tables and visually prominent text blocks in order."""
    import pymupdf

    blocks = [block for block in page.get_text("dict", sort=True)["blocks"] if block["type"] == 0]
    spans = [span for block in blocks for line in block["lines"] for span in line["spans"]
             if span["text"].strip()]
    body_size = median(span["size"] for span in spans) if spans else 0
    tables = page.find_tables().tables if len(page.get_drawings()) > 2 else []
    tables_to_emit = []
    for table in tables:
        bounds = pymupdf.Rect(table.bbox)
        parts = [pymupdf.Rect(block["bbox"]) for block in blocks]
        # If a text block crosses the table edge, retain the original layout for review.
        if any((part & bounds).get_area() and not bounds.contains(part) for part in parts):
            continue
        markdown = table.to_markdown()
        if markdown.strip():
            tables_to_emit.append((bounds, markdown.strip()))
    positioned = [(box.y0, box.x0, markdown) for box, markdown in tables_to_emit]
    for block in blocks:
        bounds = pymupdf.Rect(block["bbox"])
        if any(box.contains(bounds) for box, _ in tables_to_emit):
            continue
        lines = ["".join(span["text"] for span in line["spans"]) for line in block["lines"]]
        text = "\n".join(lines).strip()
        if not text:
            continue
        sizes = [span["size"] for line in block["lines"] for span in line["spans"] if span["text"].strip()]
        if len(lines) == 1 and len(text) <= 140 and min(sizes, default=0) >= 1.3 * body_size:
            text = f"### {text}"
        positioned.append((bounds.y0, bounds.x0, text))
    return "\n\n".join(text for _, _, text in sorted(positioned)), bool(tables)


def digital(page, engine):
    if engine == "pymupdf":
        text, table = native_markdown(page)
        fonts = [str(font[3]) for font in page.get_fonts()]
        boxes = [im["bbox"] for im in page.get_image_info()]
        area = page.rect.get_area()
    else:
        text = page.extract_text(layout=False) or ""
        fonts = {char["fontname"] for char in page.chars}
        boxes = [(im["x0"], im["top"], im["x1"], im["bottom"]) for im in page.images]
        area = page.width * page.height
        table = bool(page.find_tables()) if len(page.edges) > 2 else False
    coverage = max(((x1-x0)*(y1-y0)/area for x0,y0,x1,y1 in boxes), default=0)
    return text.strip(), fonts, coverage, table


def compare(reference, candidate):
    compact = lambda value: " ".join(value.split())[:16000]
    return round(SequenceMatcher(None, compact(reference), compact(candidate)).ratio(), 3)


def process_page(page, engine, settings, work, number, rotation=0):
    notes = ["Verify source order, printed/paperbook folios, citations and footnotes against the page."]
    try:
        layer, fonts, coverage, table = digital(page, engine)
    except Exception as error:
        layer, fonts, coverage, table = "", (), 0, False
        notes.append(f"Digital extraction failed: {error}")
    corrupted = suspicious(layer, fonts)
    if corrupted:
        notes.append("Text layer has possible legacy encoding or OCR corruption.")
    if coverage >= .15:
        notes.append("Significant image content may contain missing or unreliable text.")
    if table:
        notes.append("Table layout needs manual comparison with the source.")
    text, method, agreement = layer, engine, None
    need_ocr = not layer or corrupted or coverage >= .15 or rotation != 0
    if settings.mode != "text":
        try:
            tesseract()
            image = work / "render.png"
            render(page, engine, image, settings.dpi)
            if rotation:
                from PIL import Image

                with Image.open(image) as original:
                    rotated = original.rotate(rotation, expand=True)
                rotated.save(image)
                notes.append(f"Rendered image rotated {rotation} degrees for OCR.")
            candidate = ocr_image(image, settings.lang)
            if layer and candidate:
                agreement = compare(layer, candidate)
                if agreement < .85:
                    notes.append("Rendered-page OCR differs substantially from the text layer.")
            if settings.mode == "ocr" or need_ocr:
                text, method = candidate, "tesseract"
        except Exception as error:
            notes.append(f"Rendered-page OCR unavailable: {error}")
            if need_ocr or settings.mode == "ocr":
                method = "unprocessed"
                text = layer if settings.mode != "ocr" else ""
    elif need_ocr:
        method = "unprocessed" if not layer or corrupted else engine
        if corrupted:
            text = ""
        notes.append("Digital-only mode requires visual review for this page.")
    if method == "tesseract":
        notes.append("Compare OCR with the original scan. Confidence is not transcription accuracy.")
    if not text.strip():
        text = "[illegible]"
        method = "unprocessed"
        notes.append("No reliable reading recovered. Verify whether the source page is blank.")
    if method == "unprocessed" and text != "[illegible]":
        text = "\n\n".join(f"[uncertain: {line}]" for line in text.splitlines() if line.strip())
    if "[uncertain:" in text:
        notes.append("Contains uncertain readings.")
    # Page labels and running headers are ambiguous without inspection.
    folio_candidates = [line.strip() for line in (text.splitlines()[:3] + text.splitlines()[-3:])
                        if FOLIO.fullmatch(line.strip())]
    return {"pdf_page": number, "method": method, "warnings": notes, "text": text,
            "layer_ocr_agreement": agreement, "folio_candidates": list(dict.fromkeys(folio_candidates)),
            "provisional_text": method == "unprocessed" and text != "[illegible]"}


def publish_pdf(out, report, checkpoints, folios):
    qa = out.with_suffix(".md.qa.json")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     dir=out.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            seen = {}
            for number, checkpoint in checkpoints:
                item = json.loads(checkpoint.read_text(encoding="utf-8"))
                text = item.pop("text")
                if text != "[illegible]":
                    key = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
                    if key in seen:
                        item["warnings"].append(f"Normalized text duplicates PDF page {seen[key]}.")
                    seen.setdefault(key, number)
                labels = folios.get(str(number), {})
                item.update(labels)
                heading = [f"## PDF page {number:03d}"]
                for key, label in (("printed", "Printed page"), ("paperbook", "Paperbook page")):
                    if key in labels:
                        heading.append(f"{label}: {labels[key]}")
                stream.write("\n".join(heading) + f"\n\n{text}\n\n")
                report["pages"].append(item)
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    temporary.replace(out)
    report["pages_unprocessed"] = [p["pdf_page"] for p in report["pages"] if p["method"] == "unprocessed"]
    report["manual_review_pages"] = [p["pdf_page"] for p in report["pages"] if p["warnings"]]
    report["coverage_complete"] = len(checkpoints) == report["requested_pages"][1] - report["requested_pages"][0] + 1
    atomic(qa, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


def convert(source, out, settings, progress=lambda done, total: None):
    source, out = Path(source).resolve(strict=True), Path(out).resolve()
    qa = out.with_suffix(".md.qa.json")
    if not source.is_file() or out.suffix != ".md" or source in (out, qa):
        raise ValueError("Select a source and a separate Markdown output path")
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"source": source.name, "mode": settings.mode, "language": settings.lang,
              "pages": [], "warnings": [], "review_required": True}
    extension = source.suffix.lower()
    if extension == ".pdf":
        with open_pdf(source) as (pages, engine):
            end = settings.end if settings.end is not None else len(pages)
            if not 1 <= settings.start <= end <= len(pages):
                raise ValueError(f"Expected a range within 1–{len(pages)}")
            report.update(total_pdf_pages=len(pages), requested_pages=[settings.start, end])
            try:
                version = subprocess.run([*tesseract(), "--version"], capture_output=True,
                                         timeout=20, check=True).stdout.decode().splitlines()[0]
                ocr = [version, models()]
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                ocr = str(error)
            signature = json.dumps([4, digest(source), engine, ocr, settings.mode, settings.lang, settings.dpi])
            job = out.parent / ".checkpoints" / hashlib.sha256(signature.encode()).hexdigest()
            job.mkdir(parents=True, exist_ok=True)
            rotations = getattr(settings, "rotations", None)
            rotation_map = json.loads(rotations.read_text(encoding="utf-8-sig")) if rotations else {}
            if not isinstance(rotation_map, dict) or any(
                    not key.isascii() or not key.isdecimal() or not 1 <= int(key) <= len(pages)
                    or type(value) is not int or value not in (-90, 90, 180)
                    for key, value in rotation_map.items()):
                raise ValueError("Expected a JSON map of physical pages to angles (-90, 90 or 180)")
            if rotation_map and settings.mode == "text":
                raise ValueError("Image rotations require automatic or OCR-only extraction")
            checkpoints = []
            with tempfile.TemporaryDirectory(dir=job) as directory:
                for number in range(settings.start, end + 1):
                    rotation = rotation_map.get(str(number), 0)
                    suffix = f"-rot{rotation}" if rotation else ""
                    checkpoint = job / f"{number:06d}{suffix}.json"
                    if not checkpoint.exists():
                        page = pages[number - 1]
                        item = process_page(page, engine, settings, Path(directory), number, rotation)
                        if engine == "pdfplumber":
                            page.close()
                        atomic(checkpoint, json.dumps(item, ensure_ascii=False))
                    checkpoints.append((number, checkpoint))
                    progress(len(checkpoints), end - settings.start + 1)
            folios = getattr(settings, "folios", None)
            labels = json.loads(folios.read_text(encoding="utf-8-sig")) if folios else {}
            if not isinstance(labels, dict) or any(
                    not key.isascii() or not key.isdecimal() or not 1 <= int(key) <= len(pages)
                    or not isinstance(values, dict) or not values.keys() <= {"printed", "paperbook"}
                    or any(not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1
                           for value in values.values()) for key, values in labels.items()):
                raise ValueError("Expected a JSON object mapping physical pages to verified single-line folios")
            return publish_pdf(out, report, checkpoints, labels)
    if settings.start != 1 or settings.end is not None:
        raise ValueError("Page ranges apply to PDFs")
    if extension in IMAGES:
        if settings.mode == "text":
            raise ValueError("Image inputs require OCR")
        from PIL import Image, ImageOps, ImageSequence

        parts = []
        with Image.open(source) as image, tempfile.TemporaryDirectory() as directory:
            for frame in ImageSequence.Iterator(image):
                path = Path(directory) / "frame.png"
                ImageOps.exif_transpose(frame).convert("RGB").save(path)
                parts.append(ocr_image(path, settings.lang) or "[illegible]")
        content = "\n\n".join(parts)
        report["method"] = "tesseract"
        report["warnings"].append("Review all image readings and frame order.")
    elif extension == ".docx":
        if settings.mode == "ocr":
            raise ValueError("For OCR-only Word conversion, export a PDF first")
        from markitdown import MarkItDown

        content = MarkItDown(enable_plugins=False).convert(str(source)).text_content
        report["method"] = "markitdown"
        report["warnings"].append("Compare headings, tables, footnotes and embedded images with the Word source.")
    elif extension in {".md", ".txt"} and settings.mode != "ocr":
        content = source.read_text(encoding="utf-8-sig")
        report["method"] = "UTF-8"
    else:
        raise ValueError(f"Unsupported format or mode: {extension}")
    atomic(out, (content.strip() or "[illegible]") + "\n")
    atomic(qa, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    progress(1, 1)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", choices=("auto", "text", "ocr"), default="auto")
    parser.add_argument("--lang", choices=("eng", "ben", "eng+ben"), default="eng+ben")
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int)
    parser.add_argument("--dpi", type=int, choices=range(150, 401), metavar="150-400", default=300)
    parser.add_argument("--rotations", type=Path, help="JSON map of physical pages to OCR rotation angles")
    parser.add_argument("--folios", type=Path, help="JSON map of manually verified printed and paperbook folios")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if not args.overwrite and (args.output.exists() or args.output.with_suffix(".md.qa.json").exists()):
        parser.error("An output already exists. Use --overwrite to replace it.")
    report = convert(args.source, args.output, args, lambda done, total: print(f"{done}/{total}", flush=True)
                     if done == total or done % 25 == 0 else None)
    return 2 if report.get("pages_unprocessed") else 0


if __name__ == "__main__":
    raise SystemExit(main())




