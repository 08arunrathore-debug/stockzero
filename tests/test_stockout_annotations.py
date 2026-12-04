import unittest
from datetime import datetime, timedelta
from evaluate_stockout_annotations import evaluate

class AnnotationEvaluationTests(unittest.TestCase):
    def test_weekly_aggregation_and_retrospective_flags(self):
        rows=[]
        start=datetime(2024,1,1)
        for week in range(10):
            for day in range(7):
                rows.append({'store_id':1,'product_id':1,'dt':(start+timedelta(weeks=week,days=day)).isoformat(),
                             'sale_amount':0 if week in (8,9) else 4,
                             'stock_hour6_22_cnt':1 if (week in (8,9) or week == 2 and day == 0) else 0})
        result=evaluate(rows)
        self.assertEqual(result['weekly_rows'],10)
        self.assertEqual(result['weeks_with_any_annotated_out_of_stock_hours'],3)
        self.assertEqual(result['predicted_suspected_weeks'],2)
        self.assertEqual(result['zero_sales_annotated_weeks_flagged'],2)

if __name__=='__main__': unittest.main()
