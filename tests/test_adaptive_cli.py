"""Public CLI path for earlier-only evaluation, correction and live forecast."""
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from stockzero.cli import main
from stockzero.domain.schemas import timestamp
from stockzero.storage import write_json,read_json
from tests.test_phase2_planning import fixture,ORIGIN
from tests.test_phase2_core import history


class AdaptiveCliTests(unittest.TestCase):
    def test_evaluate_calibrate_and_apply_without_using_final_partition(self):
        data=fixture();data.tables['demand_periods']=history([8]*100)
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(StringIO()):
            root=Path(folder);dataset=root/'dataset.json';config=root/'config.json';origins=root/'origins.json'
            write_json(dataset,data.to_dict());write_json(config,{'method':'adaptive'})
            cutoff=timestamp(ORIGIN)
            write_json(origins,[(cutoff-timedelta(weeks=i)).isoformat() for i in range(44,3,-2)])
            evaluation=root/'evaluation.json';artifact=root/'artifact.json';prediction=root/'prediction.json'
            self.assertEqual(main(['evaluate',str(dataset),'--origins',str(origins),'--horizon','2','--config',str(config),
                '--partition','calibration','--output',str(evaluation)]),0)
            self.assertEqual(main(['calibrate-cumulative',str(evaluation),'--output',str(artifact)]),0)
            self.assertEqual(read_json(artifact)['per_period_shift'],0)
            self.assertEqual(main(['forecast',str(dataset),'--method','adaptive','--as-of',ORIGIN,'--horizon','2',
                '--calibration',str(artifact),'--output',str(prediction)]),0)
            result=read_json(prediction)
            self.assertEqual(result['series'][0]['point'],[8,8])
            self.assertIn('cumulative_upper',result['series'][0]['uncertainty_method'])
            record=read_json(evaluation);record['partition']='final_test';write_json(evaluation,record)
            self.assertNotEqual(main(['calibrate-cumulative',str(evaluation),'--output',str(root/'bad.json')]),0)
            self.assertFalse((root/'bad.json').exists())


if __name__=='__main__':unittest.main()
