"""Use upstream PyPI Torch on macOS, where the +cpu index has no wheel.

All other pins are identical. This does not claim macOS neural validation:
the deterministic suite does not load or download a model checkpoint.
"""
import argparse
from pathlib import Path
import sys


def requirements(text, platform):
    lines=text.splitlines()
    if platform=='darwin':
        pins=[line for line in lines if line.startswith('torch==')]
        if len(pins)!=1 or not pins[0].endswith('+cpu'):raise ValueError('EXPECTED_EXACT_CPU_TORCH_PIN')
        lines=[line.removesuffix('+cpu') if line.startswith('torch==') else line for line in lines]
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    Path(args.output).write_text(requirements((root/'requirements-lock.txt').read_text(),sys.platform),encoding='utf-8')
