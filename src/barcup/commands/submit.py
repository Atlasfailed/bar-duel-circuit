import asyncio, aiohttp, discord
from typing import Any, Dict, List
from datetime import datetime, timezone
from discord import app_commands

from ..config import (
    TEAM_SIZE, MAX_REPLAY_AGE_DAYS, MAX_TIME_BETWEEN_REPLAYS_SEC
)
from ..storage import INDEX, load_players, save_players, ensure_player
from ..storage_new import process_bo3_match, export_leaderboard_new
from ..replay import fetch_replay_json, validate_and_extract, extract_ids_from_urls, same_duel_pair, bo3_result
from ..scoring import bo3_score_gain, configure as scoring_configure
from ..config import DECAY_SPAN, DECAY_EXP
from ..github_api import create_submission_pr
from ..leaderboard import (
    compute_rows_from_local_db, load_leaderboard_rows, post_or_update_league_channel,
    update_persistent_leaderboard
)
from ..config import LEAGUE_CHANNEL_IDS
from ..leaderboard import parse_league_channel_ids

# ensure scoring params
scoring_configure(DECAY_SPAN, DECAY_EXP)

def register(tree: app_commands.CommandTree, client: discord.Client, sync_guild):
    kwargs = {"name": "submit", "description": "Submit comma-separated BAR replay links for a Bo3"}
    if sync_guild is not None:
        kwargs["guild"] = sync_guild

    @tree.command(**kwargs)
    @app_commands.describe(
        replays="Comma-separated replay URLs (e.g. https://api.bar-rts.com/replays/AAA, https://.../BBB, https://.../CCC)"
    )
    async def submit(interaction: discord.Interaction, replays: str):
        await interaction.response.defer(ephemeral=True)

        urls = [u.strip() for u in replays.split(",") if u.strip()]
        if len(urls) < 2:
            return await interaction.followup.send("❌ Provide at least **two** replay links for a Bo3.", ephemeral=True)
        if len(urls) > 3:
            return await interaction.followup.send("❌ Maximum **three** replays for a Bo3.", ephemeral=True)

        try:
            ids = extract_ids_from_urls(urls)
        except ValueError as ve:
            return await interaction.followup.send(f"❌ {ve}", ephemeral=True)

        # intra-submission dup
        dup_within = [i for i in ids if ids.count(i) > 1]
        if dup_within:
            dup_set = sorted(set(dup_within))
            return await interaction.followup.send(
                f"❌ Duplicate replay IDs **within** this submission: `{', '.join(dup_set)}`.",
                ephemeral=True
            )

        # previous submissions
        dup_before = INDEX.contains_any(ids)
        if dup_before:
            return await interaction.followup.send(
                f"❌ These replay IDs were already submitted before: `{', '.join(sorted(dup_before))}`.",
                ephemeral=True
            )

        # fetch + validate
        try:
            async with aiohttp.ClientSession() as session:
                jsons = await asyncio.gather(*[fetch_replay_json(session, u) for u in urls])
                records = [validate_and_extract(rj) for rj in jsons]
        except ValueError as ve:
            return await interaction.followup.send(f"❌ Validation error: {ve}", ephemeral=True)
        except asyncio.TimeoutError:
            return await interaction.followup.send("❌ Timeout while fetching one of the replays.", ephemeral=True)
        except Exception as e:
            return await interaction.followup.send(f"❌ Error: {type(e).__name__}: {e}", ephemeral=True)

        same, pA, pB = same_duel_pair(records)
        if not same:
            return await interaction.followup.send("❌ Replays do not feature the **same two players** in all games.", ephemeral=True)

        # team size check
        expected_players = TEAM_SIZE * 2
        player_names = {p.get("name") for rec in records for p in rec.get("players", []) if p.get("name")}
        if len(player_names) != expected_players:
            return await interaction.followup.send(
                f"❌ Submission expects {expected_players} unique players (TEAM_SIZE={TEAM_SIZE}), but found {len(player_names)}.",
                ephemeral=True
            )

        # age + time window
        now = datetime.now(timezone.utc)
        start_times = []
        for rec in records:
            st = rec.get("startTime")
            if st:
                try:
                    start_times.append(datetime.fromisoformat(st.replace("Z", "+00:00")))
                except Exception:
                    pass

        for dt in start_times:
            if (now - dt).total_seconds() / 86400.0 > MAX_REPLAY_AGE_DAYS:
                return await interaction.followup.send(
                    f"❌ One or more replays are older than {MAX_REPLAY_AGE_DAYS} days and are rejected.", ephemeral=True
                )

        if start_times:
            delta_sec = (max(start_times) - min(start_times)).total_seconds()
            if delta_sec > MAX_TIME_BETWEEN_REPLAYS_SEC:
                return await interaction.followup.send(
                    f"❌ Replays are more than {MAX_TIME_BETWEEN_REPLAYS_SEC} seconds apart ({int(delta_sec)}s); they must be within the allowed window.",
                    ephemeral=True
                )

        # bo3
        result = bo3_result(records)
        if not result["valid_best_of_3"]:
            return await interaction.followup.send(
                "❌ Not a valid Best-of-3 (need 2–3 games and a player with ≥ 2 wins).",
                ephemeral=True
            )

        # DO NOT persist dedupe yet - wait until everything succeeds

        # normalized series payload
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

        # PR
        try:
            async with aiohttp.ClientSession() as gh:
                pr_url = await create_submission_pr(gh, series_payload, ids)
        except Exception as e:
            pr_url = f"(PR failed: {type(e).__name__}: {e})"

        # response summary
        lines = [
            "✅ **Best-of-3 Submitted & Validated**",
            f"• Players: **{pA}** vs **{pB}**",
            f"• Games: {result['total_games']}  |  Wins: {result['wins']}",
            f"• Series Winner: **{result['series_winner']}**",
            "", "**Matches:**",
        ]
        for i, rec in enumerate(records, start=1):
            lines.append(f"  {i}. `{rec['id']}` | Map: **{rec['mapname']}** | Duration: {rec['duration_str']} | Winner: **{rec['winner']}**")

        # scoring update - NEW RANKING SYSTEM
        latest = max(records, key=lambda r: r.get("startTime") or "")
        sw = result["series_winner"]
        if sw:
            names = sorted([records[0]["players"][0]["name"], records[0]["players"][1]["name"]])
            loser = names[0] if names[1] == sw else names[1]

            def mu_for(rec: dict, name: str) -> float:
                for p in rec["players"]:
                    if p["name"] == name and isinstance(p.get("skill"), (int, float)):
                        return float(p["skill"])
                return 0.0

            winner_mu = mu_for(latest, sw)
            loser_mu  = mu_for(latest, loser)

            # Process with NEW ranking system
            try:
                winner, loser_player = process_bo3_match(sw, loser, winner_mu, loser_mu)
                
                # Export leaderboard with new system
                export_leaderboard_new()
                
                lines += [
                    "",
                    f"🆕 **New Ranking System Applied**",
                    f"• **{sw}:** {winner.tier} {winner.lp}LP (μ {winner_mu:.1f})",
                    f"• **{loser}:** {loser_player.tier} {loser_player.lp}LP (μ {loser_mu:.1f})",
                ]
                
                # Add series info if applicable
                if winner.in_series:
                    series = winner.in_series
                    lines.append(f"🏆 **{sw}** promotion series: {series['wins']}W-{series['losses']}L ({winner.tier}→{series['target']})")
                
                if loser_player.in_series:
                    series = loser_player.in_series
                    lines.append(f"🏆 **{loser}** promotion series: {series['wins']}W-{series['losses']}L ({loser_player.tier}→{series['target']})")
                
                # Show shields
                if winner.shields > 0:
                    lines.append(f"🛡️ **{sw}** has {winner.shields} demotion shields")
                if loser_player.shields > 0:
                    lines.append(f"🛡️ **{loser}** has {loser_player.shields} demotion shields")
                    
            except Exception as e:
                # Fallback to legacy system if new system fails
                print(f"⚠️ New ranking system failed, using legacy: {e}")
                
                gain = bo3_score_gain(winner_mu, loser_mu)
                db = load_players()
                wrow = ensure_player(db, sw, winner_mu)
                lrow = ensure_player(db, loser, loser_mu)

                wrow["score"]  = round(float(wrow.get("score", 0.0)) + float(gain), 3)
                wrow["wins"]   = int(wrow.get("wins", 0)) + 1
                wrow["best_defeated_mu"] = max(float(wrow.get("best_defeated_mu") or 0.0), float(loser_mu))
                wrow.setdefault("matches", []).append({
                    "ts": latest.get("startTime"), "type": "bo3_win", "opp": loser,
                    "winner_mu": winner_mu, "loser_mu": loser_mu, "gain": gain,
                    "ids": [r["id"] for r in records],
                })
                lrow["losses"] = int(lrow.get("losses", 0)) + 1
                lrow.setdefault("matches", []).append({
                    "ts": latest.get("startTime"), "type": "bo3_loss", "opp": sw,
                    "winner_mu": winner_mu, "loser_mu": loser_mu, "ids": [r["id"] for r in records],
                })
                save_players(db)
                _rows = compute_rows_from_local_db()

                lines += [
                    "",
                    f"**Legacy Score Gain:** +{gain:.1f}  _(winner μ {winner_mu:.2f} vs opp μ {loser_mu:.2f})_",
                    f"**New Total for {sw}:** {wrow['score']:.1f} pts",
                ]

        lines += ["", f"**Submission PR:** {pr_url}"]
        
        await interaction.followup.send("\n".join(lines), ephemeral=True)

        # persistent message + per-tier channels
        try:
            await update_persistent_leaderboard(client)
        except Exception as e:
            print(f"⚠️ Failed to update persistent leaderboard: {type(e).__name__}: {e}")

        # update tiers for the two players
        try:
            chan_map = parse_league_channel_ids(LEAGUE_CHANNEL_IDS)
            if chan_map:
                # build tier map from latest rows
                rows = await load_leaderboard_rows()
                name_to_tier = {r["player"]: r.get("tier") for r in rows}
                for name in (pA, pB):
                    tier = name_to_tier.get(name)
                    if tier and tier in chan_map:
                        await post_or_update_league_channel(client, tier, chan_map[tier])
        except Exception as e:
            print(f"⚠️ Failed to update league channels: {type(e).__name__}: {e}")

        # SUCCESS! Mark replay IDs as used ONLY after everything completes successfully
        INDEX.add_many(ids)