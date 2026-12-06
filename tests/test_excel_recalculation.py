from pathlib import Path
import tempfile
import unittest

import openpyxl
from tools.verify_excel_recalculation import verify_recalculated


class ExcelRecalculationTests(unittest.TestCase):
    def test_cached_values_match_inventory_position_math_and_detect_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.xlsx'; calculated=Path(tmp)/'calculated.xlsx'
            wb=openpyxl.Workbook(); wb.active.title='Purchase_Order'
            wb.active.append([str(i) for i in range(11)])
            wb.active.append(['A',1,.9,10,31.2,10,'=MAX(0,ROUNDUP(E2-F2-J2+K2,0))',2.5,'=G2*H2',5,3])
            wb.save(source)
            wb.active['G2']=20; wb.active['I2']=50
            wb.save(calculated)
            self.assertEqual(verify_recalculated(source,calculated)['errors'],[])
            wb.active['I2']=49.99; wb.save(calculated)
            self.assertEqual(len(verify_recalculated(source,calculated)['errors']),1)
            wb.close()


if __name__ == '__main__':
    unittest.main()
