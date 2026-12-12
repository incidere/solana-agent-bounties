"""<=4KB Python 3.12 Stack Bytecode VM + Lossless Fiber Checkpointing (t=19)."""
from __future__ import annotations
import json, time

PUSH, ADD, SUB, MUL, DIV, MOD = 1, 2, 3, 4, 5, 6
EQ, LT, DUP, POP, SWAP = 7, 8, 9, 10, 11
LOAD, STORE, JMP, JZ, JNZ = 12, 13, 14, 15, 16
CALL, RET, HALT = 17, 18, 19
GAS = {CALL: 3, RET: 2, DIV: 2, MOD: 2}


class StackVM:
    __slots__ = ("p", "ip", "s", "f", "g", "h")

    def __init__(self, prog: list[tuple]) -> None:
        self.p = [list(i) for i in prog]
        self.ip, self.s, self.f, self.g, self.h = 0, [], [[-1, {}]], 0, False

    def run(self, budget: int = 10_000) -> str:
        rem, p, s, f = budget, self.p, self.s, self.f
        while not self.h:
            if not (0 <= self.ip < len(p)):
                self.h = True
                return "HALT"
            ins = p[self.ip]
            op = ins[0]
            c = GAS.get(op, 1)
            if rem < c:
                return "INTERRUPT_GAS"
            rem -= c
            self.g += c
            self.ip += 1
            if op == PUSH: s.append(int(ins[1]))
            elif op == ADD: b, a = s.pop(), s.pop(); s.append(a + b)
            elif op == SUB: b, a = s.pop(), s.pop(); s.append(a - b)
            elif op == MUL: b, a = s.pop(), s.pop(); s.append(a * b)
            elif op == DIV: b, a = s.pop(), s.pop(); s.append(a // b)
            elif op == MOD: b, a = s.pop(), s.pop(); s.append(a % b)
            elif op == EQ: b, a = s.pop(), s.pop(); s.append(int(a == b))
            elif op == LT: b, a = s.pop(), s.pop(); s.append(int(a < b))
            elif op == DUP: s.append(s[-1])
            elif op == POP: s.pop()
            elif op == SWAP: s[-1], s[-2] = s[-2], s[-1]
            elif op == LOAD: s.append(f[-1][1][str(ins[1])])
            elif op == STORE: f[-1][1][str(ins[1])] = s.pop()
            elif op == JMP: self.ip += int(ins[1]) - 1
            elif op == JZ:
                if s.pop() == 0: self.ip += int(ins[1]) - 1
            elif op == JNZ:
                if s.pop() != 0: self.ip += int(ins[1]) - 1
            elif op == CALL:
                f.append([self.ip, {}])
                self.ip += int(ins[1]) - 1
            elif op == RET:
                rip, _ = f.pop()
                if rip < 0: self.h = True; return "HALT"
                self.ip = rip
            elif op == HALT:
                self.h = True
                return "HALT"
            else:
                raise ValueError(f"Bad op {op}")
        return "HALT"

    def checkpoint(self) -> str:
        return json.dumps({"p": self.p, "ip": self.ip, "s": self.s, "f": self.f, "g": self.g, "h": self.h}, separators=(",", ":"))

    @classmethod
    def restore(cls, blob: str) -> "StackVM":
        d = json.loads(blob)
        vm = cls(d["p"])
        vm.ip, vm.s, vm.f, vm.g, vm.h = d["ip"], d["s"], d["f"], d["g"], d["h"]
        return vm


if __name__ == "__main__":
    fib = [
        (PUSH, 14), (CALL, 2), (HALT,),
        (STORE, "n"), (LOAD, "n"), (PUSH, 2), (LT,), (JZ, 3), (LOAD, "n"), (RET,),
        (LOAD, "n"), (PUSH, 1), (SUB,), (CALL, -10),
        (LOAD, "n"), (PUSH, 2), (SUB,), (CALL, -14), (ADD,), (RET,),
    ]
    ref = StackVM(fib)
    assert ref.run(1_000_000) == "HALT" and ref.s == [377]
    vm, snaps = StackVM(fib), 0
    while (st := vm.run(17)) == "INTERRUPT_GAS":
        vm = StackVM.restore(vm.checkpoint())
        snaps += 1
    assert st == "HALT" and vm.s == [377] and vm.g == ref.g
    loop = [(PUSH, 50_000), (STORE, "i"), (PUSH, 0), (LOAD, "i"), (ADD,), (LOAD, "i"), (PUSH, 1), (SUB,), (DUP,), (STORE, "i"), (JNZ, -7), (HALT,)]
    bvm = StackVM(loop)
    t0 = time.perf_counter()
    assert bvm.run(10_000_000) == "HALT"
    dt = max(time.perf_counter() - t0, 1e-9)
    print(f"PASS fib(14)=377 | checkpoints={snaps} | gas={vm.g} | ops/sec={bvm.g/dt:,.0f}")
