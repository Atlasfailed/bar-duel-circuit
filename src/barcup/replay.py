import re, aiohttp
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

REPLAY_URL_RE = re.compile(r"https?://api\.bar-rts\.com/replays/([A-Za-z0-9]+)$")

def parse_mu(s: Optional[str]) -> Optional[float]:
    try:
        return float((s or "").strip("[]"))
    except Exception:
        return None

async def fetch_replay_json(session: aiohttp.ClientSession, url: str) -> Dict[str, Any]:
    m = REPLAY_URL_RE.match(url.strip())
    if not m:
        raise ValueError(f"Invalid replay URL: {url}")
    async with session.get(url, timeout=12) as r:
        if r.status != 200:
            raise RuntimeError(f"Fetch failed ({r.status}) for {url}")
        return await r.json()

def validate_and_extract(rj: Dict[str, Any]) -> Dict[str, Any]:
    preset = rj.get("preset")
    if preset != "duel":
        raise ValueError(f"preset={preset} (expected 'duel')")

    allyteams = rj.get("AllyTeams", []) or []
    players: List[Dict[str, Any]] = []
    winner_name: Optional[str] = None

    for at in allyteams:
        plist = at.get("Players") or []
        if plist:
            p = plist[0]
            players.append({
                "id": p.get("id"),
                "playerId": p.get("playerId"),
                "name": p.get("name"),
                "countryCode": p.get("countryCode"),
                "rank": p.get("rank"),
                "skillUncertainty": p.get("skillUncertainty"),
                "skill": parse_mu(p.get("skill")),
            })
            if at.get("winningTeam") is True:
                winner_name = p.get("name")

    if len(players) != 2:
        raise ValueError(f"Expected exactly 2 players in AllyTeams; found {len(players)}")

    if rj.get("hasBots"):
        raise ValueError("Game has bots; only human 1v1 duels are allowed.")

    host = rj.get("hostSettings", {}) or {}
    mapname = host.get("mapname") or rj.get("Map", {}).get("scriptName") or "Unknown"
    duration_ms = int(rj.get("durationMs") or 0)
    duration_str = str(timedelta(milliseconds=duration_ms)) if duration_ms else "Unknown"

    # order deterministically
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
        "diagnostics": {
            "host_numplayers": str(host.get("numplayers")),
            "hasBots": bool(rj.get("hasBots")),
            "spectators": len(rj.get("Spectators") or []),
        },
    }

def extract_ids_from_urls(urls: list[str]) -> list[str]:
    ids = []
    for u in urls:
        m = REPLAY_URL_RE.match(u.strip())
        if not m:
            raise ValueError(f"Invalid replay URL: {u}")
        ids.append(m.group(1))
    return ids

def same_duel_pair(records: List[Dict[str, Any]]) -> Tuple[bool, str, str]:
    pairs = []
    for rec in records:
        names = sorted([rec["players"][0]["name"], rec["players"][1]["name"]])
        pairs.append(tuple(names))
    base = pairs[0]
    for p in pairs[1:]:
        if p != base:
            return False, "", ""
    return True, base[0], base[1]

def bo3_result(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    wins = {}
    for rec in records:
        w = rec.get("winner")
        if w:
            wins[w] = wins.get(w, 0) + 1
    total = len(records)
    series_winner = next((n for n, c in wins.items() if c >= 2), None)
    return {
        "total_games": total,
        "wins": wins,
        "valid_best_of_3": bool(total in (2, 3) and series_winner is not None),
        "series_winner": series_winner,
    }