import discord
from discord import app_commands
from typing import Optional
from ..leaderboard import load_leaderboard_rows, make_pages

class LBView(discord.ui.View):
    def __init__(self, pages, *, timeout: int = 120):
        super().__init__(timeout=timeout)
        self.pages = pages
        self.idx = 0
        self.total = len(pages)
        self.children[0].disabled = True  # type: ignore
        if self.total <= 1:
            self.children[1].disabled = True  # type: ignore

    @discord.ui.button(label="Prev", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.idx <= 0: return
        self.idx -= 1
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

def register(tree: app_commands.CommandTree, sync_guild):
    kwargs = {"name": "leaderboard", "description": "Show the event leaderboard (with pagination)"}
    if sync_guild is not None:
        kwargs["guild"] = sync_guild

    @tree.command(**kwargs)
    async def leaderboard(interaction: discord.Interaction):
        print(f"Leaderboard command called by {interaction.user}")
        try:
            # Use local DB directly for fastest response
            from ..leaderboard import compute_rows_from_local_db
            print("Loading rows from local DB...")
            rows = compute_rows_from_local_db()
            print(f"Loaded {len(rows)} rows")
            pages = make_pages(rows, None)  # No tier filter, show all
            print(f"Created {len(pages)} pages")
            view = LBView(pages)
            print("Sending response...")
            await interaction.response.send_message(embed=pages[0], view=view, ephemeral=False)
            print("Response sent successfully")
        except Exception as e:
            print(f"Leaderboard error: {type(e).__name__}: {e}")
            try:
                await interaction.response.send_message(f"❌ Could not load leaderboard: {type(e).__name__}: {e}", ephemeral=False)
            except:
                print("Failed to send error message")