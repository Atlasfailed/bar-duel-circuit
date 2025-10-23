"""
New storage module for the tier-based ranking system
Integrates with existing storage but uses new Player model
"""

import json
import os
import time
import base64
import asyncio
from datetime import date, datetime
from typing import Dict, List, Any, Optional

from .new_ranking import (
    Player, League, process_match, apply_decay, create_player_from_legacy,
    RANKING_CONFIG, TIER_ORDER
)
from .config import (
    LEADERBOARD_LOCAL, GITHUB_AUTO_UPDATE, GITHUB_TOKEN, GITHUB_REPO, GITHUB_BASE_BRANCH
)

# File paths
PLAYERS_NEW_DB = "data/players_new.json"
LEAGUE_STATS_DB = "data/league_stats.json"
BACKUP_DIR = "data/backups"

def ensure_backup_dir():
    """Ensure backup directory exists"""
    os.makedirs(BACKUP_DIR, exist_ok=True)

def backup_file(filepath: str):
    """Create timestamped backup of file"""
    if not os.path.exists(filepath):
        return
    
    ensure_backup_dir()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    basename = os.path.basename(filepath)
    backup_path = os.path.join(BACKUP_DIR, f"{basename}.{timestamp}")
    
    try:
        import shutil
        shutil.copy2(filepath, backup_path)
        print(f"📁 Backup created: {backup_path}")
    except Exception as e:
        print(f"⚠️ Backup failed: {e}")

def load_players_new() -> Dict[str, Player]:
    """Load players from new format database"""
    try:
        with open(PLAYERS_NEW_DB, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        players = {}
        for player_id, player_data in data.items():
            players[player_id] = Player.from_dict(player_data)
        
        return players
    except FileNotFoundError:
        print(f"📂 New player database not found: {PLAYERS_NEW_DB}")
        return {}
    except Exception as e:
        print(f"❌ Error loading new players: {e}")
        return {}

def save_players_new(players: Dict[str, Player]) -> None:
    """Save players to new format database"""
    backup_file(PLAYERS_NEW_DB)
    
    data = {}
    for player_id, player in players.items():
        data[player_id] = player.to_dict()
    
    tmp = PLAYERS_NEW_DB + ".tmp"
    os.makedirs(os.path.dirname(PLAYERS_NEW_DB), exist_ok=True)
    
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PLAYERS_NEW_DB)

def load_league_stats() -> League:
    """Load league statistics"""
    try:
        with open(LEAGUE_STATS_DB, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        return League(
            avg_mu=data["avg_mu"],
            std_mu=data["std_mu"],
            last_updated=date.fromisoformat(data["last_updated"])
        )
    except FileNotFoundError:
        # Default league stats
        return League()
    except Exception as e:
        print(f"⚠️ Error loading league stats: {e}")
        return League()

def save_league_stats(league: League) -> None:
    """Save league statistics"""
    backup_file(LEAGUE_STATS_DB)
    
    data = {
        "avg_mu": league.avg_mu,
        "std_mu": league.std_mu,
        "last_updated": league.last_updated.isoformat()
    }
    
    tmp = LEAGUE_STATS_DB + ".tmp"
    os.makedirs(os.path.dirname(LEAGUE_STATS_DB), exist_ok=True)
    
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, LEAGUE_STATS_DB)

def update_league_stats(players: Dict[str, Player]) -> League:
    """Recalculate and save league statistics"""
    if not players:
        return League()
    
    mu_values = [p.mu for p in players.values()]
    avg_mu = sum(mu_values) / len(mu_values)
    
    variance = sum((mu - avg_mu) ** 2 for mu in mu_values) / len(mu_values)
    std_mu = variance ** 0.5
    
    league = League(avg_mu=avg_mu, std_mu=std_mu, last_updated=date.today())
    save_league_stats(league)
    
    return league

def ensure_player_new(players: Dict[str, Player], name: str, mu: float = 16.0) -> Player:
    """Ensure player exists in new system"""
    if name not in players:
        from .new_ranking import assign_tier, seed_lp
        
        tier = assign_tier(mu)
        lp = seed_lp(mu, tier)
        
        player = Player(
            id=name,
            name=name,
            mu=mu,
            tier=tier,
            lp=lp,
            shields=RANKING_CONFIG["shields_by_tier"][tier]
        )
        players[name] = player
    
    return players[name]

def process_bo3_match(winner_name: str, loser_name: str, winner_mu: float, loser_mu: float):
    """Process a Bo3 match using new ranking system"""
    players = load_players_new()
    league = load_league_stats()
    
    # Ensure players exist
    winner = ensure_player_new(players, winner_name, winner_mu)
    loser = ensure_player_new(players, loser_name, loser_mu)
    
    # Update μ values (these come from OpenSkill)
    winner.mu = winner_mu
    loser.mu = loser_mu
    
    # Process match
    today = date.today()
    process_match(winner, loser, winner.id, today, league)
    
    # Save updates
    save_players_new(players)
    
    # Update league stats if needed (daily)
    if (today - league.last_updated).days >= 1:
        league = update_league_stats(players)
    
    print(f"⚡ Match processed: {winner_name} ({winner.tier} {winner.lp}LP) beat {loser_name} ({loser.tier} {loser.lp}LP)")
    
    return winner, loser

def compute_leaderboard_new() -> List[Dict[str, Any]]:
    """Generate leaderboard from new ranking system"""
    players = load_players_new()
    league = load_league_stats()
    
    # Apply decay for all players
    today = date.today()
    for player in players.values():
        apply_decay(player, today)
    
    # Reset daily match counts
    for player in players.values():
        if player.last_active != today:
            player.matches_today = 0
    
    # Calculate SoS and performance rating for each player
    rows = []
    for player in players.values():
        from .new_ranking import avg_opp_mu, sos_percentile
        
        # Calculate SoS
        avg_mu = avg_opp_mu(player)
        if avg_mu is not None:
            sos = sos_percentile(avg_mu, league.avg_mu, league.std_mu)
        else:
            sos = 0.5  # Neutral SoS for new players
        
        # Convert to legacy format for compatibility
        row = {
            "player": player.name,
            "points": float(player.lp),  # Use LP as points for now
            "wins": player.wins,
            "losses": player.losses,
            "sos": sos,
            "tier": player.tier,
            "icon": get_tier_icon(player.tier),
            # New fields
            "lp": player.lp,
            "shields": player.shields,
            "in_series": player.in_series,
            "mu": player.mu,
        }
        rows.append(row)
    
    # Sort by tier hierarchy, then LP, then SoS, then wins
    def sort_key(row):
        tier_rank = TIER_ORDER.index(row["tier"])
        return (-tier_rank, -row["lp"], -row["sos"], -row["wins"])
    
    rows.sort(key=sort_key)
    
    # Save updated players (after decay and daily reset)
    save_players_new(players)
    
    return rows

def get_tier_icon(tier: str) -> str:
    """Get tier icon"""
    icons = {
        "Master": "👑",
        "Diamond": "♦",
        "Platinum": "🔷",
        "Gold": "🥇",
        "Silver": "🥈",
        "Bronze": "🥉"
    }
    return icons.get(tier, "🎯")

def export_leaderboard_new() -> None:
    """Export leaderboard and trigger GitHub update if enabled"""
    try:
        rows = compute_leaderboard_new()
        
        # Export to local file
        with open(LEADERBOARD_LOCAL, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
        
        print(f"📊 Exported {len(rows)} players to {LEADERBOARD_LOCAL}")
        
        # Auto-update GitHub if enabled
        if GITHUB_AUTO_UPDATE and GITHUB_TOKEN and GITHUB_REPO:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.create_task(_update_github_leaderboard_new(rows))
                else:
                    loop.run_until_complete(_update_github_leaderboard_new(rows))
            except Exception as e:
                print(f"⚠️ Could not schedule GitHub update: {e}")
                
    except Exception as e:
        print(f"⚠️ Could not export leaderboard: {e}")

async def _update_github_leaderboard_new(rows: List[Dict[str, Any]]) -> None:
    """Update leaderboard.json on GitHub with new ranking data"""
    try:
        import aiohttp
        import ssl
        
        headers = {
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "bar-league-bot-v2",
        }
        
        owner, repo = GITHUB_REPO.split("/", 1)
        api = "https://api.github.com"
        file_path = "public/data/leaderboard.json"
        
        # Create SSL context
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        
        connector = aiohttp.TCPConnector(ssl=ssl_context)
        async with aiohttp.ClientSession(connector=connector) as session:
            # Get current file SHA
            async with session.get(
                f"{api}/repos/{owner}/{repo}/contents/{file_path}",
                headers=headers,
                timeout=10
            ) as r:
                if r.status == 200:
                    current_file = await r.json()
                    sha = current_file.get("sha")
                elif r.status == 404:
                    sha = None
                else:
                    print(f"⚠️ GitHub API error getting file: {r.status}")
                    return
            
            # Prepare content
            content = json.dumps(rows, indent=2, ensure_ascii=False)
            content_b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
            
            # Commit message
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
            message = f"Auto-update leaderboard: {len(rows)} players (New Ranking System) ({timestamp})"
            
            # Prepare request body
            body = {
                "message": message,
                "content": content_b64,
                "branch": GITHUB_BASE_BRANCH
            }
            if sha:
                body["sha"] = sha
            
            # Update file
            async with session.put(
                f"{api}/repos/{owner}/{repo}/contents/{file_path}",
                headers=headers,
                json=body,
                timeout=15
            ) as r:
                if r.status in (200, 201):
                    print(f"✅ Auto-updated GitHub leaderboard: {len(rows)} players (New System)")
                else:
                    error_text = await r.text()
                    print(f"⚠️ GitHub update failed: {r.status} - {error_text}")
                    
    except Exception as e:
        print(f"⚠️ GitHub update error: {e}")

# Migration helper
def migrate_from_legacy():
    """One-time migration from legacy to new system"""
    from . import storage  # Import legacy storage
    
    print("🔄 Migrating from legacy ranking system...")
    
    # Load legacy players
    legacy_db = storage.load_players()
    if not legacy_db:
        print("❌ No legacy players found")
        return
    
    print(f"📂 Found {len(legacy_db)} legacy players")
    
    # Convert to new format
    new_players = {}
    for name, legacy_data in legacy_db.items():
        player = create_player_from_legacy(legacy_data)
        new_players[name] = player
        print(f"  ✅ {name}: μ={player.mu:.1f} → {player.tier} {player.lp}LP")
    
    # Save new players
    save_players_new(new_players)
    
    # Update league stats
    league = update_league_stats(new_players)
    print(f"📈 League stats: μ̄={league.avg_mu:.2f}, σ={league.std_mu:.2f}")
    
    # Export leaderboard
    export_leaderboard_new()
    
    print(f"🎯 Migration complete! New system active.")