#!/usr/bin/env python3
"""
Migration script to convert from old ranking system to new tier-based system
"""

import json
import sys
import os
from datetime import date
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from barcup.new_ranking import (
    Player, League, create_player_from_legacy, 
    RANKING_CONFIG, assign_tier, seed_lp
)

def load_legacy_players(filepath: str = "data/players.json"):
    """Load players from legacy format"""
    try:
        with open(filepath, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"❌ Legacy player file not found: {filepath}")
        return {}

def save_new_players(players: dict, filepath: str = "data/players_new.json"):
    """Save players in new format"""
    player_data = {}
    for player_id, player in players.items():
        player_data[player_id] = player.to_dict()
    
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, 'w') as f:
        json.dump(player_data, f, indent=2)
    print(f"✅ Saved {len(players)} players to {filepath}")

def calculate_league_stats(players: dict):
    """Calculate league-wide μ statistics"""
    if not players:
        return League()
    
    mu_values = [p.mu for p in players.values()]
    avg_mu = sum(mu_values) / len(mu_values)
    
    # Calculate standard deviation
    variance = sum((mu - avg_mu) ** 2 for mu in mu_values) / len(mu_values)
    std_mu = variance ** 0.5
    
    return League(avg_mu=avg_mu, std_mu=std_mu, last_updated=date.today())

def analyze_tier_distribution(players: dict):
    """Analyze tier distribution after migration"""
    tier_counts = {}
    for player in players.values():
        tier = player.tier
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
    
    print("\n📊 Tier Distribution:")
    total = len(players)
    for tier in ["Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master"]:
        count = tier_counts.get(tier, 0)
        pct = (count / total * 100) if total > 0 else 0
        print(f"  {tier:9}: {count:3} players ({pct:5.1f}%)")

def extract_mu_from_matches(matches):
    """Extract player's μ from match history"""
    if not matches:
        return 16.0  # Default
    
    # Use the most recent match
    last_match = matches[-1]
    
    if last_match.get("type") == "bo3_win":
        return last_match.get("winner_mu", 16.0)
    else:
        return last_match.get("loser_mu", 16.0)

def migrate_players():
    """Main migration function"""
    print("🔄 Starting migration from legacy to new ranking system...")
    
    # Load legacy data
    legacy_data = load_legacy_players()
    if not legacy_data:
        print("❌ No legacy data to migrate")
        return
    
    print(f"📂 Found {len(legacy_data)} players in legacy format")
    
    # Convert players
    new_players = {}
    
    for player_name, player_data in legacy_data.items():
        # Extract μ from match history or use a reasonable default
        mu = extract_mu_from_matches(player_data.get("matches", []))
        
        # Create new player
        player = create_player_from_legacy({
            **player_data,
            "best_defeated_mu": mu  # Override with extracted μ
        })
        
        new_players[player_name] = player
        
        print(f"  ✅ {player_name}: μ={mu:.1f} → {player.tier} {player.lp}LP")
    
    # Calculate league stats
    league = calculate_league_stats(new_players)
    print(f"\n📈 League Statistics:")
    print(f"  Average μ: {league.avg_mu:.2f}")
    print(f"  Std Dev μ: {league.std_mu:.2f}")
    
    # Save new format
    save_new_players(new_players)
    
    # Save league stats
    with open("data/league_stats.json", 'w') as f:
        json.dump({
            "avg_mu": league.avg_mu,
            "std_mu": league.std_mu,
            "last_updated": league.last_updated.isoformat()
        }, f, indent=2)
    
    # Analyze distribution
    analyze_tier_distribution(new_players)
    
    print(f"\n🎯 Migration complete!")
    print(f"  - Legacy file: data/players.json (preserved)")
    print(f"  - New file: data/players_new.json")
    print(f"  - League stats: data/league_stats.json")
    
    # Show tier bands for reference
    print(f"\n📋 Current Tier Bands (μ ranges):")
    for tier, (lo, hi) in RANKING_CONFIG["tier_bands_mu"].items():
        if hi == float("inf"):
            print(f"  {tier:9}: μ ≥ {lo}")
        elif lo == float("-inf"):
            print(f"  {tier:9}: μ < {hi}")
        else:
            print(f"  {tier:9}: {lo} ≤ μ < {hi}")

if __name__ == "__main__":
    migrate_players()