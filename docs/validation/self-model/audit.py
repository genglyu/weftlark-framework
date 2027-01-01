#!/usr/bin/env python3
"""Recompute the geometry, read requests, trial scores and precision comparison."""
import argparse
import csv
import json
import subprocess
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product
from math import floor
from pathlib import Path

MENU = [(x, z) for z in range(210, 391, 60) for x in range(-120, 121, 40)]
WIDE, NOMINAL = (40, 60), (20, 30)
VIEWS = ('wrist', 'depth')
STATES = ('hit', 'wrong', 'excluded', 'false_exclusion', 'unknown', 'conflict')


def observations():
    groups = defaultdict(list)
    for z, x in product(range(180, 421, 30), range(-120, 121, 20)):
        column = floor(Fraction(12*x, z) + Fraction(1, 2))
        for reach, spread, prior in product((300, 350, 400), (80, 100), ('all', str((z-180)//90))):
            groups[reach, spread, prior, column].append((x, z))
    return dict(groups)


def sensor(p, spread, view, bias=0):
    x, z = p
    camera = 120 if view == 0 else -120
    intercept = camera + Fraction(60, z) * (x-camera)
    if abs(abs(intercept)-spread) <= 6:
        return 0
    if view == 1:
        return 1 + (z+bias)//60
    return 64 + floor(Fraction(24*(x-camera), z) + Fraction(1, 2))


def decide(allowed, points):
    if not points:
        return 'conflict', None
    options = [allowed[p] for p in points]
    common = set.intersection(*options)
    if common:
        return 'common', min(common)
    return ('unknown' if set.union(*options) else 'excluded'), None


class Table:
    def __init__(self, points, reach, spread, tolerance=NOMINAL, bounded=False):
        self.points = points
        dx, dz = tolerance
        self.allowed = {(x, z): {i for i, (u, v) in enumerate(MENU)
                        if u*u+v*v <= reach*reach and abs(x-u) <= dx and abs(z-v) <= dz}
                        for x, z in points}
        self.initial = decide(self.allowed, points)[0]
        self.branches = [defaultdict(set), defaultdict(set)]
        self.sizes, self.costs = [], []
        for v, sections in enumerate(self.branches):
            for p in points:
                for offset in (range(-30, 31) if bounded and v == 1 else (0,)):
                    sections[sensor(p, spread, v, offset)].add(p)
            self.sizes.append(max(map(len, sections.values())))
            self.costs.append(max((len(g) for g in sections.values()
                                  if decide(self.allowed, g)[0] == 'unknown'), default=0))

    def choose(self, size_only=False):
        costs = self.sizes if size_only else self.costs
        if self.initial == 'unknown' and min(costs) < len(self.points):
            return costs.index(min(costs))
        return None

    def result(self, view, value):
        branch = self.points if view is None else self.branches[view].get(value, set())
        state, action = decide(self.allowed, branch)
        pick = self.choose() if view is None else None
        return dict(decision=state, action=action, remaining=len(branch), view=pick,
                    worst=self.costs[pick] if pick is not None else None)

    def packet(self):
        return dict(complete=True, observed=None,
                    rows=[['pass' if i in self.allowed[p] else 'fail' for i in range(len(MENU))]
                          for p in self.points],
                    views=[[sorted(k for k, part in sections.items() if p in part)
                            for p in self.points] for sections in self.branches])


def counterfactual(groups):
    by_group, by_sample, final = Counter(), Counter(), Counter()
    tied = Counter()
    for (reach, spread, _, _), points in groups.items():
        pair = [Table(points, reach, spread, tol) for tol in (WIDE, NOMINAL)]
        old, new = [VIEWS[t.choose()] if t.choose() is not None else t.initial for t in pair]
        by_group[old + ' -> ' + new] += 1
        by_sample[old + ' -> ' + new] += len(points)
        if old in VIEWS and new in VIEWS and old != new:
            for label, table in zip(('wide', 'original'), pair):
                if table.costs[0] == table.costs[1]:
                    tied[label] += 1
        for truth in points:
            answers = []
            for table in pair:
                v = table.choose()
                reading = sensor(truth, spread, v) if v is not None else None
                answers.append(table.result(v, reading)['decision'])
            final[' -> '.join(answers)] += 1
    return dict(initial_groups=by_group, initial_samples=by_sample,
                changed_view_with_tie=tied, final_samples=final)


def check(actual, expected, where):
    if actual != expected:
        raise ValueError((where, actual, expected))


def replay(groups, solver):
    # Reverse candidate order while keeping the columns and view priority fixed.
    lines, expected = [], []
    for (reach, spread, _, _), points in groups.items():
        for tol in (WIDE, NOMINAL):
            table = Table(points[::-1], reach, spread, tol)
            packet = table.packet()
            lines.append(json.dumps(packet))
            expected.append(table.result(None, None))
            for view, branches in enumerate(table.branches):
                for reading in branches:
                    lines.append(json.dumps(dict(packet, observed=[view, reading])))
                    expected.append(table.result(view, reading))
    output = subprocess.run([solver.resolve()], input='\n'.join(lines) + '\n', text=True,
                            check=True, stdout=subprocess.PIPE).stdout.splitlines()
    check(len(output), len(expected), 'replay count')
    for n, (actual, answer) in enumerate(zip(output, expected), 1):
        check(json.loads(actual), answer, ('reversed candidates', n))
    return len(output)


def csv_row(values):
    return tuple('' if v is None else str(v) for v in values)


def check_csv(path, headers, expected):
    with path.open(newline='') as file:
        records = csv.reader(file)
        check(next(records), headers.split(), path)
        for n, row in enumerate(records, 2):
            if tuple(row) not in expected:
                raise ValueError((path, n, 'unexpected or repeated', row))
            expected.remove(tuple(row))
    if expected:
        raise ValueError((path, 'missing', next(iter(expected))))


def audit(folder, groups, baseline=None):
    bounded = baseline is not None
    group_ids, views = {}, {}
    raw = folder / 'raw'
    unmatched = groups.copy()
    answers, records, correct = {}, set(), defaultdict(set)
    totals, diagnostics = defaultdict(Counter), Counter()
    for line in (raw / 'groups.jsonl').read_text().splitlines():
        data = json.loads(line)
        g, reach, spread = data['group'], data['R'], data['d']
        group_ids[g] = reach, spread, data['prior'], data['col']
        points = unmatched.pop(group_ids[g])
        table = Table(points, reach, spread, bounded=bounded)
        check(data['points'], list(map(list, points)), g)
        check(data['packet'], table.packet(), g)
        if len({bool(choices) for choices in table.allowed.values()}) > 1:
            diagnostics['mixed_feasibility_groups'] += 1
            diagnostics['mixed_feasibility_samples'] += len(points)
        if table.initial == 'common' and len({z for _, z in points}) > 1:
            diagnostics['shared_action_across_depths_groups'] += 1
            diagnostics['shared_action_across_depths_samples'] += len(points)
        picks = {'bounded': table.choose()} if bounded else {
            'none': None, 'other': 0, 'depth': 1, 'size': table.choose(True), 'task': table.choose()}
        answers[g, None, None] = table.result(None, None)
        for (i, p), bias, policy in product(enumerate(points), (0, 30), picks):
            v = picks[policy] if table.initial == 'unknown' else None
            if policy in ('task', 'bounded'):
                views[g, i] = v
            reading = None if v is None else sensor(p, spread, v, bias)
            answer = answers[g, v, reading] = table.result(v, reading)
            outcome, action = answer['decision'], answer['action']
            if outcome == 'common':
                outcome = 'hit' if action in table.allowed[p] else 'wrong'
            elif outcome == 'excluded' and table.allowed[p]:
                outcome = 'false_exclusion'
            if outcome in ('hit', 'excluded'):
                correct[bias, policy].add((g, i))
            records.add(csv_row((g, i, *p, bias, policy, v, reading, answer['remaining'], action, outcome)))
            totals[bias, policy].update((outcome, v))
    check(len(unmatched), 0, 'missing inputs')
    check({g for g, _, _ in answers}, set(range(len(groups))), 'group identifiers')
    counts = dict(groups=len(groups), answers=len(answers), trials=len(records), **diagnostics)
    for line in (raw / 'answers.jsonl').read_text().splitlines():
        response = json.loads(line)
        key = response['group'], response['view'], response['value']
        check(response['answer'], answers.pop(key), key)
    check(len(answers), 0, 'missing answers')
    check_csv(raw / 'trials.csv', 'group row x z bias policy view value remaining action outcome', records)
    results, switches, suffix = set(), (), 'task_gain task_loss'
    if bounded:
        old_groups, old_correct, old_views = baseline
        check(group_ids, old_groups, 'paired group keys')
        moves = Counter((old_views[k], v) for k, v in views.items())
        switches = moves[1, 0], moves[0, 1], moves[0, None] + moves[1, None]
        suffix = 'bounded_gain bounded_loss to_other to_depth to_none'
    for (bias, policy), t in totals.items():
        hits = correct[bias, policy]
        new, old = (hits, old_correct[bias, 'task']) if bounded else (correct[bias, 'task'], hits)
        results.add(csv_row((bias, policy, 1404, len(hits), *(t[s] for s in STATES),
                             t[0], t[1], len(new-old), len(old-new), *switches)))
    check_csv(folder / 'results.csv', 'bias_mm policy n correct hit wrong excluded false_exclusion '
              'unknown conflict other_reads depth_reads ' + suffix, results)
    return counts, (group_ids, correct, views)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='experiment folder containing raw/ and results.csv')
    parser.add_argument('--solver', type=Path, help='also verify both tolerances with reversed row order')
    args = parser.parse_args()
    grid = observations()
    original, baseline = audit(args.folder, grid)
    bounded, _ = audit(args.folder / 'bounded', grid, baseline)
    result = dict(original=original, bounded=bounded, tolerances=counterfactual(grid))
    if args.solver:
        result['reversed_replies'] = replay(grid, args.solver)
    print(json.dumps(result, sort_keys=True, indent=2))
