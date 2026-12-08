"""Small dependency-free AST release gate for dangerous execution primitives.

This supplements tests and dependency advisory checks. It is not a security
certification. Import aliases are resolved, but data-flow and generated code
are outside this small gate's scope.
"""
import ast
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def scan_source(source,filename='<source>'):
    """Inspect direct and import-aliased execution primitives without running code."""
    errors=[]
    tree=ast.parse(source,filename=str(filename));aliases={}
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            for item in node.names:aliases[item.asname or item.name.split('.')[0]]=item.name
        elif isinstance(node,ast.ImportFrom) and node.module:
            for item in node.names:aliases[item.asname or item.name]=node.module+'.'+item.name
    def qualified(node):
        if isinstance(node,ast.Name):return aliases.get(node.id,node.id)
        if isinstance(node,ast.Attribute):return qualified(node.value)+'.'+node.attr
        return ''
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):continue
        name=qualified(node.func)
        if name in ('eval','exec','builtins.eval','builtins.exec'):
            errors.append(f'{filename}:{node.lineno}: dynamic Python execution')
        if name.startswith('subprocess.') and name.rsplit('.',1)[-1] in ('run','Popen','call','check_call','check_output'):
            if any(k.arg=='shell' and isinstance(k.value,ast.Constant) and k.value.value is True for k in node.keywords):
                errors.append(f'{filename}:{node.lineno}: shell=True subprocess')
        if name in {module+'.'+method for module in ('pickle','joblib','cloudpickle','dill') for method in ('load','loads')}:
            errors.append(f'{filename}:{node.lineno}: executable deserialization')
    return errors


def check(root=ROOT/'stockzero'):
    errors=[]
    for path in sorted(root.rglob('*.py')):
        try:label=path.relative_to(ROOT)
        except ValueError:label=path
        errors.extend(scan_source(path.read_text(encoding='utf-8'),label))
    return errors


if __name__=='__main__':
    findings=check()
    for finding in findings:print(finding,file=sys.stderr)
    print('AST source checks:',len(findings),'findings')
    raise SystemExit(bool(findings))
