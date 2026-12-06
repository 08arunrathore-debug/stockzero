"""Local runtime identity without collecting customer content or network data."""
from hashlib import sha256
from importlib import metadata
from pathlib import Path
import platform
import sys


def runtime_manifest():
    root=Path(__file__).resolve().parents[1]
    packages={}
    for name in ('numpy','pandas','scipy','openpyxl','defusedxml','xlrd','streamlit','tabicl','torch'):
        try:packages[name]=metadata.version(name)
        except metadata.PackageNotFoundError:packages[name]=None
    return {'schema_version':'2.0','python':sys.version,'platform':platform.platform(),'packages':packages,
            'code_sha256':{str(p.relative_to(root)):sha256(p.read_bytes()).hexdigest() for p in [*sorted((root/'stockzero').rglob('*.py')),root/'currencies.py']},
            'model_checkpoint':None,'model_note':'Historical/manual baselines do not load a neural checkpoint; neural experiment tools record checkpoint hashes separately.'}
