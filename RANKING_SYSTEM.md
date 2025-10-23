# BAR League Player Ranking System

This document describes the complete player ranking system used in the BAR League tournament, including all current mechanics and areas for future improvement.

## Overview

The BAR League uses a skill-based scoring system that rewards consistent play against strong opponents while preventing exploitation through strategic losses or "farming" weaker players.

## Current Ranking System

### 1. Initial Player Setup

When a player first joins the league:

1. **Starting Score Calculation** (based on BAR skill rating μ):
   - μ < 10: 100 points (Bronze)
   - μ 10-19: 150 points (Silver) 
   - μ 20-29: 200 points (Gold)
   - μ 30-39: 300 points (Platinum)
   - μ 40-49: 400 points (Diamond)
   - μ ≥ 50: 550 points (Master)

2. **Initial Stats**:
   - Wins: 0
   - Losses: 0
   - Best Defeated μ: null
   - Matches: [] (empty match history)

### 2. Score Calculation (Bo3 Scoring System)

#### Base Formula
```
Points Gained = Base Points + Bonus Points
Base Points = 1.0 (always awarded for winning)
```

#### Bonus Calculation
**For Upset Victories** (winner μ ≤ loser μ):
```
Bonus = loser_mu (full opponent skill value)
Total Gain = 1.0 + loser_mu
```

**For Expected Victories** (winner μ > loser μ):
```
Gap = winner_mu - loser_mu
Factor = max(0.1, (1.0 - (gap / DECAY_SPAN))^DECAY_EXP)
Bonus = loser_mu × Factor
Total Gain = 1.0 + Bonus
```

Where:
- `DECAY_SPAN = 20.0` (controls diminishing returns rate)
- `DECAY_EXP = 1.0` (controls diminishing returns curve)
- `Factor` has minimum of 0.1 (guarantees some points even vs much weaker opponents)

#### Example Calculations
- **Upset win**: μ15 beats μ20 → 1.0 + 20.0 = 21.0 points
- **Expected win**: μ25 beats μ15 → 1.0 + (15.0 × 0.5) = 8.5 points
- **Major skill gap**: μ40 beats μ10 → 1.0 + (10.0 × 0.1) = 2.0 points

### 3. Player Stats Updates

After each Bo3 match:

#### Winner Updates
- `score += points_gained`
- `wins += 1`
- `best_defeated_mu = max(current_best, loser_mu)`
- Match record added to history

#### Loser Updates
- `losses += 1` (no score change)
- Match record added to history

### 4. Tier Classification

Tiers are determined by current score:

| Tier | Score Range | Icon | Starting μ Requirement |
|------|-------------|------|------------------------|
| 👑 Master | 500+ | 👑 | 50+ (or earned through play) |
| ♦ Diamond | 400-499 | ♦ | 40-49 |
| 🔷 Platinum | 300-399 | 🔷 | 30-39 |
| 🥇 Gold | 200-299 | 🥇 | 20-29 |
| 🥈 Silver | 100-199 | 🥈 | 10-19 |
| 🥉 Bronze | 0-99 | 🥉 | 0-9 |

**Note**: Master tier can be reached through exceptional starting skill (μ ≥ 50) or earned through competitive play.

### 5. Leaderboard Ranking

Players are sorted by:
1. **Primary**: Points (descending)
2. **Secondary**: Strength of Schedule - SoS (descending) 
3. **Tertiary**: Wins (descending)

### 6. Strength of Schedule (SoS)

**Current Implementation**: 
- SoS is always set to 0.0 in the current system
- The field exists in the database but is not calculated

**Intended Calculation** (not yet implemented):
```
SoS = Average μ of all opponents faced
```

This would reward players who consistently face stronger opponents.

---

## Areas for Future Improvement

### 1. Implement True Strength of Schedule

**Current Gap**: SoS is hardcoded to 0.0

**Proposed Implementation**:
```python
def calculate_sos(player_matches):
    if not player_matches:
        return 0.0
    
    opponent_skills = []
    for match in player_matches:
        if match['type'] == 'bo3_win':
            opponent_skills.append(match['loser_mu'])
        else:  # bo3_loss
            opponent_skills.append(match['winner_mu'])
    
    return sum(opponent_skills) / len(opponent_skills)
```

**Benefits**:
- Rewards players who face stronger competition
- Provides better tiebreaker for equal point totals
- Encourages competitive matchmaking

### 2. Seasonal Rating Decay

**Current Gap**: Scores never decay, inactive players maintain position

**Proposed System**:
- Monthly decay rate (e.g., 2% per month of inactivity)
- Minimum activity threshold (e.g., 1 match per month)
- Decay affects points but not tier floors

**Implementation**:
```python
def apply_seasonal_decay(player_data, months_inactive):
    if months_inactive > 0:
        decay_rate = 0.02  # 2% per month
        total_decay = 1 - (decay_rate * months_inactive)
        player_data['score'] *= max(0.5, total_decay)  # 50% minimum
```

### 3. Dynamic Tier Boundaries

**Current Gap**: Fixed point thresholds may not reflect skill distribution

**Proposed System**:
- Percentage-based tiers (e.g., top 5% = Master)
- Seasonal tier boundary adjustments
- Minimum activity requirements for tier maintenance

### 4. Match Recency Weighting

**Current Gap**: All matches weighted equally regardless of age

**Proposed Enhancement**:
```python
def calculate_weighted_sos(matches, current_time):
    total_weight = 0
    weighted_sum = 0
    
    for match in matches:
        days_ago = (current_time - match['ts']).days
        weight = math.exp(-days_ago / 90)  # 90-day half-life
        
        opponent_mu = match['loser_mu'] if match['type'] == 'bo3_win' else match['winner_mu']
        weighted_sum += opponent_mu * weight
        total_weight += weight
    
    return weighted_sum / total_weight if total_weight > 0 else 0.0
```

### 5. Anti-Farming Measures

**Current Protection**: Diminishing returns prevent farming lower-skilled players

**Additional Proposals**:
- Minimum opponent activity requirements
- Penalties for repeated matches against same opponent
- Bonus multipliers for facing new opponents

### 6. Promotion/Demotion Mechanics

**Current System**: Immediate tier changes based on points

**Proposed Enhancement**:
- Tier promotion requires consistent performance (e.g., 3 wins at tier boundary)
- Demotion protection (grace period at tier boundaries)
- Visual indicators for players near tier boundaries

### 7. Team/Coalition Support

**Current Limitation**: Individual players only

**Future Expansion**:
- Team scoring systems
- Coalition leaderboards
- Team vs. individual play differentiation

### 8. Statistical Enhancements

**Proposed Additions**:
- Win rate vs. expected win rate (based on μ difference)
- Performance streaks tracking
- Head-to-head records
- Map-specific performance statistics
- Time-of-day/day-of-week performance patterns

### 9. Matchmaking Integration

**Current Gap**: No automated matchmaking suggestions

**Proposed Features**:
- Opponent recommendation system based on skill proximity
- Balanced match generation for tournaments
- Skill uncertainty tracking and updates

### 10. Advanced Metrics

**Proposed New Statistics**:

```python
# Skill-adjusted win rate
def skill_adjusted_winrate(player_matches):
    expected_wins = 0
    actual_wins = 0
    
    for match in player_matches:
        player_mu = match['winner_mu'] if match['type'] == 'bo3_win' else match['loser_mu']
        opponent_mu = match['loser_mu'] if match['type'] == 'bo3_win' else match['winner_mu']
        
        # Expected win probability based on skill difference
        expected_prob = 1 / (1 + 10**((opponent_mu - player_mu) / 10))
        expected_wins += expected_prob
        
        if match['type'] == 'bo3_win':
            actual_wins += 1
    
    return (actual_wins / expected_wins) if expected_wins > 0 else 1.0

# Performance momentum
def calculate_momentum(recent_matches, window_size=5):
    if len(recent_matches) < window_size:
        return 0.0
    
    recent = recent_matches[-window_size:]
    wins = sum(1 for m in recent if m['type'] == 'bo3_win')
    return (wins / len(recent)) - 0.5  # -0.5 to 0.5 scale
```

---

## Implementation Priority

### High Priority
1. **Implement SoS calculation** - Critical for fair ranking
2. **Add recency weighting** - Prevents stale rankings
3. **Seasonal decay system** - Maintains active competition

### Medium Priority  
4. **Dynamic tier boundaries** - Better skill distribution
5. **Enhanced statistics** - Richer player profiles
6. **Anti-farming measures** - Competitive integrity

### Low Priority
7. **Team support** - Feature expansion
8. **Matchmaking integration** - Quality of life
9. **Advanced analytics** - Deep insights

---

## Technical Notes

### Database Schema Additions

The following fields would need to be added to support improvements:

```python
player_data = {
    # Existing fields
    "player": str,
    "score": float,
    "wins": int, 
    "losses": int,
    "best_defeated_mu": float,
    "matches": list,
    
    # Proposed additions
    "sos": float,           # Calculated strength of schedule
    "last_active": str,     # ISO timestamp of last match
    "skill_uncertainty": float,  # Confidence in skill rating
    "momentum": float,      # Recent performance trend
    "tier_stability": int,  # Matches at current tier
    "streak": dict,         # Win/loss streak info
}
```

### Configuration Parameters

```python
# Tunable system parameters
RANKING_CONFIG = {
    "decay_span": 20.0,           # Diminishing returns span
    "decay_exp": 1.0,             # Diminishing returns exponent  
    "seasonal_decay_rate": 0.02,  # Monthly decay percentage
    "recency_half_life": 90,      # Days for match weight decay
    "min_matches_for_sos": 3,     # Minimum matches to calculate SoS
    "tier_promotion_buffer": 3,   # Wins needed for promotion
    "tier_demotion_grace": 5,     # Matches before demotion
}
```

This ranking system provides a solid foundation for competitive play while offering numerous avenues for enhancement and refinement based on community feedback and tournament evolution.