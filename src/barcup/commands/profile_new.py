"""
Profile command for new ranking system
"""

import discord
from discord import app_commands
from typing import Optional

from ..storage_new import load_players_new, load_league_stats
from ..new_ranking import avg_opp_mu, sos_percentile

def register_new(tree: app_commands.CommandTree, client: discord.Client, sync_guild):
    """Register the new profile command"""
    kwargs = {"name": "profile2", "description": "Show detailed BAR Duel Circuit player profile (new ranking system)"}
    if sync_guild is not None:
        kwargs["guild"] = sync_guild

    @tree.command(**kwargs)
    @app_commands.describe(
        player="Player name (leave empty for your Discord username)"
    )
    async def profile2(interaction: discord.Interaction, player: Optional[str] = None):
        await interaction.response.defer(ephemeral=True)
        
        # Determine player name
        if player is None:
            player_name = interaction.user.display_name
        else:
            player_name = player.strip()
        
        try:
            # Load player data
            players = load_players_new()
            
            # Find player (case insensitive)
            found_player = None
            for name, p in players.items():
                if name.lower() == player_name.lower():
                    found_player = p
                    break
            
            if not found_player:
                # Show available players
                player_names = list(players.keys())[:10]  # Show first 10
                names_text = ", ".join(player_names)
                if len(players) > 10:
                    names_text += f"... ({len(players)} total)"
                
                await interaction.followup.send(
                    f"❌ Player '{player_name}' not found.\n\n**Available players:** {names_text}",
                    ephemeral=True
                )
                return
            
            # Create profile embed
            embed = create_profile_embed(found_player)
            await interaction.followup.send(embed=embed, ephemeral=True)
            
        except Exception as e:
            await interaction.followup.send(f"❌ Error loading profile: {e}", ephemeral=True)
            raise

def create_profile_embed(player) -> discord.Embed:
    """Create detailed profile embed"""
    
    # Tier colors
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
        color=color,
        description=f"**{player.tier} Tier** • {player.lp}/100 LP"
    )
    
    # Basic stats
    embed.add_field(
        name="📊 Match Record",
        value=f"**{player.wins}** wins • **{player.losses}** losses\n"
              f"Win Rate: **{calculate_win_rate(player.wins, player.losses):.1f}%**",
        inline=True
    )
    
    embed.add_field(
        name="🎯 Skill Rating",
        value=f"**μ {player.mu:.1f}**" + (f" (σ {player.sigma:.1f})" if player.sigma else ""),
        inline=True
    )
    
    # Activity
    import datetime
    days_inactive = (datetime.date.today() - player.last_active).days
    activity_text = "Active today" if days_inactive == 0 else f"{days_inactive} days ago"
    
    embed.add_field(
        name="📅 Last Active",
        value=activity_text,
        inline=True
    )
    
    # Promotion series
    if player.in_series:
        series = player.in_series
        need_wins = series["best_of"] // 2 + 1
        embed.add_field(
            name=f"🏆 Promotion Series",
            value=f"**{player.tier} → {series['target']}**\n"
                  f"{series['wins']}W - {series['losses']}L (Bo{series['best_of']})\n"
                  f"Need **{need_wins - series['wins']}** more wins",
            inline=False
        )
    
    # Demotion protection
    if player.shields > 0:
        embed.add_field(
            name="🛡️ Demotion Protection",
            value=f"**{player.shields}** shields remaining\n"
                  f"Protected from demotion on next losses",
            inline=True
        )
    
    # Strength of Schedule
    league = load_league_stats()
    avg_mu = avg_opp_mu(player)
    if avg_mu is not None and len(player.sos_hist) >= 3:
        sos = sos_percentile(avg_mu, league.avg_mu, league.std_mu)
        sos_desc = get_sos_description(sos)
        
        embed.add_field(
            name="⚖️ Strength of Schedule",
            value=f"**{sos*100:.0f}th percentile** ({sos_desc})\n"
                  f"Avg opponent: μ {avg_mu:.1f}",
            inline=True
        )
    
    # Recent performance (if enough matches)
    if len(player.sos_hist) >= 5:
        recent_trend = calculate_recent_trend(player)
        embed.add_field(
            name="📈 Recent Form",
            value=recent_trend,
            inline=True
        )
    
    # Volume and activity info
    volume_info = []
    if player.matches_today > 0:
        volume_info.append(f"Today: {player.matches_today} matches")
    
    if volume_info:
        embed.add_field(
            name="🎮 Activity",
            value="\n".join(volume_info),
            inline=True
        )
    
    # Footer with system info
    embed.set_footer(text="BAR Duel Circuit • Tier-Based Ranking System • LP = League Points")
    
    return embed

def calculate_win_rate(wins: int, losses: int) -> float:
    """Calculate win rate percentage"""
    total = wins + losses
    if total == 0:
        return 0.0
    return (wins / total) * 100

def get_sos_description(sos_percentile: float) -> str:
    """Get human-readable SoS description"""
    if sos_percentile >= 0.8:
        return "Very Strong"
    elif sos_percentile >= 0.6:
        return "Strong"
    elif sos_percentile >= 0.4:
        return "Average"
    elif sos_percentile >= 0.2:
        return "Weak"
    else:
        return "Very Weak"

def calculate_recent_trend(player) -> str:
    """Calculate recent performance trend"""
    # This is a placeholder - in a real implementation you'd track
    # wins/losses in recent matches and show trend
    total_matches = player.wins + player.losses
    if total_matches >= 10:
        recent_wr = calculate_win_rate(player.wins, player.losses)
        if recent_wr >= 60:
            return "📈 Hot streak"
        elif recent_wr <= 40:
            return "📉 Cold streak"  
        else:
            return "➡️ Stable"
    else:
        return f"📊 {total_matches} matches played"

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