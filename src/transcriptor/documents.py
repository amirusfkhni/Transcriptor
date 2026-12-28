"""Word (.docx) and PDF transcripts.

Word files are written directly as Office Open XML, so no extra library is needed. PDFs are laid
out by Qt, which shapes Arabic and Persian script, handles right-to-left text and falls back to
other installed fonts for scripts the main font lacks.
"""

import io
import os
import re
import sys
import time
import zipfile
from html import escape as html_escape
from pathlib import Path
from xml.sax.saxutils import escape

from . import core

# Languages written from right to left (Whisper's codes).
RTL_LANGUAGES = frozenset({"ar", "ckb", "fa", "he", "ur", "ps", "yi", "sd"})
_RTL_CHARS = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")
_LETTERS = re.compile(r"[^\W\d_]")


def is_rtl(text: str, language: str | None = None) -> bool:
    """Right-to-left by language, or (when it is unknown) by the letters themselves."""
    if language:
        return language in RTL_LANGUAGES
    sample = text[:2000]
    letters = len(_LETTERS.findall(sample))
    return bool(letters) and len(_RTL_CHARS.findall(sample)) > letters / 2


def language_name(code: str | None) -> str:
    from .core import LANGUAGE_NAMES
    return LANGUAGE_NAMES.get(code, code or "")


def _parts(paragraphs: list, meta: dict) -> tuple[str, str]:
    """The document's title and the line under it."""
    title = Path(meta.get("file") or "Transcript").stem
    bits = [language_name(meta.get("language"))]
    if meta.get("task") == "translate":
        bits = ["Translated into English"]
    if meta.get("duration"):
        from .core import format_duration
        bits.append(format_duration(meta["duration"]))
    bits.append(time.strftime("%d %B %Y").lstrip("0"))
    return title, "  ·  ".join(b for b in bits if b)


# --------------------------------------------------------------------------- #
# Word
# --------------------------------------------------------------------------- #
_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults>
<w:rPrDefault><w:rPr><w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi" w:cstheme="minorBidi"/>
<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="40"/></w:pPr>
<w:rPr><w:b/><w:bCs/><w:sz w:val="40"/><w:szCs w:val="40"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="360"/></w:pPr>
<w:rPr><w:color w:val="6B6B6B"/><w:sz w:val="19"/><w:szCs w:val="19"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="320" w:after="120"/>
<w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:bCs/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:spacing w:after="20"/></w:pPr></w:style>
<w:style w:type="paragraph" w:customStyle="1" w:styleId="Source"><w:name w:val="Quote source"/><w:basedOn w:val="Subtitle"/>
<w:pPr><w:spacing w:after="200"/></w:pPr></w:style>
<w:style w:type="paragraph" w:customStyle="1" w:styleId="QuoteNote"><w:name w:val="Quote note"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:i/><w:iCs/></w:rPr></w:style>
</w:styles>"""


def _w_paragraph(text: str, style: str | None, rtl: bool, lang: str | None) -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:bidi/>" if rtl else "")
    rpr = "<w:rtl/>" if rtl else ""
    if lang:
        rpr += f'<w:lang w:bidi="{lang}"/>' if rtl else f'<w:lang w:val="{lang}"/>'
    lines = core.printable(text).split("\n")
    runs = '<w:br/>'.join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in lines)
    return f"<w:p><w:pPr>{ppr}</w:pPr><w:r><w:rPr>{rpr}</w:rPr>{runs}</w:r></w:p>"


def docx_bytes(paragraphs: list, meta: dict | None = None) -> bytes:
    """A Word document: the recording's name, a line about it, then the transcript. A paragraph can
    also be (style, text), with one of the styles above."""
    meta = meta or {}
    styles = [None if isinstance(p, str) else p[0] for p in paragraphs]
    paragraphs = [p if isinstance(p, str) else p[1] for p in paragraphs]
    title, subtitle = _parts(paragraphs, meta)
    lang = None if meta.get("task") == "translate" else meta.get("language")
    rtl = is_rtl(" ".join(paragraphs), "en" if meta.get("task") == "translate" else lang)
    body = [_w_paragraph(title, "Title", is_rtl(title), None), _w_paragraph(subtitle, "Subtitle", rtl, None)]
    both = meta.get("both")                              # two languages: each paragraph has its own direction
    body += [_w_paragraph(p, style, is_rtl(p) if both else rtl, lang)
             for style, p in zip(styles, paragraphs, strict=True) if p.strip()]
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body>" + "".join(body) +
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'          # A4, 2.2 cm margins
                '<w:pgMar w:top="1247" w:right="1247" w:bottom="1247" w:left="1247" w:header="708" '
                'w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>')
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    core_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f"<dc:title>{escape(title)}</dc:title>"
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created>'
                "</cp:coreProperties>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/styles.xml", _STYLES)
        z.writestr("word/document.xml", document)
        z.writestr("docProps/core.xml", core_xml)
    return out.getvalue()


def read_docx(path) -> list:
    """The transcript paragraphs of a .docx written by docx_bytes (title and subtitle left out)."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    out = []
    for p in re.findall(r"<w:p>(.*?)</w:p>", xml, re.S):
        if 'w:pStyle w:val="Title"' in p or 'w:pStyle w:val="Subtitle"' in p:
            continue
        text = "\n".join("".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", part, re.S))
                         for part in p.split("<w:br/>"))
        text = (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                .replace("&apos;", "'").replace("&amp;", "&"))
        if text.strip():
            out.append(text)
    return out


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _qt():
    """Qt's text layout needs an application object; the command line has none yet."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        if (sys.platform not in ("win32", "darwin") and not os.environ.get("QT_QPA_PLATFORM")
                and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))):
            os.environ["QT_QPA_PLATFORM"] = "offscreen"             # a server without a screen
        app = QApplication(["transcriptor"])
    return app


def pdf_bytes(paragraphs: list, meta: dict | None = None) -> bytes:
    """An A4 PDF laid out like the Word document, with page numbers."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF
    from PySide6.QtGui import QFont, QFontDatabase, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    _qt()
    meta = meta or {}
    title, subtitle = _parts(paragraphs, meta)
    lang = "en" if meta.get("task") == "translate" else meta.get("language")
    direction = "rtl" if is_rtl(" ".join(paragraphs), lang) else "ltr"
    align = "right" if direction == "rtl" else "left"
    html = [f'<html><body dir="{direction}">',
            f'<p dir="{"rtl" if is_rtl(title) else "ltr"}" style="font-size:20pt; font-weight:600; '
            f'margin-bottom:2pt;">{html_escape(title)}</p>',
            f'<p align="{align}" style="font-size:9.5pt; color:#6b6b6b; margin-bottom:18pt;">'
            f'{html_escape(subtitle)}</p>']
    for p in paragraphs:
        if p.strip():
            text = html_escape(p).replace("\n", "<br/>")
            html.append(f'<p align="{align}" style="margin-bottom:9pt; line-height:140%;">{text}</p>')
    html.append("</body></html>")

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setTitle(title)
    writer.setCreator("Transcriptor")
    writer.setResolution(300)
    # QTextDocument adds 2 cm margins and page numbers itself when it paginates for the writer
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait,
                                     QMarginsF(2, 2, 2, 2), QPageLayout.Millimeter))
    doc = QTextDocument()
    font = QFont(QFontDatabase.systemFont(QFontDatabase.GeneralFont).family())
    font.setPointSizeF(11)
    doc.setDefaultFont(font)
    doc.setHtml("".join(html))
    doc.print_(writer)
    buffer.close()
    return bytes(data)
