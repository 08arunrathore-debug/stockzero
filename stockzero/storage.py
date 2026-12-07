"""Local versioned JSON with bounded reads, atomic writes and private permissions."""
import json
import os
from pathlib import Path
import re
import tempfile
from stockzero.domain.schemas import serialize


def read_json(path,maximum=50*1024**2):
    path=Path(path)
    if path.stat().st_size>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
    return parse_json(path.read_bytes(),maximum)


def parse_json(value,maximum=50*1024**2):
    """Use identical strict JSON semantics for files and GUI configuration."""
    if isinstance(value,bytes):
        if len(value)>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
        value=value.decode('utf-8')
    if not isinstance(value,str):raise ValueError('JSON_TEXT_REQUIRED')
    if len(value.encode('utf-8'))>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
    def no_duplicates(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('DUPLICATE_JSON_KEY')
            result[key]=value
        return result
    def no_constants(value):raise ValueError('NON_FINITE_JSON')
    return json.loads(value,object_pairs_hook=no_duplicates,parse_constant=no_constants)


def write_json(path,value,maximum=50*1024**2):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if path.is_symlink():raise ValueError('SYMLINK_OUTPUT_REJECTED')
    descriptor,temporary=tempfile.mkstemp(prefix='.stockzero-',dir=path.parent)
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as stream:
            json.dump(serialize(value),stream,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
            stream.write('\n');stream.flush();os.fsync(stream.fileno())
        if os.stat(temporary).st_size>maximum:
            raise ValueError(f'JSON_RESOURCE_LIMIT: result exceeds {maximum} bytes; reduce the selected cohort or split the import')
        os.chmod(temporary,0o600);os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


class LocalStore:
    def __init__(self,root='.stockzero'):
        self.root=Path(root)
        if self.root.is_symlink():raise ValueError('SYMLINK_STORE_REJECTED')
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(self.root,0o700)

    def _path(self,kind,key):
        if kind not in ('profiles','datasets','forecasts','plans','simulations'):raise ValueError('Unknown record type')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(key)):raise ValueError('Unsafe record identifier')
        folder=self.root/kind
        if folder.is_symlink():raise ValueError('SYMLINK_STORE_REJECTED')
        folder.mkdir(mode=0o700,exist_ok=True)
        return folder/(str(key)+'.json')

    def save(self,kind,key,value):write_json(self._path(kind,key),value)
    def load(self,kind,key):return read_json(self._path(kind,key))
    def delete(self,kind,key):self._path(kind,key).unlink(missing_ok=True)
    def list(self,kind):
        folder=self._path(kind,'list').parent
        return sorted(p.stem for p in folder.glob('*.json') if p.is_file() and not p.is_symlink())
