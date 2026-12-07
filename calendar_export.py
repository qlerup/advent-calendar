from io import BytesIO
from pathlib import Path
from mimetypes import guess_type
import re
from tempfile import TemporaryFile
from xml.sax.saxutils import escape
from zipfile import ZipFile

import reportlab
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer


font_dir = Path(reportlab.__file__).parent / 'fonts'
pdfmetrics.registerFont(TTFont('Calendar', str(font_dir / 'Vera.ttf')))
pdfmetrics.registerFont(TTFont('CalendarBold', str(font_dir / 'VeraBd.ttf')))
green = colors.HexColor('#204d3c')
title_style = ParagraphStyle('Title', fontName='CalendarBold', fontSize=24, leading=30, textColor=green)
door_style = ParagraphStyle('Door', fontName='CalendarBold', fontSize=14, leading=20, textColor=green,
                           spaceBefore=14, spaceAfter=6, keepWithNext=True)
text_style = ParagraphStyle('Text', fontName='Calendar', fontSize=10.5, leading=16, spaceAfter=5)


def door_name(num):
    return f'Låge {num:02}' if num <= 24 else f'{num - 24}. advent'


def calendar_pdf(title, entries, cover=None):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, title=title, leftMargin=48, rightMargin=48)
    story = [Paragraph(escape(title), title_style), Spacer(1, 10)]
    if cover:
        story.append(Image(BytesIO(cover), width=doc.width - 12, height=235, kind='proportional'))
    for num, day, body, link, files in entries:
        story.append(Paragraph(f'{door_name(num)} · {day:%d.%m.%Y}', door_style))
        if body:
            story.append(Paragraph('<br/>'.join(escape(body).splitlines()), text_style))
        if link:
            story.append(Paragraph(escape(link), text_style))
        if not (body or link):
            story.append(Paragraph('Vedhæftede filer' if files else 'Tom låge', text_style))
        for _, name in files:
            story.append(Paragraph(escape(name), text_style))
    doc.build(story)
    output.seek(0)
    return output


def archive_name(name, used):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name.replace('\\', '/').split('/')[-1]).strip(' .') or 'fil'
    if re.fullmatch(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])', name.split('.')[0], re.I):
        name = '_' + name
    candidate = name
    index = 2
    while candidate.casefold() in used:
        candidate = f'{Path(name).stem} ({index}){Path(name).suffix}'
        index += 1
    used.add(candidate.casefold())
    return candidate


def build_export(title, entries, media_type, read_file, cover=None):
    def is_media(name):
        mime = media_type(name) or guess_type(name)[0] or ''
        return mime.startswith(('image/', 'video/'))

    has_media = any(is_media(name) for *_, files in entries for _, name in files)
    if not has_media:
        pdf = calendar_pdf(title, entries, cover)
        if any(files for *_, files in entries):
            writer = PdfWriter(clone_from=PdfReader(pdf))
            for num, _, _, _, files in entries:
                used = set()
                for fid, name in files:
                    writer.add_attachment(f'{door_name(num)} - {archive_name(name, used)}', b''.join(read_file(fid)))
            pdf = BytesIO()
            writer.write(pdf)
            pdf.seek(0)
        return pdf, 'pdf', 'application/pdf'

    # Compose mounts the temporary directory in memory. Keep one decrypted file in Python at a time.
    output = TemporaryFile()
    try:
        with ZipFile(output, 'w') as archive:
            if cover:
                archive.writestr('Forside.webp', cover)
            for entry in entries:
                num, _, body, link, files = entry
                folder = door_name(num) + '/'
                archive.writestr(folder, b'')
                used = set()
                if body or link:
                    archive.writestr(folder + 'Tekst.pdf', calendar_pdf(title, [entry]).getvalue())
                    used.add('tekst.pdf')
                for fid, name in files:
                    with archive.open(folder + archive_name(name, used), 'w', force_zip64=True) as target:
                        for part in read_file(fid):
                            target.write(part)
        output.seek(0)
        return output, 'zip', 'application/zip'
    except BaseException:
        output.close()
        raise
