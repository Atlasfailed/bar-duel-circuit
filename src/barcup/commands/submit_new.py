"""
New submit command that integrates with the tier-based ranking system
"""

import discord
from discord import app_commands
from typing import List, Dict, Any

from ..storage_new import process_bo3_match, export_leaderboard_new
from ..new_ranking import Player

async def submit_bo3_new(interaction: discord.Interaction, records: List[Dict[str, Any]], 
                        winner_name: str, loser_name: str, winner_mu: float, loser_mu: float):
    """Process Bo3 submission with new ranking system"""
    
    try:
        # Process the match
        winner, loser = process_bo3_match(winner_name, loser_name, winner_mu, loser_mu)
        
        # Calculate changes for display
        changes = format_ranking_changes(winner, loser, winner_mu, loser_mu)
        
        # Export updated leaderboard
        export_leaderboard_new()
        
        # Build response
        lines = [
            "✅ **Bo3 Match Processed (New Ranking System)**",
            f"• **Winner:** {winner_name} ({winner.tier} {winner.lp}LP)",
            f"• **Loser:** {loser_name} ({loser.tier} {loser.lp}LP)",
            "",
            "**Ranking Changes:**",
        ]
        lines.extend(changes)
        
        # Add series information if applicable
        if winner.in_series:
            series = winner.in_series
            lines.extend([
                "",
                f"🏆 **{winner_name} Promotion Series ({winner.tier} → {series['target']})**",
                f"Progress: {series['wins']}W-{series['losses']}L (Bo{series['best_of']})",
                f"Need {series['best_of']//2 + 1} wins to promote"
            ])
        
        if loser.in_series:
            series = loser.in_series
            lines.extend([
                "",
                f"🏆 **{loser_name} Promotion Series ({loser.tier} → {series['target']})**",
                f"Progress: {series['wins']}W-{series['losses']}L (Bo{series['best_of']})",
                f"Need {series['best_of']//2 + 1} wins to promote"
            ])
        
        # Add shield information
        if winner.shields > 0:
            lines.append(f"🛡️ {winner_name} has {winner.shields} demotion shields")
        
        if loser.shields > 0:
            lines.append(f"🛡️ {loser_name} has {loser.shields} demotion shields")
        
        await interaction.followup.send("\n".join(lines), ephemeral=True)
        
    except Exception as e:
        await interaction.followup.send(f"❌ Error processing match: {e}", ephemeral=True)
        raise

def format_ranking_changes(winner: Player, loser: Player, winner_mu: float, loser_mu: float) -> List[str]:
    """Format ranking changes for display"""
    lines = []
    
    # Winner changes
    lines.append(f"📈 **{winner.name}:** +LP (now {winner.tier} {winner.lp}LP)")
    
    # Loser changes  
    lines.append(f"📉 **{loser.name}:** -LP (now {loser.tier} {loser.lp}LP)")
    
    # Show μ values for context
    lines.append(f"⚖️ Skill ratings: {winner.name} μ{winner_mu:.1f} vs {loser.name} μ{loser_mu:.1f}")
    
    return lines

def format_player_profile_new(player: Player) -> discord.Embed:
    """Create player profile embed for new ranking system"""
    
    # Determine tier color
    tier_colors = {
        "Master": 0xFFD700,    # Gold
        "Diamond": 0x00BFFF,   # Deep Sky Blue
        "Platinum": 0xC0C0C0,  # Silver
        "Gold": 0xFFD700,      # Gold
        "Silver": 0xC0C0C0,    # Silver
        "Bronze": 0xCD7F32,    # Bronze
    }
    
    color = tier_colors.get(player.tier, 0x00FF00)
    
    # Create embed
    embed = discord.Embed(
        title=f"{get_tier_icon(player.tier)} {player.name}",
        color=color
    )
    
    # Basic stats
    embed.add_field(
        name="Tier & LP",
        value=f"{player.tier} • {player.lp}/100 LP",
        inline=True
    )
    
    embed.add_field(
        name="Record",
        value=f"{player.wins}W - {player.losses}L",
        inline=True
    )
    
    embed.add_field(
        name="Skill Rating",
        value=f"μ {player.mu:.1f}",
        inline=True
    )
    
    # Series information
    if player.in_series:
        series = player.in_series
        embed.add_field(
            name="🏆 Promotion Series",
            value=f"{player.tier} → {series['target']}\n{series['wins']}W-{series['losses']}L (Bo{series['best_of']})",
            inline=False
        )
    
    # Shields
    if player.shields > 0:
        embed.add_field(
            name="🛡️ Demotion Protection",
            value=f"{player.shields} shields remaining",
            inline=True
        )
    
    # Activity
    days_inactive = (player.last_active - player.last_active).days if player.last_active else 0
    embed.add_field(
        name="Last Active",
        value=f"{days_inactive} days ago" if days_inactive > 0 else "Today",
        inline=True
    )
    
    # SoS if available
    from ..new_ranking import avg_opp_mu
    from ..storage_new import load_league_stats
    
    avg_mu = avg_opp_mu(player)
    if avg_mu is not None:
        league = load_league_stats()
        from ..new_ranking import sos_percentile
        sos = sos_percentile(avg_mu, league.avg_mu, league.std_mu)
        embed.add_field(
            name="Strength of Schedule",
            value=f"{sos*100:.0f}th percentile",
            inline=True
        )
    
    return embed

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