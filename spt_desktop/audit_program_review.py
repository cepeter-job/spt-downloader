"""Presentation and input validation shared by the Audit Program editors."""

from datetime import date
import re

from .audit_program_api import UPLOAD_LANGUAGE_OPTIONS, UPLOAD_MONTH_OPTIONS, valid_upload_fields
from .audit_program_payload import _DETAIL_COLLECTION, _detail_records, detail_row_diff
from .ui_copy import copy_text, format_text


def post_confirmation_text(packet, draft, overlay, baseline, catalog, deletion_count):
    baseline_rows = overlay.get(_DETAIL_COLLECTION) if isinstance(overlay, dict) else None
    if not isinstance(baseline_rows, list):
        baseline_rows = _detail_records(baseline.detail_rows, catalog)
    detail_diff = detail_row_diff(baseline_rows, draft.detail_rows, catalog)
    sections = [
        format_text('audit_program.post_confirm_body', case_url=draft.case_url,
                    tin=packet['tin'], taxpayer=packet['taxpayer'], period_start=draft.period_start,
                    period_end=draft.period_end, papers='; '.join(draft.working_papers),
                    positions=len(draft.positions)),
        copy_text('audit_program.post_confirm_drift', **packet['diff']),
        copy_text(
            'audit_program.post_confirm_checklist',
            incomplete_positions=sum(
                not (item.method.strip() and item.procedure.strip() and item.assignee.strip())
                for item in draft.positions),
            empty_papers=sum(
                not any(item.working_paper == paper for item in draft.positions)
                for paper in draft.working_papers),
            empty_borrow=int(not draft.documents_to_borrow)),
        copy_text('audit_program.post_confirm_detail', count=len(draft.detail_rows), **detail_diff),
    ]
    if not draft.detail_rows and detail_diff['removed']:
        sections.append(copy_text('audit_program.post_confirm_detail_clear'))
    if deletion_count:
        sections.append(copy_text('audit_program.post_confirm_lampiran', count=deletion_count))
    sections.append(copy_text('audit_program.post_confirm_local'))
    return '\n\n'.join(sections)


def _upload_wire_date(text):
    match = re.fullmatch(r'([0-9]{2})-([0-9]{2})-([0-9]{4})', text)
    if match is None:
        raise ValueError('invalid upload date')
    day, month, year = (int(part) for part in match.groups())
    return date(year, month, day).isoformat()


def upload_fields_from_text(values, path):
    values = {name: value.strip() for name, value in values.items()}
    label = values.pop('label')
    if not label:
        return None, 'audit_program.error.upload_label'
    if not path:
        return None, 'audit_program.error.upload_file'
    try:
        for key in ('document_date', 'receipt_date'):
            values[key] = _upload_wire_date(values[key])
    except ValueError:
        return None, 'audit_program.error.upload_date'
    if not values['subject'] or not values['sender']:
        return None, 'audit_program.error.upload_required'
    tax_year = values['tax_year']
    if tax_year and (re.fullmatch(r'[0-9]{4}', tax_year) is None
                     or not 1980 <= int(tax_year) <= date.today().year):
        return None, 'audit_program.error.upload_tax_year'
    values['document_no'] = values['document_no'] or label
    values['language'] = dict(UPLOAD_LANGUAGE_OPTIONS).get(values['language'], '')
    values['tax_month'] = dict(UPLOAD_MONTH_OPTIONS).get(values['tax_month'], '')
    if not valid_upload_fields(values):
        return None, 'audit_program.error.upload_required'
    return values, None


def upload_confirmation_text(packet):
    fields = packet['upload_fields']
    shown = {
        **fields,
        'language': {code: name for name, code in UPLOAD_LANGUAGE_OPTIONS}.get(fields['language'], ''),
        'tax_month': {code: name for name, code in UPLOAD_MONTH_OPTIONS}.get(fields['tax_month'], ''),
    }
    for key in ('document_date', 'receipt_date'):
        value = fields[key]
        shown[key] = f'{value[8:10]}-{value[5:7]}-{value[:4]}'
    body = format_text(
        'audit_program.upload_confirm_body', case_url=packet['case_url'],
        taxpayer=packet['taxpayer'], tin=packet['tin'], filename=packet['filename'],
        size=packet['size'], sha256=packet['sha256'], document_number=packet['document_number'])
    keys = ('document_no', 'document_date', 'receipt_date', 'subject', 'sender', 'originality',
            'description', 'notes', 'tag', 'language', 'tax_year', 'tax_month')
    details = '\n'.join(f'{copy_text(f"audit_program.upload.{key}")}: {shown[key]}' for key in keys)
    return f'{body}\n\n{details}'
