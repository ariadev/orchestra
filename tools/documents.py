"""Extract plain text from a small upload. Never use the supplied name as a path."""

import base64
import csv
import io
import subprocess
import sys
import zipfile

MAX_BYTES = 1024 * 1024
MAX_CHARS = 50_000
_FORMATS = {'txt', 'md', 'csv', 'pdf', 'docx', 'xlsx'}


class _Rejected(ValueError):
    pass


def _collect(parts):
    output = io.StringIO()
    for part in parts:
        if output.tell() + len(part) > MAX_CHARS:
            raise _Rejected(f'Document exceeds {MAX_CHARS} extracted characters.')
        output.write(part)
    text = output.getvalue().strip()
    if not text or '\x00' in text:
        raise _Rejected('Document contains no readable text.')
    return text


def _pdf(raw):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        raise _Rejected('Encrypted PDFs are not supported.')
    if len(reader.pages) > 100:
        raise _Rejected('PDF exceeds 100 pages.')
    for page in reader.pages:
        yield page.extract_text()
        yield '\n'


def _office(raw, fmt):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = archive.infolist()
        if (len(files) > 512 or len(set(archive.namelist())) != len(files)
                or sum(f.file_size for f in files) > 16 * MAX_BYTES
                or any(f.flag_bits & 1 or f.compress_type not in
                       (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for f in files)):
            raise _Rejected('Office archive is too large, encrypted or unsupported.')
        if fmt == 'docx':
            from defusedxml.ElementTree import iterparse

            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            separators = {ns + 'p': '\n', ns + 'tab': '\t', ns + 'br': '\n'}
            with archive.open('word/document.xml') as xml:
                for _, node in iterparse(xml, forbid_dtd=True):
                    if node.tag == ns + 't':
                        yield node.text or ''
                    elif node.tag in separators:
                        yield separators[node.tag]
                    node.clear()
            return

    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
    try:
        for sheet in book.worksheets:
            # Ignore untrusted declared dimensions. Only iterate actual rows.
            sheet.reset_dimensions()
            started = False
            for number, row in enumerate(sheet.values, 1):
                if number > 5000 or len(row) > 256:
                    raise _Rejected('Worksheet exceeds 5000 rows or 256 columns.')
                if not any(value is not None for value in row):
                    continue
                if not started:
                    yield f'[{sheet.title}]\n'
                    started = True
                for index, value in enumerate(row):
                    if index:
                        yield '\t'
                    if value is not None:
                        yield str(value)
                yield '\n'
    finally:
        book.close()


def extract(name: str, data: str) -> str:
    """Decode raw base64, raising ValueError rather than returning partial text."""
    fmt = name.rpartition('.')[2].lower() if isinstance(name, str) and '.' in name else ''
    if fmt not in _FORMATS:
        raise ValueError('Supported documents: txt, md, csv, pdf, docx, xlsx.')
    if not isinstance(data, str) or len(data) > 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError('Expected base64 document of at most 1 MiB.')
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError('Invalid base64 document.') from None
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError('Document must be nonempty and at most 1 MiB.')
    if fmt in {'txt', 'md', 'csv'}:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError('Text documents must be UTF-8.') from None
        result = _collect([text])
        if fmt == 'csv':
            # Preserve the original quoting, including embedded newlines.
            try:
                for number, row in enumerate(csv.reader(io.StringIO(text, newline=''), strict=True), 1):
                    if number > 5000 or len(row) > 256:
                        raise _Rejected('CSV exceeds 5000 rows or 256 columns.')
            except csv.Error:
                raise ValueError('Invalid CSV.') from None
        return result

    # Compressed PDF streams and malicious XML can exhaust parser resources
    # before any text is returned. Keep them out of the server process.
    try:
        child = subprocess.run([sys.executable, '-I', __file__, fmt], input=raw,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6)
    except subprocess.TimeoutExpired:
        raise ValueError('Document extraction timed out.') from None
    if child.returncode == 2 and child.stdout:
        raise ValueError(child.stdout.decode('utf-8'))
    if child.returncode or not child.stdout:
        raise ValueError(f'Invalid or excessively complex {fmt.upper()} document.')
    return child.stdout.decode('utf-8')


if __name__ == '__main__':
    if sys.platform.startswith('linux'):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (384 * MAX_BYTES,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    import os

    os.environ['OPENPYXL_LXML'] = 'False'
    os.environ['OPENPYXL_DEFUSEDXML'] = 'True'
    os.environ['OPENBLAS_NUM_THREADS'] = '1'
    payload = sys.stdin.buffer.read(MAX_BYTES)
    kind = sys.argv[1]
    try:
        extracted = _collect(_pdf(payload) if kind == 'pdf' else _office(payload, kind))
    except _Rejected as error:
        sys.stdout.buffer.write(str(error).encode('utf-8'))
        sys.exit(2)
    sys.stdout.buffer.write(extracted.encode('utf-8'))
