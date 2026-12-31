"""Compile developer-owned UI XML into an internal module for the frozen EXE."""

import argparse
from pathlib import Path
import ast
from pprint import pformat

from spt_desktop.ui_text_xml import CATALOG_FILE, load_strings
from spt_desktop.event_messages import MESSAGE_KEYS


OUTPUT_FILE = Path(__file__).resolve().parent.parent / 'spt_desktop' / '_ui_copy_generated.py'


def _literal_keys(node: ast.AST) -> set[str]:
    """Extract only constant UI IDs, including both sides of a ternary."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _literal_keys(node.body) | _literal_keys(node.orelse)
    return set()


def referenced_ui_keys(root: Path = CATALOG_FILE.parent.parent.parent) -> set[str]:
    """Read checked-in sources without importing or running GUI modules."""
    keys: set[str] = set()
    legacy = ('spt_desktop/app.py', 'spt_desktop/ui_views.py', 'spt_desktop/kkp_window.py',
              'spt_desktop/audit_program_window.py', 'spt_gui.py')
    paths = [root / relative for relative in (*legacy, 'spt_qt.py')]
    paths.extend(sorted((root / 'spt_desktop').glob('qt_*.py')))
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in ('copy_text', 'format_text', 'action_button', '_layout_label')
                    and node.args):
                keys.update(_literal_keys(node.args[0]))
    return keys


_DYNAMIC_UI_KEYS = frozenset({
    'form.npwp.help', 'form.year.help',
    'form.npwp.error', 'form.year.error',
    'selection.shortcuts.all', 'selection.shortcuts.latest',
    'selection.shortcuts.pph21', 'selection.shortcuts.unifikasi', 'selection.shortcuts.ppn',
    'selection.table.type', 'selection.table.period',
    'selection.table.model', 'selection.table.id',
    'audit_program.tab.case', 'audit_program.tab.business_process',
    'audit_program.tab.positions', 'audit_program.tab.general',
    'audit_program.tab.uraian', 'audit_program.tab.borrow',
    'audit_program.tab.attachments',
    'audit_program.load_live', 'audit_program.save', 'audit_program.remove_position',
    'audit_program.edit_uraian', 'audit_program.apply_position',
    'audit_program.loading', 'audit_program.stopping',
    'audit_program.loaded_live', 'audit_program.error.start', 'audit_program.error.load',
    'audit_program.upload.action', 'audit_program.upload.document_type',
    'audit_program.upload.document_no', 'audit_program.upload.taxpayer_document',
    'audit_program.upload.document_date', 'audit_program.upload.receipt_date',
    'audit_program.upload.subject', 'audit_program.upload.sender',
    'audit_program.upload.originality', 'audit_program.upload.description',
    'audit_program.upload.notes', 'audit_program.upload.tag',
    'audit_program.upload.classification', 'audit_program.upload.language',
    'audit_program.upload.physical_document', 'audit_program.upload.tax_year',
    'audit_program.upload.tax_month', 'audit_program.upload.archive',
    'audit_program.upload.choose_file', 'audit_program.upload.no_file',
    'audit_program.upload.max_size', 'audit_program.error.upload_file',
    'audit_program.error.upload_date', 'audit_program.error.upload_required',
    'audit_program.error.upload_tax_year',
    'audit_program.field.attachment_number',
    'audit_program.field.case_url', 'audit_program.field.document_version', 'audit_program.field.purpose',
    'audit_program.field.period_start', 'audit_program.field.period_end', 'audit_program.field.working_paper',
    'audit_program.field.return_type', 'audit_program.field.position', 'audit_program.field.objective',
    'audit_program.field.method', 'audit_program.field.technique', 'audit_program.field.procedure',
    'audit_program.field.assignee',
    'audit_program.field.documents_to_borrow',
    'audit_program.borrow.document', 'audit_program.borrow.remark',
    'audit_program.borrow.add', 'audit_program.borrow.edit',
    'audit_program.borrow.remove', 'audit_program.borrow.apply',
    'audit_program.error.case', 'audit_program.error.version', 'audit_program.error.period',
    'audit_program.error.purpose',
    'audit_program.error.papers', 'audit_program.error.position',
    'audit_program.error.position_format', 'audit_program.error.mapping',
    'audit_program.error.duplicate',
    'audit_program.error.document', 'audit_program.error.size',
    'audit_program.error.text',
    'wp_picker.empty', 'wp_picker.empty_audit', 'wp_picker.error', 'wp_picker.partial',
})


def validate_referenced_ui_keys(strings: dict[str, str], root: Path) -> None:
    """Fail the build if referenced static or bounded dynamic IDs are missing."""
    missing = (referenced_ui_keys(root) | _DYNAMIC_UI_KEYS | MESSAGE_KEYS) - strings.keys()
    if missing:
        raise ValueError('UI XML is missing referenced IDs: ' + ', '.join(sorted(missing)))


def generate(source: Path = CATALOG_FILE, target: Path = OUTPUT_FILE) -> Path:
    """Create Python constants from validated XML; no runtime XML is distributed."""
    strings = load_strings(source)
    validate_referenced_ui_keys(strings, Path(__file__).resolve().parent.parent)
    module = ('"""Generated at build time from resources/ui/id-ID.xml. Do not edit."""\n'
              'STRINGS = ' + pformat(strings, width=100, sort_dicts=True) + '\n')
    destination = Path(target)
    destination.write_text(module, encoding='utf-8')
    return destination


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=CATALOG_FILE)
    parser.add_argument('--output', type=Path, default=OUTPUT_FILE)
    args = parser.parse_args()
    generate(args.source, args.output)


if __name__ == '__main__':
    main()
