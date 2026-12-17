import base64
import io
import subprocess
import unittest
import zipfile
from unittest.mock import patch

from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from tools.documents import MAX_BYTES, MAX_CHARS, extract


def encoded(raw):
    return base64.b64encode(raw).decode('ascii')


def docx(xml, extra=0):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', xml)
        if extra:
            archive.writestr('other', b'a' * extra)
    return encoded(buffer.getvalue())


def pdf(encrypted=False):
    buffer = io.BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    font = DictionaryObject({NameObject(k): NameObject(v) for k, v in
                             [('/Type', '/Font'), ('/Subtype', '/Type1'), ('/BaseFont', '/Helvetica')]})
    page['/Resources'][NameObject('/Font')] = DictionaryObject({NameObject('/F1'): font})
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 12 Tf 10 100 Td (Hello PDF) Tj ET')
    page[NameObject('/Contents')] = stream
    if encrypted:
        writer.encrypt('password')
    writer.write(buffer)
    return encoded(buffer.getvalue())


class DocumentTests(unittest.TestCase):
    def test_text_formats(self):
        for name, text in [('file.TXT', 'سلام'), ('notes.md', '# Title'),
                           ('data.csv', 'x,y\n"a,b","c\nd"')]:
            with self.subTest(name=name):
                self.assertEqual(extract(name, encoded(text.encode('utf-8-sig'))), text)

    def test_invalid_uploads(self):
        for name, data in [('x.exe', 'YQ=='), ('x.txt', '***'), ('x.md', ''),
                           ('x.txt', encoded(b'\xff')), ('x.txt', encoded(b'a\0b')),
                           ('x.csv', encoded(b'"unclosed')), ('x.csv', encoded(b',' * 256)),
                           ('x.pdf', 'YQ=='), ('x.xlsx', 'YQ=='), ('x.docx', 'YQ==')]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                extract(name, data)

    def test_size_limits(self):
        with self.assertRaisesRegex(ValueError, '1 MiB'):
            extract('x.pdf', encoded(b'a' * (MAX_BYTES + 1)))
        with self.assertRaisesRegex(ValueError, 'characters'):
            extract('x.txt', encoded(b'a' * (MAX_CHARS + 1)))

    def test_docx(self):
        xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' \
              '<w:body><w:p><w:r><w:t>Hello</w:t><w:tab/><w:t>world</w:t></w:r></w:p>' \
              '<w:p><w:r><w:t>Next</w:t></w:r></w:p></w:body></w:document>'
        self.assertEqual(extract('report.docx', docx(xml)), 'Hello\tworld\nNext')
        with self.assertRaisesRegex(ValueError, 'archive'):
            extract('large.docx', docx(xml, 16 * MAX_BYTES))
        with self.assertRaises(ValueError):
            extract('entity.docx', docx('<!DOCTYPE x [<!ENTITY x "entity">]>' + xml))

    def test_workbook(self):
        book = Workbook()
        book.active.append(['Name', 'Total'])
        book.active.append(['Ada', 0])
        sheet = book.create_sheet('Totals')
        sheet.append([True, '=1+2'])
        buffer = io.BytesIO()
        book.save(buffer)
        self.assertEqual(extract('stats.xlsx', encoded(buffer.getvalue())),
                         '[Sheet]\nName\tTotal\nAda\t0\n[Totals]\nTrue\t=1+2')
        sheet['A5001'] = 'sparse'
        buffer = io.BytesIO()
        book.save(buffer)
        with self.assertRaisesRegex(ValueError, 'rows'):
            extract('sparse.xlsx', encoded(buffer.getvalue()))

    def test_pdf(self):
        self.assertEqual(extract('file.pdf', pdf()), 'Hello PDF')
        with self.assertRaisesRegex(ValueError, 'Encrypted'):
            extract('protected.pdf', pdf(encrypted=True))

    def test_timeout(self):
        with patch('tools.documents.subprocess.run', side_effect=subprocess.TimeoutExpired('parser', 6)):
            with self.assertRaisesRegex(ValueError, 'timed out'):
                extract('file.pdf', 'YQ==')
