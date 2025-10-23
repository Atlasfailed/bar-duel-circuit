#!/usr/bin/env python3
"""
Script to find good Bo3 samples from a large collection of replay files.
Analyzes replay metadata to identify potential Best-of-3 matches.
Works with JSON replay files.
"""

import os
import json
import re
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
from collections import defaultdict
import argparse

def load_replay_data(file_path: str) -> Optional[Dict]:
    """Load and parse a single replay JSON file."""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data
    except (json.JSONDecodeError, FileNotFoundError, UnicodeDecodeError):
        return None

def extract_players(data):
    """Extract player information from replay data"""
    players = []
    
    try:
        # Look for AllyTeams structure (newer format)
        if 'AllyTeams' in data and isinstance(data['AllyTeams'], list):
            for team in data['AllyTeams']:
                if 'Players' in team and isinstance(team['Players'], list):
                    for player in team['Players']:
                        if isinstance(player, dict) and 'name' in player:
                            players.append({
                                'name': player['name'],
                                'team_id': player.get('teamId', 0),
                                'is_ai': False,  # Human players
                                'winning_team': team.get('winningTeam', False)
                            })
        
        # Look for teams structure (older format)
        elif 'teams' in data and isinstance(data['teams'], list):
            for team in data['teams']:
                if 'Players' in team and isinstance(team['Players'], list):
                    for player in team['Players']:
                        if isinstance(player, dict) and 'name' in player:
                            players.append({
                                'name': player['name'],
                                'team_id': player.get('teamId', 0),
                                'is_ai': False,  # Human players
                                'winning_team': team.get('winningTeam', False)
                            })
        
        # Fallback: direct players array (if different format)
        elif 'players' in data and isinstance(data['players'], list):
            for player in data['players']:
                if isinstance(player, dict) and 'name' in player:
                    players.append({
                        'name': player['name'],
                        'team_id': player.get('teamId', player.get('team_id', 0)),
                        'is_ai': player.get('isAi', player.get('is_ai', False)),
                        'winning_team': False  # Unknown in this format
                    })
                    
    except Exception as e:
        logging.debug(f"Error extracting players: {e}")
        pass
    
    return players

def get_replay_timestamp(replay_data: Dict) -> Optional[datetime]:
    """Extract timestamp from replay data."""
    timestamp_fields = ['startTime', 'timestamp', 'gameStartedAt', 'createdAt']
    
    for field in timestamp_fields:
        if field in replay_data:
            timestamp = replay_data[field]
            try:
                if isinstance(timestamp, str):
                    # Try parsing various ISO formats
                    for fmt in ['%Y-%m-%dT%H:%M:%S.%fZ', '%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%d %H:%M:%S']:
                        try:
                            return datetime.strptime(timestamp, fmt)
                        except ValueError:
                            continue
                elif isinstance(timestamp, (int, float)):
                    # Assume Unix timestamp
                    return datetime.fromtimestamp(timestamp)
            except (ValueError, TypeError):
                continue
    
    return None

def get_map_name(replay_data: Dict) -> str:
    """Extract map name from replay data."""
    map_fields = ['mapName', 'map', 'mapFileName', 'level']
    
    for field in map_fields:
        if field in replay_data and replay_data[field]:
            map_name = replay_data[field]
            if isinstance(map_name, str):
                # Clean up map name
                map_name = re.sub(r'\.smf$', '', map_name)  # Remove .smf extension
                map_name = re.sub(r'_v\d+', '', map_name)   # Remove version numbers
                return map_name
    
    return "Unknown"

def get_game_duration(replay_data: Dict) -> Optional[int]:
    """Extract game duration in seconds."""
    duration_fields = ['durationMs', 'duration', 'gameEndedAt', 'gameDuration']
    
    for field in duration_fields:
        if field in replay_data:
            duration = replay_data[field]
            if isinstance(duration, (int, float)):
                if field == 'durationMs':
                    return int(duration / 1000)  # Convert ms to seconds
                else:
                    return int(duration)
    
    return None

def get_winner(replay_data: Dict, players: List[str]) -> Optional[str]:
    """Determine the winner from replay data."""
    # Try different winner identification methods
    
    # Method 1: Direct winner field
    if 'winner' in replay_data and replay_data['winner'] in players:
        return replay_data['winner']
    
    # Method 2: Check teams for victory condition
    if 'teams' in replay_data:
        for team in replay_data['teams']:
            if isinstance(team, dict):
                if team.get('won') or team.get('victory'):
                    team_players = []
                    if 'players' in team:
                        for player in team['players']:
                            if isinstance(player, dict):
                                name = player.get('name') or player.get('playerName')
                                if name:
                                    team_players.append(name)
                    if len(team_players) == 1 and team_players[0] in players:
                        return team_players[0]
    
    # Method 3: Check players for victory condition
    if 'players' in replay_data:
        winners = []
        for player in replay_data['players']:
            if isinstance(player, dict):
                name = player.get('name') or player.get('playerName')
                if name and name in players:
                    if player.get('won') or player.get('victory') or player.get('result') == 'victory':
                        winners.append(name)
        
        if len(winners) == 1:
            return winners[0]
    
    return None

def analyze_replay_folder(folder_path: str, max_files: int = None) -> List[Dict]:
    """Analyze all replay files in a folder."""
    print(f"🔍 Scanning replay folder: {folder_path}")
    
    replays = []
    files_processed = 0
    files_failed = 0
    
    # Get all JSON files
    json_files = []
    for root, dirs, files in os.walk(folder_path):
        for file in files:
            if file.endswith('.json'):
                json_files.append(os.path.join(root, file))
    
    total_files = len(json_files)
    if max_files:
        json_files = json_files[:max_files]
        print(f"📊 Processing {len(json_files)} of {total_files} files (limited for testing)")
    else:
        print(f"📊 Found {total_files} JSON files to process")
    
    for i, file_path in enumerate(json_files):
        if i % 1000 == 0:
            print(f"   Progress: {i}/{len(json_files)} files processed...")
        
        replay_data = load_replay_data(file_path)
        if not replay_data:
            files_failed += 1
            continue
        
        # Check if it's a duel preset (not team)
        preset = replay_data.get('preset', '').lower()
        if preset != 'duel':
            continue
        
        players = extract_players(replay_data)
        if len(players) != 2:  # Only interested in 1v1 matches for Bo3
            continue
        
        timestamp = get_replay_timestamp(replay_data)
        map_name = get_map_name(replay_data)
        duration = get_game_duration(replay_data)
        # Extract winner from the player data we already have
        winner = None
        for p in players:
            if p.get('winning_team', False):
                winner = p['name']
                break
        
        # Skip very short games (likely not complete matches)
        if duration and duration < 300:  # Less than 5 minutes
            continue
        
        replay_info = {
            'file_path': file_path,
            'file_name': os.path.basename(file_path),
            'players': sorted([p['name'] for p in players]),  # Sort just the names
            'timestamp': timestamp,
            'map_name': map_name,
            'duration': duration,
            'winner': winner,
            'raw_data': replay_data  # Keep for ID extraction if needed
        }
        
        replays.append(replay_info)
        files_processed += 1
    
    print(f"✅ Processed {files_processed} valid replays ({files_failed} failed)")
    return replays

def find_bo3_candidates(replays: List[Dict]) -> List[Dict]:
    """Find potential Bo3 matches from replay list."""
    print("🔍 Searching for Bo3 candidates...")
    
    # Group replays by player pairs
    player_pairs = defaultdict(list)
    
    for replay in replays:
        if len(replay['players']) == 2:
            # Create a consistent key for player pairs
            pair_key = tuple(sorted(replay['players']))
            player_pairs[pair_key].append(replay)
    
    bo3_candidates = []
    
    pairs_with_multiple_games = [(pair, len(replays)) for pair, replays in player_pairs.items() if len(replays) >= 2]
    if pairs_with_multiple_games:
        print(f"   Found {len(pairs_with_multiple_games)} player pairs with multiple games:")
        # Show top 5 pairs with most games
        pairs_with_multiple_games.sort(key=lambda x: x[1], reverse=True)
        for i, (pair, count) in enumerate(pairs_with_multiple_games[:5]):
            print(f"     {i+1}. {' vs '.join(pair)}: {count} games")
    
    for pair, pair_replays in player_pairs.items():
        if len(pair_replays) < 3:
            continue
        
        # Sort by timestamp
        pair_replays.sort(key=lambda x: x['timestamp'] or datetime.min)
        
        # Look for groups of 3+ games within a reasonable time window
        for i in range(len(pair_replays) - 2):
            # Take 3 consecutive games
            game_group = pair_replays[i:i+3]
            
            # Check if they're within a reasonable time window (e.g., 4 hours)
            first_time = game_group[0]['timestamp']
            last_time = game_group[2]['timestamp']
            
            if not first_time or not last_time:
                continue
            
            time_diff = (last_time - first_time).total_seconds()
            
            # Accept anything within 7 days (more realistic for replay data)
            if time_diff > 7 * 24 * 3600:  # More than 7 days apart
                continue
            
            # Check for winners in all games
            winners = [g['winner'] for g in game_group if g['winner']]
            if len(winners) >= 2:  # At least 2 games have winners
                # Count wins for each player
                win_counts = defaultdict(int)
                for winner in winners:
                    win_counts[winner] += 1
                
                # Accept any valid series for testing
                if len(win_counts) >= 1:
                    # Calculate score properly
                    max_wins = max(win_counts.values()) if win_counts else 0
                    min_wins = min(win_counts.values()) if len(win_counts) > 1 else 0
                    
                    bo3_info = {
                        'players': list(pair),
                        'games': game_group,
                        'series_winner': max(win_counts, key=win_counts.get) if win_counts else 'Unknown',
                        'score': f"{max_wins}-{min_wins}",
                        'time_span_hours': round(time_diff / 3600, 1),
                        'maps': [g['map_name'] for g in game_group],
                        'total_duration': sum(g['duration'] for g in game_group if g['duration']),
                        'competitive': len(win_counts) > 1  # Both players won at least once
                    }
                    bo3_candidates.append(bo3_info)
    
    print(f"🎯 Found {len(bo3_candidates)} Bo3 candidates")
    return bo3_candidates

def print_bo3_summary(bo3_candidates: List[Dict], limit: int = 10):
    """Print a summary of found Bo3 matches."""
    print(f"\n🏆 TOP {min(limit, len(bo3_candidates))} Bo3 MATCHES FOUND:")
    print("=" * 80)
    
    # Sort by total duration (longer matches are often better quality)
    sorted_bo3 = sorted(bo3_candidates, key=lambda x: x.get('total_duration', 0), reverse=True)
    
    for i, bo3 in enumerate(sorted_bo3[:limit], 1):
        print(f"\n{i}. {' vs '.join(bo3['players'])}")
        print(f"   Winner: {bo3['series_winner']} ({bo3['score']})")
        print(f"   Time span: {bo3['time_span_hours']} hours")
        print(f"   Maps: {', '.join(bo3['maps'])}")
        if bo3.get('total_duration'):
            total_mins = bo3['total_duration'] // 60
            print(f"   Total game time: {total_mins} minutes")
        
        print("   Game files:")
        for j, game in enumerate(bo3['games'], 1):
            winner_mark = "👑" if game['winner'] == bo3['series_winner'] else "  "
            duration_str = f"{game['duration']//60}m" if game['duration'] else "??m"
            print(f"     {j}. {winner_mark} {game['file_name']} ({duration_str}, {game['map_name']}, winner: {game['winner']})")

def export_bo3_csv(bo3_candidates: List[Dict], output_file: str = "bo3_samples.csv", limit: int = None):
    """Export Bo3 replay URLs in CSV format for easy copy-paste to Discord."""
    import csv
    
    export_count = len(bo3_candidates) if limit is None else min(limit, len(bo3_candidates))
    print(f"\n📝 Exporting {export_count} Bo3 matches to {output_file}")
    
    # Sort by quality (total duration)
    sorted_bo3 = sorted(bo3_candidates, key=lambda x: x.get('total_duration', 0), reverse=True)
    
    with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
        fieldnames = [
            'bo3_id', 'players', 'winner', 'score', 'replay_urls', 
            'maps', 'total_duration_min', 'time_span_hours', 'description'
        ]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        
        export_list = sorted_bo3 if limit is None else sorted_bo3[:limit]
        for i, bo3 in enumerate(export_list, 1):
            # Extract replay IDs from match data
            game_ids = []
            for game in bo3['games']:
                # Try to get match ID first (for parquet data)
                if 'match_id' in game:
                    replay_id = str(game['match_id'])
                # Try to extract ID from filename (for JSON files)
                elif 'file_name' in game:
                    file_name = game['file_name']
                    replay_id = file_name.replace('.json', '').replace('match_', '')
                # Try raw data
                elif 'raw_data' in game:
                    if 'id' in game['raw_data']:
                        replay_id = str(game['raw_data']['id'])
                    elif 'replayId' in game['raw_data']:
                        replay_id = str(game['raw_data']['replayId'])
                    else:
                        replay_id = f"unknown_{len(game_ids)}"
                else:
                    replay_id = f"unknown_{len(game_ids)}"
                
                game_ids.append(replay_id)
            
            # Format as comma-separated URLs for Discord /submit command
            urls = [f"https://api.bar-rts.com/replays/{game_id}" for game_id in game_ids]
            replay_urls_str = ",".join(urls)
            
            # Create description for easy identification
            duration_str = f"{bo3.get('total_duration', 0) // 60}min" if bo3.get('total_duration') else "??min"
            description = f"Bo3 {i}: {' vs '.join(bo3['players'])} - {bo3['series_winner']} wins {bo3['score']} ({duration_str})"
            
            writer.writerow({
                'bo3_id': f"Bo3_{i:02d}",
                'players': " vs ".join(bo3['players']),
                'winner': bo3['series_winner'],
                'score': bo3['score'],
                'replay_urls': replay_urls_str,
                'maps': ", ".join(bo3['maps']),
                'total_duration_min': bo3.get('total_duration', 0) // 60 if bo3.get('total_duration') else 0,
                'time_span_hours': bo3['time_span_hours'],
                'description': description
            })
    
    print(f"✅ Exported to {output_file}")
    print(f"💡 To test: Copy URLs from 'replay_urls' column and paste into Discord /submit command")

def main():
    parser = argparse.ArgumentParser(description="Find Bo3 replay samples from a replay folder")
    parser.add_argument("folder_path", help="Path to folder containing replay JSON files")
    parser.add_argument("--limit", "-l", type=int, default=None, help="Limit number of files to process (for testing)")
    parser.add_argument("--output", "-o", default="bo3_samples.csv", help="Output CSV file for replay URLs")
    parser.add_argument("--show", "-s", type=int, default=10, help="Number of Bo3 matches to display")
    parser.add_argument("--export", "-e", type=int, default=None, help="Number of Bo3 matches to export (default: all)")
    
    args = parser.parse_args()
    
    if not os.path.exists(args.folder_path):
        print(f"❌ Error: Folder {args.folder_path} does not exist")
        return
    
    print("🚀 BAR Bo3 Replay Finder")
    print("=" * 50)
    
    # Step 1: Analyze all replays
    replays = analyze_replay_folder(args.folder_path, max_files=args.limit)
    
    if not replays:
        print("❌ No valid replays found")
        return
    
    # Step 2: Find Bo3 candidates
    bo3_candidates = find_bo3_candidates(replays)
    
    if not bo3_candidates:
        print("❌ No Bo3 candidates found")
        return
    
    # Step 3: Display results
    print_bo3_summary(bo3_candidates, limit=args.show)
    
    # Step 4: Export CSV for testing
    export_bo3_csv(bo3_candidates, output_file=args.output, limit=args.export)
    
    print(f"\n🎉 Analysis complete! Found {len(bo3_candidates)} Bo3 matches from {len(replays)} replays")
    print(f"📋 Open {args.output} to copy-paste replay URLs for Discord testing")

if __name__ == "__main__":
    main()