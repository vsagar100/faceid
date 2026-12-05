"""Self-contained XLSX evidence, metadata and report-ready panels; no linked images."""
import base64
from collections import Counter
from io import BytesIO
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

GREEN = '28694E'
PALE = 'EDF4ED'
LABELS = {'pending': 'Pending review', 'confirmed': 'Confirmed by reviewer', 'rejected': 'Rejected by reviewer',
          'uncertain': 'Uncertain', 'expired': 'Expired without review', 'cleared': 'Cleared without review'}


def write(cell, value):
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub('', value)[:32767]
        cell.data_type = 's'  # User notes/titles must never become Excel formulae.
    else:
        cell.value = value
    cell.alignment = Alignment(vertical='top', wrap_text=True)
    cell.font = Font(name='Calibri', size=11, color='26382C')


def embed(sheet, encoded, anchor, size):
    if not encoded:
        write(sheet[anchor], 'No image retained')
        return
    image = Image(BytesIO(base64.b64decode(encoded, validate=True)))
    image.width = image.height = size
    sheet.add_image(image, anchor)


def header(sheet, row, titles):
    for column, title in enumerate(titles, 1):
        cell = sheet.cell(row, column)
        write(cell, title)
        cell.fill = PatternFill('solid', fgColor=GREEN)
        cell.font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
    sheet.row_dimensions[row].height = 30


def build_workbook(records, metadata, title='FaceID review evidence', prepared_by=''):
    workbook = Workbook()
    overview = workbook.active
    overview.title = 'Overview'
    evidence = workbook.create_sheet('Review evidence')
    panels = workbook.create_sheet('Report panels')
    provenance = workbook.create_sheet('Provenance')
    for sheet in workbook:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_options.horizontalCentered = True
        sheet.sheet_properties.outlinePr.summaryRight = False
    header(overview, 1, [title, 'Value'])
    overview.column_dimensions['A'].width = 33
    overview.column_dimensions['B'].width = 100
    entries = [('Prepared by', prepared_by), ('Export time (UTC)', metadata['exported_at']),
               ('Application', metadata['version']), ('Exported records', len(records)),
               ('Scope', 'Controlled demonstrative research. Reviewer outcomes are not independent ground truth.'),
               ('Scores', 'Cosine similarities, not identity probabilities; thresholds remain provisional.'),
               ('Images', 'Probe and enrollment references are embedded inside this workbook, not linked externally.'),
               ('Privacy', 'This exported workbook is not encrypted. Handle images under your study consent and retention policy.'),
               ('Dates', 'All exported timestamps and date filters use UTC.'),
               ('Selection / filters', metadata.get('selection', ''))]
    entries += [(LABELS[key], value) for key, value in Counter(record['status'] for record in records).items()]
    for row, (key, value) in enumerate(entries, 2):
        write(overview.cell(row, 1), key)
        write(overview.cell(row, 2), value)
        overview.row_dimensions[row].height = 34 if isinstance(value, str) and len(value) > 80 else 24
    titles = ['No.', 'Participant', 'Review outcome', 'Captured (UTC)', 'Reviewed (UTC)', 'Source',
              'Cosine similarity', 'Identity gap', 'Observations', 'Reviewer / notes', 'Probe image', 'Enrollment reference']
    header(evidence, 1, titles)
    widths = [7, 14, 26, 29, 29, 13, 15, 15, 14, 45, 21, 24]
    for column, width in enumerate(widths, 1):
        evidence.column_dimensions[get_column_letter(column)].width = width
    evidence.freeze_panes = 'C2'
    evidence.auto_filter.ref = f'A1:L{len(records)+1}'
    evidence.print_title_rows = '1:1'
    evidence.page_setup.orientation = 'landscape'
    evidence.page_setup.paperSize = evidence.PAPERSIZE_A3
    evidence.page_setup.fitToWidth = 1
    evidence.page_setup.fitToHeight = 0
    header(provenance, 1, ['Evidence ID', 'Participant', 'Model / preprocessing contract', 'Policy version',
                           'Cosine threshold', 'Margin threshold', 'Gallery version', 'Capture session',
                           'Saved (UTC)', 'Reviewer', 'Notes'])
    for column, width in enumerate([38, 14, 90, 30, 20, 20, 38, 38, 29, 24, 70], 1):
        provenance.column_dimensions[get_column_letter(column)].width = width
    provenance.freeze_panes = 'A2'
    for index, record in enumerate(records, 1):
        row = index + 1
        values = [index, record['participant'], LABELS[record['status']], record['captured_at'],
                  record.get('reviewed_at', ''), record['source'], record['score'], record.get('gap'),
                  record['samples'], '\n'.join(filter(None, [record.get('reviewer', ''), record.get('notes', '')]))]
        for column, value in enumerate(values, 1):
            write(evidence.cell(row, column), value)
            if index % 2 == 0:
                evidence.cell(row, column).fill = PatternFill('solid', fgColor=PALE)
        evidence.cell(row, 7).number_format = '0.000'
        evidence.cell(row, 8).number_format = '0.000'
        evidence.row_dimensions[row].height = 100
        embed(evidence, record.get('evidence'), f'K{row}', 120)
        embed(evidence, record.get('reference'), f'L{row}', 120)
        raw = [record['id'], record['participant'], record.get('model', ''), record.get('policy', ''),
               record.get('threshold'), record.get('margin_threshold'), record.get('gallery_version', ''),
               record.get('session', ''), record.get('saved_at', ''), record.get('reviewer', ''), record.get('notes', '')]
        for column, value in enumerate(raw, 1):
            write(provenance.cell(row, column), value)
        provenance.row_dimensions[row].height = 45
        start = (index-1) * 18 + 1
        panels.merge_cells(start_row=start, start_column=1, end_row=start, end_column=8)
        write(panels.cell(start, 1), f"Evidence {index:03d} · {record['participant']} · {LABELS[record['status']]}")
        panels.cell(start, 1).fill = PatternFill('solid', fgColor=GREEN)
        panels.cell(start, 1).font = Font(name='Calibri', size=14, bold=True, color='FFFFFF')
        panels.row_dimensions[start].height = 32
        panels.merge_cells(start_row=start+1, start_column=2, end_row=start+1, end_column=4)
        panels.merge_cells(start_row=start+1, start_column=5, end_row=start+1, end_column=7)
        panels.row_dimensions[start+1].height = 27
        write(panels.cell(start+1, 2), 'Probe observation')
        write(panels.cell(start+1, 5), 'Enrollment reference')
        embed(panels, record.get('evidence'), f'B{start+2}', 160)
        embed(panels, record.get('reference'), f'E{start+2}', 160)
        for offset in range(2, 11):
            panels.row_dimensions[start+offset].height = 16
        lines = [f"Cosine {record['score']:.3f} | {record['samples']} observation(s) | {record['source']}",
                 f"Captured UTC: {record['captured_at']} | Reviewed UTC: {record.get('reviewed_at') or 'Not reviewed'}",
                 f"Reviewer: {record.get('reviewer') or 'Not specified'} | Notes: {record.get('notes') or 'None'}",
                 f"Evidence ID: {record['id']}",
                 'Demonstrative evidence; similarity and human confirmation do not establish identity or research accuracy.']
        for offset, text in enumerate(lines, 11):
            panels.merge_cells(start_row=start+offset, start_column=1, end_row=start+offset, end_column=8)
            write(panels.cell(start+offset, 1), text)
            panels.row_dimensions[start+offset].height = 34 if offset in (12, 13, 15) else 24
        if index < len(records):
            panels.row_breaks.append(Break(id=start+17))
    for column in range(1, 9):
        panels.column_dimensions[get_column_letter(column)].width = 12
    panels.page_setup.paperSize = panels.PAPERSIZE_A4
    panels.page_setup.orientation = 'portrait'
    panels.page_setup.fitToWidth = 1
    panels.page_setup.fitToHeight = 0
    panels.print_area = f'A1:H{len(records)*18}'
    overview.freeze_panes = 'B2'
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
