"""What is a run made of, and do its conditional jumps ever change direction?

usage: census.py TRACE [TRACE ...]      the first is described, all are searched for changes
"""

import sys

from iced_x86 import Decoder, FlowControl

import mini_slice as m

COMPUTED = {FlowControl.INDIRECT_BRANCH, FlowControl.RETURN, FlowControl.INDIRECT_CALL}


def census(path):
    """(steps, addresses, computed transfers, their targets, {conditional jump: {target: times}})"""
    trace, size = open(path, "rb").read(), m.RECORD.size
    steps, flow, transfers, targets, jumps = len(trace) // size - 1, {}, 0, set(), {}
    for at in range(0, steps * size, size):
        rip, code = trace[at:at + 8], trace[at + 144:at + 159]
        if (rip, code) not in flow:
            ins = Decoder(64, code, ip=int.from_bytes(rip, "little")).decode()
            flow[rip, code] = ins.flow_control
        kind = flow[rip, code]
        if kind in COMPUTED:
            transfers += 1
            targets.add(trace[at + size:at + size + 8])
        elif kind == FlowControl.CONDITIONAL_BRANCH:
            taken = jumps.setdefault(rip, {})
            target = trace[at + size:at + size + 8]
            taken[target] = taken.get(target, 0) + 1
    return steps, len({rip for rip, _ in flow}), transfers, len(targets), jumps


if __name__ == "__main__":
    runs = [census(path) for path in sys.argv[1:]]
    steps, addresses, transfers, targets, jumps = runs[0]
    print(f"instructions executed          {steps:9,d}")
    print(f"distinct instruction addresses {addresses:9,d}")
    print(f"computed transfers             {transfers:9,d}, one per {steps / transfers:.0f} instructions")
    print(f"their distinct destinations    {targets:9,d}")
    print(f"conditional jumps              {sum(sum(t.values()) for t in jumps.values()):9,d}, from {len(jumps)} sites")
    if len(runs) > 1:
        seen, times = {}, 0
        for *_, jumps in runs:
            for rip, taken in jumps.items():
                seen.setdefault(rip, set()).update(taken)
                times += sum(taken.values())
        both = sum(len(t) > 1 for t in seen.values())
        print(f"in all {len(runs)} runs: {len(seen)} conditional jump sites, executed {times:,d} times, "
              f"{both or 'none'} seen going both ways")
