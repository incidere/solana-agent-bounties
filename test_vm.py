"""Tests & ops/sec benchmark for <=4KB StackVM (t=19)."""
import time
from pathlib import Path
import pytest
from vm_solution import PUSH, ADD, SUB, MUL, DIV, JMP, JZ, JNZ, CALL, RET, HALT, StackVM, GasExhausted


def test_size_under_4096_bytes():
    size = Path(__file__).with_name("vm_solution.py").stat().st_size
    assert size <= 4096, f"vm_solution.py is {size} bytes (> 4096)"


def test_arithmetic_call_ret_and_jumps():
    # Compute (10 + 5) * 2 using a subroutine at offset +3
    code = [
        (PUSH, 10),
        (PUSH, 5),
        (CALL, 3),   # -> index 5
        (PUSH, 2),
        (MUL,),
        (HALT,),
        # subroutine: add top 2 and return
    ]
    # Fix jump offsets: index 2 CALL +3 -> index 5
    code = [
        (PUSH, 10),  # 0
        (PUSH, 5),   # 1
        (CALL, 3),   # 2 -> 5
        (PUSH, 2),   # 3
        (MUL,),      # 4
        (HALT,),     # 5? wait: if CALL +3 goes to 5, let's put HALT at 5 and sub at 6 -> CALL +4
    ]
    code = [
        (PUSH, 10),  # 0
        (PUSH, 5),   # 1
        (CALL, 4),   # 2 -> 6
        (PUSH, 2),   # 3
        (MUL,),      # 4
        (HALT,),     # 5
        (ADD,),      # 6
        (RET,),      # 7
    ]
    assert StackVM(code).run() == 30


def test_lossless_mid_fiber_checkpoint_resume():
    code = [
        (PUSH, 10),  # 0
        (PUSH, 5),   # 1
        (CALL, 4),   # 2 -> 6
        (PUSH, 3),   # 3
        (SUB,),      # 4
        (HALT,),     # 5
        (ADD,),      # 6
        (RET,),      # 7
    ]
    vm = StackVM(code)
    # Interrupt mid-subroutine after 4 steps (inside CALL frame)
    assert vm.run(max_steps=4) is None
    blob = vm.checkpoint()
    resumed = StackVM.resume(code, blob)
    assert resumed.run() == 12
    assert resumed.s.gas_used == 8


def test_gas_metering():
    code = [(PUSH, 1), (JMP, 0)]
    with pytest.raises(GasExhausted):
        StackVM(code).run(gas_limit=50)


def test_ops_per_sec_benchmark():
    code = [(PUSH, 1), (PUSH, 2), (ADD,), (HALT,)]
    t0 = time.perf_counter()
    for _ in range(1000):
        StackVM(code).run()
    dt = time.perf_counter() - t0
    ops_sec = (4000 / dt)
    assert ops_sec > 10_000
