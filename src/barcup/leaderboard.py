import aiohttp, math, time, discord
from typing import Any, Dict, List, Optional
from .config import (
    LEADERBOARD_URL, LEADERBOARD_LOCAL, CACHE_TTL,
    LEADERBOARD_CHANNEL_ID, LEADERBOARD_MESSAGE_ID
)
from .storage import load_players, export_leaderboard_local
from .scoring import tier_icon_from_score, tier_name_from_score

_CACHE: Dict[str, Any] = {"data": None, "ts": 0}

def compute_rows_from_local_db() -> List[Dict[str, Any]]:
    db = load_players()
    rows: List[Dict[str, Any]] = []
    for name, row in db.items():
        points = float(row.get("score", 0.0))
        wins   = int(row.get("wins", 0))
        losses = int(row.get("losses", 0))
        best_mu = row.get("best_defeated_mu")
        rows.append({
            "player": name,
            "points": points,
            "wins": wins,
            "losses": losses,
            "sos": 0.0,
            "tier": tier_name_from_score(points),
            "icon": tier_icon_from_score(points),
        })
    rows.sort(key=lambda r: (r["points"], r["wins"]), reverse=True)
    return rows

async def load_leaderboard_rows() -> List[Dict[str, Any]]:
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < CACHE_TTL:
        return _CACHE["data"]

    if LEADERBOARD_URL:
        async with aiohttp.ClientSession() as s:
            async with s.get(LEADERBOARD_URL, timeout=10) as r:
                if r.status != 200:
                    raise RuntimeError(f"Failed to fetch leaderboard (HTTP {r.status})")
                # GitHub raw URLs return text/plain, so ignore content type
                rows = await r.json(content_type=None)
    else:
        rows = compute_rows_from_local_db()

    rows = sorted(rows, key=lambda x: (x.get("points", 0), x.get("wins", 0)), reverse=True)
    _CACHE["data"] = rows
    _CACHE["ts"] = now
    return rows

def podium_lines(rows: List[Dict[str, Any]]) -> List[str]:
    medals = ["🥇", "🥈", "🥉"]
    out = []
    for i, row in enumerate(rows[:3]):
        icon = row.get("icon", "")
        out.append(f"{medals[i]} {icon} **{row['player']}** — {row.get('points',0):.1f} pts  ·  W/L {row.get('wins',0)}/{row.get('losses',0)}  ·  {row.get('tier','')}")
    return out

def rank_line(idx: int, row: Dict[str, Any]) -> str:
    icon = row.get("icon", "")
    return f"**{idx+1:>2}.** {icon} **{row['player']}** — {row.get('points',0):.1f} pts | W/L {row.get('wins',0)}/{row.get('losses',0)} | {row.get('tier','')}"

def slice_pages(rows: List[Dict[str, Any]], page: int, page_size: int) -> List[Dict[str, Any]]:
    start = page * page_size
    end = start + page_size
    return rows[start:end]

def make_pages(rows: List[Dict[str, Any]], tier: Optional[str]) -> List[discord.Embed]:
    filtered = [r for r in rows if (not tier or str(r.get("tier","")).lower() == tier.lower())]
    if not filtered:
        embed = discord.Embed(title="Leaderboard", description=f"No entries for tier: {tier}" if tier else "No entries.")
        return [embed]

    # page 0
    top10 = filtered[:10]
    podium = podium_lines(filtered)
    rest = [rank_line(i, r) for i, r in enumerate(top10[3:], start=3)]
    desc = ""
    if podium: desc += "\n".join(podium) + "\n\n"
    if rest:   desc += "\n".join(rest)
    title = f"Leaderboard ({tier})" if tier else "Leaderboard"
    p0 = discord.Embed(title=title, description=desc)
    p0.set_footer(text=f"Total players: {len(filtered)}")

    pages = [p0]

    # additional pages
    page_size = 15
    remaining = filtered[10:]
    total_pages = math.ceil(len(remaining) / page_size)
    for pi in range(total_pages):
        chunk = slice_pages(remaining, pi, page_size)
        lines = [rank_line(i + 10, r) for i, r in enumerate(chunk)]
        emb = discord.Embed(title=title, description="\n".join(lines))
        emb.set_footer(text=f"Page {pi+2}/{total_pages+1} • Total players: {len(filtered)}")
        pages.append(emb)
    return pages

async def update_persistent_leaderboard(client: discord.Client):
    if not LEADERBOARD_CHANNEL_ID:
        return
    try:
        channel_id = int(LEADERBOARD_CHANNEL_ID)
        channel = client.get_channel(channel_id)
        if not channel:
            print(f"⚠️ Leaderboard channel {channel_id} not found")
            return

        # Force local DB → rows for the persistent message
        rows = compute_rows_from_local_db()
        export_leaderboard_local(rows)

        embed = create_persistent_embed(rows)

        mid = int(LEADERBOARD_MESSAGE_ID) if LEADERBOARD_MESSAGE_ID else None
        if mid:
            try:
                msg = await channel.fetch_message(mid)
                await msg.edit(embed=embed)
                print(f"✅ Updated persistent leaderboard message {mid}")
                return
            except discord.NotFound:
                print(f"⚠️ Message {mid} not found, creating new one")

        msg = await channel.send(embed=embed)
        print(f"✅ Created new persistent leaderboard message {msg.id}")
        print(f"💡 Add this to your .env: LEADERBOARD_MESSAGE_ID={msg.id}")

    except Exception as e:
        print(f"❌ Error updating persistent leaderboard: {type(e).__name__}: {e}")

def create_persistent_embed(rows: List[Dict[str, Any]]) -> discord.Embed:
    if not rows:
        return discord.Embed(
            title="🏆 League Leaderboard",
            description="No players yet. Submit your Bo3 matches to get started!",
            color=0x00ff00
        )
    top = rows[:10]
    pods = podium_lines(top)
    rest = [rank_line(i - 1, r) for i, r in enumerate(top[3:], start=4)]
    desc = "\n".join([*pods, "", *rest]) if rest else "\n".join(pods)

    emb = discord.Embed(title="🏆 League Leaderboard", description=desc, color=0x00ff00)
    total_players = len(rows)
    total_matches = sum(r.get('wins', 0) + r.get('losses', 0) for r in rows) // 2
    emb.set_footer(text=f"📊 {total_players} players • {total_matches} matches • Updated: {discord.utils.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")

    tiers: Dict[str, int] = {}
    for r in rows:
        t = r.get('tier', 'Unknown')
        tiers[t] = tiers.get(t, 0) + 1
    if len(tiers) > 1:
        tier_text = " • ".join([f"{t}: {c}" for t, c in sorted(tiers.items())])
        emb.add_field(name="📊 Tier Distribution", value=tier_text, inline=False)
    return emb

def parse_league_channel_ids(raw: str) -> dict[str, int]:
    out: dict[str, int] = {}
    if not raw:
        return out
    for pair in raw.split(","):
        if ":" in pair:
            t, cid = pair.split(":", 1)
            try:
                out[t.strip()] = int(cid.strip())
            except ValueError:
                pass
    return out

async def post_or_update_league_channel(client: discord.Client, tier: str, channel_id: int):
    try:
        channel = client.get_channel(channel_id)
        if not channel:
            print(f"⚠️ League channel {channel_id} not found for tier {tier}")
            return

        rows = await load_leaderboard_rows()
        filtered = [r for r in rows if str(r.get("tier", "")).lower() == tier.lower()]
        if not filtered:
            return

        embed = create_league_tier_embed(tier, filtered)

        async for message in channel.history(limit=100):
            if message.author == client.user and message.embeds:
                if message.embeds[0].title and f"{tier} League Leaderboard" in message.embeds[0].title:
                    await message.edit(embed=embed)
                    print(f"✅ Updated {tier} league leaderboard in channel {channel_id}")
                    return
        await channel.send(embed=embed)
        print(f"✅ Posted new {tier} league leaderboard in channel {channel_id}")

    except Exception as e:
        print(f"❌ Error posting/updating {tier} league channel {channel_id}: {type(e).__name__}: {e}")

def tier_color(tier: str) -> int:
    colors = {
        "Bronze": 0xcd7f32, "Silver": 0xc0c0c0, "Gold": 0xffd700,
        "Platinum": 0xe5e4e2, "Diamond": 0xb9f2ff,
    }
    return colors.get(tier, 0x00ff00)

def create_league_tier_embed(tier: str, rows: List[Dict[str, Any]]) -> discord.Embed:
    top = rows[:10]
    parts: List[str] = []
    if len(top) >= 3:
        parts.extend(podium_lines(top)); parts.append("")
    start_idx = 3 if len(top) >= 3 else 0
    for i, r in enumerate(top[start_idx:], start=start_idx + 1):
        parts.append(rank_line(i - 1, r))
    desc = "\n".join(parts) if parts else f"No {tier} players yet!"
    embed = discord.Embed(title=f"🏆 {tier} League Leaderboard", description=desc, color=tier_color(tier))
    total_players = len(rows)
    total_matches = sum(r.get('wins', 0) + r.get('losses', 0) for r in rows) // 2
    embed.set_footer(text=f"📊 {total_players} players • {total_matches} matches • Updated: {discord.utils.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    return embed