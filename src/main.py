# ── Simple /submit: comma-separated replays, Bo3 validation, dedupe ────────────
import os, json, re, aiohttp, asyncio, base64, urllib.parse, time, math
from datetime import timedelta, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from discord import app_commands
import discord
from dotenv import load_dotenv

# Import new ranking system commands
from barcup.commands import leaderboard_new, profile_new, decay_new

load_dotenv()

REPLAY_URL_RE = re.compile(r"https?://api\.bar-rts\.com/replays/([A-Za-z0-9]+)$")
SUBMISSION_INDEX_PATH = os.getenv("SUBMISSION_INDEX_PATH", "data/submissions_index.json")

# Leaderboard configuration
LEADERBOARD_URL = os.getenv("LEADERBOARD_URL", "").strip()  # e.g. https://raw.githubusercontent.com/you/repo/main/public/data/leaderboard.json
LEADERBOARD_LOCAL = os.getenv("LEADERBOARD_LOCAL", "public/data/leaderboard.json")

# Persistent leaderboard configuration
LEADERBOARD_CHANNEL_ID = os.getenv("LEADERBOARD_CHANNEL_ID", "").strip()
LEADERBOARD_MESSAGE_ID = os.getenv("LEADERBOARD_MESSAGE_ID", "").strip()

# Tournament / submission configuration (customize per event)
# TEAM_SIZE: number of players per team (1 = duel). Default 1.
TEAM_SIZE = int(os.getenv("TEAM_SIZE", "1"))
# Maximum replay age (days). Replays older than this will be rejected. Default 30 days.
MAX_REPLAY_AGE_DAYS = int(os.getenv("MAX_REPLAY_AGE_DAYS", "30"))
# Maximum allowed time between replays in the same submission (seconds). Default 7 days.
MAX_TIME_BETWEEN_REPLAYS_SEC = int(os.getenv("MAX_TIME_BETWEEN_REPLAYS_SEC", str(7*24*3600)))

# League channels configuration (preferred)
# Format example: "Bronze:123456789012345678,Silver:234567890123456789"
LEAGUE_CHANNEL_IDS = os.getenv("LEAGUE_CHANNEL_IDS", "").strip()
# Backwards-compatible: original threads channel + ids (kept for legacy behavior)
LEAGUE_THREADS_CHANNEL_ID = os.getenv("LEAGUE_THREADS_CHANNEL_ID", "").strip()
LEAGUE_THREAD_IDS = os.getenv("LEAGUE_THREAD_IDS", "").strip()  # Format: Bronze:1234567890,Silver:2345678901

# Simple in-memory cache to avoid hitting GitHub every time
_LEADERBOARD_CACHE: Dict[str, Any] = {"data": None, "ts": 0}
_CACHE_TTL = 30  # seconds

# Ensure index folder exists
os.makedirs(os.path.dirname(SUBMISSION_INDEX_PATH) or ".", exist_ok=True)

class SubmissionIndex:
    """File-backed set of replay IDs to prevent duplicate submissions across time."""
    def __init__(self, path: str):
        self.path = path
        self.ids = set()  # type: set[str]
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self.ids = set(map(str, data))
        except FileNotFoundError:
            self.ids = set()
        except Exception:
            # Corrupt? Start fresh (or you can raise)
            self.ids = set()

    def contains_any(self, ids: List[str]) -> List[str]:
        return [i for i in ids if i in self.ids]

    def add_many(self, ids: List[str]):
        self.ids.update(ids)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(self.ids), f, indent=2)
        os.replace(tmp, self.path)

INDEX = SubmissionIndex(SUBMISSION_INDEX_PATH)

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
_guild_id_env = os.getenv("GUILD_ID")
SYNC_GUILD: Optional[discord.Object] = None
if _guild_id_env:
    try:
        SYNC_GUILD = discord.Object(id=int(_guild_id_env))
    except (TypeError, ValueError):
        SYNC_GUILD = None

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

_command_kwargs: Dict[str, Any] = {
    "name": "submit",
    "description": "Submit comma-separated BAR Duel Circuit replay links for a Bo3",
}
if SYNC_GUILD is not None:
    _command_kwargs["guild"] = SYNC_GUILD
_tree_synced = False

def _parse_float_in_brackets(s: Optional[str]) -> Optional[float]:
    try:
        return float((s or "").strip("[]"))
    except Exception:
        return None

async def _fetch_replay_json(session: aiohttp.ClientSession, url: str) -> Dict[str, Any]:
    m = REPLAY_URL_RE.match(url.strip())
    if not m:
        raise ValueError(f"Invalid replay URL: {url}")
    async with session.get(url, timeout=12) as r:
        if r.status != 200:
            raise RuntimeError(f"Fetch failed ({r.status}) for {url}")
        return await r.json()

def _extract_duel_players(allyteams: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    players: List[Dict[str, Any]] = []
    winner_name: Optional[str] = None
    for at in (allyteams or []):
        plist = at.get("Players") or []
        if not plist:
            continue
        p = plist[0]
        players.append({
            "id": p.get("id"),
            "playerId": p.get("playerId"),
            "name": p.get("name"),
            "countryCode": p.get("countryCode"),
            "rank": p.get("rank"),
            "skillUncertainty": p.get("skillUncertainty"),
            "skill": _parse_float_in_brackets(p.get("skill")),
        })
        if at.get("winningTeam") is True:
            winner_name = p.get("name")
    return players, winner_name

def _validate_and_extract(rj: Dict[str, Any]) -> Dict[str, Any]:
    host = rj.get("hostSettings", {}) or {}
    preset = rj.get("preset")
    if preset != "duel":
        raise ValueError(f"preset={preset} (expected 'duel')")

    # Count actual players from AllyTeams (ignore spectators)
    allyteams = rj.get("AllyTeams", []) or []
    players: List[Dict[str, Any]] = []
    winner_name: Optional[str] = None

    for at in allyteams:
        plist = at.get("Players") or []
        if plist:
            p = plist[0]  # duel: 1 per team
            players.append({
                "id": p.get("id"),
                "playerId": p.get("playerId"),
                "name": p.get("name"),
                "countryCode": p.get("countryCode"),
                "rank": p.get("rank"),
                "skillUncertainty": p.get("skillUncertainty"),
                "skill": _parse_float_in_brackets(p.get("skill")),
            })
            if at.get("winningTeam") is True:
                winner_name = p.get("name")

    if len(players) != 2:
        raise ValueError(f"Expected exactly 2 players in AllyTeams; found {len(players)}")

    # Optional: reject bot games
    if rj.get("hasBots"):
        raise ValueError("Game has bots; only human 1v1 duels are allowed.")

    # Non-fatal note if hostSettings.numplayers counts spectators
    numplayers_raw = str(host.get("numplayers"))
    if numplayers_raw and numplayers_raw != "2":
        # Don’t raise, just keep a note if you want to log/attach this later
        pass

    mapname = host.get("mapname") or rj.get("Map", {}).get("scriptName") or "Unknown"
    duration_ms = int(rj.get("durationMs") or 0)
    duration_str = str(timedelta(milliseconds=duration_ms)) if duration_ms else "Unknown"

    # Order players deterministically
    players = sorted(players, key=lambda p: (p.get("playerId", 9999), p.get("name") or ""))

    return {
        "id": rj.get("id"),
        "mapname": mapname,
        "preset": preset,
        "duration_s": duration_ms // 1000 if duration_ms else None,
        "duration_str": duration_str,
        "players": players,
        "winner": winner_name,
        "verified_ranked": bool(rj.get("gameEndedNormally")) and (rj.get("gameSettings", {}) or {}).get("ranked_game") == "1",
        "replay_url": f"https://api.bar-rts.com/replays/{rj.get('id')}",
        "startTime": rj.get("startTime"),
        # Optional diagnostics:
        "diagnostics": {
            "host_numplayers": numplayers_raw,
            "hasBots": bool(rj.get("hasBots")),
            "spectators": len(rj.get("Spectators") or []),
        },
    }

def _same_duel_pair(records: List[Dict[str, Any]]) -> Tuple[bool, str, str]:
    pairs = []
    for rec in records:
        names = sorted([rec["players"][0]["name"], rec["players"][1]["name"]])
        pairs.append(tuple(names))
    base = pairs[0]
    for p in pairs[1:]:
        if p != base:
            return False, "", ""
    return True, base[0], base[1]

def _bo3_result(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    wins: Dict[str, int] = {}
    for rec in records:
        w = rec.get("winner")
        if w:
            wins[w] = wins.get(w, 0) + 1
    total = len(records)
    valid_count = total in (2, 3)
    series_winner = next((n for n, c in wins.items() if c >= 2), None)
    return {
        "total_games": total,
        "wins": wins,
        "valid_best_of_3": bool(valid_count and series_winner is not None),
        "series_winner": series_winner,
    }

def _extract_ids_from_urls(urls: List[str]) -> List[str]:
    ids = []
    for u in urls:
        m = REPLAY_URL_RE.match(u.strip())
        if not m:
            raise ValueError(f"Invalid replay URL: {u}")
        ids.append(m.group(1))
    return ids

async def create_submission_pr(
    session: aiohttp.ClientSession,
    series_payload: dict,
    ids: list[str],
) -> str:
    """
    Creates a PR with a single JSON file containing the series payload.
    Returns the PR html_url on success.
    """
    GH_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
    REPO = os.getenv("GITHUB_REPO", "").strip()          # "owner/name"
    BASE = os.getenv("GITHUB_BASE_BRANCH", "main").strip()

    if not GH_TOKEN or not REPO:
        raise RuntimeError("Missing GITHUB_TOKEN or GITHUB_REPO env vars")

    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bar-cup-bot",
    }

    owner, name = REPO.split("/", 1)
    api = "https://api.github.com"

    # 1) get base branch SHA
    async with session.get(f"{api}/repos/{owner}/{name}/git/ref/heads/{BASE}", headers=headers, timeout=12) as r:
        if r.status != 200:
            raise RuntimeError(f"GitHub: cannot read base branch {BASE} (HTTP {r.status})")
        ref_data = await r.json()
    base_sha = ref_data["object"]["sha"]

    # 2) create a new branch
    ts = int(time.time())
    pA, pB = series_payload["players"]
    safe_pA = re.sub(r"[^A-Za-z0-9_\-]+", "-", pA)[:24] or "pA"
    safe_pB = re.sub(r"[^A-Za-z0-9_\-]+", "-", pB)[:24] or "pB"
    branch_name = f"submissions/bo3-{ts}-{safe_pA}-vs-{safe_pB}"

    payload_ref = {"ref": f"refs/heads/{branch_name}", "sha": base_sha}
    async with session.post(f"{api}/repos/{owner}/{name}/git/refs", headers=headers, json=payload_ref, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot create branch ({r.status}): {text}")

    # 3) commit file via contents API
    ids_part = "-".join(ids)
    path = f"submissions/bo3/{ts}_{safe_pA}_vs_{safe_pB}_{ids_part}.json"
    content_b64 = base64.b64encode(json.dumps(series_payload, indent=2, ensure_ascii=False).encode("utf-8")).decode("ascii")
    put_body = {
        "message": f"Add Bo3: {pA} vs {pB} ({ids_part})",
        "content": content_b64,
        "branch": branch_name,
    }
    # URL-encode path segments
    enc_path = "/".join(urllib.parse.quote(p) for p in path.split("/"))
    async with session.put(f"{api}/repos/{owner}/{name}/contents/{enc_path}", headers=headers, json=put_body, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot add file ({r.status}): {text}")

    # 4) open PR
    pr_body = {
        "title": f"Bo3: {pA} vs {pB} – {ids_part}",
        "head": branch_name,
        "base": BASE,
        "body": "Automated submission from Discord bot.\n\nThis PR adds a normalized Bo3 JSON record.",
    }
    async with session.post(f"{api}/repos/{owner}/{name}/pulls", headers=headers, json=pr_body, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot open PR ({r.status}): {text}")
        pr_data = await r.json()
    return pr_data.get("html_url", "<no url>")

@client.event
async def on_ready():
    global _tree_synced
    if not _tree_synced:
        # Register new ranking system commands
        leaderboard_new.register_new(tree, client, SYNC_GUILD)
        profile_new.register_new(tree, client, SYNC_GUILD) 
        decay_new.register_new(tree, client, SYNC_GUILD)
        
        if SYNC_GUILD is not None:
            await tree.sync(guild=SYNC_GUILD)
        else:
            await tree.sync()
        _tree_synced = True
    user = client.user
    if user is not None:
        print(f"Logged in as {user} (ID: {user.id})")
    else:
        print("Logged in, but no user information available.")


@tree.command(**_command_kwargs)
@app_commands.describe(
    replays="Comma-separated replay URLs (e.g. https://api.bar-rts.com/replays/AAA, https://.../BBB, https://.../CCC)"
)
async def submit(interaction: discord.Interaction, replays: str):
    await interaction.response.defer(ephemeral=True)

    # 1) Parse and normalize URLs
    urls = [u.strip() for u in replays.split(",") if u.strip()]
    if len(urls) < 2:
        return await interaction.followup.send("❌ Provide at least **two** replay links for a Bo3.", ephemeral=True)
    if len(urls) > 3:
        return await interaction.followup.send("❌ Maximum **three** replays for a Bo3.", ephemeral=True)

    # 2) Check uniqueness within the submission (by ID)
    try:
        ids = _extract_ids_from_urls(urls)
    except ValueError as ve:
        return await interaction.followup.send(f"❌ {ve}", ephemeral=True)

    # Intra-submission duplicates?
    dup_within = [i for i in ids if ids.count(i) > 1]
    if dup_within:
        dup_set = sorted(set(dup_within))
        return await interaction.followup.send(
            f"❌ Duplicate replay IDs **within** this submission: `{', '.join(dup_set)}`.",
            ephemeral=True
        )

    # 3) Check against previous submissions (file-backed index)
    dup_before = INDEX.contains_any(ids)
    if dup_before:
        return await interaction.followup.send(
            f"❌ These replay IDs were already submitted before: `{', '.join(sorted(dup_before))}`.",
            ephemeral=True
        )

    # 4) Fetch & validate each replay
    try:
        async with aiohttp.ClientSession() as session:
            jsons = await asyncio.gather(*[_fetch_replay_json(session, u) for u in urls])
            records = [_validate_and_extract(rj) for rj in jsons]
    except ValueError as ve:
        return await interaction.followup.send(f"❌ Validation error: {ve}", ephemeral=True)
    except asyncio.TimeoutError:
        return await interaction.followup.send("❌ Timeout while fetching one of the replays.", ephemeral=True)
    except Exception as e:
        return await interaction.followup.send(f"❌ Error: {type(e).__name__}: {e}", ephemeral=True)

    # 5) Ensure same two players across all matches
    same, pA, pB = _same_duel_pair(records)
    if not same:
        return await interaction.followup.send("❌ Replays do not feature the **same two players** in all games.", ephemeral=True)

    # Additional configurable checks: team size and replay age/time-window
    # Ensure configured team size matches players seen
    expected_players = TEAM_SIZE * 2
    # compute unique player names across the records
    player_names = set()
    for rec in records:
        for p in rec.get("players", []):
            if p.get("name"):
                player_names.add(p.get("name"))
    if len(player_names) != expected_players:
        return await interaction.followup.send(
            f"❌ Submission expects {expected_players} unique players (TEAM_SIZE={TEAM_SIZE}), but found {len(player_names)}.",
            ephemeral=True
        )

    # Check replay age and time window between replays
    now = datetime.now(timezone.utc)
    start_times = []
    for rec in records:
        st = rec.get("startTime")
        if st:
            try:
                # Parse ISO8601-ish strings; fallback to None
                dt = datetime.fromisoformat(st.replace("Z", "+00:00"))
                start_times.append(dt)
            except Exception:
                # Unknown start time format; allow but warn in diagnostics
                pass

    # Age check
    for dt in start_times:
        age_days = (now - dt).total_seconds() / 86400.0
        if age_days > MAX_REPLAY_AGE_DAYS:
            return await interaction.followup.send(
                f"❌ One or more replays are older than {MAX_REPLAY_AGE_DAYS} days and are rejected.", ephemeral=True
            )

    # Time-between check
    if start_times:
        max_dt = max(start_times)
        min_dt = min(start_times)
        delta_sec = (max_dt - min_dt).total_seconds()
        if delta_sec > MAX_TIME_BETWEEN_REPLAYS_SEC:
            return await interaction.followup.send(
                f"❌ Replays are more than {MAX_TIME_BETWEEN_REPLAYS_SEC} seconds apart ({int(delta_sec)}s); they must be within the allowed window.",
                ephemeral=True
            )

    # 6) Bo3 logic
    result = _bo3_result(records)
    if not result["valid_best_of_3"]:
        return await interaction.followup.send(
            "❌ Not a valid Best-of-3 (need 2–3 games and a player with ≥ 2 wins).",
            ephemeral=True
        )

    # 7) Update the index (persist dedupe first so replays can't be reused if PR fails/retries later)
    INDEX.add_many(ids)

    # build series payload
    series_payload = {
        "type": "best_of_3",
        "players": [pA, pB],
        "matches": records,
        "result": {
            "total_games": result["total_games"],
            "wins": result["wins"],
            "series_winner": result["series_winner"],
            "valid_best_of_3": True,
        },
        "created_by": interaction.user.name,
        "created_at": discord.utils.utcnow().isoformat(),
    }

    # open GitHub PR
    pr_url: str
    try:
        async with aiohttp.ClientSession() as gh:
            pr_url = await create_submission_pr(gh, series_payload, ids)
    except Exception as e:
        pr_url = f"(PR failed: {type(e).__name__}: {e})"

    # 8) Reply summary
    lines = [
        "✅ **Best-of-3 Submitted & Validated**",
        f"• Players: **{pA}** vs **{pB}**",
        f"• Games: {result['total_games']}  |  Wins: {result['wins']}",
        f"• Series Winner: **{result['series_winner']}**",
        "",
        "**Matches:**",
    ]
    for i, rec in enumerate(records, start=1):
        lines.append(
            f"  {i}. `{rec['id']}` | Map: **{rec['mapname']}** | Duration: {rec['duration_str']} | Winner: **{rec['winner']}**"
        )

    lines.append("")
    lines.append(f"**Submission PR:** {pr_url}")
    await interaction.followup.send("\n".join(lines), ephemeral=True)
    
    # Auto-update persistent leaderboard after successful submission
    try:
        await update_persistent_leaderboard()
    except Exception as e:
        # Don't fail the submission if leaderboard update fails
        print(f"⚠️ Failed to update persistent leaderboard: {type(e).__name__}: {e}")
    
    # Auto-update league threads for the tiers involved in this match
    try:
        # Get tiers from the match participants
        for record in records:
            for player in record.get("players", []):
                player_name = player.get("name")
                # Find this player's tier from leaderboard data
                leaderboard_data = await load_leaderboard()
                for lb_entry in leaderboard_data:
                    if lb_entry.get("player") == player_name:
                        tier = lb_entry.get("tier")
                        if tier:
                            await update_league_thread_leaderboard(tier)
                        break
    except Exception as e:
        print(f"⚠️ Failed to update league threads: {type(e).__name__}: {e}")


# ── /leaderboard (embeds + pagination, optional tier filter) ───────────────────

async def load_leaderboard() -> List[Dict[str, Any]]:
    import time
    now = time.time()
    if _LEADERBOARD_CACHE["data"] is not None and now - _LEADERBOARD_CACHE["ts"] < _CACHE_TTL:
        return _LEADERBOARD_CACHE["data"]

    data: List[Dict[str, Any]] = []
    # Prefer URL if provided
    if LEADERBOARD_URL:
        async with aiohttp.ClientSession() as s:
            async with s.get(LEADERBOARD_URL, timeout=10) as r:
                if r.status != 200:
                    raise RuntimeError(f"Failed to fetch leaderboard (HTTP {r.status})")
                data = await r.json()
    else:
        with open(LEADERBOARD_LOCAL, "r", encoding="utf-8") as f:
            data = json.load(f)

    # Ensure consistent sort: points desc, SoS desc, wins desc
    data = sorted(data, key=lambda x: (x.get("points", 0), x.get("sos", 0), x.get("wins", 0)), reverse=True)
    _LEADERBOARD_CACHE["data"] = data
    _LEADERBOARD_CACHE["ts"] = now
    return data

def _podium_lines(rows: List[Dict[str, Any]]) -> List[str]:
    medals = ["🥇", "🥈", "🥉"]
    out = []
    for i, row in enumerate(rows[:3]):
        out.append(f"{medals[i]} **{row['player']}** — {row.get('points',0)} pts  ·  W/L {row.get('wins',0)}/{row.get('losses',0)}  ·  SoS {row.get('sos',0):.2f}  ·  {row.get('tier','')}")
    return out

def _rank_line(idx: int, row: Dict[str, Any]) -> str:
    # idx is 0-based; display rank is idx+1
    return f"**{idx+1:>2}.** {row['player']} — {row.get('points',0)} pts | W/L {row.get('wins',0)}/{row.get('losses',0)} | SoS {row.get('sos',0):.2f} | {row.get('tier','')}"

def _slice_pages(rows: List[Dict[str, Any]], page: int, page_size: int) -> List[Dict[str, Any]]:
    start = page * page_size
    end = start + page_size
    return rows[start:end]

class LBView(discord.ui.View):
    def __init__(self, pages: List[discord.Embed], *, timeout: int = 120):
        super().__init__(timeout=timeout)
        self.pages = pages
        self.idx = 0
        self.total = len(pages)
        # Disable prev at start
        self.children[0].disabled = True  # type: ignore
        if self.total <= 1:
            self.children[1].disabled = True  # type: ignore

    @discord.ui.button(label="Prev", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.idx <= 0: return
        self.idx -= 1
        # Update buttons
        self.children[0].disabled = (self.idx == 0)             # type: ignore
        self.children[1].disabled = (self.idx == self.total-1)  # type: ignore
        await interaction.response.edit_message(embed=self.pages[self.idx], view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.primary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.idx >= self.total - 1: return
        self.idx += 1
        self.children[0].disabled = (self.idx == 0)             # type: ignore
        self.children[1].disabled = (self.idx == self.total-1)  # type: ignore
        await interaction.response.edit_message(embed=self.pages[self.idx], view=self)

def _make_pages(rows: List[Dict[str, Any]], tier: Optional[str]) -> List[discord.Embed]:
    filtered = [r for r in rows if (not tier or str(r.get("tier","")).lower() == tier.lower())]
    if not filtered:
        embed = discord.Embed(title="BAR Duel Circuit Leaderboard", description=f"No entries for tier: {tier}" if tier else "No entries.")
        return [embed]

    # page 0: podium + top-10
    top10 = filtered[:10]
    podium = _podium_lines(filtered)
    rest = [ _rank_line(i, r) for i, r in enumerate(top10[3:], start=3) ]
    desc = ""
    if podium: desc += "\n".join(podium) + "\n\n"
    if rest:   desc += "\n".join(rest)
    title = f"BAR Duel Circuit Leaderboard ({tier})" if tier else "BAR Duel Circuit Leaderboard"
    p0 = discord.Embed(title=title, description=desc)
    p0.set_footer(text=f"Total players: {len(filtered)}")

    pages = [p0]

    # additional pages: 15 per page starting from rank 11
    page_size = 15
    remaining = filtered[10:]
    total_pages = math.ceil(len(remaining) / page_size)
    for pi in range(total_pages):
        chunk = _slice_pages(remaining, pi, page_size)
        lines = [ _rank_line(i+10, r) for i, r in enumerate(chunk) ]
        emb = discord.Embed(title=title, description="\n".join(lines))
        emb.set_footer(text=f"Page {pi+2}/{total_pages+1} • Total players: {len(filtered)}")
        pages.append(emb)
    return pages

_leaderboard_command_kwargs: Dict[str, Any] = {
    "name": "leaderboard",
    "description": "Show the BAR Duel Circuit leaderboard (with pagination)",
}
if SYNC_GUILD is not None:
    _leaderboard_command_kwargs["guild"] = SYNC_GUILD

@tree.command(**_leaderboard_command_kwargs)
@app_commands.describe(
    tier="Optional tier filter (e.g. Bronze, Silver, Gold, Platinum, Diamond)",
    public="Set true to post publicly; default shows only to you"
)
async def leaderboard(interaction: discord.Interaction, tier: Optional[str] = None, public: Optional[bool] = False):
    await interaction.response.defer(ephemeral=not public)
    try:
        rows = await load_leaderboard()
    except Exception as e:
        return await interaction.followup.send(f"❌ Could not load leaderboard: {type(e).__name__}: {e}", ephemeral=not public)

    pages = _make_pages(rows, tier)
    view = LBView(pages)
    await interaction.followup.send(embed=pages[0], view=view, ephemeral=not public)


# ── Persistent Leaderboard (auto-updating message) ─────────────────────────

async def update_persistent_leaderboard():
    """Updates the persistent leaderboard message in the designated channel."""
    if not LEADERBOARD_CHANNEL_ID:
        return  # No channel configured
    
    try:
        channel_id = int(LEADERBOARD_CHANNEL_ID)
        channel = client.get_channel(channel_id)
        if not channel:
            print(f"⚠️ Leaderboard channel {channel_id} not found")
            return
        
        # Load leaderboard data
        rows = await load_leaderboard()
        pages = _make_pages(rows, None)  # Full leaderboard, no tier filter
        
        # Create a comprehensive embed for the persistent view
        embed = _create_persistent_embed(rows)
        
        # Check if we should edit existing message or create new one
        message_id = int(LEADERBOARD_MESSAGE_ID) if LEADERBOARD_MESSAGE_ID else None
        
        if message_id:
            try:
                # Try to edit existing message
                message = await channel.fetch_message(message_id)
                await message.edit(embed=embed)
                print(f"✅ Updated persistent leaderboard message {message_id}")
                return
            except discord.NotFound:
                print(f"⚠️ Message {message_id} not found, creating new one")
            except discord.HTTPException as e:
                print(f"⚠️ Failed to edit message {message_id}: {e}")
        
        # Create new message
        message = await channel.send(embed=embed)
        print(f"✅ Created new persistent leaderboard message {message.id}")
        print(f"💡 Add this to your .env: LEADERBOARD_MESSAGE_ID={message.id}")
        
    except Exception as e:
        print(f"❌ Error updating persistent leaderboard: {type(e).__name__}: {e}")

def _create_persistent_embed(rows: List[Dict[str, Any]]) -> discord.Embed:
    """Creates a comprehensive embed for the persistent leaderboard."""
    if not rows:
        return discord.Embed(
            title="🏆 BAR Duel Circuit Leaderboard", 
            description="No players yet. Submit your Bo3 matches to get started!",
            color=0x00ff00
        )
    
    # Top 10 players for the persistent view
    top_players = rows[:10]
    
    # Podium
    podium_lines = _podium_lines(top_players)
    
    # Remaining top 10
    remaining_lines = []
    for i, row in enumerate(top_players[3:], start=4):
        remaining_lines.append(_rank_line(i-1, row))
    
    # Build description
    desc_parts = []
    if podium_lines:
        desc_parts.extend(podium_lines)
        desc_parts.append("")
    
    if remaining_lines:
        desc_parts.extend(remaining_lines)
    
    description = "\n".join(desc_parts)
    
    embed = discord.Embed(
        title="🏆 BAR Duel Circuit Leaderboard",
        description=description,
        color=0x00ff00
    )
    
    # Add stats footer
    total_players = len(rows)
    total_matches = sum(row.get('wins', 0) + row.get('losses', 0) for row in rows) // 2  # Divide by 2 since each match has 2 players
    
    embed.set_footer(text=f"📊 {total_players} players • {total_matches} matches • Updated: {discord.utils.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    # Add tier breakdown if we have tier data
    tiers = {}
    for row in rows:
        tier = row.get('tier', 'Unknown')
        tiers[tier] = tiers.get(tier, 0) + 1
    
    if len(tiers) > 1:
        tier_text = " • ".join([f"{tier}: {count}" for tier, count in sorted(tiers.items())])
        embed.add_field(name="📊 Tier Distribution", value=tier_text, inline=False)
    
    return embed

_update_leaderboard_command_kwargs: Dict[str, Any] = {
    "name": "update_leaderboard", 
    "description": "Manually update the persistent BAR Duel Circuit leaderboard message"
}
if SYNC_GUILD is not None:
    _update_leaderboard_command_kwargs["guild"] = SYNC_GUILD

@tree.command(**_update_leaderboard_command_kwargs)
async def update_leaderboard_command(interaction: discord.Interaction):
    """Manual command to update both the persistent leaderboard and all tier channels."""
    await interaction.response.defer(ephemeral=True)
    
    if not LEADERBOARD_CHANNEL_ID and not LEAGUE_CHANNEL_IDS:
        return await interaction.followup.send("❌ No leaderboard or league channels configured. Set LEADERBOARD_CHANNEL_ID and/or LEAGUE_CHANNEL_IDS in .env", ephemeral=True)
    
    updates = []
    errors = []
    
    # Update main persistent leaderboard
    if LEADERBOARD_CHANNEL_ID:
        try:
            await update_persistent_leaderboard()
            updates.append("✅ Main leaderboard updated")
        except Exception as e:
            errors.append(f"❌ Main leaderboard failed: {type(e).__name__}: {e}")
    
    # Update all tier channels
    chan_map = _parse_league_channel_ids()
    if chan_map:
        for tier, channel_id in chan_map.items():
            try:
                await _post_or_update_league_channel(tier, channel_id)
                updates.append(f"✅ {tier} channel updated")
            except Exception as e:
                errors.append(f"❌ {tier} channel failed: {type(e).__name__}: {e}")
    
    # Prepare response
    response_parts = []
    if updates:
        response_parts.append("\n".join(updates))
    if errors:
        response_parts.append("\n".join(errors))
    
    if not response_parts:
        response = "❌ No updates performed"
    else:
        response = "\n\n".join(response_parts)
    
    await interaction.followup.send(response, ephemeral=True)


# ── League Threads (individual threads per tier/league) ────────────────────────

def _parse_league_thread_ids() -> Dict[str, int]:
    """Parse the LEAGUE_THREAD_IDS env var into a dict."""
    if not LEAGUE_THREAD_IDS:
        return {}
    
    thread_map = {}
    for pair in LEAGUE_THREAD_IDS.split(","):
        if ":" in pair:
            tier, thread_id = pair.split(":", 1)
            try:
                thread_map[tier.strip()] = int(thread_id.strip())
            except ValueError:
                continue
    return thread_map


def _parse_league_channel_ids() -> Dict[str, int]:
    """Parse the LEAGUE_CHANNEL_IDS env var into a dict mapping tier->channel id."""
    if not LEAGUE_CHANNEL_IDS:
        return {}

    chan_map: Dict[str, int] = {}
    for pair in LEAGUE_CHANNEL_IDS.split(","):
        if ":" in pair:
            tier, chan_id = pair.split(":", 1)
            try:
                chan_map[tier.strip()] = int(chan_id.strip())
            except ValueError:
                continue
    return chan_map

async def create_or_get_league_thread(tier: str) -> Optional[discord.Thread]:
    """Create or get the thread for a specific league tier."""
    # Legacy behavior: threads. Prefer channels if configured.
    return None
    
    try:
        channel_id = int(LEAGUE_THREADS_CHANNEL_ID)
        channel = client.get_channel(channel_id)
        if not channel:
            print(f"⚠️ League threads channel {channel_id} not found")
            return None
        
        # Check if we already have a thread ID for this tier
        thread_map = _parse_league_thread_ids()
        if tier in thread_map:
            try:
                thread = channel.get_thread(thread_map[tier])
                if thread:
                    return thread
            except:
                pass
        
        # Create new thread for this tier
        thread_name = f"🏆 {tier} League"
        message = await channel.send(f"Creating {tier} league thread...")
        thread = await message.create_thread(name=thread_name)
        
        # Post initial message in the thread
        initial_embed = discord.Embed(
            title=f"🏆 {tier} League",
            description=f"Welcome to the **{tier}** league! This thread will show all matches and rankings for {tier} tier players.\n\nUse `/leaderboard tier:{tier}` to see current standings.",
            color=_get_tier_color(tier)
        )
        await thread.send(embed=initial_embed)
        
        print(f"✅ Created new {tier} league thread {thread.id}")
        print(f"💡 Add this to your .env LEAGUE_THREAD_IDS: {tier}:{thread.id}")
        
        return thread
        
    except Exception as e:
        print(f"❌ Error creating league thread for {tier}: {type(e).__name__}: {e}")
        return None

def _get_tier_color(tier: str) -> int:
    """Get color for tier embed."""
    colors = {
        "Bronze": 0xcd7f32,
        "Silver": 0xc0c0c0, 
        "Gold": 0xffd700,
        "Platinum": 0xe5e4e2,
        "Diamond": 0xb9f2ff,
    }
    return colors.get(tier, 0x00ff00)

async def update_league_thread_leaderboard(tier: str):
    """Update the leaderboard for a specific league tier.

    Preferred behavior: post/update an embedded message in a configured channel per-tier.
    Falls back to thread-based behavior if LEAGUE_CHANNEL_IDS is not configured but LEAGUE_THREADS_* are.
    """
    # Check for configured channel mapping first
    chan_map = _parse_league_channel_ids()
    if tier in chan_map:
        await _post_or_update_league_channel(tier, chan_map[tier])
        return

    # Fallback to legacy thread behavior
    thread = await create_or_get_league_thread(tier)
    if not thread:
        return
    
    try:
        # Load leaderboard data filtered by tier
        rows = await load_leaderboard()
        filtered_rows = [r for r in rows if str(r.get("tier", "")).lower() == tier.lower()]
        
        if not filtered_rows:
            return
        
        # Create tier-specific embed
        embed = _create_league_thread_embed(tier, filtered_rows)
        
        # Try to find and edit the latest bot message, or send new one
        async for message in thread.history(limit=50):
            if message.author == client.user and message.embeds:
                embed_title = message.embeds[0].title
                if f"{tier} League Leaderboard" in embed_title:
                    await message.edit(embed=embed)
                    print(f"✅ Updated {tier} league thread leaderboard")
                    return
        
        # No existing message found, send new one
        await thread.send(embed=embed)
        print(f"✅ Posted new {tier} league leaderboard")
        
    except Exception as e:
        print(f"❌ Error updating {tier} league thread: {type(e).__name__}: {e}")

def _create_league_thread_embed(tier: str, rows: List[Dict[str, Any]]) -> discord.Embed:
    """Create leaderboard embed for a specific tier."""
    # Top 10 for this tier
    top_players = rows[:10]
    
    # Podium if we have at least 3 players
    desc_parts = []
    if len(top_players) >= 3:
        podium_lines = _podium_lines(top_players)
        desc_parts.extend(podium_lines)
        desc_parts.append("")
    
    # Remaining players
    start_idx = 3 if len(top_players) >= 3 else 0
    remaining_lines = []
    for i, row in enumerate(top_players[start_idx:], start=start_idx+1):
        remaining_lines.append(_rank_line(i-1, row))
    
    if remaining_lines:
        desc_parts.extend(remaining_lines)
    
    description = "\n".join(desc_parts) if desc_parts else f"No {tier} players yet!"
    
    embed = discord.Embed(
        title=f"🏆 {tier} BAR Duel Circuit Leaderboard",
        description=description,
        color=_get_tier_color(tier)
    )
    
    # Stats
    total_players = len(rows)
    total_matches = sum(row.get('wins', 0) + row.get('losses', 0) for row in rows) // 2
    
    embed.set_footer(text=f"📊 {total_players} players • {total_matches} matches • Updated: {discord.utils.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
    
    return embed


async def _post_or_update_league_channel(tier: str, channel_id: int):
    """Post or update the league leaderboard in a static channel (admin-created).

    The function edits the most recent bot message with a matching embed title, or posts a new message.
    """
    try:
        channel = client.get_channel(channel_id)
        if not channel:
            print(f"⚠️ League channel {channel_id} not found for tier {tier}")
            return

        # Load leaderboard data filtered by tier
        rows = await load_leaderboard()
        filtered_rows = [r for r in rows if str(r.get("tier", "")).lower() == tier.lower()]
        if not filtered_rows:
            return

        embed = _create_league_thread_embed(tier, filtered_rows)

        # Try to find the latest bot message in the channel with the same title and update it
        async for message in channel.history(limit=100):
            if message.author == client.user and message.embeds:
                try:
                    if message.embeds[0].title and f"{tier} BAR Duel Circuit Leaderboard" in message.embeds[0].title:
                        await message.edit(embed=embed)
                        print(f"✅ Updated {tier} league leaderboard in channel {channel_id}")
                        return
                except Exception:
                    continue

        # No existing message found; send a new one
        await channel.send(embed=embed)
        print(f"✅ Posted new {tier} league leaderboard in channel {channel_id}")

    except Exception as e:
        print(f"❌ Error posting/updating {tier} league channel {channel_id}: {type(e).__name__}: {e}")

_create_league_threads_command_kwargs: Dict[str, Any] = {
    "name": "create_league_threads",
    "description": "Create individual threads for each league tier"
}
if SYNC_GUILD is not None:
    _create_league_threads_command_kwargs["guild"] = SYNC_GUILD

@tree.command(**_create_league_threads_command_kwargs)
async def create_league_threads_command(interaction: discord.Interaction):
    """Command to create threads for all league tiers."""
    await interaction.response.defer(ephemeral=True)
    
    if not LEAGUE_THREADS_CHANNEL_ID:
        return await interaction.followup.send("❌ No league threads channel configured. Set LEAGUE_THREADS_CHANNEL_ID in .env", ephemeral=True)
    
    try:
        # Send immediate response to prevent timeout
        await interaction.followup.send("🔄 Creating league threads...", ephemeral=True)
        
        # Get all tiers from current leaderboard data
        rows = await load_leaderboard()
        tiers = set(row.get('tier', 'Unknown') for row in rows if row.get('tier'))
        
        if not tiers:
            tiers = {"Bronze", "Silver", "Gold", "Platinum", "Diamond"}  # Default tiers
        
        created_threads = []
        for tier in sorted(tiers):
            if tier != "Unknown":
                thread = await create_or_get_league_thread(tier)
                if thread:
                    created_threads.append(f"{tier}: {thread.mention}")
        
        # Send final result
        if created_threads:
            response = "✅ League threads created/updated:\n" + "\n".join(created_threads)
        else:
            response = "❌ No league threads were created"
        
        # Edit the original response
        await interaction.edit_original_response(content=response)
        
        # Update leaderboards in background (don't wait for this)
        for tier in sorted(tiers):
            if tier != "Unknown":
                try:
                    await update_league_thread_leaderboard(tier)
                except Exception as e:
                    print(f"⚠️ Failed to update {tier} thread leaderboard: {e}")
        
    except Exception as e:
        try:
            await interaction.edit_original_response(content=f"❌ Error creating league threads: {type(e).__name__}: {e}")
        except:
            await interaction.followup.send(f"❌ Error creating league threads: {type(e).__name__}: {e}", ephemeral=True)


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN environment variable is required.")
    client.run(DISCORD_TOKEN)
