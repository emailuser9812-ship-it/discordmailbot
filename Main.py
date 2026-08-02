import discord
from discord.ext import commands
from discord import app_commands
import json
import os
import io
import asyncio
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from datetime import datetime, timedelta
from collections import defaultdict

# ====================== FILES ======================
TOKEN_FILE = "bot_token.txt"
CONFIG_FILE = "config.json"
TICKETS_FILE = "tickets.json"
BLACKLIST_FILE = "blacklist.json"

def load_json(path, default=None):
    if default is None:
        default = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

config = load_json(CONFIG_FILE)
tickets = load_json(TICKETS_FILE)
blacklist = load_json(BLACKLIST_FILE)

rate_limits = defaultdict(list)
RATE_LIMIT = 6
RATE_SECONDS = 25

# ====================== BOT ======================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.dm_messages = True
intents.guilds = True
intents.moderation = True

bot = commands.Bot(command_prefix="!", intents=intents)

def is_staff(member: discord.Member) -> bool:
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True
    staff_roles = config.get("staff_roles", [])
    return any(r.id in staff_roles for r in member.roles)

def is_blacklisted(user_id: int) -> bool:
    return str(user_id) in blacklist

class TicketControls(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=None)
        self.user_id = user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not is_staff(interaction.user):
            await interaction.response.send_message("Only staff can use these buttons.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.primary, custom_id="mm:claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await interaction.channel.edit(name=f"claimed-{interaction.user.name}-{self.user_id}"[:95])
            embed = discord.Embed(
                title="Ticket Claimed",
                description=f"Claimed by {interaction.user.mention}",
                color=discord.Color.blue(),
                timestamp=datetime.utcnow()
            )
            await interaction.response.send_message(embed=embed)
            button.disabled = True
            await interaction.message.edit(view=self)
        except Exception as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, custom_id="mm:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CloseModal(self.user_id))

    @discord.ui.button(label="Ban", style=discord.ButtonStyle.danger, custom_id="mm:ban")
    async def ban(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.ban_members:
            return await interaction.response.send_message("Missing Ban Members permission.", ephemeral=True)
        await interaction.response.send_modal(BanModal(self.user_id))

    @discord.ui.button(label="Blacklist", style=discord.ButtonStyle.secondary, custom_id="mm:blacklist")
    async def blacklist_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BlacklistModal(self.user_id))

    @discord.ui.button(label="Delete", style=discord.ButtonStyle.secondary, custom_id="mm:delete")
    async def delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Deleting channel in 3 seconds...", ephemeral=True)
        await asyncio.sleep(3)
        try:
            await interaction.channel.delete(reason=f"Deleted by {interaction.user}")
        except:
            pass

class CloseModal(discord.ui.Modal, title="Close Ticket"):
    reason = discord.ui.TextInput(label="Reason (optional)", required=False, max_length=400)

    def __init__(self, user_id: int):
        super().__init__()
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        channel = interaction.channel
        user = None
        try:
            user = bot.get_user(self.user_id) or await bot.fetch_user(self.user_id)
        except:
            pass

        lines = []
        try:
            async for msg in channel.history(limit=None, oldest_first=True):
                time = msg.created_at.strftime("%Y-%m-%d %H:%M")
                content = msg.content or "[embed/attachment]"
                lines.append(f"[{time}] {msg.author} ({msg.author.id}): {content}")
        except:
            lines.append("Could not fetch full history.")

        transcript_text = "\n".join(lines) if lines else "No messages."
        file = discord.File(fp=io.BytesIO(transcript_text.encode("utf-8")), filename=f"transcript-{self.user_id}.txt")

        log_id = config.get("log_channel")
        if log_id:
            log_channel = bot.get_channel(log_id)
            if log_channel:
                embed = discord.Embed(
                    title="Ticket Closed",
                    description=(
                        f"**User:** {user or self.user_id}\n"
                        f"**Closed by:** {interaction.user.mention}\n"
                        f"**Reason:** {self.reason.value or 'No reason'}"
                    ),
                    color=discord.Color.red(),
                    timestamp=datetime.utcnow()
                )
                try:
                    await log_channel.send(embed=embed, file=file)
                except:
                    pass

        if user:
            try:
                close_embed = discord.Embed(
                    title="Ticket Closed",
                    description=f"Your ticket has been closed.\n**Reason:** {self.reason.value or 'No reason provided'}",
                    color=discord.Color.red()
                )
                await user.send(embed=close_embed)
            except:
                pass

        uid = str(self.user_id)
        if uid in tickets:
            del tickets[uid]
            save_json(TICKETS_FILE, tickets)

        await interaction.followup.send("Ticket closed. Channel will be deleted in 4 seconds.", ephemeral=True)
        await asyncio.sleep(4)
        try:
            await channel.delete(reason=f"Closed by {interaction.user}")
        except:
            pass

class BanModal(discord.ui.Modal, title="Ban User"):
    reason = discord.ui.TextInput(label="Ban reason", required=True, max_length=400)

    def __init__(self, user_id: int):
        super().__init__()
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        try:
            user = await bot.fetch_user(self.user_id)
            await interaction.guild.ban(user, reason=f"[Modmail] {interaction.user}: {self.reason.value}")
            await interaction.response.send_message(f"Banned **{user}**")
        except Exception as e:
            await interaction.response.send_message(f"Ban failed: {e}", ephemeral=True)

class BlacklistModal(discord.ui.Modal, title="Blacklist User"):
    reason = discord.ui.TextInput(label="Reason", required=True, max_length=400)

    def __init__(self, user_id: int):
        super().__init__()
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        blacklist[str(self.user_id)] = self.reason.value
        save_json(BLACKLIST_FILE, blacklist)

        uid = str(self.user_id)
        if uid in tickets:
            ch = bot.get_channel(tickets[uid])
            if ch:
                try:
                    await ch.send(f"User blacklisted by {interaction.user.mention}")
                    await asyncio.sleep(2)
                    await ch.delete()
                except:
                    pass
            del tickets[uid]
            save_json(TICKETS_FILE, tickets)

        await interaction.response.send_message(f"User `{self.user_id}` blacklisted.")

@bot.event
async def on_ready():
    log(f"Logged in as {bot.user} ({bot.user.id})")
    bot.add_view(TicketControls(0))
    try:
        synced = await bot.tree.sync()
        log(f"Synced {len(synced)} slash commands")
    except Exception as e:
        log(f"Command sync error: {e}")

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    if isinstance(message.channel, discord.DMChannel):
        user = message.author

        if is_blacklisted(user.id):
            await message.channel.send("You are blacklisted from using modmail.")
            return

        now = datetime.utcnow()
        rate_limits[user.id] = [t for t in rate_limits[user.id] if now - t < timedelta(seconds=RATE_SECONDS)]
        if len(rate_limits[user.id]) >= RATE_LIMIT:
            await message.channel.send("You are sending messages too fast. Please wait.")
            return
        rate_limits[user.id].append(now)

        guild_id = config.get("guild_id")
        category_id = config.get("category_id")

        if not guild_id or not category_id:
            await message.channel.send("Modmail is not set up. Ask an admin to run /setup.")
            return

        guild = bot.get_guild(guild_id)
        if not guild:
            await message.channel.send("Bot configuration error.")
            return

        if str(user.id) in tickets:
            channel = bot.get_channel(tickets[str(user.id)])
            if channel:
                embed = discord.Embed(
                    description=message.content or "*No content*",
                    color=0x57F287,
                    timestamp=datetime.utcnow()
                )
                embed.set_author(name=str(user), icon_url=user.display_avatar.url)
                embed.set_footer(text=f"ID: {user.id}")

                files = []
                for att in message.attachments:
                    try:
                        files.append(await att.to_file())
                    except:
                        pass

                await channel.send(embed=embed, files=files or None)
                try:
                    await message.add_reaction("\u2705")
                except:
                    pass
                return

        category = guild.get_channel(category_id)
        if not category:
            await message.channel.send("Modmail category missing. Please run /setup again.")
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True,
                manage_channels=True, manage_messages=True, attach_files=True
            ),
        }

        for role_id in config.get("staff_roles", []):
            role = guild.get_role(role_id)
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        try:
            channel = await category.create_text_channel(
                name=f"mail-{user.name}-{user.id}"[:95],
                overwrites=overwrites,
                topic=f"Modmail with {user} ({user.id})"
            )
        except Exception as e:
            await message.channel.send(f"Failed to create ticket channel: {e}")
            return

        tickets[str(user.id)] = channel.id
        save_json(TICKETS_FILE, tickets)

        member = guild.get_member(user.id)
        info = discord.Embed(title="New Modmail Ticket", color=0x5865F2, timestamp=datetime.utcnow())
        info.set_author(name=str(user), icon_url=user.display_avatar.url)
        info.add_field(name="User", value=f"{user.mention}\n`{user}`", inline=True)
        info.add_field(name="ID", value=f"`{user.id}`", inline=True)
        info.add_field(name="Account Created", value=f"<t:{int(user.created_at.timestamp())}:R>", inline=True)

        if member and member.joined_at:
            info.add_field(name="Joined Server", value=f"<t:{int(member.joined_at.timestamp())}:R>", inline=True)
            roles = [r.mention for r in member.roles if r != guild.default_role][:12]
            info.add_field(name=f"Roles ({len(member.roles)-1})", value=" ".join(roles) if roles else "None", inline=False)

        info.set_thumbnail(url=user.display_avatar.url)

        content = None
        if config.get("ping_role"):
            content = f"<@&{config['ping_role']}>"

        await channel.send(content=content, embed=info, view=TicketControls(user.id))

        msg_embed = discord.Embed(
            description=message.content or "*No content*",
            color=0x57F287,
            timestamp=datetime.utcnow()
        )
        msg_embed.set_author(name=str(user), icon_url=user.display_avatar.url)

        files = []
        for att in message.attachments:
            try:
                files.append(await att.to_file())
            except:
                pass

        await channel.send(embed=msg_embed, files=files or None)

        confirm = discord.Embed(
            title="Message Received",
            description="Your message has been sent to the staff team.\nPlease wait for a reply.",
            color=0x57F287
        )
        await message.channel.send(embed=confirm)
        return

    if message.guild and message.channel.id in tickets.values():
        user_id = next((int(uid) for uid, cid in tickets.items() if cid == message.channel.id), None)
        if not user_id:
            return

        if not is_staff(message.author):
            return

        user = bot.get_user(user_id)
        if not user:
            try:
                user = await bot.fetch_user(user_id)
            except:
                await message.channel.send("Could not find the user.")
                return

        embed = discord.Embed(
            description=message.content or "*No content*",
            color=0x5865F2,
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=f"Staff - {message.author.display_name}",
            icon_url=message.author.display_avatar.url
        )
        embed.set_footer(text="Reply to this message to continue")

        files = []
        for att in message.attachments:
            try:
                files.append(await att.to_file())
            except:
                pass

        try:
            await user.send(embed=embed, files=files or None)
            await message.add_reaction("\u2705")
        except discord.Forbidden:
            await message.channel.send("Cannot DM this user (DMs closed or bot blocked).")
        except Exception as e:
            await message.channel.send(f"Error sending DM: {e}")

    await bot.process_commands(message)

@bot.tree.command(name="setup", description="Setup the modmail system")
@app_commands.describe(staff_role="Role that can handle tickets")
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction, staff_role: discord.Role = None):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild

    category = await guild.create_category("Modmail")
    await category.set_permissions(guild.default_role, view_channel=False)
    await category.set_permissions(guild.me, view_channel=True, manage_channels=True)

    if staff_role:
        await category.set_permissions(staff_role, view_channel=True, send_messages=True)

    log_channel = await guild.create_text_channel(
        "modmail-logs",
        category=category,
        overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(view_channel=True)
        }
    )

    config["guild_id"] = guild.id
    config["category_id"] = category.id
    config["log_channel"] = log_channel.id
    config["staff_roles"] = [staff_role.id] if staff_role else []
    save_json(CONFIG_FILE, config)

    embed = discord.Embed(
        title="Modmail Setup Complete",
        description=(
            f"**Category:** {category.mention}\n"
            f"**Logs:** {log_channel.mention}\n"
            f"**Staff Role:** {staff_role.mention if staff_role else 'Admins only'}\n\n"
            "Users can now DM the bot to open tickets."
        ),
        color=0x57F287
    )
    await interaction.followup.send(embed=embed, ephemeral=True)

@bot.tree.command(name="blacklist", description="Blacklist a user from modmail")
@app_commands.checks.has_permissions(manage_guild=True)
async def blacklist_cmd(interaction: discord.Interaction, user: discord.User, reason: str = "No reason"):
    blacklist[str(user.id)] = reason
    save_json(BLACKLIST_FILE, blacklist)

    if str(user.id) in tickets:
        ch = bot.get_channel(tickets[str(user.id)])
        if ch:
            try:
                await ch.delete(reason="User blacklisted")
            except:
                pass
        del tickets[str(user.id)]
        save_json(TICKETS_FILE, tickets)

    await interaction.response.send_message(f"**{user}** blacklisted.\nReason: {reason}")

@bot.tree.command(name="unblacklist", description="Remove user from blacklist")
@app_commands.checks.has_permissions(manage_guild=True)
async def unblacklist_cmd(interaction: discord.Interaction, user: discord.User):
    if str(user.id) in blacklist:
        del blacklist[str(user.id)]
        save_json(BLACKLIST_FILE, blacklist)
        await interaction.response.send_message(f"**{user}** removed from blacklist.")
    else:
        await interaction.response.send_message("User is not blacklisted.", ephemeral=True)

@bot.tree.command(name="forceclose", description="Force close a ticket by user ID")
@app_commands.checks.has_permissions(manage_messages=True)
async def forceclose(interaction: discord.Interaction, user_id: str):
    if user_id in tickets:
        ch = bot.get_channel(tickets[user_id])
        if ch:
            try:
                await ch.delete(reason=f"Force closed by {interaction.user}")
            except:
                pass
        del tickets[user_id]
        save_json(TICKETS_FILE, tickets)
        await interaction.response.send_message(f"Ticket for `{user_id}` closed.")
    else:
        await interaction.response.send_message("No open ticket found.", ephemeral=True)

@bot.tree.command(name="close", description="Close the current ticket")
@app_commands.checks.has_permissions(manage_messages=True)
async def close_cmd(interaction: discord.Interaction):
    user_id = next((uid for uid, cid in tickets.items() if cid == interaction.channel.id), None)
    if not user_id:
        return await interaction.response.send_message("This is not a modmail channel.", ephemeral=True)
    await interaction.response.send_modal(CloseModal(int(user_id)))

# ====================== GUI ======================
class BotGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Modmail Bot")
        self.root.geometry("700x520")
        self.root.resizable(False, False)

        self.bot_thread = None
        self.running = False

        # Token frame
        frame_token = ttk.LabelFrame(root, text="Bot Token", padding=10)
        frame_token.pack(fill="x", padx=10, pady=8)

        self.token_var = tk.StringVar()
        self.token_entry = ttk.Entry(frame_token, textvariable=self.token_var, width=70, show="*")
        self.token_entry.pack(side="left", padx=(0, 8))

        ttk.Button(frame_token, text="Save Token", command=self.save_token).pack(side="left")

        # Buttons
        frame_btn = ttk.Frame(root)
        frame_btn.pack(fill="x", padx=10, pady=5)

        self.start_btn = ttk.Button(frame_btn, text="Start Bot", command=self.start_bot)
        self.start_btn.pack(side="left", padx=5)

        self.stop_btn = ttk.Button(frame_btn, text="Stop Bot", command=self.stop_bot, state="disabled")
        self.stop_btn.pack(side="left", padx=5)

        # Logs
        frame_log = ttk.LabelFrame(root, text="Logs", padding=8)
        frame_log.pack(fill="both", expand=True, padx=10, pady=8)

        self.log_area = scrolledtext.ScrolledText(frame_log, state="disabled", height=20, wrap=tk.WORD)
        self.log_area.pack(fill="both", expand=True)

        # Load saved token
        self.load_token()

    def log(self, message):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_area.config(state="normal")
        self.log_area.insert(tk.END, f"[{timestamp}] {message}\n")
        self.log_area.see(tk.END)
        self.log_area.config(state="disabled")

    def save_token(self):
        token = self.token_var.get().strip()
        if not token:
            messagebox.showwarning("Warning", "Please enter a token first.")
            return
        with open(TOKEN_FILE, "w") as f:
            f.write(token)
        self.log("Token saved successfully.")
        messagebox.showinfo("Saved", "Bot token has been saved.")

    def load_token(self):
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, "r") as f:
                token = f.read().strip()
                self.token_var.set(token)
                self.log("Saved token loaded.")

    def start_bot(self):
        token = self.token_var.get().strip()
        if not token:
            messagebox.showerror("Error", "Please enter a bot token.")
            return

        self.running = True
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.token_entry.config(state="disabled")

        self.log("Starting bot...")

        def run():
            try:
                bot.run(token, log_handler=None)
            except Exception as e:
                self.log(f"Bot error: {e}")
                self.running = False
                self.root.after(0, self.reset_buttons)

        self.bot_thread = threading.Thread(target=run, daemon=True)
        self.bot_thread.start()

    def stop_bot(self):
        self.log("Stopping bot...")
        self.running = False
        try:
            asyncio.run_coroutine_threadsafe(bot.close(), bot.loop)
        except:
            pass
        self.reset_buttons()
        self.log("Bot stopped.")

    def reset_buttons(self):
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        self.token_entry.config(state="normal")

# Global log function so bot can use it
gui_instance = None

def log(msg):
    if gui_instance:
        gui_instance.root.after(0, lambda: gui_instance.log(msg))
    else:
        print(msg)

if __name__ == "__main__":
    root = tk.Tk()
    gui_instance = BotGUI(root)
    root.mainloop()
