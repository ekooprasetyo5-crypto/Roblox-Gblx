"""Undervisited Radar ranker.

Scores under-visited games by projecting their recent, spike-clipped
active-window trend forward, instead of trusting raw totals or a
whole-history slope that pre-release zero days distort.
"""

import json
import math
import os


def median(values):
    """Median of a list of numbers; 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2 == 1:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def clamp(value, low, high):
    if value < low:
        return low
    if value > high:
        return high
    return value


def fit_line(ys):
    """Least-squares fit of ys against x = 0..n-1.

    Returns (slope, intercept). A single point has slope 0 and its
    own value as intercept; an empty series gives (0, 0).
    """
    n = len(ys)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return 0.0, float(ys[0])
    mean_x = (n - 1) / 2.0
    mean_y = sum(ys) / n
    numerator = 0.0
    denominator = 0.0
    for x, y in enumerate(ys):
        dx = x - mean_x
        numerator += dx * (y - mean_y)
        denominator += dx * dx
    if denominator == 0:
        return 0.0, float(mean_y)
    slope = numerator / denominator
    intercept = mean_y - slope * mean_x
    return slope, intercept


def full_series_slope(daily):
    """Log-slope over the whole daily list, clamped, with no shrink."""
    if not daily:
        return 0.0
    logged = [math.log1p(d) for d in daily]
    slope, _ = fit_line(logged)
    return clamp(slope, -1.0, 1.0)


def project_game(game):
    """Return (base, recent) for one game.

    base is visits plus the 30-day projected gain from the fitted
    active window; recent is the mean of the last three clipped days,
    used only as a tie-breaker.
    """
    visits = game.get("visits") or 0
    daily = game.get("daily_visits") or []

    positives = [d for d in daily if d > 0]
    med = median(positives)
    cap = 2.5 * med
    clipped = [min(d, cap) for d in daily]

    start = None
    for i, d in enumerate(daily):
        if d > 0:
            start = i
            break
    if start is None:
        act = clipped[-1:] if clipped else [0.0]
    else:
        act = clipped[start:]
    n = len(act)

    logged = [math.log1p(v) for v in act]
    slope, intercept = fit_line(logged)
    slope = clamp(slope, -1.0, 1.0)

    shrunk = slope * n / (n + 2)
    rate = clamp(math.expm1(shrunk), -0.08, 0.30)

    fitted_end = clamp(intercept + slope * (n - 1), -20.0, 20.0)
    level = math.expm1(fitted_end)
    if level < 0:
        level = 0.0

    gain = 0.0
    cur = level
    r = rate
    for _ in range(30):
        gain += cur
        cur *= 1.0 + r
        r *= 0.95

    if clipped:
        tail = clipped[-3:]
        recent = sum(tail) / len(tail)
    else:
        recent = 0.0

    return visits + gain, recent


def week_limit(games):
    """Platform-drift gate over every game in the input.

    Returns None for a dead week (caller emits an empty list), else
    how many games the ranked list may hold.
    """
    slopes = []
    for game in games:
        daily = game.get("daily_visits") or []
        slopes.append(full_series_slope(daily))
    drift = median(slopes)
    if drift < -0.008:
        return None
    if drift < 0.005:
        return 4
    if drift < 0.02:
        return 7
    return 10


def rank_games(payload):
    games = payload.get("games") or []

    limit = week_limit(games)
    if limit is None:
        return []

    scored = []
    for game in games:
        game_id = game.get("id")
        if game_id is None:
            continue
        visits = game.get("visits") or 0
        if visits >= 25000:
            continue
        base, recent = project_game(game)
        fav_ratio = (game.get("favorites") or 0) / max(visits, 1)
        sess = game.get("avg_session_min") or 0
        quality = (1 + 6 * fav_ratio) * (1 + 0.025 * sess)
        score = base * quality
        scored.append((game_id, score, recent))

    scored.sort(key=lambda item: (-item[1], -item[2], item[0]))
    return [game_id for game_id, _, _ in scored[:limit]]


def main():
    input_dir = os.environ["MAKEFUN_INPUT_DIR"]
    output_dir = os.environ["MAKEFUN_OUTPUT_DIR"]
    os.makedirs(output_dir, exist_ok=True)
    for name in sorted(os.listdir(input_dir)):
        if not name.endswith(".in"):
            continue
        path = os.path.join(input_dir, name)
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        ranked = rank_games(payload)
        stem = name[: -len(".in")]
        out_path = os.path.join(output_dir, stem + ".out")
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump({"ranked": ranked}, handle)


if __name__ == "__main__":
    main()
