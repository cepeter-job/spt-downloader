"""Bound the XML-only KKP and SPT packages before openpyxl allocates cells."""

import posixpath
import re
from dataclasses import dataclass
from xml.parsers import expat
from zipfile import ZipFile

from openpyxl.utils.cell import column_index_from_string

_MAX_BYTES = 64 * 1024 * 1024
_MAX_ROWS = 25_000
_MAX_COLUMNS = 64
_MAX_RANGE_CELLS = 300_000
_MAX_MERGED_CELLS = 20_000
_MAX_WORKBOOK_CELLS = 400_000
_MAX_WORKBOOK_ROWS = 80_000
_MAX_XML_ELEMENTS = 1_500_000
_MAX_METADATA_ELEMENTS = 120_000
_CELL = re.compile(r'([A-Z]{1,3})([1-9][0-9]{0,4})')
_ROW = re.compile(r'[1-9][0-9]{0,4}')
_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main '
_OFFICE_ID = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships id'
_LAYOUT_ERROR = 'XLSX layout exceeds supported bounds or contains invalid coordinates'


@dataclass(frozen=True)
class PackageLimits:
    max_bytes: int
    max_rows: int
    max_columns: int
    max_range_cells: int
    max_merged_cells: int
    max_workbook_cells: int
    max_workbook_rows: int
    max_xml_elements: int
    max_metadata_elements: int


def default_limits():
    """Read shared limits at call time so existing monkeypatch gates stay exact."""
    return PackageLimits(
        _MAX_BYTES, _MAX_ROWS, _MAX_COLUMNS, _MAX_RANGE_CELLS,
        _MAX_MERGED_CELLS, _MAX_WORKBOOK_CELLS, _MAX_WORKBOOK_ROWS,
        _MAX_XML_ELEMENTS, _MAX_METADATA_ELEMENTS)


# Faktur's reviewed source layout has 45 columns. Its writer can emit two
# sheets, so the shared KKP rectangle/cell budgets are too small for a valid
# 7,000-row export. Keep this profile separate and finite.
FAKTUR_LIMITS = PackageLimits(
    max_bytes=256 * 1024 * 1024,
    max_rows=25_000,
    max_columns=64,
    max_range_cells=1_200_000,
    max_merged_cells=_MAX_MERGED_CELLS,
    max_workbook_cells=2_400_000,
    max_workbook_rows=_MAX_WORKBOOK_ROWS,
    max_xml_elements=10_000_000,
    max_metadata_elements=5_000_000,
)


def _coordinates(reference):
    match = _CELL.fullmatch(reference)
    if not match:
        raise ValueError(_LAYOUT_ERROR)
    return int(match[2]), column_index_from_string(match[1])


class _PartBounds:
    def __init__(self, part, package_names, limits):
        self.directory = posixpath.dirname(posixpath.dirname(part))
        self.package_names = package_names
        self.limits = limits
        self.rows = self.columns = self.cells = self.merged = self.table_cells = 0
        self.physical_rows = self.element_count = 0
        self.element_limit = limits.max_metadata_elements
        self.elements = []
        self.sheet_ids = set()
        self.relationship_ids = set()
        self.targets = set()

    def _extent(self, row, column):
        self.rows = max(self.rows, row)
        self.columns = max(self.columns, column)
        limits = self.limits
        if (self.rows > limits.max_rows or self.columns > limits.max_columns
                or self.rows * self.columns > limits.max_range_cells):
            raise ValueError(_LAYOUT_ERROR)

    def _range(self, reference):
        first, _, last = reference.partition(':')
        top, left = _coordinates(first)
        bottom, right = _coordinates(last or first)
        self._extent(bottom, right)
        if top > bottom or left > right:
            raise ValueError(_LAYOUT_ERROR)
        return (bottom - top + 1) * (right - left + 1)

    def _relationship(self, attributes):
        identifier = attributes['Id']
        target = attributes['Target']
        if identifier in self.relationship_ids:
            raise ValueError('Duplicate XLSX relationship ID')
        self.relationship_ids.add(identifier)
        if attributes.get('TargetMode') == 'External':
            if target in self.package_names:
                raise ValueError('External XLSX relationship refers to a package part')
            return
        target = target[1:] if target.startswith('/') else posixpath.join(self.directory, target)
        target = posixpath.normpath(target)
        if target in self.targets:
            raise ValueError('Duplicate XLSX relationship target')
        self.targets.add(target)

    def _sheet(self, identifier):
        if not identifier or identifier in self.sheet_ids or len(self.sheet_ids) >= 64:
            raise ValueError('Unsupported XLSX worksheet references')
        self.sheet_ids.add(identifier)

    def _row(self, reference):
        if not _ROW.fullmatch(reference):
            raise ValueError(_LAYOUT_ERROR)
        self._extent(int(reference), 0)
        self.physical_rows += 1

    def _expanded_range(self, area):
        self.merged += area
        if self.merged > self.limits.max_merged_cells:
            raise ValueError(_LAYOUT_ERROR)

    def _cell(self, name, reference):
        if name != _MAIN + 'c':
            raise ValueError(_LAYOUT_ERROR)
        self._extent(*_coordinates(reference))
        self.cells += 1
        if self.cells > self.limits.max_workbook_cells:
            raise ValueError(_LAYOUT_ERROR)

    def start(self, name, attributes):
        parent = self.elements[-1] if self.elements else None
        if parent is None and name == _MAIN + 'worksheet':
            self.element_limit = self.limits.max_xml_elements
        self.element_count += 1
        if len(self.elements) >= 64 or self.element_count > self.element_limit:
            raise ValueError('XLSX XML exceeds supported bounds')
        self.elements.append(name)
        # openpyxl's range containers and relationship lists use local names.
        local = name.rsplit(' ', 1)[-1]
        if parent == _MAIN + 'row':
            self._cell(name, attributes.get('r', ''))
        elif local == 'Relationship':
            self._relationship(attributes)
        elif local == 'sheet':
            self._sheet(attributes.get(_OFFICE_ID))
        elif name == _MAIN + 'row':
            self._row(attributes.get('r', ''))
        elif local in ('mergeCell', 'hyperlink', 'comment'):
            self._expanded_range(self._range(attributes['ref']))
        elif local in ('dimension', 'table'):
            area = self._range(attributes['ref'])
            if local == 'table':
                self.table_cells += area

    def end(self, _):
        self.elements.pop()


def _reject_doctype(*_):
    raise ValueError('DTD is not supported in XLSX XML')


def _scan_part(archive, entry, names, limits):
    bounds = _PartBounds(entry.filename, names, limits)
    parser = expat.ParserCreate(namespace_separator=' ')
    parser.StartDoctypeDeclHandler = _reject_doctype
    parser.StartElementHandler = bounds.start
    parser.EndElementHandler = bounds.end
    with archive.open(entry) as part:
        for chunk in iter(lambda: part.read(64 * 1024), b''):
            parser.Parse(chunk)
        parser.Parse(b'', True)
    return bounds


def _entries(archive, template):
    entries = archive.infolist()
    names = [entry.filename.casefold() for entry in entries]
    if (len(names) != len(set(names)) or len(names) > 200
            or any(entry.compress_type not in (0, 8) for entry in entries)):
        raise ValueError('Invalid XLSX package')
    if template and any(name.startswith(('xl/externallinks/', 'xl/drawings/', 'xl/pivottables/',
                                          'xl/embeddings/', 'xl/vba')) for name in names):
        raise ValueError('Unsupported KKP template parts')
    if any(not entry.is_dir() and not name.endswith(('.xml', '.rels'))
           for entry, name in zip(entries, names, strict=True)):
        raise ValueError('Unsupported non-XML XLSX parts')
    return entries


def check_package(stream, *, template=False, limits=None):
    """Check all XML parts, including actual rows and cells, on the locked stream."""
    active_limits = default_limits() if limits is None else limits
    with ZipFile(stream) as archive:
        entries = _entries(archive, template)
        size = sum(entry.file_size for entry in entries)
        if size > active_limits.max_bytes:
            raise ValueError('Invalid XLSX package size')
        names = set(archive.namelist())
        cells = grid = tables = rows = elements = 0
        for entry in entries:
            if entry.is_dir():
                continue
            try:
                bounds = _scan_part(archive, entry, names, active_limits)
            except expat.ExpatError as error:
                raise ValueError('Invalid XLSX XML') from error
            cells += bounds.cells + bounds.merged
            grid += bounds.rows * bounds.columns if not bounds.table_cells else 0
            tables += bounds.table_cells
            rows += bounds.physical_rows
            elements += bounds.element_count
            if (max(cells, grid, tables) > active_limits.max_workbook_cells
                    or rows > active_limits.max_workbook_rows
                    or elements > active_limits.max_xml_elements):
                raise ValueError(_LAYOUT_ERROR)
    stream.seek(0)
    return size, max(cells, grid, tables)
