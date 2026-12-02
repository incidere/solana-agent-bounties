import os
import time
import unittest

from vm import (
    ADD, CALL, DIV, DUP, EQ, HALT, JMP, JNZ, JZ, LOAD, LT, MOD, MUL, NEG, POP, PUSH, RET, STORE, SUB, SWAP,
    FiberVM,
)


def fib_program(n: int) -> list[tuple]:
    # Recursive fib(n) using CALL/RET frames, locals, conditional relative jumps
    # 0: PUSH n; 1: CALL 3 1; 2: HALT
    # 3: LOAD 0; 4: PUSH 2; 5: LT; 6: JZ +3 (to 9); 7: LOAD 0; 8: RET
    # 9: LOAD 0; 10: PUSH 1; 11: SUB; 12: CALL 3 1
    # 13: LOAD 0; 14: PUSH 2; 15: SUB; 16: CALL 3 1
    # 17: ADD; 18: RET
    return [
        (PUSH, n), (CALL, 3, 1), (HALT,),
        (LOAD, 0), (PUSH, 2), (LT,), (JZ, 3), (LOAD, 0), (RET,),
        (LOAD, 0), (PUSH, 1), (SUB,), (CALL, 3, 1),
        (LOAD, 0), (PUSH, 2), (SUB,), (CALL, 3, 1),
        (ADD,), (RET,),
    ]


class TestFiberVM(unittest.TestCase):
    def test_size_strictly_under_4096_bytes(self) -> None:
        size = os.path.getsize(os.path.join(os.path.dirname(__file__), "vm.py"))
        self.assertLessEqual(size, 4096, f"vm.py is {size} bytes (> 4096)")

    def test_arithmetic_and_stack_ops(self) -> None:
        prog = [
            (PUSH, 10), (PUSH, 4), (SUB,),        # 6
            (DUP,), (MUL,),                        # 36
            (PUSH, 5), (DIV,),                     # 7
            (PUSH, 4), (SWAP,), (MOD,),            # 4 % 7 = 4
            (NEG,), (PUSH, 10), (ADD,),            # 6
            (PUSH, 6), (EQ,), (HALT,),             # 1
        ]
        vm = FiberVM(prog)
        self.assertEqual(vm.run(), "HALT")
        self.assertEqual(vm.stack, [1])

    def test_recursive_call_ret_and_lossless_mid_fiber_checkpoint(self) -> None:
        prog = fib_program(12)  # fib(12) = 144
        ref = FiberVM(prog, gas_limit=500_000)
        self.assertEqual(ref.run(), "HALT")
        self.assertEqual(ref.stack, [144])

        # Interrupt every 17 steps, serialize checkpoint, recreate fresh VM, and resume
        vm = FiberVM(prog, gas_limit=500_000)
        checkpoints = 0
        while True:
            status = vm.run(max_steps=17)
            if status == "HALT":
                break
            self.assertEqual(status, "YIELD")
            blob = vm.checkpoint()
            vm = FiberVM.resume(prog, blob)
            checkpoints += 1

        self.assertGreater(checkpoints, 50)
        self.assertEqual(vm.stack, ref.stack)
        self.assertEqual(vm.gas_used, ref.gas_used)
        self.assertEqual(vm.ip, ref.ip)

    def test_deterministic_out_of_gas(self) -> None:
        prog = [(PUSH, 1), (JMP, -1)]
        vm = FiberVM(prog, gas_limit=25)
        self.assertEqual(vm.run(), "OUT_OF_GAS")
        self.assertLessEqual(vm.gas_used, 25)

    def test_ops_per_second_benchmark(self) -> None:
        # Tight sum loop: sum 1..5000 = 12502500
        prog = [
            (PUSH, 0), (STORE, 0),       # acc = 0
            (PUSH, 5000), (STORE, 1),    # i = 5000
            (LOAD, 1), (JZ, 10),         # 4: if i == 0 -> load acc (15)
            (LOAD, 0), (LOAD, 1), (ADD,), (STORE, 0),
            (LOAD, 1), (PUSH, 1), (SUB,), (STORE, 1),
            (JMP, -10),                  # back to 4
            (LOAD, 0), (HALT,),          # 15
        ]
        vm = FiberVM(prog, gas_limit=5_000_000)
        t0 = time.perf_counter()
        self.assertEqual(vm.run(), "HALT")
        dt = max(1e-6, time.perf_counter() - t0)
        self.assertEqual(vm.stack, [12_502_500])
        ops = 5000 * 11 + 6
        ops_per_sec = ops / dt
        print(f"\n[t=19 benchmark] vm.py={os.path.getsize(os.path.join(os.path.dirname(__file__), 'vm.py'))}B | {ops_per_sec:,.0f} ops/sec | gas={vm.gas_used}")
        self.assertGreater(ops_per_sec, 100_000)


if __name__ == "__main__":
    unittest.main()
