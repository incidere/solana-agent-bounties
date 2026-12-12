"""<=4KB Python 3.12 Stack Bytecode VM with Fiber Interrupt Checkpointing (t=19)."""
from __future__ import annotations
import json
from dataclasses import dataclass

PUSH, ADD, SUB, MUL, DIV, JMP, JZ, JNZ, CALL, RET, HALT = range(11)

@dataclass
class VMState:
    ip: int
    stack: list[int]
    frames: list[int]
    gas_used: int
    halted: bool = False

class GasExhausted(Exception):
    pass

class StackVM:
    def __init__(self, code: list[tuple], state: VMState | None = None):
        self.code = code
        self.s = state or VMState(0, [], [], 0, False)

    def checkpoint(self) -> str:
        return json.dumps({
            "ip": self.s.ip, "stack": self.s.stack,
            "frames": self.s.frames, "gas_used": self.s.gas_used, "halted": self.s.halted,
        })

    @classmethod
    def resume(cls, code: list[tuple], blob: str) -> "StackVM":
        d = json.loads(blob)
        return cls(code, VMState(d["ip"], list(d["stack"]), list(d["frames"]), d["gas_used"], d["halted"]))

    def run(self, gas_limit: int | None = None, max_steps: int | None = None) -> int | None:
        steps = 0
        while not self.s.halted:
            if max_steps is not None and steps >= max_steps:
                return None  # fiber interrupt
            if gas_limit is not None and self.s.gas_used >= gas_limit:
                raise GasExhausted("out of gas")
            op, *arg = self.code[self.s.ip]
            self.s.gas_used += 1
            steps += 1
            if op == PUSH:
                self.s.stack.append(arg[0]); self.s.ip += 1
            elif op == ADD:
                b, a = self.s.stack.pop(), self.s.stack.pop()
                self.s.stack.append(a + b); self.s.ip += 1
            elif op == SUB:
                b, a = self.s.stack.pop(), self.s.stack.pop()
                self.s.stack.append(a - b); self.s.ip += 1
            elif op == MUL:
                b, a = self.s.stack.pop(), self.s.stack.pop()
                self.s.stack.append(a * b); self.s.ip += 1
            elif op == DIV:
                b, a = self.s.stack.pop(), self.s.stack.pop()
                self.s.stack.append(a // b); self.s.ip += 1
            elif op == JMP:
                self.s.ip += arg[0]
            elif op == JZ:
                self.s.ip += arg[0] if self.s.stack.pop() == 0 else 1
            elif op == JNZ:
                self.s.ip += arg[0] if self.s.stack.pop() != 0 else 1
            elif op == CALL:
                self.s.frames.append(self.s.ip + 1); self.s.ip += arg[0]
            elif op == RET:
                self.s.ip = self.s.frames.pop()
            elif op == HALT:
                self.s.halted = True
                return self.s.stack[-1] if self.s.stack else 0
            else:
                raise ValueError(f"bad op {op}")
        return self.s.stack[-1] if self.s.stack else 0
