from typing import Optional

# Static OS diminishing-returns scoring
DECAY_SPAN = 20.0
DECAY_EXP = 1.0

def configure(decay_span: float, decay_exp: float):
    global DECAY_SPAN, DECAY_EXP
    DECAY_SPAN = decay_span
    DECAY_EXP = decay_exp

def bo3_score_gain(winner_mu: float, loser_mu: float) -> float:
    """
    Score gain for Bo3 wins. Base points + bonus for beating stronger opponents.
    Always gives at least some points for winning.
    """
    base_points = 1.0  # Always get at least 1 point for winning
    
    if loser_mu >= winner_mu:
        # Upset victory - full opponent skill value as bonus
        return base_points + loser_mu
    
    # Normal victory - diminishing returns for beating weaker opponents
    gap = winner_mu - loser_mu
    factor = max(0.1, 1.0 - (gap / DECAY_SPAN)) ** DECAY_EXP  # Minimum 0.1 factor
    bonus = loser_mu * factor
    
    return base_points + bonus

def get_starting_score(player_skill: float) -> float:
    """Get starting score based on player's skill level."""
    if player_skill < 10:
        return 100.0
    elif player_skill < 20:
        return 200.0
    elif player_skill < 30:
        return 300.0
    elif player_skill < 40:
        return 400.0
    else:
        return 400.0  # Cap starting score at 400, but players can earn above 500

def tier_icon_from_score(score: float) -> str:
    """Get tier icon based on current score."""
    if score >= 500:   return "👑"  # Master
    if score >= 400:   return "♦"   # Diamond
    if score >= 300:   return "🔷"  # Platinum
    if score >= 200:   return "🥇"  # Gold
    if score >= 100:   return "🥈"  # Silver
    return "🥉"                     # Bronze

def tier_name_from_score(score: float) -> str:
    """Get tier name based on current score."""
    if score >= 500:   return "Master"
    if score >= 400:   return "Diamond"
    if score >= 300:   return "Platinum"
    if score >= 200:   return "Gold"
    if score >= 100:   return "Silver"
    return "Bronze"