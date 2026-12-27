# Bilingual Markdown Converter (Bengali & English)

Version 0.2.0

Convert English, বাংলা and mixed-language PDFs, Word .docx files and document images to UTF-8 Markdown using local OCR. The Codex skill wraps the CLI. The browser interface runs on your computer.

## Quick start in Codex

1. **Download and unzip the plugin.** [Download Bilingual Markdown Converter v0.2.0](https://github.com/Ehsan1978/bilingual-markdown-converter-bengali-english/releases/download/v0.2.0/Bilingual-Markdown-Converter-0.2.0-MIT.zip).
2. **Install the local dependencies.** Follow [Install](#install) to set up Python and Tesseract. For bilingual OCR, install the English (`eng`) and Bengali (`ben`) language data.
3. **Add the plugin to Codex.** Follow [Use from Codex](#use-from-codex) to register the extracted folder as a local plugin. Select **Bilingual Markdown Converter** in Codex.
4. **Give Codex a document.** Attach a PDF, DOCX file, or scan, or point Codex to a local file. Try this prompt:

   > Convert this document to Markdown. Preserve the Bengali and English text and original page references. Flag uncertain readings and include a quality-control report.

5. **Review the result.** Check flagged readings, especially names, numbers, and legal citations, against the original.

## Install

Use Python 3.11–3.13. From this package directory:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python` in place of the Windows commands. Use a supported native Tesseract 5 distribution and install its English and Bengali trained data. Verify both with `tesseract --list-langs`. Set `TESSERACT_CMD` to the executable path if Tesseract is outside PATH, and set `TESSDATA_PREFIX` if the installer stores data elsewhere.

Alternatively, install Node.js 20 or later and run `npm install --prefix ocr`. Place uncompressed `eng.traineddata` and `ben.traineddata` in `ocr/tessdata` from the official [Tesseract models](https://github.com/tesseract-ocr/tessdata_best). Set `BMC_TESSERACT_JS` to the absolute path of `ocr/tesseract.cjs`. Set `BMC_TESSDATA` to use a different model directory. Run `node ocr/tesseract.cjs --list-langs` to verify the fallback. All document data and OCR inference stay on the machine after setup.

PyMuPDF is the primary PDF backend. pdfplumber supplies a fallback when PyMuPDF is absent. MarkItDown handles Word .docx. Export older .doc files or Word scans to PDF using your local word processor before conversion.

## Use the local interface

Using the interpreter from the virtual environment, run:

```text
python -m streamlit run app.py --server.address 127.0.0.1 --server.maxUploadSize 1024 --browser.gatherUsageStats false
```

Open the local URL printed by Streamlit. Drop a document or use the file picker, choose mode and language, select a physical PDF page range, and choose **Convert or resume**. After conversion, review the PDF preview, save page edits and download the Markdown and JSON quality-control report. The report describes the extraction run. Review it again after making manual edits.

The local UI keeps upload copies, page checkpoints and edits in `.bmc-data` or the directory set by `BMC_DATA_DIR`. Use a private folder for confidential material. For very large inputs, use the CLI to avoid loading the uploaded file into the web process.

## Use from Codex

Extract the ZIP. Select its plugin folder as a local plugin source using your host's supported marketplace or plugin installation flow. Codex discovers local marketplaces via `~/.agents/plugins/marketplace.json`. Point a local marketplace entry at this plugin folder and reload it through the plugin picker. Preserve existing entries. The plugin manifest is `.codex-plugin/plugin.json`. Once enabled, select **Bilingual Markdown Converter** and authorize the input and output paths. Give Codex the virtual environment interpreter path if it is outside PATH. Standard hosted ChatGPT needs access to a compatible execution environment with the same dependencies. Start the local UI separately on the computer with the source files.

CLI example:

```text
python skills/bilingual-markdown/scripts/convert.py "source.pdf" --output "review/source.md" --mode auto --lang eng+ben --start 1 --end 25
```

Remove the range to process the entire PDF. The converter writes one atomic checkpoint per physical page and reads existing checkpoints when you rerun with the same source, settings and output directory. Different ranges can reuse those checkpoints. `--overwrite` permits replacing final output files. To force a fresh run after changing model files, use a new output directory. Exit code 2 means one or more PDF pages have incomplete readings.

Use `--folios verified.json` to supply source-verified labels. Example:

```json
{"1":{"printed":"5"},"12":{"printed":"১২","paperbook":"PB-34"}}
```

For sideways scans, use `--rotations rotations.json`. For example, `{"24":-90}` turns the rendered image for physical page 24 clockwise before OCR. The report records the applied angle.

Use physical PDF page numbers for folio keys. The Markdown keeps printed and paperbook numbers separate. The report lists simple folio candidates for review. OCR candidates do not become claimed folios automatically.

## Review and maintenance

- Automatic mode checks digital text for known legacy font names, replacement characters and common extraction artifacts. It compares selectable text against rendered-page OCR and selects OCR for scanned or suspect pages. A comparison score describes agreement between extractions and does not measure accuracy.
- Tesseract confidence below 75 triggers inline uncertainty markers. Empty or failed readings receive an illegibility marker and review flags. OCR may still misread words at higher confidence, skip passages or scramble columns. Review legal citations, Bengali conjuncts, footnotes, tables and folios against the source. The PyMuPDF path formats clearly bounded native tables and uses font size as a heading cue. Scanned or ambiguous PDF tables may need manual reconstruction. OCR preserves approximate reading order and paragraph boundaries.
- Check `coverage_complete`, `pages_unprocessed`, duplicate warnings and `manual_review_pages` in the report. Complete page coverage means each requested page has a corresponding section. Manual review also covers omissions that OCR cannot detect.
- Install `requirements-dev.txt`, then run `python -m unittest discover -s tests -v` after updating dependencies or extraction logic. Verify representative digital, scanned and mixed pages with both language models. Keep prior results and checkpoints until the updated output has been reviewed.
- For a release, increment both plugin manifest versions, update the skill and setup docs, run the tests, and package the source and assets. Exclude user documents, OCR models, virtual environments, caches and build outputs. Keep the plugin's existing name when reloading a new version.

## License

Bilingual Markdown Converter is licensed under the [MIT License](LICENSE).
