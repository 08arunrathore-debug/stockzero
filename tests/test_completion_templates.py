import csv
from io import BytesIO, StringIO
import json
import unittest
from zipfile import ZipFile

from stockzero.ingestion.pipeline import REQUIRED
from stockzero.templates import template_archive,template_files


class TemplateTests(unittest.TestCase):
    def test_all_business_templates_are_blank_and_unconfirmed(self):
        files=template_files()
        with ZipFile(BytesIO(template_archive())) as archive:
            self.assertEqual(set(files),set(archive.namelist()))
            for table,required in REQUIRED.items():
                rows=list(csv.reader(StringIO(archive.read(table+'.csv').decode('utf-8'))))
                self.assertEqual(len(rows),1)
                self.assertTrue(set(required)<=set(rows[0]))
                self.assertEqual(len(rows[0]),len(set(rows[0])))
            settings=json.loads(archive.read('mapping_profile.json'))
            self.assertIs(settings['confirmed'],False)
            self.assertEqual(len(settings['tables']),14)
        self.assertIn(b'blank file does not confirm zero stock',files['README.txt'])


if __name__=='__main__':unittest.main()
