"""Bounded data readers. Never evaluate formulas, links or macro content."""
import csv
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import posixpath
import stat
import zipfile

import openpyxl
from defusedxml import ElementTree


@dataclass(frozen=True)
class ImportLimits:
    file_bytes: int = 25*1024**2
    uncompressed_bytes: int = 100*1024**2
    zip_members: int = 5000
    expansion_ratio: int = 200
    rows: int = 1_000_000
    columns: int = 1000
    cells: int = 2_000_000
    preview_rows: int = 100
    preview_columns: int = 100
    files: int = 20
    total_bytes: int = 100*1024**2


def source_bytes(source,maximum=None):
    if isinstance(source,tuple) and len(source)==2:
        return str(source[0]),bytes(source[1])
    path=Path(source)
    if maximum is not None and path.stat().st_size>maximum:raise ValueError('FILE_SIZE_LIMIT: '+path.name)
    return path.name,path.read_bytes()


def check_source(source,limits):
    name,data=source_bytes(source,limits.file_bytes)
    if len(data)>limits.file_bytes:
        raise ValueError(f'FILE_SIZE_LIMIT: {name}')
    suffix=Path(name).suffix.lower()
    if suffix not in ('.xlsx','.xls','.csv'):
        raise ValueError('UNSUPPORTED_FORMAT: use XLSX, CSV or verified XLS')
    if suffix=='.xlsx':
        if not data.startswith(b'PK'):
            raise ValueError('SIGNATURE_MISMATCH: XLSX must be an unencrypted ZIP workbook')
        with zipfile.ZipFile(BytesIO(data)) as archive:
            members=archive.infolist()
            if len({i.filename for i in members})!=len(members):raise ValueError('DUPLICATE_ZIP_MEMBER')
            if len(members)>limits.zip_members or sum(i.file_size for i in members)>limits.uncompressed_bytes:
                raise ValueError('ZIP_RESOURCE_LIMIT')
            for item in members:
                # ZipInfo normalizes Windows separators while reading. Inspect
                # orig_filename too, before that transformation can hide them.
                original=item.orig_filename
                path=PurePosixPath(original)
                # ZIP member names use POSIX separators, but uploads must be
                # equally safe on Windows.  A drive-qualified name is not
                # absolute to PurePosixPath; alternate streams and NUL/control
                # characters are likewise never valid workbook part names.
                if (path.is_absolute() or '..' in path.parts or '\\' in original
                        or PureWindowsPath(original).drive or ':' in original
                        or any(ord(c)<32 or ord(c)==127 for c in original)
                        or stat.S_ISLNK(item.external_attr>>16) or item.flag_bits&1):
                    raise ValueError('UNSAFE_ZIP_MEMBER')
                if item.file_size/max(1,item.compress_size)>limits.expansion_ratio:
                    raise ValueError('ZIP_EXPANSION_LIMIT')
                lower=item.filename.lower()
                if lower.endswith(('.zip','.xlsm','.bin')) or 'externallinks/' in lower:
                    raise ValueError('ACTIVE_OR_EXTERNAL_CONTENT: nested files, macros and external links are unsupported')
            if not {'[Content_Types].xml','xl/workbook.xml'}<=set(archive.namelist()):
                raise ValueError('INVALID_XLSX_CONTAINER')
            # Inspect relationships before handing the workbook to a reader.
            # keep_links=False is not itself an explicit rejection policy and
            # does not cover hyperlinks or external worksheet relationships.
            for item in members:
                if not item.filename.lower().endswith('.rels'):continue
                relationships=ElementTree.fromstring(archive.read(item))
                if any(node.attrib.get('TargetMode','').lower()=='external'
                       for node in relationships):
                    raise ValueError('ACTIVE_OR_EXTERNAL_CONTENT: external relationships are unsupported')
    elif suffix=='.xls' and not data.startswith(bytes.fromhex('D0CF11E0A1B11AE1')):
        raise ValueError('SIGNATURE_MISMATCH: XLS needs the binary Excel signature')
    elif suffix=='.csv' and (b'\0' in data or data.startswith((b'PK',bytes.fromhex('D0CF11E0')))):
        raise ValueError('SIGNATURE_MISMATCH: CSV must be plain text')
    return name,data,sha256(data).hexdigest()


def _check_rows(rows,limits):
    result=[]; cells=0
    for index,row in enumerate(rows,1):
        if index>limits.rows or len(row)>limits.columns:
            raise ValueError('TABLE_DIMENSION_LIMIT')
        cells+=len(row)
        if cells>limits.cells:
            raise ValueError('CELL_RESOURCE_LIMIT')
        result.append(list(row))
    return result


def read_tables(source,settings=None,limits=None,preview=False):
    try:return _read_tables(source,settings,limits,preview)
    except ValueError:raise
    except Exception as exc:raise ValueError('SOURCE_READER_ERROR: '+type(exc).__name__+': '+str(exc)[:500]) from exc


def _read_tables(source,settings=None,limits=None,preview=False):
    limits=limits or ImportLimits();settings=settings or {}
    name,data,digest=check_source(source,limits)
    suffix=Path(name).suffix.lower(); tables=[]
    if suffix=='.csv':
        encoding=settings.get('encoding','utf-8-sig')
        text=data.decode(encoding,errors='strict')
        delimiter=settings.get('delimiter')
        if delimiter is None:
            try:delimiter=csv.Sniffer().sniff(text[:65536],delimiters=',;\t|').delimiter
            except csv.Error:delimiter=','
        if len(delimiter)!=1:
            raise ValueError('CSV delimiter must be one character')
        reader=csv.reader(StringIO(text,newline=''),delimiter=delimiter,strict=True)
        if preview:
            from itertools import islice
            reader=islice(reader,limits.preview_rows)
        rows=_check_rows(reader,limits)
        ragged=settings.get('ragged_csv','reject')
        if ragged not in ('reject','pad_trailing'):raise ValueError('RAGGED_CSV_RULE: choose reject or pad_trailing')
        padded=0
        if rows and any(len(r)!=len(rows[0]) for r in rows):
            if ragged=='reject':raise ValueError('RAGGED_CSV: malformed rows are never silently skipped')
            width=max(map(len,rows))
            if width*len(rows)>limits.cells:raise ValueError('CELL_RESOURCE_LIMIT')
            padded=sum(len(r)<width for r in rows)
            rows=[r+[None]*(width-len(r)) for r in rows]
        tables.append({'sheet':'CSV','rows':rows,'hidden':False,'merged_ranges':[],'hidden_rows':[],'hidden_columns':[],
                       'padded_row_count':padded,
                       'settings':{'encoding':encoding,'delimiter':delimiter,**({'ragged_csv':ragged} if ragged!='reject' else {})}})
    elif suffix=='.xlsx':
        if not openpyxl.xml.DEFUSEDXML:
            raise ValueError('SAFE_XML_PARSER_UNAVAILABLE: install the pinned defusedxml')
        workbook=openpyxl.load_workbook(BytesIO(data),read_only=True,data_only=True,keep_links=False)
        try:
            for sheet in workbook:
                if settings.get('selected_sheets') and sheet.title not in settings['selected_sheets']:continue
                sheet.reset_dimensions()
                iterator=sheet.iter_rows(max_row=limits.preview_rows if preview else None)
                rows=[];count=0
                for index,row in enumerate(iterator,1):
                    if index>limits.rows or len(row)>limits.columns:
                        raise ValueError('TABLE_DIMENSION_LIMIT')
                    values=[]
                    for cell in row:
                        if cell.data_type=='e' and not preview:raise ValueError(f'EXCEL_ERROR_CELL: {sheet.title}!R{index}')
                        value=cell.value
                        # Only an unambiguous zero mask can reconstruct an ID.
                        if isinstance(value,(int,float)) and not isinstance(value,bool) and not cell.is_date and value==int(value) and re.fullmatch('0{2,}',cell.number_format):
                            value=str(int(value)).zfill(len(cell.number_format))
                        values.append(value)
                    count+=len(values)
                    if count>limits.cells:
                        raise ValueError('CELL_RESOURCE_LIMIT')
                    rows.append(values)
                tables.append({'sheet':sheet.title,'rows':rows,'hidden':sheet.sheet_state!='visible',
                               'merged_ranges':[],'hidden_rows':[],'hidden_columns':[],'settings':{}})
        finally:workbook.close()
        # XML scan is streaming and bounded by the verified ZIP limits.
        with zipfile.ZipFile(BytesIO(data)) as archive:
            relationships=ElementTree.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
            targets={r.attrib['Id']:r.attrib.get('Target','') for r in relationships}
            entries={}
            for node in ElementTree.fromstring(archive.read('xl/workbook.xml')).iter():
                if node.tag.rsplit('}',1)[-1]!='sheet':continue
                rel=node.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                target=targets.get(rel,'')
                entry=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
                if not entry.startswith('xl/'):raise ValueError('UNSAFE_WORKSHEET_RELATIONSHIP')
                entries[node.attrib['name']]=entry
            for index,table in enumerate(tables,1):
                table['metadata_partial']=False
                entry=entries.get(table['sheet'])
                if entry not in archive.namelist():continue
                formula_count=0
                with archive.open(entry) as stream:
                    for _,element in ElementTree.iterparse(stream,events=('end',)):
                        tag=element.tag.rsplit('}',1)[-1]
                        if tag=='mergeCell':table['merged_ranges'].append(element.attrib.get('ref'))
                        if tag=='row' and element.attrib.get('hidden') in ('1','true'):
                            number=int(element.attrib['r'])
                            if number>limits.rows:raise ValueError('TABLE_DIMENSION_LIMIT')
                            table['hidden_rows'].append(number)
                        if tag=='col' and element.attrib.get('hidden') in ('1','true'):
                            first,last=int(element.attrib['min']),int(element.attrib['max'])
                            if first<1 or last>16384 or first>last:raise ValueError('INVALID_COLUMN_METADATA')
                            table['hidden_columns'].extend(range(first,last+1))
                        if tag=='f':formula_count+=1
                        element.clear()
                table['formula_count']=formula_count
    else:
        import xlrd
        book=xlrd.open_workbook(file_contents=data,on_demand=True,formatting_info=True)
        try:
            for sheet in book.sheets():
                if settings.get('selected_sheets') and sheet.name not in settings['selected_sheets']:continue
                if sheet.nrows>limits.rows or sheet.ncols>limits.columns or sheet.nrows*sheet.ncols>limits.cells:
                    raise ValueError('TABLE_DIMENSION_LIMIT')
                rows=[]
                for r in range(min(sheet.nrows,limits.preview_rows) if preview else sheet.nrows):
                    values=[]
                    for c in range(sheet.ncols):
                        cell=sheet.cell(r,c);value=cell.value
                        if cell.ctype==xlrd.XL_CELL_DATE:value=xlrd.xldate_as_datetime(value,book.datemode)
                        elif cell.ctype in (xlrd.XL_CELL_EMPTY,xlrd.XL_CELL_BLANK):value=None
                        elif cell.ctype==xlrd.XL_CELL_ERROR:
                            if not preview:raise ValueError(f'EXCEL_ERROR_CELL: {sheet.name}!R{r+1}C{c+1}')
                            value=None
                        elif cell.ctype==xlrd.XL_CELL_NUMBER:
                            fmt=book.format_map[book.xf_list[sheet.cell_xf_index(r,c)].format_key].format_str
                            if value==int(value) and re.fullmatch('0{2,}',fmt):value=str(int(value)).zfill(len(fmt))
                        values.append(value)
                    rows.append(values)
                from openpyxl.utils.cell import get_column_letter
                merged=[f'{get_column_letter(c1+1)}{r1+1}:{get_column_letter(c2)}{r2}' for r1,r2,c1,c2 in sheet.merged_cells]
                tables.append({'sheet':sheet.name,'rows':rows,'hidden':sheet.visibility!=0,'merged_ranges':merged,
                    'hidden_rows':[r+1 for r,info in sheet.rowinfo_map.items() if info.hidden],
                    'hidden_columns':[c+1 for c,info in sheet.colinfo_map.items() if info.hidden],'settings':{},'metadata_partial':False})
        finally:book.release_resources()
    for table in tables:
        table.update(source_name=name,source_sha256=digest,source_bytes=len(data),reader=suffix[1:],preview_only=preview)
    return tables
