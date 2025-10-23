import discord
from discord import app_commands
from dotenv import load_dotenv

# Load environment variables before importing config
load_dotenv()

from .config import DISCORD_TOKEN, sync_guild_object_or_none
from .commands import submit, leaderboard, profile
from .commands import leaderboard_new, profile_new, decay_new

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

@client.event
async def on_ready():
    # register commands globally for faster propagation
    print("Registering commands globally...")

    try:
        # Register legacy commands globally (no guild restriction)
        submit.register(tree, client, None)
        leaderboard.register(tree, None)
        profile.register(tree, None)
        
        # Register new BAR Duel Circuit commands
        leaderboard_new.register_new(tree, client, None)
        profile_new.register_new(tree, client, None)
        decay_new.register_new(tree, client, None)
        
        # Sync globally
        synced = await tree.sync()
        print(f"Synced {len(synced)} command(s) globally")
        print("BAR Duel Circuit commands available: /leaderboard2, /profile2, /decay2, /apply_decay")
        
    except Exception as e:
        print(f"Failed to sync commands: {e}")

    user = client.user
    if user:
        print(f"Logged in as {user} (ID: {user.id})")

@tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"Command error: {error}")
    if not interaction.response.is_done():
        await interaction.response.send_message(f"❌ Error: {error}", ephemeral=True)
    else:
        await interaction.followup.send(f"❌ Error: {error}", ephemeral=True)

def run():
    if not DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN environment variable is required.")
    client.run(DISCORD_TOKEN)

if __name__ == "__main__":
    run()