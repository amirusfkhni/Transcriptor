"""Word and PDF transcripts."""

import threading
import xml.dom.minidom
import zipfile

from transcriptor import core, documents

META = {"file": "Entrevista con Lucía.mp3", "language": "es", "duration": 1260.0, "task": "transcribe"}
PARAS = ["Gracias por venir hoy, Lucía. ¿Cómo llegaste a la fotografía?",
         "Pues empezó casi por casualidad <y> & sin plan.\nUna segunda línea."]


def test_word_document_is_valid_and_complete(tmp_path):
    data = documents.docx_bytes(PARAS, META)
    path = tmp_path / "t.docx"
    path.write_bytes(data)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        for name in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml",
                     "word/_rels/document.xml.rels", "docProps/core.xml"):
            xml.dom.minidom.parseString(z.read(name))          # well-formed XML
        doc = z.read("word/document.xml").decode()
    assert "Entrevista con Lucía" in doc and "Spanish" in doc and "21m 00s" in doc
    assert 'w:lang w:val="es"' in doc and "<w:bidi/>" not in doc
    assert documents.read_docx(path) == PARAS                  # escaping and line breaks survive


def test_right_to_left_languages_are_marked():
    doc = zipfile.ZipFile(__import__("io").BytesIO(
        documents.docx_bytes(["سلام به همه، خوش آمدید."], {"file": "جلسه.m4a", "language": "fa"}))
    ).read("word/document.xml").decode()
    assert "<w:bidi/>" in doc and "<w:rtl/>" in doc and 'w:bidi="fa"' in doc
    assert documents.is_rtl("שלום לכולם") and not documents.is_rtl("Hello", None)
    assert not documents.is_rtl("سلام", "en")                  # a translation is English, whatever the source


def test_pdf_is_written_with_every_script(qapp):
    data = documents.pdf_bytes(PARAS + ["سلام به همه", "大家好，欢迎。"] + ["Lorem ipsum dolor. " * 60] * 12, META)
    assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page\r") + data.count(b"/Type /Page/") >= 1
    assert len(data) > 2000


def test_batch_writes_word_and_pdf_and_reads_word_back(media_dir, fake_engine, qapp):
    media = media_dir / "a.mp3"
    events = []
    core.run_batch(core.Settings(formats=("docx", "pdf")), core.JobQueue([media]),
                   lambda k, **d: events.append(k), threading.Event(), fake_engine())
    docx, pdf = (core.output_path(media, None, f) for f in ("docx", "pdf"))
    assert "file_done" in events and pdf.read_bytes().startswith(b"%PDF-")
    assert core.read_transcript([pdf, docx]) == [(-1.0, -1.0, "Hello there. This is a test.")]
    assert not list(media_dir.glob("*.partial.*"))             # the in-progress text copy is cleaned up
