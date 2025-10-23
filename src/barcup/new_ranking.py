"""
BAR League Ranking System - New Implementation
Based on BAR_League_Ranking_Spec.md

This module implements a sophisticated tier-based ranking system with:
- Zero-sum LP (League Points) transfer
- OpenSkill μ-based expectations and SoS
- Promotion series and demotion shields
- Inactivity decay
- Anti-repeat and volume damping
"""

import math
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
import json

# Configuration - matches the spec
RANKING_CONFIG = {
    "tier_bands_mu": {
        "Bronze": (float("-inf"), 12.2),
        "Silver": (12.2, 16.4),
        "Gold": (16.4, 19.6),
        "Platinum": (19.6, 25.5),
        "Diamond": (25.5, 32.6),
        "Master": (32.6, float("inf")),
    },
    "elo_divisor": 15.0,
    "K_by_tier": {
        "Bronze": 28,
        "Silver": 26,
        "Gold": 24,
        "Platinum": 22,
        "Diamond": 20,
        "Master": 18
    },
    "lp_cap": 30,
    "sos": {
        "lookback": 12,
        "beta": 0.30,
        "min": 0.85,
        "max": 1.15
    },
    "repeat": {
        "step": 0.20,
        "min": 0.60,
        "window_days": 14
    },
    "series": {
        "post_promo_lp": 25,
        "post_fail_lp": 75,
        "bo": {
            ("Bronze", "Silver"): 5,
            ("Silver", "Gold"): 5,
            ("Gold", "Platinum"): 5,
            ("Platinum", "Diamond"): 5,
            ("Diamond", "Master"): 3,
        }
    },
    "demote_to_lp": 75,
    "shields_by_tier": {
        "Bronze": 0,
        "Silver": 5,
        "Gold": 5,
        "Platinum": 5,
        "Diamond": 5,
        "Master": 3
    },
    "decay": {
        "Bronze": {"grace": 60, "rate": 0, "demote": False},
        "Silver": {"grace": 45, "rate": 0, "demote": False},
        "Gold": {"grace": 30, "rate": 2, "demote": False},
        "Platinum": {"grace": 21, "rate": 3, "demote": True},
        "Diamond": {"grace": 14, "rate": 4, "demote": True},
        "Master": {"grace": 10, "rate": 5, "demote": True},
    },
    "volume_cap": {
        "daily_full": 10,
        "daily_min": 0.5,
        "daily_floor_at": 25
    }
}

TIER_ORDER = ["Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master"]


@dataclass
class Player:
    """Player data model for the new ranking system"""
    id: str
    name: str
    mu: float  # OpenSkill μ (externally updated)
    sigma: Optional[float] = None
    tier: str = "Bronze"
    lp: int = 0  # 0..100
    shields: int = 0
    in_series: Optional[Dict[str, Any]] = None  # {"target":str,"wins":int,"losses":int,"best_of":int}
    last_active: date = field(default_factory=date.today)
    sos_hist: List[float] = field(default_factory=list)  # rolling opponent μ (cap 50)
    repeat_hist: Dict[str, int] = field(default_factory=dict)  # opponent_id -> count within window
    matches_today: int = 0
    
    # Legacy compatibility
    wins: int = 0
    losses: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        return {
            "id": self.id,
            "name": self.name,
            "mu": self.mu,
            "sigma": self.sigma,
            "tier": self.tier,
            "lp": self.lp,
            "shields": self.shields,
            "in_series": self.in_series,
            "last_active": self.last_active.isoformat(),
            "sos_hist": self.sos_hist,
            "repeat_hist": self.repeat_hist,
            "matches_today": self.matches_today,
            "wins": self.wins,
            "losses": self.losses,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Player':
        """Create Player from dictionary"""
        player = cls(
            id=data["id"],
            name=data["name"],
            mu=data["mu"],
            sigma=data.get("sigma"),
            tier=data.get("tier", "Bronze"),
            lp=data.get("lp", 0),
            shields=data.get("shields", 0),
            in_series=data.get("in_series"),
            last_active=date.fromisoformat(data.get("last_active", date.today().isoformat())),
            sos_hist=data.get("sos_hist", []),
            repeat_hist=data.get("repeat_hist", {}),
            matches_today=data.get("matches_today", 0),
            wins=data.get("wins", 0),
            losses=data.get("losses", 0),
        )
        return player


@dataclass
class League:
    """League-wide statistics"""
    avg_mu: float = 16.0
    std_mu: float = 8.0
    last_updated: date = field(default_factory=date.today)


def assign_tier(mu: float) -> str:
    """Assign tier based on OpenSkill μ"""
    for tier, (lo, hi) in RANKING_CONFIG["tier_bands_mu"].items():
        if lo <= mu < hi:
            return tier
    return "Master"


def seed_lp(mu: float, tier: str) -> int:
    """Calculate starting LP within assigned tier"""
    lo, hi = RANKING_CONFIG["tier_bands_mu"][tier]
    
    # Master starts at 25 LP
    if hi == float("inf"):
        return 25
    
    # Start at 10-90 LP within the tier based on μ position
    frac = max(0.0, min(1.0, (mu - lo) / max(1e-6, (hi - lo))))
    return int(round(10 + 80 * frac))


def expected(mu_a: float, mu_b: float, divisor: float = None) -> float:
    """Probability A beats B based on μ difference"""
    if divisor is None:
        divisor = RANKING_CONFIG["elo_divisor"]
    return 1.0 / (1.0 + 10 ** ((mu_b - mu_a) / divisor))


def sos_percentile(avg_opp_mu: float, league_avg_mu: float, league_std_mu: float) -> float:
    """Convert average opponent μ to SoS percentile"""
    if league_std_mu <= 1e-6:
        return 0.5
    z = (avg_opp_mu - league_avg_mu) / league_std_mu
    # Sigmoid maps z roughly to (0,1) with more weight near center
    return 1.0 / (1.0 + math.exp(-z))


def repeat_mult(repeats: int) -> float:
    """Damping multiplier for repeated opponents"""
    if repeats <= 1:
        return 1.0
    step = RANKING_CONFIG["repeat"]["step"]
    min_mult = RANKING_CONFIG["repeat"]["min"]
    return max(min_mult, 1 - step * (repeats - 1))


def sos_mult_for_players(perc_a: float, perc_b: float) -> float:
    """SoS-based K multiplier for both players"""
    beta = RANKING_CONFIG["sos"]["beta"]
    sos_min = RANKING_CONFIG["sos"]["min"]
    sos_max = RANKING_CONFIG["sos"]["max"]
    
    base = 1 + beta * (((perc_a + perc_b) / 2.0) - 0.5)
    return max(sos_min, min(sos_max, base))


def k_effective(tier: str, sos_mult: float, repeat_mult_val: float, k_override: float = None) -> float:
    """Calculate effective K factor"""
    k0 = RANKING_CONFIG["K_by_tier"][tier] if k_override is None else k_override
    return k0 * sos_mult * repeat_mult_val


def k_volume_scale(matches_today: int) -> float:
    """Reduce K after many matches in a day"""
    daily_full = RANKING_CONFIG["volume_cap"]["daily_full"]
    daily_min = RANKING_CONFIG["volume_cap"]["daily_min"]
    daily_floor_at = RANKING_CONFIG["volume_cap"]["daily_floor_at"]
    
    if matches_today <= daily_full:
        return 1.0
    if matches_today >= daily_floor_at:
        return daily_min
    return 1.0 - (matches_today - daily_full) * ((1.0 - daily_min) / (daily_floor_at - daily_full))


def next_tier(current_tier: str) -> Optional[str]:
    """Get the next tier for promotion"""
    try:
        idx = TIER_ORDER.index(current_tier)
        return TIER_ORDER[idx + 1] if idx < len(TIER_ORDER) - 1 else None
    except ValueError:
        return None


def prev_tier(current_tier: str) -> Optional[str]:
    """Get the previous tier for demotion"""
    try:
        idx = TIER_ORDER.index(current_tier)
        return TIER_ORDER[idx - 1] if idx > 0 else None
    except ValueError:
        return None


def avg_opp_mu(player: Player, lookback: int = None) -> Optional[float]:
    """Calculate average opponent μ from recent matches"""
    if lookback is None:
        lookback = RANKING_CONFIG["sos"]["lookback"]
    
    if len(player.sos_hist) < 3:  # Need at least 3 matches for meaningful SoS
        return None
    
    recent = player.sos_hist[-lookback:] if len(player.sos_hist) > lookback else player.sos_hist
    return sum(recent) / len(recent) if recent else None


def repeat_count_vs(player: Player, opponent_id: str) -> int:
    """Count recent matches vs specific opponent"""
    return player.repeat_hist.get(opponent_id, 0)


def push_opp_mu(player: Player, opp_mu: float):
    """Add opponent μ to history"""
    player.sos_hist.append(opp_mu)
    if len(player.sos_hist) > 50:  # Cap history at 50
        player.sos_hist = player.sos_hist[-50:]


def bump_repeat(player: Player, opponent_id: str):
    """Increment repeat counter for opponent"""
    player.repeat_hist[opponent_id] = player.repeat_hist.get(opponent_id, 0) + 1


def start_series_if_ready(player: Player):
    """Start promotion series if player reaches 100 LP"""
    if player.lp < 100 or player.in_series:
        return
    
    nxt = next_tier(player.tier)
    if not nxt:
        return  # Already at Master
    
    bo = RANKING_CONFIG["series"]["bo"][(player.tier, nxt)]
    player.in_series = {
        "target": nxt,
        "wins": 0,
        "losses": 0,
        "best_of": bo
    }
    player.lp = 100  # Lock LP during series


def resolve_series(player: Player, won: bool):
    """Resolve promotion series match"""
    if not player.in_series:
        return
    
    s = player.in_series
    need = s["best_of"] // 2 + 1
    
    if won:
        s["wins"] += 1
    else:
        s["losses"] += 1
    
    if s["wins"] >= need:
        # Promote
        player.tier = s["target"]
        player.lp = RANKING_CONFIG["series"]["post_promo_lp"]
        player.shields = RANKING_CONFIG["shields_by_tier"][player.tier]
        player.in_series = None
    elif s["losses"] >= need:
        # Fail series
        player.lp = RANKING_CONFIG["series"]["post_fail_lp"]
        player.in_series = None


def handle_loss_at_zero_lp(player: Player):
    """Handle demotion logic when losing at 0 LP"""
    if player.lp > 0:
        return
    
    if player.shields > 0:
        player.shields -= 1
    else:
        # Demote
        prev = prev_tier(player.tier)
        if prev:
            player.tier = prev
            player.lp = RANKING_CONFIG["demote_to_lp"]
            player.shields = RANKING_CONFIG["shields_by_tier"][player.tier]


def apply_match(p: Player, q: Player, result_for_p: int, league: League):
    """Apply match result with zero-sum LP transfer"""
    # Expected from OpenSkill μ
    E = expected(p.mu, q.mu, RANKING_CONFIG["elo_divisor"])
    
    # SoS percentiles
    avg_a = avg_opp_mu(p, RANKING_CONFIG["sos"]["lookback"])
    avg_b = avg_opp_mu(q, RANKING_CONFIG["sos"]["lookback"])
    
    perc_a = sos_percentile(avg_a if avg_a is not None else league.avg_mu, league.avg_mu, league.std_mu)
    perc_b = sos_percentile(avg_b if avg_b is not None else league.avg_mu, league.avg_mu, league.std_mu)
    
    # Symmetric multipliers
    sos_m = sos_mult_for_players(perc_a, perc_b)
    rep_m = repeat_mult(repeat_count_vs(p, q.id))  # Same value used for both players
    vol_m = min(k_volume_scale(p.matches_today), k_volume_scale(q.matches_today))
    
    K = k_effective(p.tier, sos_m, rep_m) * vol_m
    delta = int(max(-RANKING_CONFIG["lp_cap"], min(RANKING_CONFIG["lp_cap"], round(K * (result_for_p - E)))))
    
    # Zero-sum transfer
    p.lp = max(0, min(100, p.lp + delta))
    q.lp = max(0, min(100, q.lp - delta))
    
    # Update histories
    push_opp_mu(p, q.mu)
    push_opp_mu(q, p.mu)
    bump_repeat(p, q.id)
    bump_repeat(q, p.id)
    
    # Update win/loss counts for legacy compatibility
    if result_for_p == 1:
        p.wins += 1
        q.losses += 1
    else:
        p.losses += 1
        q.wins += 1


def apply_decay(player: Player, today: date = None):
    """Apply inactivity decay"""
    if today is None:
        today = date.today()
    
    cfg = RANKING_CONFIG["decay"][player.tier]
    days = (today - player.last_active).days
    over = max(0, days - cfg["grace"])
    
    if over == 0 or cfg["rate"] == 0:
        return
    
    dec = over * cfg["rate"]
    if dec == 0:
        return
    
    player.lp = max(0, player.lp - dec)
    
    if cfg["demote"] and player.lp == 0:
        # Immediate demote on decay at 0 LP
        prev = prev_tier(player.tier)
        if prev:
            player.tier = prev
            player.lp = RANKING_CONFIG["demote_to_lp"]
            player.shields = 0


def get_decay_info(player: Player, today: date = None) -> Dict[str, Any]:
    """Get decay information for a player"""
    if today is None:
        today = date.today()
    
    cfg = RANKING_CONFIG["decay"][player.tier]
    days_inactive = (today - player.last_active).days
    
    # Check if this tier decays at all
    decays = cfg["rate"] > 0
    
    # Calculate grace period status
    grace_days = cfg["grace"]
    days_until_decay = max(0, grace_days - days_inactive)
    
    # Will decay if past grace period and has decay rate
    will_decay = decays and days_inactive >= grace_days
    
    # Calculate decay amount
    decay_amount = 0
    if will_decay:
        over = days_inactive - grace_days
        decay_amount = min(player.lp, over * cfg["rate"])
    
    return {
        "decays": decays,
        "grace_days": grace_days,
        "days_inactive": days_inactive,
        "days_until_decay": days_until_decay,
        "will_decay": will_decay,
        "decay_rate": cfg["rate"],
        "decay_amount": decay_amount,
    }


def process_match(p: Player, q: Player, winner_id: str, today: date, league: League):
    """Main match processing flow"""
    p.last_active = q.last_active = today
    p.matches_today += 1
    q.matches_today += 1
    
    # Handle series matches
    if p.in_series or q.in_series:
        if p.in_series:
            resolve_series(p, won=(winner_id == p.id))
        if q.in_series:
            resolve_series(q, won=(winner_id == q.id))
    else:
        # Regular LP match
        result_p = 1 if winner_id == p.id else 0
        apply_match(p, q, result_p, league)
        
        # Check for promotion series
        start_series_if_ready(p)
        start_series_if_ready(q)
        
        # Handle demotions
        if result_p == 0:
            handle_loss_at_zero_lp(p)
        else:
            handle_loss_at_zero_lp(q)


def create_player_from_legacy(legacy_data: Dict[str, Any]) -> Player:
    """Convert legacy player data to new system"""
    name = legacy_data.get("player", "Unknown")
    mu = legacy_data.get("best_defeated_mu") or 16.0  # Default to average if no data
    
    # Try to extract μ from match history if available
    matches = legacy_data.get("matches", [])
    if matches:
        # Use most recent match μ
        last_match = matches[-1]
        if last_match.get("type") == "bo3_win":
            mu = last_match.get("winner_mu", mu)
        else:
            mu = last_match.get("loser_mu", mu)
    
    tier = assign_tier(mu)
    lp = seed_lp(mu, tier)
    
    player = Player(
        id=name,  # Use name as ID for now
        name=name,
        mu=mu,
        tier=tier,
        lp=lp,
        shields=RANKING_CONFIG["shields_by_tier"][tier],
        wins=legacy_data.get("wins", 0),
        losses=legacy_data.get("losses", 0),
    )
    
    return player