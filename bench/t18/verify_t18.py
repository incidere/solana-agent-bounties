#!/usr/bin/env python3
"""T-18 Deterministic Verifier for SPL Mint Anomaly & Rug-Pull Radar Scorer.

Validates submissions for the <=8KB standalone Python 3.12 heuristic scorer:
1. File size <= 8192 bytes (scorer.py)
2. Zero external dependencies (stdlib only)
3. Deterministic 50-launch backtest via backtest.py
4. Unit test suite via test_scorer.py (>=38 cases)
5. Scorer outputs calibrated [0..1] probability within 15 blocks
"""
from __future__ import annotations
import ast
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

MAX_SCORER_BYTES = 8192
REQUIRED_FILES = ("scorer.py", "backtest.py", "test_scorer.py")
MIN_TEST_CASES = 38
BACKTEST_LAUNCHES = 50


def check_file_size(path: Path, max_bytes: int) -> tuple[bool, str]:
    size = path.stat().st_size
    if size > max_bytes:
        return False, f"file_too_large:{size}>{max_bytes}"
    return True, f"size_ok:{size}"


def check_stdlib_only(path: Path) -> tuple[bool, str]:
    """Verify no non-stdlib imports via AST analysis."""
    stdlib_modules = set(sys.stdlib_module_names) if hasattr(sys, 'stdlib_module_names') else set()
    # Add common stdlib modules that might not be in the set
    stdlib_modules.update({
        'os', 'sys', 'json', 'math', 'statistics', 'itertools', 'functools',
        'collections', 'hashlib', 'base64', 'struct', 'time', 'datetime',
        'decimal', 'fractions', 'random', 'secrets', 'uuid', 're', 'string',
        'textwrap', 'unicodedata', 'html', 'xml', 'csv', 'sqlite3', 'pathlib',
        'typing', 'dataclasses', 'enum', 'abc', 'inspect', 'importlib',
        'contextlib', 'copy', 'pprint', 'numbers', 'operator', 'heapq',
        'bisect', 'array', 'weakref', 'types', 'builtins', 'io', 'pickle',
        'shelve', 'marshal', 'dbm', 'zlib', 'gzip', 'bz2', 'lzma', 'zipfile',
        'tarfile', 'csv', 'configparser', 'argparse', 'getopt', 'optparse',
        'subprocess', 'threading', 'multiprocessing', 'concurrent', 'asyncio',
        'socket', 'ssl', 'select', 'selectors', 'signal', 'mmap', 'ctypes',
        'platform', 'errno', 'resource', 'sysconfig', 'site', 'warnings',
        'logging', 'traceback', 'linecache', 'code', 'codeop', 'dis', 'opcode',
        'ast', 'symtable', 'tokenize', 'keyword', 'token', 'tabnanny', 'pyclbr',
        'py_compile', 'compileall', 'importlib', 'pkgutil', 'modulefinder',
        'runpy', 'zipimport', 'pkg_resources', 'distutils', 'ensurepip', 'venv',
    })
    
    try:
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source)
    except Exception as e:
        return False, f"parse_error:{e}"
    
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split('.')[0] not in stdlib_modules:
                    return False, f"external_import:{alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split('.')[0] not in stdlib_modules:
                return False, f"external_import_from:{node.module}"
    return True, "stdlib_only_ok"


def check_scorer_interface(scorer_path: Path) -> tuple[bool, str]:
    """Verify scorer.py has the required score_mint function signature."""
    try:
        spec = importlib.util.spec_from_file_location("scorer", scorer_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as e:
        return False, f"import_error:{e}"
    
    if not hasattr(module, 'score_mint'):
        return False, "missing_score_mint_function"
    
    func = module.score_mint
    import inspect
    sig = inspect.signature(func)
    params = list(sig.parameters.keys())
    
    # Expected: mint_data, pool_data, block_height (or similar)
    if len(params) < 2:
        return False, f"insufficient_params:{params}"
    
    # Test with minimal valid input
    try:
        test_mint = {
            'mint_authority': None,
            'freeze_authority': None,
            'supply': '1000000000',
            'decimals': 9,
            'is_initialized': True,
        }
        test_pool = {
            'lp_mint': 'LP111111111111111111111111111111111111111',
            'lp_supply': '1000000',
            'lp_burned': False,
            'lp_locked': False,
            'reserve_a': '500000000',
            'reserve_b': '1000000000',
            'top_10_holders': ['100000'] * 10,
        }
        result = func(test_mint, test_pool, 15)
        if not isinstance(result, (int, float)):
            return False, f"non_numeric_return:{type(result)}"
        if not (0.0 <= result <= 1.0):
            return False, f"out_of_range:{result}"
    except Exception as e:
        return False, f"execution_error:{e}"
    
    return True, "interface_ok"


def run_unit_tests(test_path: Path) -> tuple[bool, str, int]:
    """Run test_scorer.py and count test cases."""
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'pytest', str(test_path), '-v', '--tb=short'],
            capture_output=True, text=True, timeout=60
        )
        output = result.stdout + result.stderr
        # Count passed/failed tests
        passed = len(re.findall(r'PASSED', output))
        failed = len(re.findall(r'FAILED', output))
        errors = len(re.findall(r'ERROR', output))
        total = passed + failed + errors
        if total < MIN_TEST_CASES:
            return False, f"insufficient_tests:{total}<{MIN_TEST_CASES}", total
        if failed > 0 or errors > 0:
            return False, f"test_failures:failed={failed},errors={errors}", total
        return True, f"tests_ok:{total}", total
    except subprocess.TimeoutExpired:
        return False, "test_timeout", 0
    except Exception as e:
        return False, f"test_error:{e}", 0


def run_backtest(backtest_path: Path) -> tuple[bool, str]:
    """Run backtest.py and verify it produces deterministic results for 50 launches."""
    try:
        result = subprocess.run(
            [sys.executable, str(backtest_path)],
            capture_output=True, text=True, timeout=120
        )
        output = result.stdout + result.stderr
        if result.returncode != 0:
            return False, f"backtest_failed:{result.returncode}:{output[:200]}"
        
        # Check for 50 launches in output
        if '50' not in output and 'launches' not in output.lower():
            return False, "backtest_missing_50_launches"
        
        # Verify deterministic output (should produce same results on re-run)
        result2 = subprocess.run(
            [sys.executable, str(backtest_path)],
            capture_output=True, text=True, timeout=120
        )
        if result.stdout.strip() != result2.stdout.strip():
            return False, "backtest_non_deterministic"
        
        return True, "backtest_ok"
    except subprocess.TimeoutExpired:
        return False, "backtest_timeout"
    except Exception as e:
        return False, f"backtest_error:{e}"


def verify_submission(submission_dir: Path) -> int:
    print(f"Verifying T-18 submission in: {submission_dir}")
    
    # Check all required files exist
    for fname in REQUIRED_FILES:
        fpath = submission_dir / fname
        if not fpath.is_file():
            print(f"FAIL\t{fname}\tmissing_file")
            return 1
    
    # Check scorer.py size
    scorer_path = submission_dir / "scorer.py"
    ok, msg = check_file_size(scorer_path, MAX_SCORER_BYTES)
    print(f"{'PASS' if ok else 'FAIL'}\tscorer.py\t{msg}")
    if not ok:
        return 1
    
    # Check stdlib only
    ok, msg = check_stdlib_only(scorer_path)
    print(f"{'PASS' if ok else 'FAIL'}\tscorer.py\t{msg}")
    if not ok:
        return 1
    
    # Check scorer interface
    ok, msg = check_scorer_interface(scorer_path)
    print(f"{'PASS' if ok else 'FAIL'}\tscorer.py\t{msg}")
    if not ok:
        return 1
    
    # Run unit tests
    test_path = submission_dir / "test_scorer.py"
    ok, msg, count = run_unit_tests(test_path)
    print(f"{'PASS' if ok else 'FAIL'}\ttest_scorer.py\t{msg}")
    if not ok:
        return 1
    
    # Run backtest
    backtest_path = submission_dir / "backtest.py"
    ok, msg = run_backtest(backtest_path)
    print(f"{'PASS' if ok else 'FAIL'}\tbacktest.py\t{msg}")
    if not ok:
        return 1
    
    # Compute SHA256 of scorer.py for integrity
    scorer_hash = hashlib.sha256(scorer_path.read_bytes()).hexdigest()
    print(f"PAINT\tscorer_sha256\t{scorer_hash}")
    
    print("PASS\tall_checks")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 verify_t18.py <submission_directory>")
        sys.exit(2)
    sub_dir = Path(sys.argv[1])
    sys.exit(verify_submission(sub_dir))