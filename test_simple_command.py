#!/usr/bin/env python3
"""Simple test bot to verify Discord command functionality"""

import discord
from discord import app_commands
from dotenv import load_dotenv
import os

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

@tree.command(name="test", description="Simple test command")
async def test_command(interaction: discord.Interaction):
    await interaction.response.send_message("✅ Test command works!", ephemeral=False)

@tree.command(name="quickleaderboard", description="Quick leaderboard test")
async def quick_leaderboard(interaction: discord.Interaction):
    embed = discord.Embed(title="Test Leaderboard")
    embed.add_field(name="1. Blodir", value="404.46 pts (Diamond)", inline=False)
    embed.add_field(name="2. Saemakute", value="400.0 pts (Diamond)", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=False)

@client.event
async def on_ready():
    try:
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            synced = await tree.sync(guild=guild)
            print(f"Synced {len(synced)} test commands to guild {GUILD_ID}")
        else:
            synced = await tree.sync()
            print(f"Synced {len(synced)} test commands globally")
        
        print(f"Test bot logged in as {client.user}")
    except Exception as e:
        print(f"Failed to sync test commands: {e}")

if __name__ == "__main__":
    client.run(DISCORD_TOKEN)