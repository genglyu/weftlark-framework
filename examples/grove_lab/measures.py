"""Count independent trials, group conflicts and matched changes without averaging groups."""
from collections import Counter, defaultdict
from world import GROUPS, LANES, encode, optimum, legacy, simulate
from worker import measured


def sizes(values):
    return dict(total=sum(values), n=len(values), max=max(values),
                mean=round(sum(values) / len(values), 4))


def conflicts(rows, states):
    histogram = defaultdict(Counter)
    lengths = []
    for x, state in zip(rows, states, strict=True):
        key = encode(state)
        lengths.append(len(key))
        histogram[key][optimum(x["times"])] += 1
    mixed = [h for h in histogram.values() if len(h) > 1]
    return dict(unique=len(histogram), bytes=sizes(lengths), mixed=len(mixed),
                affected=sum(h.total() for h in mixed),
                disagreeing_pairs=sum((h.total()**2 - sum(n**2 for n in h.values())) // 2
                                       for h in mixed),
                min_wrong_at_full_coverage=sum(h.total() - max(h.values()) for h in mixed))


def baseline(x):
    state = x["observation"]["old"]
    action, ops = measured(legacy, state)
    return dict(state=state, action=action, doubt=None, review=None, ops=dict(decide=ops))


def by_group(rows, *predictions):
    for group in (*GROUPS, "all"):
        indices = [i for i, x in enumerate(rows) if group == "all" or x["group"] == group]
        yield group, [[items[i] for i in indices] for items in (rows, *predictions)]


def truth(rows):
    result = {}
    for group, (xs,) in by_group(rows):
        result[group] = dict(n=len(xs), targets=Counter(optimum(x["times"]) for x in xs),
                             full=conflicts(xs, [x["observation"] for x in xs]),
                             old=conflicts(xs, [x["observation"]["old"] for x in xs]),
                             simulation_ops=sizes([measured(simulate, x["observation"], x["k"])[1]
                                                   for x in xs]))
    return result


def outcome(x, p):
    if p["action"] is None:
        return "unknown"
    return "correct" if p["action"] == optimum(x["times"]) else "wrong"


def score(xs, ps):
    counts = Counter(n=len(xs), correct=0, wrong=0, unknown=0, issued=0, tie_errors=0,
                     total_delay=0)
    for x, p in zip(xs, ps, strict=True):
        status = outcome(x, p)
        counts[status] += 1
        if p["review"] is not None:
            pre = p["doubt"]
            flags = list(p["review"].values())
            counts["pre"] += pre
            counts["pre_" + status] += pre
            counts["replay_trials"] += len(flags)
            counts["replay_flags"] += sum(flags)
            counts["replay_any"] += any(flags)
            counts["replay_all"] += all(flags)
        if status == "unknown":
            continue
        counts["issued"] += 1
        delay = x["times"][LANES.index(p["action"])] - min(x["times"])
        counts["tie_errors"] += status == "wrong" and not delay
        counts["total_delay"] += delay
        if p["review"] is not None:
            post = p["review"][p["action"]]
            counts["post"] += post
            counts["post_" + status] += post
            counts["post_only"] += post and not pre
            counts["unflagged_" + status] += not (pre or post)
    return dict(counts=counts, projection=conflicts(xs, [p["state"] for p in ps]),
                opcodes={k: sizes([p["ops"][k] for p in ps]) for k in ps[0]["ops"]})


def paired(xs, first, second):
    return Counter(outcome(x, p) + "_to_" + outcome(x, q)
                   for x, p, q in zip(xs, first, second, strict=True))


def transfer(rows, predictions):
    control = {x["index"]: (x, p) for x, p in zip(rows, predictions, strict=True)
               if x["group"] == "control"}
    output = {group: Counter() for group in ("appearance", "changed")}
    for y, q in zip(rows, predictions, strict=True):
        if y["group"] not in output:
            continue
        x, p = control[y["index"]]
        c = output[y["group"]]
        flip = optimum(x["times"]) != optimum(y["times"])
        c["n"] += 1
        c["target_flip"] += flip
        c["same_state"] += encode(p["state"]) == encode(q["state"])
        c["same_action"] += p["action"] == q["action"]
        c["flip_same_state"] += flip and encode(p["state"]) == encode(q["state"])
        c[outcome(x, p) + "_to_" + outcome(y, q)] += 1
        if q["review"] is not None:
            c["pre_on_flip"] += flip and q["doubt"]
            if q["action"] is not None:
                c["issued_on_flip"] += flip
                c["post_on_flip"] += flip and q["review"][q["action"]]
    return output
