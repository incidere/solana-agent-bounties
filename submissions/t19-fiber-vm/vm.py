"""Compact <=4KB Python 3.12 Stack Bytecode VM with Lossless Fiber Checkpointing (t=19)."""
from __future__ import annotations
import json

PUSH, POP, DUP, SWAP = 1, 2, 3, 4
ADD, SUB, MUL, DIV, MOD, NEG, EQ, LT = 16, 17, 18, 19, 20, 21, 22, 23
JMP, JZ, JNZ, CALL, RET, LOAD, STORE, HALT = 32, 33, 34, 48, 49, 64, 65, 255
GAS = {1:1,2:1,3:1,4:1,16:2,17:2,18:3,19:5,20:5,21:1,22:2,23:2,32:2,33:3,34:3,48:8,49:4,64:2,65:3,255:1}


class FiberVM:
    __slots__ = ("code", "ip", "stack", "frames", "locals", "gas_used", "gas_limit", "halted")

    def __init__(self, code: list[tuple], gas_limit: int = 100_000) -> None:
        self.code = [tuple(ins) for ins in code]
        self.ip, self.gas_used, self.gas_limit, self.halted = 0, 0, int(gas_limit), False
        self.stack: list[int] = []
        self.frames: list[tuple[int, dict[int, int]]] = []
        self.locals: dict[int, int] = {}

    def step(self) -> str:
        if self.halted or not (0 <= self.ip < len(self.code)):
            self.halted = True; return "HALT"
        ins = self.code[self.ip]
        op = ins[0]
        cost = GAS.get(op, 1)
        if self.gas_used + cost > self.gas_limit: return "OUT_OF_GAS"
        self.gas_used += cost; self.ip += 1; st = self.stack
        if op == PUSH: st.append(int(ins[1]))
        elif op == POP: st.pop()
        elif op == DUP: st.append(st[-1])
        elif op == SWAP: st[-1], st[-2] = st[-2], st[-1]
        elif op == ADD: b, a = st.pop(), st.pop(); st.append(a + b)
        elif op == SUB: b, a = st.pop(), st.pop(); st.append(a - b)
        elif op == MUL: b, a = st.pop(), st.pop(); st.append(a * b)
        elif op == DIV:
            b, a = st.pop(), st.pop()
            if b == 0: raise ZeroDivisionError("div0")
            st.append(int(a / b))
        elif op == MOD:
            b, a = st.pop(), st.pop()
            if b == 0: raise ZeroDivisionError("mod0")
            st.append(a % b)
        elif op == NEG: st.append(-st.pop())
        elif op == EQ: b, a = st.pop(), st.pop(); st.append(int(a == b))
        elif op == LT: b, a = st.pop(), st.pop(); st.append(int(a < b))
        elif op == JMP: self.ip += int(ins[1]) - 1
        elif op == JZ:
            if st.pop() == 0: self.ip += int(ins[1]) - 1
        elif op == JNZ:
            if st.pop() != 0: self.ip += int(ins[1]) - 1
        elif op == CALL:
            argc = int(ins[2]) if len(ins) > 2 else 0
            args = [st.pop() for _ in range(argc)][::-1]
            self.frames.append((self.ip, self.locals))
            self.locals = {i: v for i, v in enumerate(args)}
            self.ip = int(ins[1])
        elif op == RET:
            if not self.frames: self.halted = True; return "HALT"
            self.ip, self.locals = self.frames.pop()
        elif op == LOAD: st.append(self.locals[int(ins[1])])
        elif op == STORE: self.locals[int(ins[1])] = st.pop()
        elif op == HALT: self.halted = True; return "HALT"
        else: raise ValueError(f"bad op {op}")
        return "OK"

    def run(self, max_steps: int | None = None) -> str:
        n = 0
        while not self.halted:
            if max_steps is not None and n >= max_steps: return "YIELD"
            st = self.step(); n += 1
            if st != "OK": return st
        return "HALT"

    def checkpoint(self) -> str:
        return json.dumps({
            "ip": self.ip, "stack": self.stack,
            "frames": [[r, sorted(l.items())] for r, l in self.frames],
            "locals": sorted(self.locals.items()),
            "gas_used": self.gas_used, "gas_limit": self.gas_limit, "halted": self.halted,
        }, separators=(",", ":"))

    @classmethod
    def resume(cls, code: list[tuple], blob: str) -> "FiberVM":
        d = json.loads(blob)
        vm = cls(code, gas_limit=d["gas_limit"])
        vm.ip, vm.gas_used, vm.halted = int(d["ip"]), int(d["gas_used"]), bool(d["halted"])
        vm.stack = [int(x) for x in d["stack"]]
        vm.frames = [(int(r), {int(k): int(v) for k, v in l}) for r, l in d["frames"]]
        vm.locals = {int(k): int(v) for k, v in d["locals"]}
        return vm
