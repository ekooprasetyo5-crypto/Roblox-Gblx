# Undervisited Radar — value model (plain language)
# ---------------------------------------------------
# A "breakout" is a game that is still small today (fewer than 25,000 total
# visits, so it is eligible) but is about to grow fast enough to gain roughly
# 100,000 more visits over the next 30 days. We rank eligible games by how
# likely that breakout is, most likely first, and return at most 10 ids.
#
# Signals used for each eligible game:
#   * Recent level: how many visits it got in the last 3 days / last day.
#     A game already pulling real traffic needs less luck to break out.
#   * Growth ratio: last-3-days average vs first-3-days average, turned into
#     a damped daily growth rate and projected 30 days forward; the projected
#     gain is compared with the ~100k visits still needed ("margin").
#   * Spike penalty: a single huge day (max vs mean) is discounted — one-off
#     spikes rarely sustain, steady growth does.
#   * Staying power: favorites per visit and average session minutes. Games
#     people favorite and play longer keep their growth instead of fading,
#     so staying power also slows the decay of the projected growth rate.
#   * Age: very young games (<= 7 days since release) get a small level
#     interaction; older age itself is a mild negative.
#   * Slope of log daily visits, zero-visit days, and total visits so far
#     are included as supporting context features.
#
# Week-kind drift policy: each snapshot has a market-wide "drift" — the
# median log-visit slope across ALL games that week. In a falling week
# (drift < -0.008) breakouts essentially do not happen, so we return an
# empty list rather than waste picks. In a flat week we return only the
# top 4, in a mildly rising week the top 7, and in a strongly rising week
# the full top 10.
#
# The logistic weights, means and standard deviations embedded below were
# fitted on the 12 public practice snapshots. This program is pure Python
# standard library, deterministic, and uses no network access.
"""Undervisited Radar: rank the next Roblox breakout (see header comment)."""

import json
import math
import os
import statistics

# Fitted logistic model (feature order matches the fit's key list exactly):
# log_margin, log_last3, log_last1, slope, log_ratio, spike, fav, sess,
# stay, log_age, young, young_level, zeros, log_visits, drift,
# fav_x_sess, last_over_mean
MU = [
    -2.425972748372911, 4.712228743890272, 4.727516067341359,
    0.1199096547828977, 0.9530012185319937, 2.800746939185726,
    0.052467210006016916, 13.898709677419369, 1.9145430678021047,
    3.6516849955654798, 0.16516129032258065, 0.9603324325922038,
    2.0683870967741935, 8.06029058782559, 0.006929417640751849,
    0.8678214957649806, 1.962719531158305,
]
SD = [
    2.351705496760957, 1.5461124289882395, 1.5710085796189377,
    0.20498982164021237, 1.5751423884255762, 2.4704310191001793,
    0.02984697592663667, 7.748135708201991, 0.9831633715613887,
    1.480906496544965, 0.3713260551647545, 2.1982825557634933,
    4.027759935096761, 1.3149902108839395, 0.018434558713622227,
    0.8428996275822382, 2.3874098796980996,
]
W = [
    1.4349295931668273, 0.4376655532253116, 0.7550216906142398,
    -1.141412801057246, 0.49600464673801836, -1.588847959853873,
    0.5275990631473028, 0.18211587448576255, 0.3036913548822639,
    -0.568600021344548, -0.10369566556612866, 0.03625442527602212,
    0.023656642150316914, -0.4232737400628633, 1.0179517545268928,
    -0.34322109589093774, 0.8982617734126778,
]
B = -4.174168017925186

ELIGIBLE_VISITS = 25000
TARGET_VISITS = 100000


def slope_of(daily):
    """Least-squares slope of log1p(daily) vs day index; 0.0 if <2 positive days."""
    if sum(1 for d in daily if d > 0) < 2:
        return 0.0
    n = len(daily)
    ys = [math.log1p(d) for d in daily]
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    num = sum((i - mx) * (y - my) for i, y in enumerate(ys))
    den = sum((i - mx) ** 2 for i in range(n))
    return num / den if den else 0.0


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def features(game, drift):
    daily = game.get("daily_visits") or []
    v = game.get("visits") or 0
    fav_ratio = (game.get("favorites") or 0) / max(v, 1)
    sess = game.get("avg_session_min") or 0
    age = game.get("days_since_release") or 0

    need = TARGET_VISITS - v
    last3 = _mean(daily[-3:])
    last1 = daily[-1] if daily else 0
    first3 = _mean(daily[:3])
    sl = slope_of(daily)
    ratio = (last3 + 10) / (first3 + 10)
    spike = (max(daily) if daily else 0) / (_mean(daily) + 1)
    stay = fav_ratio * 10 + sess / 10
    young = 1.0 if age <= 7 else 0.0
    zeros = sum(1 for d in daily if d == 0)

    gday = _clamp(ratio ** (1 / 11) - 1, -0.03, 0.20)
    damp = 0.90 + 0.08 * min(stay, 1.5) / 1.5
    tot = 0.0
    cur = last3
    rr = gday
    for _ in range(30):
        tot += cur
        cur *= (1 + rr)
        rr *= damp
    margin = tot / need if need else 0.0

    return [
        math.log(margin + 1e-3),          # log_margin
        math.log1p(last3),                # log_last3
        math.log1p(last1),                # log_last1
        sl,                               # slope
        math.log(ratio),                  # log_ratio
        spike,                            # spike
        fav_ratio,                        # fav
        sess,                             # sess
        stay,                             # stay
        math.log1p(age),                  # log_age
        young,                            # young
        young * math.log1p(last1),        # young_level
        zeros,                            # zeros
        math.log1p(v),                    # log_visits
        drift,                            # drift
        fav_ratio * sess,                 # fav_x_sess
        (last1 + 1) / (_mean(daily) + 1),  # last_over_mean
    ]


def score(feats):
    z = sum(((x - m) / s) * w for x, m, s, w in zip(feats, MU, SD, W)) + B
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def rank_snapshot(games):
    if not games:
        return []
    drift = statistics.median(slope_of(g.get("daily_visits") or []) for g in games)
    if drift < -0.008:
        return []
    k = 4 if drift < 0.005 else 7 if drift < 0.02 else 10
    scored = []
    for g in games:
        if (g.get("visits") or 0) >= ELIGIBLE_VISITS:
            continue
        if not g.get("id"):
            continue  # a pick must name a game; id-less rows cannot be ranked
        daily = g.get("daily_visits") or []
        scored.append((score(features(g, drift)), _mean(daily[-3:]), g.get("id")))
    # Deterministic order: probability desc, recent level desc, id asc.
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
