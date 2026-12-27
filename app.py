"""Launch with: python -m streamlit run app.py --server.address 127.0.0.1"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "skills/bilingual-markdown/scripts"))
from convert import atomic, convert, open_pdf, render

st.set_page_config(page_title="Bilingual Markdown Converter", layout="wide")
st.title("Bilingual Markdown Converter")
upload = st.file_uploader("Source document", type=["pdf", "docx", "png", "jpg", "jpeg", "tif",
                                                   "tiff", "bmp", "webp", "txt", "md"])
if upload is None:
    st.stop()

root = Path(os.environ.get("BMC_DATA_DIR", str(Path.cwd() / ".bmc-data")))
buffer = upload.getbuffer()
identity = sha256(buffer).hexdigest()
directory = root / identity
directory.mkdir(parents=True, exist_ok=True)
source = directory / Path(upload.name).name
if not source.exists():
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        handle.write(buffer)
    Path(handle.name).replace(source)

pdf = source.suffix.lower() == ".pdf"
columns = st.columns(2)
mode = columns[0].selectbox("Extraction", ["Automatic", "OCR only", "Digital text"])
language = columns[1].selectbox("OCR language", ["English + বাংলা", "English", "বাংলা"])
settings = SimpleNamespace(mode={"Automatic": "auto", "OCR only": "ocr", "Digital text": "text"}[mode],
                           lang={"English + বাংলা": "eng+ben", "English": "eng", "বাংলা": "ben"}[language],
                           start=1, end=None, dpi=300)
if pdf:
    try:
        with open_pdf(source) as (pages, _):
            count = len(pages)
    except Exception as error:
        st.error(str(error))
        st.stop()
    if count > 1:
        settings.start, settings.end = st.slider("Physical PDF pages", 1, count, (1, count))
    else:
        settings.end = 1

key = f"{settings.mode}-{settings.lang}-{settings.start}-{settings.end}"
job_dir = directory / f"job-{key}"
output = job_dir / "converted.md"
qa = output.with_suffix(".md.qa.json")
edited = job_dir / "edited.md"
if st.button("Convert or resume", type="primary"):
    progress = st.progress(0)
    try:
        with st.spinner("Extracting document locally"):
            convert(source, output, settings,
                    lambda done, total: progress.progress(done / total, text=f"{done} of {total} processed"))
    except Exception as error:
        st.error(str(error))

if not output.is_file() or not qa.is_file():
    st.stop()
report = json.loads(qa.read_text(encoding="utf-8"))
if report.get("pages_unprocessed"):
    st.warning(f'{len(report["pages_unprocessed"])} pages have incomplete readings. See the QC report.')
current = (edited if edited.is_file() else output).read_text(encoding="utf-8")
if pdf:
    number = st.number_input("Preview PDF page", settings.start, settings.end, settings.start, key=f"{identity}-{key}")
    left, right = st.columns(2)
    with left:
        st.subheader("Original")
        preview_file = job_dir / f"preview-{number}.png"
        if not preview_file.exists():
            with open_pdf(source) as (pages, engine):
                render(pages[number - 1], engine, preview_file, 120)
        st.image(str(preview_file))
    with right:
        st.subheader("Markdown")
        pattern = re.compile(rf"(?ms)(^## PDF page {number:03d}\n(?:(?:Printed|Paperbook) page: [^\n]*\n)*\n)(.*?)(?=^## PDF page [0-9]+\n|\Z)")
        match = pattern.search(current)
        if match:
            value = st.text_area("Edit this page", match[2].rstrip(), height=560,
                                 key=f"edit-{identity}-{key}-{number}")
            if st.button("Save page edits"):
                current = current[:match.start(2)] + value.rstrip() + "\n\n" + current[match.end(2):]
                atomic(edited, current)
else:
    current = st.text_area("Edit Markdown", current, height=560, key=f"edit-{identity}-{key}")
    if st.button("Save edits"):
        atomic(edited, current)

left, right = st.columns(2)
left.download_button("Download Markdown", current.encode("utf-8"), f"{source.stem}.md", "text/markdown")
right.download_button("Download quality-control report", qa.read_bytes(),
                      f"{source.stem}.qa.json", "application/json")
