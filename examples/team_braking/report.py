"""Reduce the audited braking curves to per-seed evidence and a two-panel plot."""
import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean

WORLDS = ("matched", "shifted")
ARMS = ("independent", "shared", "staggered", "coordinated")
SEEDS = range(41000, 41064)
ROUNDS = range(97)
N = len(SEEDS) * 256


def plot(curves):
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 520" width="1200" height="520">',
        '<title>四车停车仿真中，经验能否迁移改变了共享的效果</title>',
        '<desc>左图四台车适用同一条规律，右图每台车另有未声明的偏差。'
        '横轴是全队累计练习次数，纵轴是留出目标停车成功率。每条线取 64 个场景的平均。</desc>',
        '<rect width="1200" height="520" fill="#fafbfc"/>',
        '<g font-family="Arial, Noto Sans CJK SC, Microsoft YaHei, sans-serif" fill="#1c3147">',
        '<text x="44" y="44" font-size="25" font-weight="bold">四车练习停车</text>',
        '<text x="235" y="44" font-size="17">同组新目标的停车成功率 · 64 个配对场景</text>',
    ]
    legend = (("independent", "#3859a1", "各自学习"), ("shared", "#007765", "共享学习"))
    for i, (_, color, label) in enumerate(legend):
        x = 869 + i * 157
        lines.append(f'<path d="M{x} 37h35" stroke="{color}" stroke-width="4"/>')
        lines.append(f'<text x="{x+46}" y="43" font-size="17">{label}</text>')
    for panel, world in enumerate(WORLDS):
        x = 87 + 582 * panel
        title = ("标定后，路面规律相同", "同名路面，车辆还有未知偏差")[panel]
        lines.append(f'<text x="{x}" y="97" font-size="21" font-weight="bold">{title}</text>')
        for tick in (0, 20, 40, 60, 85, 100):
            y = 418 - 2.90 * tick
            style = 'stroke="#987334" stroke-dasharray="6 5"' if tick == 85 else 'stroke="#d5dee7"'
            lines.append(f'<path d="M{x} {y}h416" {style}/>')
            lines.append(f'<text x="{x-12}" y="{y+5}" text-anchor="end" font-size="15">{tick}%</text>')
        for r in range(0, 97, 24):
            lines.append(f'<text x="{x+104*r//24}" y="445" text-anchor="middle" font-size="16">{4*r}</text>')
        for i, (arm, color, _) in enumerate(legend):
            rates = [curves[world, arm, r] / N * 100 for r in ROUNDS]
            points = " ".join(f"{x+416*r/96:.1f},{418-2.9*p:.1f}" for r, p in enumerate(rates))
            y = 418 - 2.9 * rates[-1]
            ly = y + ((9 if i == 0 else -3) if panel == 0 else 5)
            lines.append(f'<polyline points="{points}" stroke="{color}" stroke-width="3.5" '
                         'stroke-linejoin="round" stroke-linecap="round" fill="none"/>')
            lines.append(f'<circle cx="{x+416}" cy="{y:.1f}" r="4.5" fill="{color}"/>')
            lines.append(f'<text x="{x+428}" y="{ly:.1f}" font-size="17" fill="{color}" '
                         f'font-weight="bold">{rates[-1]:.1f}%</text>')
    lines.extend([
        '<text x="600" y="492" font-size="17" text-anchor="middle">全队累计练习次数'
        '　·　虚线为 85% 参考线，达标按每个场景连续三轮计算</text>',
        '</g></svg>',
    ])
    return "\n".join(lines) + "\n"


def run(data, out):
    out.mkdir(parents=True, exist_ok=True)
    audit = json.loads((data / "audit.json").read_text())
    series = defaultdict(list)
    curves = defaultdict(int)
    with gzip.open(data / "curves.csv.gz", "rt", newline="") as f:
        for row in csv.DictReader(f):
            w, a, s = row["world"], row["arm"], int(row["seed"])
            r, p, t = (int(row[k]) for k in ("round", "passed", "cumulative_ns"))
            points = series[w, a, s]
            if r != len(points) or not 0 <= p <= 256 or int(row["total"]) != 256:
                raise ValueError(f"Invalid curve {w}/{a}/{s}/{r}")
            points.append((p, t))
            curves[w, a, r] += p
    expected = {(w, a, s) for w in WORLDS for a in ARMS for s in SEEDS}
    if series.keys() != expected or any(len(v) != 97 for v in series.values()):
        raise ValueError("Missing or unexpected curve")
    with (out / "curves.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("world", "team_practice", "total", *ARMS))
        for w in WORLDS:
            for r in ROUNDS:
                writer.writerow((w, 4*r, N, *(curves[w, a, r] for a in ARMS)))
    with (out / "seeds.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("world", "arm", "seed", "reach_round", "capped_practice", "reach_cpu_ns",
                         "full_cpu_ns", "pass24", "pass48", "pass96", "common_limit_ns",
                         "affordable_round", "affordable_pass", "common_round", "common_round_pass",
                         "fell_below_after_hit"))
        for w in WORLDS:
            for a in ARMS:
                reached, at_limit, same_round = [], [], []
                for s in SEEDS:
                    points = series[w, a, s]
                    hit = next((r for r in range(3, 97)
                                if all(p >= 218 for p, _ in points[r-2:r+1])), None)
                    limit = min(series[w, b, s][-1][1] for b in ARMS)
                    last = {b: max(r for r, (_, t) in enumerate(series[w, b, s]) if t <= limit)
                            for b in ARMS}
                    common = min(last.values())
                    if hit is not None:
                        reached.append(points[hit][1])
                    at_limit.append(points[last[a]][0])
                    same_round.append(points[common][0])
                    writer.writerow((w, a, s, hit, 4*(hit or 96), points[hit][1] if hit else None,
                                     points[-1][1], *(points[r][0] for r in (24, 48, 96)), limit,
                                     last[a], at_limit[-1], common, same_round[-1],
                                     int(any(p < 218 for p, _ in points[hit+1:])) if hit else None))
                ref = audit["worlds"][w]
                if (len(reached) != ref["arms"][a]["achieved"]
                        or fmean(at_limit) != ref["equal_cpu_and_practice"][a]["mean_passed_of_256"]
                        or curves[w, a, 96] != audit["deployment"][w + "/" + a]["passed"]):
                    raise ValueError(f"Report disagrees with audit for {w}/{a}")
                cpu = f"{fmean(reached)/1000:.2f} us" if reached else "unreached"
                print(w, a, "CPU at target", cpu, "same round within CPU limit", sum(same_round), "/", N)
    (out / "learning.svg").write_text(plot(curves), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.out)
