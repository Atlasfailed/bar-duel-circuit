"""
New leaderboard command for tier-based ranking system
"""

import discord
from discord import app_commands
from typing import List, Dict, Any, Optional

from ..storage_new import compute_leaderboard_new, load_players_new
from ..new_ranking import TIER_ORDER

def register_new(tree: app_commands.CommandTree, client: discord.Client, sync_guild):
    """Register the new leaderboard command"""
    kwargs = {"name": "leaderboard2", "description": "Show BAR Duel Circuit leaderboard (new ranking system)"}
    if sync_guild is not None:
        kwargs["guild"] = sync_guild

    @tree.command(**kwargs)
    @app_commands.describe(
        tier="Filter by tier (Bronze, Silver, Gold, Platinum, Diamond, Master)",
        public="Show publicly (default: private)"
    )
    async def leaderboard2(interaction: discord.Interaction, tier: Optional[str] = None, public: Optional[bool] = False):
        await interaction.response.defer(ephemeral=not public)
        
        try:
            # Load leaderboard data
            rows = compute_leaderboard_new()
            
            if not rows:
                await interaction.followup.send("📊 No players found in the ranking system.", ephemeral=not public)
                return
            
            # Filter by tier if requested
            if tier:
                tier = tier.capitalize()
                if tier not in TIER_ORDER:
                    valid_tiers = ", ".join(TIER_ORDER)
                    await interaction.followup.send(f"❌ Invalid tier. Valid tiers: {valid_tiers}", ephemeral=True)
                    return
                
                rows = [r for r in rows if r["tier"] == tier]
                if not rows:
                    await interaction.followup.send(f"📊 No players found in {tier} tier.", ephemeral=not public)
                    return
            
            # Create embeds
            embeds = create_leaderboard_embeds(rows, tier_filter=tier)
            
            # Send first embed
            if embeds:
                await interaction.followup.send(embed=embeds[0], ephemeral=not public)
                
                # Send additional embeds if any
                for embed in embeds[1:]:
                    await interaction.followup.send(embed=embed, ephemeral=not public)
            
        except Exception as e:
            await interaction.followup.send(f"❌ Error loading leaderboard: {e}", ephemeral=True)
            raise

def create_leaderboard_embeds(rows: List[Dict[str, Any]], tier_filter: Optional[str] = None, page_size: int = 10) -> List[discord.Embed]:
    """Create leaderboard embeds with tier separation"""
    
    if tier_filter:
        # Single tier view
        return create_single_tier_embeds(rows, tier_filter, page_size)
    else:
        # Multi-tier view
        return create_multi_tier_embeds(rows, page_size)

def create_single_tier_embeds(rows: List[Dict[str, Any]], tier: str, page_size: int) -> List[discord.Embed]:
    """Create embeds for a single tier"""
    embeds = []
    
    # Tier colors
    tier_colors = {
        "Master": 0xFFD700,    # Gold
        "Diamond": 0x00BFFF,   # Deep Sky Blue  
        "Platinum": 0xC0C0C0,  # Silver
        "Gold": 0xFFD700,      # Gold
        "Silver": 0xC0C0C0,    # Silver
        "Bronze": 0xCD7F32,    # Bronze
    }
    
    color = tier_colors.get(tier, 0x00FF00)
    tier_icon = get_tier_icon(tier)
    
    # Split into pages
    for page in range(0, len(rows), page_size):
        page_rows = rows[page:page + page_size]
        
        embed = discord.Embed(
        title=f"{tier_icon} {tier} Tier",
        color=color,
        description=f"BAR Duel Circuit • {tier} Division"
    )
        
        # Add players
        for i, row in enumerate(page_rows):
            rank = page + i + 1
            embed.add_field(
                name=f"#{rank} {row['player']}",
                value=format_player_line(row),
                inline=False
            )
        
        # Add footer with tier info
        embed.set_footer(text=f"Page {len(embeds) + 1} • New Ranking System")
        embeds.append(embed)
    
    return embeds

def create_multi_tier_embeds(rows: List[Dict[str, Any]], page_size: int) -> List[discord.Embed]:
    """Create embeds showing all tiers"""
    embeds = []
    
    # Group by tier
    tier_groups = {}
    for row in rows:
        tier = row["tier"]
        if tier not in tier_groups:
            tier_groups[tier] = []
        tier_groups[tier].append(row)
    
    # Create overview embed
    embed = discord.Embed(
        title="🏆 BAR Duel Circuit Standings",
        color=0x00FF00,
        description="Tier-based ranking system with LP (League Points)"
    )
    
    # Add tier summaries
    total_players = len(rows)
    for tier in TIER_ORDER:
        if tier in tier_groups:
            players = tier_groups[tier]
            count = len(players)
            pct = (count / total_players * 100) if total_players > 0 else 0
            
            # Show top player from tier
            top_player = players[0]
            embed.add_field(
                name=f"{get_tier_icon(tier)} {tier} ({count} players, {pct:.0f}%)",
                value=f"👑 **{top_player['player']}** • {top_player['lp']}LP",
                inline=True
            )
    
    # Add stats
    embed.add_field(
        name="📊 League Statistics",
        value=f"Total Players: {total_players}\nActive Tiers: {len(tier_groups)}",
        inline=False
    )
    
    embed.set_footer(text="Use /leaderboard2 tier:TierName for detailed view • New Ranking System")
    embeds.append(embed)
    
    return embeds

def format_player_line(row: Dict[str, Any]) -> str:
    """Format a player line for display"""
    parts = []
    
    # LP and tier info
    parts.append(f"**{row['lp']}/100 LP**")
    
    # Record
    parts.append(f"({row['wins']}W-{row['losses']}L)")
    
    # Series info
    if row.get("in_series"):
        series = row["in_series"]
        parts.append(f"🏆 Series: {series['wins']}W-{series['losses']}L")
    
    # Shields
    if row.get("shields", 0) > 0:
        parts.append(f"🛡️ {row['shields']} shields")
    
    # SoS if significant
    sos = row.get("sos", 0.5)
    if sos > 0.6 or sos < 0.4:
        parts.append(f"SoS: {sos*100:.0f}%")
    
    return " • ".join(parts)

def get_tier_icon(tier: str) -> str:
    """Get tier icon"""
    icons = {
        "Master": "👑",
        "Diamond": "♦️",
        "Platinum": "🔷", 
        "Gold": "🥇",
        "Silver": "🥈",
        "Bronze": "🥉"
    }
    return icons.get(tier, "🎯")