from io import BytesIO
from pathlib import Path
import stat
import unittest
from unittest.mock import patch
from zipfile import ZipFile,ZipInfo

import openpyxl

from stockzero.ingestion.readers import check_source,ImportLimits
from tools.check_source_safety import scan_source
from tools.prepare_ci_requirements import requirements
from currencies import resolve_currency


def workbook(extra_name=None,content=b'x',symlink=False):
    stream=BytesIO();book=openpyxl.Workbook();book.active.append(['SKU','Qty']);book.save(stream);book.close()
    output=BytesIO()
    with ZipFile(stream) as source,ZipFile(output,'w') as archive:
        for item in source.infolist():archive.writestr(item,source.read(item))
        if extra_name:
            # ZipInfo constructor normalizes backslashes on Windows. Set the
            # stored filename afterwards to create the deliberately hostile ZIP.
            item=ZipInfo();item.filename=extra_name
            if symlink:item.create_system=3;item.external_attr=(stat.S_IFLNK|0o777)<<16
            archive.writestr(item,content)
    return ('fixture.xlsx',output.getvalue())


class HardeningTests(unittest.TestCase):
    def test_windows_and_posix_archive_paths_and_links_rejected(self):
        for name in ('C:/host/path.xml','C:relative.xml','../outside.xml','/absolute.xml','xl\\evil.xml','xl/data.xml:secret','xl/\x01evil.xml'):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError,'UNSAFE_ZIP_MEMBER'):check_source(workbook(name),ImportLimits())
        with self.assertRaisesRegex(ValueError,'UNSAFE_ZIP_MEMBER'):check_source(workbook('xl/link.xml',symlink=True),ImportLimits())
        hostile=workbook('xl\\evil.xml')
        with patch('zipfile.os.sep','\\'):
            with self.assertRaisesRegex(ValueError,'UNSAFE_ZIP_MEMBER'):check_source(hostile,ImportLimits())

    def test_external_relationships_and_entity_expansion_rejected(self):
        external=b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="external" Target="https://example.com/private" TargetMode="External" Type="hyperlink"/></Relationships>'
        with self.assertRaisesRegex(ValueError,'ACTIVE_OR_EXTERNAL'):check_source(workbook('xl/worksheets/_rels/sheet1.xml.rels',external),ImportLimits())
        entity=b'<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///private">]><Relationships>&secret;</Relationships>'
        with self.assertRaises(Exception):check_source(workbook('xl/worksheets/_rels/sheet1.xml.rels',entity),ImportLimits())
        # A normal generated XLSX remains accepted, without executing any link.
        self.assertEqual(check_source(workbook(),ImportLimits())[0],'fixture.xlsx')

    def test_static_gate_resolves_aliases_without_flagging_safe_loaders(self):
        hostile='import subprocess as sp\nfrom pickle import loads as decode\nfrom builtins import eval as evaluate\nsp.run(["x"],shell=True)\ndecode(b"x")\nevaluate("1")'
        self.assertEqual(len(scan_source(hostile)),3)
        self.assertEqual(scan_source('import json\njson.loads("{}")\n'),[])

    def test_macos_dependency_delta_is_only_torch_local_tag(self):
        pins='numpy==2.5.5\ntorch==2.15.0+cpu\ntabicl==2.2.0\n'
        self.assertEqual(requirements(pins,'win32'),pins)
        self.assertEqual(requirements(pins,'darwin'),pins.replace('+cpu',''))
        with self.assertRaises(ValueError):requirements('torch>=2\n','darwin')

    def test_currency_console_fallback_preserves_workbook_symbol(self):
        currency=resolve_currency('INR')
        self.assertEqual(currency.console_symbol('cp1252'),'INR ')
        self.assertEqual(currency.console_symbol('utf-8'),'₹')
        self.assertIn('₹',currency.excel_format)


if __name__=='__main__':unittest.main()
