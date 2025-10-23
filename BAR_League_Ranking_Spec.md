
# BAR Duel Circuit Ranking System — Implementation Guide
**Version:** 1.0  
**Date:** 2025-10-23

This document is a **developer-ready specification** for the BAR Duel Circuit tiered ranking system. It blends:
- **Zero-sum LP** (gain on win, lose on loss) to prevent inflation.
- **OpenSkill (OS) μ** as the single source of truth for expectations and Strength of Schedule (SoS).
- **SoS-weighted K-factor** so players who play tougher opponents advance faster if they hold their own.
- **League of Legends–style** promotion series, demotion protection (shields), and inactivity decay.

> TL;DR: Players are **seeded by OpenSkill μ into tiers**, then move with **zero-sum LP** per match. LP swings use **(S–E)** from μ and are **scaled by SoS**. Promotions require a short **series**, demotions are **shield-protected**, and **decay** keeps the ladder fresh.

---

## 1) Tiering From OpenSkill μ

### 1.1 Percentile → Tier Bands
Use the current OpenSkill distribution to define tier μ ranges:

| Tier | Percentile | μ Range (approx.) |
|---|---:|---:|
| Bronze | 0–20% | μ < 12.2 |
| Silver | 20–50% | 12.2–16.4 |
| Gold | 50–70% | 16.4–19.6 |
| Platinum | 70–90% | 19.6–25.5 |
| Diamond | 90–97% | 25.5–32.6 |
| Master | 97–100% | μ ≥ 32.6 |

> Keep these bands in config and re-cut each season if the μ distribution shifts.

### 1.2 Initial Placement (Join Flow)
```python
TIER_BANDS = {{
    "Bronze":   (float("-inf"), 12.2),
    "Silver":   (12.2, 16.4),
    "Gold":     (16.4, 19.6),
    "Platinum": (19.6, 25.5),
    "Diamond":  (25.5, 32.6),
    "Master":   (32.6, float("inf")),
}}

def assign_tier(mu: float) -> str:
    for tier, (lo, hi) in TIER_BANDS.items():
        if lo <= mu < hi:
            return tier
    return "Master"

def seed_lp(mu: float, tier: str) -> int:
    lo, hi = TIER_BANDS[tier]
    # Start at 10–90 LP within the tier based on μ position; Master starts at 25 LP
    if hi == float("inf"):
        return 25
    frac = max(0.0, min(1.0, (mu - lo) / max(1e-6, (hi - lo))))
    return int(round(10 + 80*frac))
```

---

## 2) Rating Engine

### 2.1 Expected Score From OpenSkill
Use μ-vs-μ to compute expected outcome (logistic like Elo). If σ is available and large, you may reduce K (see 2.5).

```python
import math

def expected(mu_a: float, mu_b: float, divisor: float = 15.0) -> float:
    """Probability A beats B based on μ difference."""
    return 1.0 / (1.0 + 10 ** ((mu_b - mu_a) / divisor))
```

### 2.2 Strength of Schedule (SoS)
Maintain a rolling list of opponent μ values for each player (wins + losses). Compute a **percentile proxy** using league mean/std and a smooth sigmoid.

```python
def sos_percentile(avg_opp_mu: float, league_avg_mu: float, league_std_mu: float) -> float:
    if league_std_mu <= 1e-6:
        return 0.5
    z = (avg_opp_mu - league_avg_mu) / league_std_mu
    # Sigmoid maps z roughly to (0,1) with more weight near center
    return 1.0 / (1.0 + math.exp(-z))
```

- Use last **N = 12** opponents by default. If fewer than 3, treat percentile as **0.5** (neutral).  
- Recompute league mean/std (active pool) nightly, cache for 24h.

### 2.3 Zero-Sum LP Transfer
LP changes are **equal and opposite** per match:  
\( \Delta_i = K_{{eff}}\,(S_i - E_i),\ \Delta_j = -\Delta_i \)

```python
CONF = {{
    "K_by_tier": {{"Bronze":28,"Silver":26,"Gold":24,"Platinum":22,"Diamond":20,"Master":18}},
    "lp_cap": 30,                 # per-match clamp
    "sos_beta": 0.30, "sos_min":0.85, "sos_max":1.15,
    "lookback": 12,               # SoS window size
    "repeat_step":0.20, "repeat_min":0.60,   # anti-repeat damping
    "elo_divisor": 15.0
}}

def repeat_mult(repeats:int)->float:
    if repeats <= 1: return 1.0
    return max(CONF["repeat_min"], 1 - CONF["repeat_step"]*(repeats-1))

def sos_mult_for_players(perc_a: float, perc_b: float) -> float:
    base = 1 + CONF["sos_beta"] * (((perc_a + perc_b)/2.0) - 0.5)
    return max(CONF["sos_min"], min(CONF["sos_max"], base))

def k_effective(tier:str, sos_mult:float, repeat_mult_val:float, k_override:float=None)->float:
    k0 = CONF["K_by_tier"][tier] if k_override is None else k_override
    return k0 * sos_mult * repeat_mult_val
```

**Match update:**
```python
def apply_match(p, q, result_for_p:int, league):
    # expected from OpenSkill μ
    E = expected(p.mu, q.mu, CONF["elo_divisor"])

    # SoS percentiles
    avg_a = p.avg_opp_mu(CONF["lookback"])  # returns None if insufficient data
    avg_b = q.avg_opp_mu(CONF["lookback"])
    perc_a = sos_percentile(avg_a if avg_a is not None else league.avg_mu, league.avg_mu, league.std_mu)
    perc_b = sos_percentile(avg_b if avg_b is not None else league.avg_mu, league.avg_mu, league.std_mu)

    # symmetric multipliers
    sos_m = sos_mult_for_players(perc_a, perc_b)
    rep_m = repeat_mult(p.repeat_count_vs(q.id))   # same value used for both players

    K = k_effective(p.tier, sos_m, rep_m)
    delta = int(max(-CONF["lp_cap"], min(CONF["lp_cap"], round(K * (result_for_p - E)))))

    p.lp = max(0, min(100, p.lp + delta))
    q.lp = max(0, min(100, q.lp - delta))

    # histories
    p.push_opp_mu(q.mu); q.push_opp_mu(p.mu)
    p.bump_repeat(q.id); q.bump_repeat(p.id)
```

### 2.4 Promotion, Series, Demotion, Shields
- Tiers have **0–100 LP**.
- Reaching **100 LP** triggers a **Promotion Series** (LP freezes during series).
- Series: **Bo5** for Bronze→Diamond; **Bo3** for Diamond→Master.
- **Pass series:** move to next tier at **25 LP**, grant **shields** by tier.  
- **Fail series:** stay in current tier at **75 LP**.
- **Loss at 0 LP:** if shields remain → consume one; else **demote** to lower tier at **75 LP**.

```python
CONF.update({{
    "series_bo": {{
        ("Bronze","Silver"):5, ("Silver","Gold"):5, ("Gold","Platinum"):5,
        ("Platinum","Diamond"):5, ("Diamond","Master"):3,
    }},
    "post_promo_lp": 25,
    "post_fail_lp": 75,
    "demote_to_lp": 75,
    "shields_by_tier": {{"Bronze":0,"Silver":5,"Gold":5,"Platinum":5,"Diamond":5,"Master":3}},
}})

def start_series_if_ready(p):
    if p.lp < 100 or p.in_series: return
    nxt = p.next_tier()
    bo = CONF["series_bo"][(p.tier, nxt)]
    p.in_series = {{"target": nxt, "wins":0, "losses":0, "best_of":bo}}
    p.lp = 100  # locked

def resolve_series(p, won:bool):
    s = p.in_series;  need = s["best_of"]//2 + 1
    s["wins" if won else "losses"] += 1
    if s["wins"] >= need:
        p.tier = s["target"]; p.lp = CONF["post_promo_lp"]
        p.shields = CONF["shields_by_tier"][p.tier]; p.in_series=None
    elif s["losses"] >= need:
        p.lp = CONF["post_fail_lp"]; p.in_series=None

def handle_loss_at_zero_lp(p):
    if p.lp > 0: return
    if p.shields > 0:
        p.shields -= 1
    else:
        p.tier = p.prev_tier(); p.lp = CONF["demote_to_lp"]
        p.shields = CONF["shields_by_tier"][p.tier]
```

### 2.5 Inactivity Decay (LP Sink)
- Gold: 30d grace, −2 LP/day (no decay demotion)
- Platinum: 21d, −3 LP/day (can demote)
- Diamond: 14d, −4 LP/day (can demote)
- Master: 10d, −5 LP/day (can demote)

```python
from datetime import date

DECAY = {{
    "Bronze":   {{"grace":60,"rate":0,"demote":False}},
    "Silver":   {{"grace":45,"rate":0,"demote":False}},
    "Gold":     {{"grace":30,"rate":2,"demote":False}},
    "Platinum": {{"grace":21,"rate":3,"demote":True}},
    "Diamond":  {{"grace":14,"rate":4,"demote":True}},
    "Master":   {{"grace":10,"rate":5,"demote":True}},
}}

def apply_decay(p, today:date):
    cfg = DECAY[p.tier]
    days = (today - p.last_active).days
    over = max(0, days - cfg["grace"])
    if over == 0 or cfg["rate"] == 0: return
    dec = over * cfg["rate"]
    if dec == 0: return
    p.lp = max(0, p.lp - dec)
    if cfg["demote"] and p.lp == 0:
        # Policy: immediate demote on decay at 0 LP
        p.tier = p.prev_tier(); p.lp = CONF["demote_to_lp"]
        p.shields = 0
```

### 2.6 Volume Damping (Anti-Grind)
Reduce K after many matches in a day.

```python
def k_volume_scale(matches_today:int) -> float:
    if matches_today <= 10: return 1.0
    if matches_today >= 25: return 0.5
    return 1.0 - (matches_today - 10) * (0.5/15)
```

---

## 3) Data Model
```python
class Player:
    id: str
    mu: float               # OpenSkill μ (externally updated)
    sigma: float | None
    tier: str               # Bronze..Master
    lp: int                 # 0..100
    shields: int
    in_series: dict | None  # {{"target":str,"wins":int,"losses":int,"best_of":int}}
    last_active: date
    sos_hist: list[float]   # rolling opponent μ (cap 50)
    repeat_hist: dict[str,int]  # opponent_id -> count within window
    matches_today: int
```

Persist `league_avg_mu` and `league_std_mu` daily; cap `sos_hist` to 50; roll `repeat_hist` on a 14‑day window.

---

## 4) Match Processing Flow
```python
def process_match(p, q, winner_id: str, today: date, league):
    p.last_active = q.last_active = today
    p.matches_today += 1; q.matches_today += 1

    if p.in_series or q.in_series:
        if p.in_series: resolve_series(p, won=(winner_id == p.id))
        if q.in_series: resolve_series(q, won=(winner_id == q.id))
    else:
        result_p = 1 if winner_id == p.id else 0
        apply_match(p, q, result_p, league)
        start_series_if_ready(p); start_series_if_ready(q)
        if result_p == 0: handle_loss_at_zero_lp(p)
        else:             handle_loss_at_zero_lp(q)
```

Nightly jobs: recompute league μ stats; apply decay; reset matches_today; roll repeat window.

---

## 5) Leaderboard & Tiebreakers
1) Tier (Master → Bronze)  
2) LP  
3) SoS (avg of last 12 opponent μ)  
4) Performance Rating PR = Σ(S−E) over last 20 matches  
5) Total wins

---

## 6) Visualization (UX)
- Tier badge + LP bar; series panel (BoX progress); shields icon with counter.  
- SoS tooltip: “Recent schedule tougher than **76%** of players. LP swings ×**1.16**.”  
- Match recap: “+18 LP (K 24 → SoS ×1.12, repeat ×0.8)”  
- Decay banner: “Inactive 23 days (Gold). Decay starts in 7 days (−2 LP/day).”

---

## 7) Config Block (for your admin panel)
```python
RANKING_CONFIG = {{
  "tier_bands_mu": {{"Bronze":(-1e9,12.2),"Silver":(12.2,16.4),"Gold":(16.4,19.6),"Platinum":(19.6,25.5),"Diamond":(25.5,32.6),"Master":(32.6,1e9)}},
  "elo_divisor": 15.0,
  "K_by_tier": {{"Bronze":28,"Silver":26,"Gold":24,"Platinum":22,"Diamond":20,"Master":18}},
  "lp_cap": 30,
  "sos": {{"lookback":12, "beta":0.30, "min":0.85, "max":1.15}},
  "repeat": {{"step":0.20, "min":0.60, "window_days":14}},
  "series": {{"post_promo_lp":25,"post_fail_lp":75,"bo":{{"Bronze->Silver":5,"Silver->Gold":5,"Gold->Platinum":5,"Platinum->Diamond":5,"Diamond->Master":3}}}},
  "shields": {{"Bronze":0,"Silver":5,"Gold":5,"Platinum":5,"Diamond":5,"Master":3}},
  "decay": {{"Gold":{{"grace":30,"rate":2,"demote":False}},"Platinum":{{"grace":21,"rate":3,"demote":True}},"Diamond":{{"grace":14,"rate":4,"demote":True}},"Master":{{"grace":10,"rate":5,"demote":True}}}},
  "volume_cap": {{"daily_full":10, "daily_min":0.5, "daily_floor_at":25}}
}}
```

---

## 8) QA Checklist
- Zero-sum per match (sum ΔLP ≈ 0).  
- SoS≥80th percentile + neutral W/L → net positive LP over 10–20 matches.  
- Repeat damping applies from 2nd meeting within 14 days (≥40% reduction by 3rd).  
- Series freeze LP at 100; pass → 25 LP; fail → 75 LP.  
- Shields prevent demotion until consumed; decay demotion only Platinum+.  

---

**End of Spec — ship it.**
