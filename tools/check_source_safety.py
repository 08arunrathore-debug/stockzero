"""Small dependency-free AST release gate for dangerous execution primitives.

This supplements tests and dependency advisory checks. It is not a security
certification and deliberately does not guess business logic from syntax.
"""
import ast
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def check(root=ROOT/'stockzero'):
    errors=[]
    for path in sorted(root.rglob('*.py')):
        tree=ast.parse(path.read_text(encoding='utf-8'),filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node,ast.Call):continue
            name=node.func.id if isinstance(node.func,ast.Name) else node.func.attr if isinstance(node.func,ast.Attribute) else ''
            if name in ('eval','exec'):
                errors.append(f'{path.relative_to(ROOT)}:{node.lineno}: dynamic Python execution')
            if name in ('run','Popen','call','check_call','check_output'):
                if any(k.arg=='shell' and isinstance(k.value,ast.Constant) and k.value.value is True for k in node.keywords):
                    errors.append(f'{path.relative_to(ROOT)}:{node.lineno}: shell=True subprocess')
            if name=='load' and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id in ('pickle','joblib'):
                errors.append(f'{path.relative_to(ROOT)}:{node.lineno}: executable deserialization')
    return errors


if __name__=='__main__':
    findings=check()
    for finding in findings:print(finding,file=sys.stderr)
    print('AST source checks:',len(findings),'findings')
    raise SystemExit(bool(findings))
