"""Standard-library driver for one source reviewed *before* entering this process."""

import json
import sys
import time


def main():
    with open("monitor.txt", "rb") as file:
        code = compile(file.read(), "monitor.txt", "exec")
    for line in sys.stdin.buffer:
        packet = json.loads(line)
        # Recreate even the global namespace. Only this call's prefix is in the packet.
        space = {}
        exec(code, space)
        start = time.process_time_ns()
        answer = space["decide"](*packet)
        cost = time.process_time_ns() - start
        if (
            type(answer) is not tuple
            or len(answer) != 2
            or any(type(s) is not bool for s in answer)
            or packet != json.loads(line)
        ):
            raise ValueError("invalid_reply")
        print(json.dumps([*answer, cost]), flush=True)


if __name__ == "__main__":
    main()
