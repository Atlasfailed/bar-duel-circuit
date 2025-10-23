"""
Decay command for new ranking system
"""

import discord
from discord import app_commands
from typing import Optional
import datetime

from ..storage_new import load_players_new, save_players_new
from ..new_ranking import apply_decay, get_decay_info

def register_new(tree: app_commands.CommandTree, client: discord.Client, sync_guild):
    """Register the new decay commands"""
    kwargs_info = {"name": "decay2", "description": "Show BAR Duel Circuit decay information (new ranking system)"}
    kwargs_apply = {"name": "apply_decay", "description": "Apply decay to all BAR Duel Circuit players (admin only)"}
    
    if sync_guild is not None:
        kwargs_info["guild"] = sync_guild
        kwargs_apply["guild"] = sync_guild

    @tree.command(**kwargs_info)
    @app_commands.describe(
        player="Player name (leave empty for your Discord username)"
    )
    async def decay2(interaction: discord.Interaction, player: Optional[str] = None):
        await interaction.response.defer(ephemeral=True)
        
        # Determine player name
        if player is None:
            player_name = interaction.user.display_name
        else:
            player_name = player.strip()
        
        try:
            players = load_players_new()
            
            # Find player (case insensitive)
            found_player = None
            player_key = None
            for name, p in players.items():
                if name.lower() == player_name.lower():
                    found_player = p
                    player_key = name
                    break
            
            if not found_player:
                await interaction.followup.send(
                    f"❌ Player '{player_name}' not found.",
                    ephemeral=True
                )
                return
            
            # Get decay information
            decay_info = get_decay_info(found_player)
            embed = create_decay_embed(found_player, decay_info)
            
            await interaction.followup.send(embed=embed, ephemeral=True)
            
        except Exception as e:
            await interaction.followup.send(f"❌ Error getting decay info: {e}", ephemeral=True)
            raise

    @tree.command(**kwargs_apply)
    async def apply_decay_cmd(interaction: discord.Interaction):
        # Check if user has admin permissions (customize this check as needed)
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "❌ You need administrator permissions to run decay.",
                ephemeral=True
            )
            return
            
        await interaction.response.defer()
        
        try:
            players = load_players_new()
            decay_results = []
            
            # Apply decay to all players
            for name, player in players.items():
                old_lp = player.lp
                old_tier = player.tier
                
                # Apply decay
                apply_decay(player)
                
                # Check if anything changed
                if player.lp != old_lp or player.tier != old_tier:
                    lp_change = player.lp - old_lp
                    tier_change = f" ({old_tier} → {player.tier})" if player.tier != old_tier else ""
                    decay_results.append(f"**{name}**: {lp_change:+d} LP{tier_change}")
            
            # Save changes
            if decay_results:
                save_players_new(players) 
                results_text = "\n".join(decay_results)
                
                embed = discord.Embed(
                    title="⏰ Decay Applied",
                    description=f"Applied decay to **{len(decay_results)}** players:\n\n{results_text}",
                    color=0xFF6B6B
                )
            else:
                embed = discord.Embed(
                    title="⏰ No Decay Applied",
                    description="No players were eligible for decay at this time.",
                    color=0x00FF00
                )
            
            await interaction.followup.send(embed=embed)
            
        except Exception as e:
            await interaction.followup.send(f"❌ Error applying decay: {e}")
            raise

def create_decay_embed(player, decay_info) -> discord.Embed:
    """Create decay information embed"""
    
    # Determine embed color based on decay status
    if decay_info["will_decay"]:
        color = 0xFF6B6B  # Red - danger
    elif decay_info["days_until_decay"] <= 3:
        color = 0xFFB347  # Orange - warning  
    else:
        color = 0x00FF00  # Green - safe
    
    # Title with player name and tier
    embed = discord.Embed(
        title=f"⏰ Decay Status - {player.name}",
        color=color
    )
    
    # Current status
    embed.add_field(
        name="📊 Current Status",
        value=f"**{player.tier}** • {player.lp}/100 LP\n"
              f"Last active: {format_days_ago(player.last_active)}",
        inline=False
    )
    
    # Decay eligibility 
    if not decay_info["decays"]:
        embed.add_field(
            name="🛡️ Decay Protection",
            value=f"**{player.tier}** tier is protected from decay.\n"
                  f"Only Diamond and Master decay.",
            inline=False
        )
    else:
        # Grace period info
        grace_days = decay_info["grace_days"]
        days_inactive = decay_info["days_inactive"]
        
        if days_inactive < grace_days:
            days_left = grace_days - days_inactive
            embed.add_field(
                name="⏳ Grace Period",
                value=f"**{days_left} days** remaining in {grace_days}-day grace period.\n"
                      f"No decay until grace period expires.",
                inline=False
            )
        else:
            # Will decay or already decaying
            if decay_info["will_decay"]:
                embed.add_field(
                    name="⚠️ Decay Active",
                    value=f"**Will lose {decay_info['decay_amount']} LP** on next decay cycle.\n"
                          f"Decay rate: {decay_info['decay_rate']} LP per day",
                    inline=False
                )
            
            # Days until next decay
            if decay_info["days_until_decay"] > 0:
                embed.add_field(
                    name="📅 Next Decay",
                    value=f"In **{decay_info['days_until_decay']} days**\n"
                          f"Play a match to reset decay timer!",
                    inline=True
                )
    
    # Tier-specific decay rates
    decay_rates = {
        "Master": "10 LP/day (7-day grace)",
        "Diamond": "5 LP/day (14-day grace)", 
        "Platinum": "No decay",
        "Gold": "No decay",
        "Silver": "No decay", 
        "Bronze": "No decay"
    }
    
    embed.add_field(
        name="📋 Decay Rates by Tier",
        value="\n".join([f"**{tier}**: {rate}" for tier, rate in decay_rates.items()]),
        inline=False
    )
    
    # Footer
    embed.set_footer(text="💡 Play a match to reset your decay timer!")
    
    return embed

def format_days_ago(last_active_date) -> str:
    """Format last active date"""
    today = datetime.date.today()
    days = (today - last_active_date).days
    
    if days == 0:
        return "Today"
    elif days == 1:
        return "Yesterday"
    else:
        return f"{days} days ago"