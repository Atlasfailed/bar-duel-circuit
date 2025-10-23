import discord
from discord import app_commands
from typing import Optional, Dict, Any
from ..storage import load_players
from ..scoring import tier_icon_from_score, tier_name_from_score

def _find_by_name(db: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    # exact match first
    if name in db:
        return db[name]
    # case-insensitive fallback
    for k in db.keys():
        if k.lower() == name.lower():
            return db[k]
    return None

def _recent_matches_block(row: Dict[str, Any], limit: int = 5) -> str:
    matches = list(reversed(row.get("matches", [])[-limit:]))  # newest first
    if not matches:
        return "_No recorded matches yet._"
    lines = []
    for m in matches[:limit]:
        kind = "✅" if m.get("type") == "bo3_win" else "❌"
        opp = m.get("opp", "?")
        ts = m.get("ts", "") or ""
        gain = m.get("gain", None)
        gain_part = f" +{gain:.1f}" if isinstance(gain, (int, float)) else ""
        ids = ", ".join(m.get("ids", []))
        lines.append(f"{kind} {ts[:19]} vs **{opp}**{gain_part}  •  `{ids}`")
    return "\n".join(lines)

def register(tree: app_commands.CommandTree, sync_guild):
    kwargs = {"name": "profile", "description": "Show a player's event profile (points, W/L, recent matches)"}
    if sync_guild is not None:
        kwargs["guild"] = sync_guild

    @tree.command(**kwargs)
    @app_commands.describe(player="Player name (exact in BAR replays)")
    async def profile(interaction: discord.Interaction, player: str):
        await interaction.response.defer(ephemeral=True)
        db = load_players()
        row = _find_by_name(db, player)
        if not row:
            return await interaction.followup.send(f"❌ No profile found for **{player}**.", ephemeral=True)

        points = float(row.get("score", 0.0))
        wins   = int(row.get("wins", 0))
        losses = int(row.get("losses", 0))
        best_mu = row.get("best_defeated_mu")
        icon = tier_icon_from_score(points)
        tier = tier_name_from_score(points)

        emb = discord.Embed(
            title=f"{icon} {row['player']} — {points:.1f} pts",
            description=f"**Tier:** {tier}\n**Record:** {wins}/{losses}\n**Best win μ:** {best_mu:.1f}" if isinstance(best_mu,(int,float)) else f"**Tier:** {tier}\n**Record:** {wins}/{losses}",
            color=0x00ff00
        )
        emb.add_field(name="Recent Matches", value=_recent_matches_block(row), inline=False)
        await interaction.followup.send(embed=emb, ephemeral=True)