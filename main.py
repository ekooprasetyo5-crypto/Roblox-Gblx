# Undervisited Radar v2 — how it ranks (plain language)
# -----------------------------------------------------
# A "breakout" is an eligible game (fewer than 25,000 total visits today)
# whose visits reach 100,000 within 30 days after the snapshot. We score
# every eligible game by a projected end-of-month visit count and return
# the highest scorers, most likely first, at most 10 ids.
#
# What v1 got wrong (see DIAGNOSIS.md): it read a game's last days at face
# value, so one huge spike day — the classic trap, a game that flashes for
# a day or two and then fades — looked exactly like real growth. v2 fixes
# that in four ways:
#
#   * Spike clipping: before anything is measured, each day's visits are
#     capped at 2.5x the game's own median positive day. A single wild day
#     can no longer drag the trend line up; smooth multi-week growth is
#     barely touched by the cap.
#   * Active-window trend: the growth trend is a log-linear fit over the
#     days since the game actually launched (its first non-zero day), not
#     over the pre-release zeros, which made brand-new flat launches look
#     like rockets. The fit also yields a spike-resistant current level
#     (the fitted value at the last day, not the raw last day).
#   * Shrunken slope: the fitted daily growth rate is shrunk toward zero
#     by act_days / (act_days + 2), so a trend read off three noisy days
#     counts for less than the same trend read off fourteen.
#   * Damped projection: the current level is projected 30 days forward
#     with the growth rate decaying 5% a day (growth spurts do not run at
#     full tilt for a month), the rate itself clamped to [-8%, +30%] a
#     day. The projection is then lifted by a quality multiplier built
#     from the game's favorites share and average session minutes — the
#     two staying-power signals the snapshot carries: games people
#     favorite and play longer keep growing after flat starts, which a
#     pure trajectory read cannot see.
#
# Week gate (unchanged in spirit from v1, it was never the problem): the
# snapshot's drift is the median log-slope across ALL games that week.
# In a dead week (drift < -0.008) breakouts essentially do not happen and
# an empty list is the only answer that scores; in a flat week we return
# the top 4, in a mildly rising week the top 7, in a strongly rising
# week the full top 10.
#
# Validation on the 12 public practice snapshots (leave-one-out over the
# design's knobs, see DIAGNOSIS.md): v2 totals 6.82/12 against v1's 6.61,
# passing 7 of the 12 at the 0.4 bar against v1's 6.
#
# Pure Python standard library, deterministic, no network access.
"""Undervisited Radar v2: spike-clipped projection breakout ranker."""

import json
import math
import os
import statistics

ELIGIBLE_VISITS = 25000

# Design constants (see header; chosen on a broad plateau of the practice
# snapshots, not a single sharp peak).
WINSOR_MULT = 2.5        # daily cap, in multiples of the median positive day
SLOPE_SHRINK = 2.0       # slope *= act_days / (act_days + SLOPE_SHRINK)
GROWTH_CAP = 0.30        # max daily growth rate fed to the projection
GROWTH_FLOOR = -0.08     # min daily growth rate fed to the projection
GROWTH_DAMP = 0.95       # the growth rate keeps 95% of itself each day
PROJECTION_DAYS = 30
FAV_WEIGHT = 6.0         # quality multiplier: 1 + FAV_WEIGHT * favorites/visits
SESS_WEIGHT = 0.025      # quality multiplier: 1 + SESS_WEIGHT * avg_session_min

# Week gate thresholds on the snapshot drift (median log-slope, all games).
DEAD_DRIFT = -0.008      # below this, return an empty list
FLAT_DRIFT = 0.005       # below this, return the top 4
RISING_DRIFT = 0.02      # below this, return the top 7; else the top 10


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def fit_line(ys):
    """Least-squares fit of log1p(ys) against the day index.

    Returns (slope, fitted level at the last day). The level is read off
    the fitted line, so one wild day cannot set it. All exponentials are
    clamped so an extreme series can never overflow.
    """
    n = len(ys)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return 0.0, float(ys[0])
    ly = [math.log1p(v) for v in ys]
    mx = (n - 1) / 2.0
    my = sum(ly) / n
    den = sum((i - mx) ** 2 for i in range(n))
    num = sum((i - mx) * (y - my) for i, y in enumerate(ly))
    slope = num / den if den else 0.0
    slope = _clamp(slope, -1.0, 1.0)
    intercept = my - slope * mx
    arg = _clamp(intercept + slope * (n - 1), -20.0, 20.0)
    return slope, max(math.expm1(arg), 0.0)


def clipped(daily):
    """Cap each day at WINSOR_MULT x the median positive day."""
    pos = [d for d in daily if d > 0]
    if not pos:
        return list(daily)
    cap = WINSOR_MULT * statistics.median(pos)
    return [min(d, cap) for d in daily]


def game_score(game):
    """Projected end-of-month visits for one eligible game."""
    visits = game.get("visits") or 0
    daily = game.get("daily_visits") or []
    series = clipped(daily)
    start = next((i for i, d in enumerate(daily) if d > 0), len(series))
    act = series[start:] if start < len(series) else series[-1:]
    slope, level = fit_line(act)
    if act:
        slope *= len(act) / (len(act) + SLOPE_SHRINK)
    rate = _clamp(math.expm1(_clamp(slope, -1.0, 1.0)), GROWTH_FLOOR, GROWTH_CAP)
    gain = 0.0
    cur = level
    r = rate
    for _ in range(PROJECTION_DAYS):
        gain += cur
        cur *= (1.0 + r)
        r *= GROWTH_DAMP
    fav_ratio = (game.get("favorites") or 0) / max(visits, 1)
    sess = game.get("avg_session_min") or 0
    quality = (1.0 + FAV_WEIGHT * fav_ratio) * (1.0 + SESS_WEIGHT * sess)
    return (visits + gain) * quality


def rank_snapshot(games):
    if not games:
        return []
    drift = statistics.median(fit_line(g.get("daily_visits") or [])[0] for g in games)
    if drift < DEAD_DRIFT:
        return []
    k = 4 if drift < FLAT_DRIFT else 7 if drift < RISING_DRIFT else 10
    scored = []
    for g in games:
        if (g.get("visits") or 0) >= ELIGIBLE_VISITS:
            continue
        if not g.get("id"):
            continue  # a pick must name a game; id-less rows cannot be ranked
        daily = g.get("daily_visits") or []
        tail = clipped(daily)[-3:]
        recent = sum(tail) / len(tail) if tail else 0.0
        scored.append((game_score(g), recent, g.get("id")))
    # Deterministic order: score desc, recent level desc, id asc.
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    return [gid for _, _, gid in scored[:k]]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        if not name.endswith(".in"):
            continue
        with open(os.path.join(in_dir, name), encoding="utf-8") as fh:
            snap = json.load(fh)
        ranked = rank_snapshot(snap.get("games") or [])
        stem = name[:-3]
        with open(os.path.join(out_dir, stem + ".out"), "w", encoding="utf-8") as fh:
            json.dump({"ranked": ranked}, fh)


if __name__ == "__main__":
    main()
