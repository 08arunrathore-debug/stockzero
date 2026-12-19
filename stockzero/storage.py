"""Local versioned JSON with bounded reads, atomic writes and private permissions."""
import json
import math
import os
from pathlib import Path
import re
import tempfile
from stockzero.domain.schemas import serialize


def local_path(path):
    """Normalize the OS temporary-root alias (e.g. macOS /var → /private/var).

    Links beneath that trusted OS-configured root remain subject to rejection.
    This allows native temporary directories without accepting user store links.
    """
    path=Path(path).absolute();temporary=Path(tempfile.gettempdir()).absolute()
    if path.is_relative_to(temporary):
        path=temporary.resolve()/path.relative_to(temporary)
    return path


def read_json(path,maximum=50*1024**2):
    path=Path(path)
    if path.stat().st_size>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
    with path.open('rb') as stream:value=stream.read(maximum+1)
    return parse_json(value,maximum)


def parse_json(value,maximum=50*1024**2):
    """Use identical strict JSON semantics for files and GUI configuration."""
    if isinstance(value,bytes):
        if len(value)>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
        value=value.decode('utf-8')
    if not isinstance(value,str):raise ValueError('JSON_TEXT_REQUIRED')
    if len(value.encode('utf-8'))>maximum:raise ValueError('JSON_RESOURCE_LIMIT')
    # Bound nesting before calling the C decoder, including on runtimes with
    # unusually high recursion limits. Brackets inside strings are literals.
    depth=0;quoted=False;escaped=False
    for char in value:
        if quoted:
            if escaped:escaped=False
            elif char=='\\':escaped=True
            elif char=='"':quoted=False
        elif char=='"':quoted=True
        elif char in '[{':
            depth+=1
            if depth>128:raise ValueError('JSON_NESTING_LIMIT')
        elif char in ']}':depth-=1
    def no_duplicates(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('DUPLICATE_JSON_KEY')
            result[key]=value
        return result
    def no_constants(value):raise ValueError('NON_FINITE_JSON')
    def finite_float(value):
        result=float(value)
        if not math.isfinite(result):raise ValueError('NON_FINITE_JSON')
        return result
    try:return json.loads(value,object_pairs_hook=no_duplicates,parse_constant=no_constants,parse_float=finite_float)
    except RecursionError as exc:raise ValueError('JSON_NESTING_LIMIT') from exc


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
        self.root=local_path(root)
        if any(p.is_symlink() for p in (self.root,*self.root.absolute().parents)):raise ValueError('SYMLINK_STORE_REJECTED')
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(self.root,0o700)

    def _path(self,kind,key):
        if kind not in ('profiles','datasets','forecasts','plans','simulations','shadow_cycles','proposals'):raise ValueError('Unknown record type')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',str(key)):raise ValueError('Unsafe record identifier')
        folder=self.root/kind
        if folder.is_symlink():raise ValueError('SYMLINK_STORE_REJECTED')
        folder.mkdir(mode=0o700,exist_ok=True)
        path=folder/(str(key)+'.json')
        if path.is_symlink():raise ValueError('SYMLINK_STORE_REJECTED')
        return path

    def save(self,kind,key,value):write_json(self._path(kind,key),value)
    def load(self,kind,key):return read_json(self._path(kind,key))
    def delete(self,kind,key):self._path(kind,key).unlink(missing_ok=True)
    def list(self,kind):
        folder=self._path(kind,'list').parent
        return sorted(p.stem for p in folder.glob('*.json') if p.is_file() and not p.is_symlink())
