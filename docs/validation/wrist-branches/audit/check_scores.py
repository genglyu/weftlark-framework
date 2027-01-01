"""Optional check of every recorded training score using vectorized branch evaluation."""
import argparse
from collections import defaultdict
from pathlib import Path
from audit import PRIOR, SCALE, check, np, policy, rows, samples


def score(program, obs, opening, labels, mask):
    op = opening[:, None, None]
    w = np.asarray(program['weights'])
    values = obs[:, :, 4:] @ w
    best, matched = np.zeros(len(obs)), np.zeros(mask.shape)
    for pose in program['poses']:
        predicted = pose['center'] + (op - pose['op'])*np.array(pose['slope'])
        residual = (obs[:, :, None, :3] - predicted[:, None]) / [pose['sigma'], pose['sigma'], 1.]
        proximity = np.exp(-.5 * np.sum(residual**2, axis=-1))
        agree = (proximity * obs[:, :, None, 3]).max(axis=1).mean(axis=1)
        active = agree > best
        best[active] = agree[active]
        matched[active] = proximity[active].max(axis=-1)
    bonus = np.clip((best - .47)/.39, 0, 1)[:, None]
    values -= bonus * (program['strength']*matched + .87*(1-matched)*(obs[:, :, 6:9] @ w[2:5]))
    positive = np.linalg.norm(obs[:, :, :2] - labels[:, None, :], axis=-1) <= 4
    positive &= mask & (labels[:, 0] >= 0)[:, None]
    valid = np.where(mask, values, -np.inf)
    hits = np.where(valid.max(axis=1) <= 0, labels[:, 0] < 0,
                    positive[np.arange(len(obs)), valid.argmax(axis=1)])
    errors = np.logaddexp(0., np.where(positive, -values, values))
    loss = (errors * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
    penalty = .0006 * np.sum(((w-PRIOR['weights'])/SCALE)**2)
    weights = np.ones(len(obs))
    if len(obs) > 48:
        weights[:48] = .65
    return (weights @ hits - .1 * np.tanh(weights @ loss + penalty)) / weights.sum()


def verify(root):
    inputs = {r['id']: r for r in rows(root, 'inputs')}
    obs = defaultdict(list)
    arrays = {}
    total = 0
    max_error = 0.
    for row in rows(root, 'steps'):
        s, m, key = row['seed'], row['machine'], row['input']
        if key not in arrays:
            rgb, opening, labels, _, _ = samples(root, inputs[key])
            history = obs[s, m]
            for image, op, label in zip(rgb, opening, labels, strict=True):
                history.append((*policy._observe(image, op), label))
            size = (len(history), max(1, max(len(a) for a, _, _ in history)))
            values, mask = np.zeros((*size, 11)), np.zeros(size, bool)
            for j, (a, _, _) in enumerate(history):
                values[j, :len(a)], mask[j, :len(a)] = a, True
            arrays[key] = (values, np.array([x[1] for x in history]), np.array([x[2] for x in history]), mask)
        records = row['log']['candidates']
        scores = [score(r['program'], *arrays[key]) for r in records]
        delta = max(abs(r['score']-v) for r, v in zip(records, scores, strict=True))
        max_error = max(max_error, delta)
        check(delta < 1e-12, row['id'])
        check(records[np.argmax(scores)]['id']==row['log']['selected'], row['id'])
        total += len(scores)
    print(f'{len(arrays)} training batches, {total} scores, max absolute error {max_error:.4g}, all selections agree')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path)
    verify(parser.parse_args().result)
