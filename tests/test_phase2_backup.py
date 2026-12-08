from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import openpyxl

from stockzero.backup import backup_store,inspect_backup,restore_store
from stockzero.cli import main
from stockzero.legacy import import_legacy
from stockzero.storage import LocalStore,parse_json,read_json,write_json


def changed_archive(blob, transform):
    with ZipFile(BytesIO(blob)) as archive:
        parts={name:archive.read(name) for name in archive.namelist()}
    transform(parts)
    stream=BytesIO()
    with ZipFile(stream,'w') as archive:
        for name,value in parts.items():archive.writestr(name,value)
    return stream.getvalue()


class BackupTests(unittest.TestCase):
    def test_roundtrip_all_record_kinds_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=LocalStore(root/'original')
            for kind in ('profiles','datasets','forecasts','plans','simulations'):
                store.save(kind,'001',{'schema_version':'2.0','quantity':1000000000000000,'money':'0.001','sku':'001','currency':'INR'})
            blob=backup_store(store);manifest,_=inspect_backup(blob)
            self.assertEqual(len(manifest['records']),5)
            result=restore_store(blob,root/'restored')
            self.assertEqual(result['restored_records'],5)
            restored=LocalStore(root/'restored')
            for kind in ('profiles','datasets','forecasts','plans','simulations'):
                self.assertEqual(store.load(kind,'001'),restored.load(kind,'001'))
            with self.assertRaisesRegex(ValueError,'NEW_DIRECTORY'):restore_store(blob,root/'original')
            self.assertEqual(store.list('datasets'),['001'])

    def test_corrupt_and_unsafe_archives_do_not_create_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=LocalStore(root/'original');store.save('profiles','p',{'x':1})
            blob=backup_store(store)
            malicious=[changed_archive(blob,lambda p:p.update({'profiles/p.json':b'{"x":9}'})),
                changed_archive(blob,lambda p:p.update({'../escape.json':b'{}'})),
                changed_archive(blob,lambda p:p.update({'C:/outside.json':b'{}'})),
                changed_archive(blob,lambda p:p.update({'manifest.json':b'{"version":99}'})),b'not a zip']
            for raw in malicious:
                with self.subTest(raw=raw[:20]):
                    with self.assertRaises(ValueError):restore_store(raw,root/'new')
                    self.assertFalse((root/'new').exists())
            self.assertFalse((root/'escape.json').exists())

    def test_mid_restore_failure_leaves_no_half_store(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=LocalStore(root/'original');store.save('profiles','p',{'x':1})
            blob=backup_store(store)
            with patch('stockzero.backup.LocalStore.save',side_effect=OSError('disk full')):
                with self.assertRaisesRegex(OSError,'disk full'):restore_store(blob,root/'new')
            self.assertEqual(sorted(p.name for p in root.iterdir()),['original'])

    def test_resource_and_duplicate_manifest_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            store=LocalStore(Path(folder)/'store');store.save('profiles','p',{'x':'large'})
            with patch('stockzero.backup.MAX_BYTES',4):
                with self.assertRaisesRegex(ValueError,'RESOURCE_LIMIT'):backup_store(store)
            blob=backup_store(store)
            def duplicate(parts):
                manifest=json.loads(parts['manifest.json']);manifest['records']*=2
                parts['manifest.json']=json.dumps(manifest).encode()
            with self.assertRaisesRegex(ValueError,'DUPLICATE'):inspect_backup(changed_archive(blob,duplicate))

    def test_store_symlink_and_overflow_json_rejected(self):
        for text in ('{"x":1e999}','{"x":-1e999}'):
            with self.assertRaisesRegex(ValueError,'NON_FINITE'):parse_json(text)
        with self.assertRaisesRegex(ValueError,'NESTING'):parse_json('['*2000+'0'+']'*2000)
        if os.name=='nt':return  # Creating links may require Windows developer/admin privileges.
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=LocalStore(root/'store');outside=root/'private.json';write_json(outside,{'secret':True})
            (store._path('profiles','p')).symlink_to(outside)
            with self.assertRaisesRegex(ValueError,'SYMLINK'):store.load('profiles','p')
            (root/'alias').symlink_to(root/'store',target_is_directory=True)
            with self.assertRaisesRegex(ValueError,'SYMLINK'):LocalStore(root/'alias'/'nested')

    def test_cli_backup_restore_and_explicit_legacy_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=LocalStore(root/'store');store.save('profiles','p',{'x':1})
            self.assertEqual(main(['backup','--store',str(store.root),'--output',str(root/'saved.zip')]),0)
            self.assertEqual(main(['restore',str(root/'saved.zip'),'--store',str(root/'restored')]),0)
            self.assertEqual(LocalStore(root/'restored').load('profiles','p'),{'x':1})
            book=openpyxl.Workbook();sales=book.active;sales.title='Sales_Export'
            sales.append(['Week_Date','SKU_Code','Units_Sold']);sales.append(['2026-11-30','001',8])
            econ=book.create_sheet('SKU_Economics');econ.append(['SKU','Unit_Cost','Unit_Margin_Stockout_Cost','Weekly_Holding_Cost','Lead_Time_Weeks','On_Hand_Stock']);econ.append(['001',5,5,.1,1,20])
            path=root/'legacy.xlsx';book.save(path);book.close()
            migrated=import_legacy(path,'INR')
            self.assertEqual(migrated.schema_version,'2.0');self.assertEqual(migrated['inventory_snapshots'],[])
            self.assertEqual(migrated['demand_periods'][0]['fulfilled_sales'],8)
            self.assertEqual(migrated.provenance[0]['source_schema_version'],'1.0')
            self.assertEqual(len(migrated.provenance[0]['source_sha256']),64)


if __name__=='__main__':unittest.main()
