#!/usr/bin/env python3
"""
Recalculate scores for existing players with the new scoring system.
"""

import sys
import os
sys.path.append('src')

from barcup.storage import load_players, save_players
from barcup.scoring import bo3_score_gain, get_starting_score

def recalculate_scores():
    db = load_players()
    print("Recalculating scores with new scoring system...")
    
    for player_name, player_data in db.items():
        print(f"\nPlayer: {player_name}")
        print(f"  Old score: {player_data.get('score', 0.0)}")
        
        # Get player's initial skill to determine starting score
        matches = player_data.get('matches', [])
        starting_score = 0.0
        
        # Find the player's skill from their first match
        if matches:
            first_match = matches[0]
            if first_match['type'] == 'bo3_win':
                player_skill = first_match.get('winner_mu', 0.0)
            else:
                player_skill = first_match.get('loser_mu', 0.0)
            starting_score = get_starting_score(player_skill)
            print(f"  Player skill: {player_skill:.1f} → Starting score: {starting_score}")
        
        # Reset score and recalculate
        new_score = starting_score
        matches = player_data.get('matches', [])
        
        # Remove duplicates by creating a set of unique match signatures
        unique_matches = []
        seen_matches = set()
        
        for match in matches:
            # Create a signature for duplicate detection
            ids_tuple = tuple(sorted(match.get('ids', [])))
            match_type = match.get('type')
            opp = match.get('opp')
            signature = (ids_tuple, match_type, opp)
            
            if signature not in seen_matches:
                seen_matches.add(signature)
                unique_matches.append(match)
            else:
                print(f"    Removing duplicate match vs {opp}")
        
        # Recalculate score from unique matches
        for match in unique_matches:
            if match['type'] == 'bo3_win':
                winner_mu = match.get('winner_mu', 0.0)
                loser_mu = match.get('loser_mu', 0.0)
                gain = bo3_score_gain(winner_mu, loser_mu)
                new_score += gain
                # Update the gain in the match record
                match['gain'] = gain
                print(f"    Win vs {match['opp']}: +{gain:.2f} points")
        
        # Update player data
        player_data['score'] = round(new_score, 2)
        player_data['matches'] = unique_matches
        player_data['wins'] = len([m for m in unique_matches if m['type'] == 'bo3_win'])
        player_data['losses'] = len([m for m in unique_matches if m['type'] == 'bo3_loss'])
        
        print(f"  New score: {player_data['score']}")
        print(f"  Record: {player_data['wins']} wins, {player_data['losses']} losses")
    
    save_players(db)
    print("\n✅ Scores recalculated and saved!")

if __name__ == "__main__":
    recalculate_scores()