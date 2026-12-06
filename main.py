import discord
import os
import asyncio
import yt_dlp
import logging
import sys
import json
from discord.ext import commands
from discord.ui import Button, View, Select
from dotenv import load_dotenv

# ─── CONFIGURATION LOGGING ───────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler("bot.log", encoding="utf-8"), logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("MusicBot")

load_dotenv()
TOKEN = os.getenv('DISCORD_TOKEN')
PREFIX = os.getenv('PREFIX', '$')
BOT_COLOR = 0x00AEFF

DOWNLOAD_DIR = "downloads"
if not os.path.exists(DOWNLOAD_DIR): os.makedirs(DOWNLOAD_DIR)

YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'outtmpl': f'{DOWNLOAD_DIR}/%(id)s.%(ext)s',
    'noplaylist': False,
    'quiet': True,
    'no_warnings': True,
    'source_address': '0.0.0.0',
    'extractor_args': {
        'youtube': {
            'player_client': ['android', 'ios']
        }
    }
}

FFMPEG_OPTIONS = {'options': '-vn -ar 48000 -ac 2 -b:a 192k'}
ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)

# ─── COMPOSANTS INTERACTIFS ──────────────────────────────────────

class QueueSelect(Select):
    def __init__(self, bot, guild_id, options):
        super().__init__(placeholder="Sélectionne une chanson à jouer...", options=options)
        self.bot = bot
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        index = int(self.values[0])
        if self.guild_id in self.bot.queue and len(self.bot.queue[self.guild_id]) > index:
            chosen_song = self.bot.queue[self.guild_id].pop(index)
            self.bot.queue[self.guild_id].insert(0, chosen_song)
            if interaction.guild.voice_client:
                interaction.guild.voice_client.stop()
                await interaction.followup.send(f"🚀 On passe à : **{chosen_song['title']}**", ephemeral=True)
            else:
                await interaction.followup.send("Le bot n'est pas connecté au vocal.", ephemeral=True)
        else:
            await interaction.followup.send("Chanson introuvable dans la file d'attente.", ephemeral=True)

class MusicControlView(View):
    def __init__(self, bot, ctx, queue_options=None):
        super().__init__(timeout=None)
        self.bot = bot; self.ctx = ctx
        if queue_options: self.add_item(QueueSelect(bot, ctx.guild.id, queue_options))

    @discord.ui.button(label="⏯️ Pause", style=discord.ButtonStyle.secondary)
    async def pause_resume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if not self.ctx.voice_client: return
        if self.ctx.voice_client.is_playing(): self.ctx.voice_client.pause()
        elif self.ctx.voice_client.is_paused(): self.ctx.voice_client.resume()

    @discord.ui.button(label="⏭️ Skip", style=discord.ButtonStyle.primary)
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if self.ctx.voice_client: self.ctx.voice_client.stop()

    @discord.ui.button(label="📜 Queue", style=discord.ButtonStyle.secondary)
    async def queue_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = self.ctx.guild.id
        if guild_id not in self.bot.queue or not self.bot.queue[guild_id]: 
            return await interaction.response.send_message("File vide.", ephemeral=True)
        desc = ""; options = []
        for i, song in enumerate(self.bot.queue[guild_id][:25], 0):
            desc += f"{i+1}. **{song['title']}**\n"
            options.append(discord.SelectOption(label=f"{i+1}. {song['title']}"[:100], value=str(i)))
        embed = discord.Embed(title="📜 File d'attente", description=desc[:2000], color=BOT_COLOR)
        view = View(); view.add_item(QueueSelect(self.bot, guild_id, options))
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="🗑️ Clear", style=discord.ButtonStyle.secondary)
    async def clear_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.ctx.guild.id in self.bot.queue and self.bot.queue[self.ctx.guild.id]:
            self.bot.queue[self.ctx.guild.id] = []
            await interaction.response.send_message("🧹 File vidée !", ephemeral=True)
        else:
            await interaction.response.send_message("File déjà vide.", ephemeral=True)

    @discord.ui.button(label="🛑 Stop", style=discord.ButtonStyle.danger)
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.ctx.voice_client:
            self.bot.queue[self.ctx.guild.id] = []
            await self.ctx.voice_client.disconnect()
            await interaction.response.send_message("🛑 Stop", ephemeral=True)
        else:
            await interaction.response.send_message("Le bot n'est pas connecté.", ephemeral=True)

# ─── HEALTH CHECK SERVER ─────────────────────────────────────────
HEALTH_PORT = 8002

async def health_handler(reader, writer):
    """Serveur HTTP minimal pour le health check Uptime Kuma."""
    try:
        await reader.read(1024)
        bot_instance = MusicBot._instance
        if bot_instance and bot_instance.is_ready():
            status = {
                "status": "ok",
                "bot": bot_instance.user.name if bot_instance.user else "unknown",
                "latency_ms": round(bot_instance.latency * 1000, 2),
                "guilds": len(bot_instance.guilds),
                "voice_connections": len(bot_instance.voice_clients),
            }
            body = json.dumps(status)
            response = f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n{body}"
        else:
            body = json.dumps({"status": "starting"})
            response = f"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n{body}"
        writer.write(response.encode())
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()

# ─── BOT LOGIC ───────────────────────────────────────────────────

CATEGORY_ID = 1518049645861797928
SEPARATOR_ID = 1540131501172334652

class MusicBot(commands.Bot):
    _instance = None

    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True; intents.voice_states = True
        intents.guilds = True; intents.members = True; intents.dm_messages = True
        super().__init__(command_prefix=PREFIX, intents=intents, help_command=None, case_insensitive=True)
        self.queue = {}; self.volumes = {}; self.current_songs = {}; self.temp_channels = {} 
        self.generator_ids = {1518065067755700405}
        self.private_generator_ids = set()
        self.public_generator_ids = set()
        MusicBot._instance = self

    async def setup_hook(self):
        # Démarrage du serveur de health check
        server = await asyncio.start_server(health_handler, "0.0.0.0", HEALTH_PORT)
        asyncio.create_task(server.serve_forever())
        logger.info(f"Health check démarré sur le port {HEALTH_PORT}")

        logger.info(f"Bot DJ-CANICHE PRO — Connecté : {self.user}")
        if os.path.exists(DOWNLOAD_DIR):
            for file in os.listdir(DOWNLOAD_DIR):
                file_path = os.path.join(DOWNLOAD_DIR, file)
                try:
                    if os.path.isfile(file_path):
                        os.remove(file_path)
                except Exception as e:
                    logger.error(f"Erreur nettoyage initial {file_path} : {e}")

bot = MusicBot()

@bot.event
async def on_ready():
    logger.info(f"Bot connecté en tant que {bot.user.name} (ID: {bot.user.id})")
    
    count = 0
    for guild in bot.guilds:
        category = guild.get_channel(CATEGORY_ID) or discord.utils.find(lambda c: "niche" in c.name.lower(), guild.categories)
        if category:
            if category.name != "🐾・Niches":
                try:
                    await category.edit(name="🐾・Niches", reason="Renommage de la catégorie avec émoji")
                    logger.info("Catégorie mise à jour vers '🐾・Niches'")
                except Exception as e:
                    logger.error(f"Impossible de renommer la catégorie : {e}")

            # Organiser l'ordre fixe : 0=Privé, 1=Public, 2=Séparateur
            priv_gen = discord.utils.find(lambda c: ("privé" in c.name.lower() or "private" in c.name.lower() or "🔒" in c.name) and c.category_id == category.id, category.voice_channels)
            pub_gen = discord.utils.find(lambda c: ("public" in c.name.lower() or "🌐" in c.name) and c.category_id == category.id, category.voice_channels)
            separator = guild.get_channel(SEPARATOR_ID)

            if priv_gen:
                bot.generator_ids.add(priv_gen.id)
                bot.private_generator_ids.add(priv_gen.id)
                try: await priv_gen.edit(position=0)
                except Exception: pass
            if pub_gen:
                bot.generator_ids.add(pub_gen.id)
                bot.public_generator_ids.add(pub_gen.id)
                try: await pub_gen.edit(position=1)
                except Exception: pass
            if separator:
                try:
                    await separator.set_permissions(guild.default_role, connect=False, view_channel=True)
                    await separator.edit(position=2)
                except Exception: pass

            for channel in category.voice_channels:
                ch_name = channel.name.lower()
                is_protected = (
                    channel.id in bot.generator_ids or
                    channel.id == SEPARATOR_ID or
                    "canichage" in ch_name or
                    "créer" in ch_name or
                    "generator" in ch_name
                )
                if is_protected:
                    if channel.id != SEPARATOR_ID:
                        bot.generator_ids.add(channel.id)
                    continue

                if len(channel.members) == 0:
                    try:
                        await channel.delete()
                        logger.info(f"Nettoyage salon temporaire orphelin au démarrage : {channel.name}")
                    except Exception as e:
                        logger.error(f"Erreur nettoyage orphelin {channel.name} : {e}")
                else:
                    bot.temp_channels[channel.id] = {
                        'category': category,
                        'voice': channel,
                        'owner_id': None
                    }
                    count += 1

            # Réorganiser les positions des salons temporaires enregistrés pour qu'ils soient tous sous le séparateur
            pos = 3
            for channel in category.voice_channels:
                if channel.id not in bot.generator_ids and channel.id != SEPARATOR_ID:
                    try:
                        await channel.edit(position=pos)
                        pos += 1
                    except Exception:
                        pass

    if count > 0:
        logger.info(f"Reconstruit {count} salon(s) temporaire(s) actif(s) après redémarrage.")

# ─── GESTION DES SALONS TEMPORAIRES ──────────────────────────────

@bot.event
async def on_voice_state_update(member, before, after):
    # 0. Éjection immédiate de QUICONQUE (y compris les Administrateurs) qui tente de rejoindre le séparateur
    if after.channel and after.channel.id == SEPARATOR_ID:
        try:
            await member.move_to(None)
            logger.info(f"{member.display_name} déconnecté du salon séparateur.")
        except Exception as e:
            logger.error(f"Erreur lors de la déconnexion du séparateur : {e}")
        return

    # 1. Création d'un salon temporaire lorsqu'un membre rejoint un générateur
    if after.channel:
        ch_name = after.channel.name.lower()
        is_gen = (
            after.channel.id in bot.generator_ids or
            "canichage" in ch_name or
            "créer" in ch_name or
            "generator" in ch_name
        )
        if is_gen:
            guild = member.guild
            category = after.channel.category or guild.get_channel(CATEGORY_ID)
            bot.generator_ids.add(after.channel.id)

            is_private = (
                after.channel.id in bot.private_generator_ids or
                "privé" in ch_name or
                "private" in ch_name or
                "🔒" in ch_name
            )
            if not is_private and (after.channel.id in bot.public_generator_ids or "public" in ch_name or "🌐" in ch_name):
                is_private = False

            if is_private:
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False),
                    member: discord.PermissionOverwrite(
                        manage_channels=True, manage_permissions=True, view_channel=True,
                        connect=True, speak=True, mute_members=True, deafen_members=True, move_members=True
                    )
                }
                voice_name = f"🔒 Niche Privée : {member.display_name}"
            else:
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True),
                    member: discord.PermissionOverwrite(
                        manage_channels=True, manage_permissions=True, view_channel=True,
                        connect=True, speak=True, mute_members=True, deafen_members=True, move_members=True
                    )
                }
                voice_name = f"🔊 Niche Publique : {member.display_name}"

            try:
                voice = await guild.create_voice_channel(
                    name=voice_name,
                    category=category,
                    overwrites=overwrites
                )
                bot.temp_channels[voice.id] = {
                    'category': category,
                    'voice': voice,
                    'owner_id': member.id,
                    'is_private': is_private
                }
                await member.move_to(voice)

                # Maintien strict de la hiérarchie haut de catégorie :
                # Pos 0 = Privé, Pos 1 = Public, Pos 2 = Séparateur, Pos 3 = Nouveau salon temporaire
                priv_gen = discord.utils.find(lambda c: ("privé" in c.name.lower() or "private" in c.name.lower() or "🔒" in c.name) and c.category_id == category.id, category.voice_channels)
                pub_gen = discord.utils.find(lambda c: ("public" in c.name.lower() or "🌐" in c.name) and c.category_id == category.id, category.voice_channels)
                separator = guild.get_channel(SEPARATOR_ID)

                if priv_gen: await priv_gen.edit(position=0)
                if pub_gen: await pub_gen.edit(position=1)
                if separator: await separator.edit(position=2)
                await voice.edit(position=3)

                logger.info(f"Niche {'privée' if is_private else 'publique'} créée pour {member.display_name} ({voice.name}) sous le séparateur.")
            except Exception as e:
                logger.error(f"Erreur création salon temporaire : {e}")

    # 2. Suppression d'un salon temporaire s'il devient vide
    if before.channel and before.channel.id in bot.temp_channels:
        voice = before.channel
        if len(voice.members) == 0:
            temp_data = bot.temp_channels.pop(voice.id, None)
            if temp_data:
                try:
                    await temp_data['voice'].delete()
                    logger.info(f"Salon temporaire supprimé (vide) : {voice.name}")
                except Exception as e:
                    logger.error(f"Erreur suppression vocal : {e}")

    # 3. Déconnexion automatique du bot musique si le salon est vide
    if before.channel:
        voice_client = before.channel.guild.voice_client
        if voice_client and voice_client.channel == before.channel:
            non_bot_members = [m for m in before.channel.members if not m.bot]
            if len(non_bot_members) == 0:
                guild_id = before.channel.guild.id
                if guild_id in bot.queue:
                    bot.queue[guild_id] = []
                await voice_client.disconnect()
                logger.info(f"Déconnexion automatique de {before.channel.name} car vide.")

# ─── LOGIQUE MUSIQUE ──────────────────────────────────────────────

async def play_next(ctx):
    guild_id = ctx.guild.id
    if guild_id not in bot.queue or not bot.queue[guild_id]:
        bot.current_songs[guild_id] = None
        return

    if not ctx.voice_client or not ctx.voice_client.is_connected():
        logger.warning(f"Lecture annulée : Bot non connecté au vocal dans {ctx.guild.name}")
        return

    if ctx.voice_client.is_playing() or ctx.voice_client.is_paused():
        logger.warning("Un morceau est déjà en cours de lecture. play_next annulé.")
        return

    song = bot.queue[guild_id].pop(0)
    try:
        if not song.get('filename') or not os.path.exists(song['filename']):
            data = await bot.loop.run_in_executor(None, lambda: ytdl.extract_info(song['url'], download=True))
            song['filename'] = ytdl.prepare_filename(data)
            if data:
                if song.get('title') in ["Chargement...", "Titre inconnu", None]:
                    song['title'] = data.get('title') or song['title']
                if not song.get('thumbnail'):
                    song['thumbnail'] = data.get('thumbnail')
        
        bot.current_songs[guild_id] = song
        ffmpeg_path = 'ffmpeg'
        source = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(song['filename'], executable=ffmpeg_path, **FFMPEG_OPTIONS))
        source.volume = bot.volumes.get(guild_id, 0.5)

        def after_playing(error):
            if error: logger.error(f"Erreur après lecture : {error}")
            
            async def cleanup_and_next():
                filename = song.get('filename')
                if filename and os.path.exists(filename):
                    await asyncio.sleep(1)
                    for _ in range(5):
                        try:
                            os.remove(filename)
                            logger.info(f"Fichier nettoyé : {filename}")
                            break
                        except PermissionError:
                            await asyncio.sleep(1)
                        except Exception as e:
                            logger.error(f"Erreur lors de la suppression de {filename} : {e}")
                            break
                await play_next(ctx)
                
            bot.loop.create_task(cleanup_and_next())

        ctx.voice_client.play(source, after=after_playing)
        
        embed = discord.Embed(title="▶️ Lecture", description=f"[{song['title']}]({song['url']})", color=0x00FF00)
        if song.get('thumbnail'): embed.set_thumbnail(url=song['thumbnail'])
        await ctx.send(embed=embed, view=MusicControlView(bot, ctx))
        
    except Exception as e:
        logger.error(f"Erreur dans play_next : {e}")
        try:
            await ctx.send(f"❌ Erreur lors de la lecture de **{song.get('title', 'inconnu')}** : `{str(e)[:150]}`")
        except Exception as send_err:
            logger.error(f"Impossible d'envoyer le message de log : {send_err}")
            
        if "Already playing audio" in str(e):
            bot.queue[guild_id].insert(0, song)
            logger.warning(f"Audio déjà en lecture, morceau {song.get('title')} remis dans la file.")
        elif "Not connected to voice" not in str(e):
            await asyncio.sleep(2)
            bot.loop.create_task(play_next(ctx))

async def ensure_voice(ctx):
    if not ctx.voice_client:
        await ctx.author.voice.channel.connect(self_deaf=True)
    elif not ctx.voice_client.is_connected():
        try:
            await ctx.voice_client.disconnect(force=True)
        except Exception:
            pass
        await ctx.author.voice.channel.connect(self_deaf=True)
    elif ctx.voice_client.channel != ctx.author.voice.channel:
        await ctx.voice_client.move_to(ctx.author.voice.channel)

# ─── COMMANDES ───

@bot.command(name='play', aliases=['p'])
async def play(ctx, *, search: str):
    if not ctx.guild: return await ctx.send("Serveur requis.")
    if not ctx.author.voice: return await ctx.send("Vocal requis !")
    await ensure_voice(ctx)
    async with ctx.typing():
        try:
            params = YTDL_OPTIONS.copy(); params['noplaylist'] = True
            with yt_dlp.YoutubeDL(params) as ydl:
                data = await bot.loop.run_in_executor(None, lambda: ydl.extract_info(search, download=False))
            if 'entries' in data: data = data['entries'][0]
            song = {'title': data.get('title'), 'url': data.get('webpage_url'), 'thumbnail': data.get('thumbnail'), 'filename': None}
            if ctx.guild.id not in bot.queue: bot.queue[ctx.guild.id] = []
            if ctx.voice_client.is_playing():
                bot.queue[ctx.guild.id].append(song)
                await ctx.send(embed=discord.Embed(title="📑 Ajouté", description=song['title'], color=BOT_COLOR), view=MusicControlView(bot, ctx))
            else:
                bot.queue[ctx.guild.id].insert(0, song); await play_next(ctx)
        except Exception as e: await ctx.send(f"❌ Erreur : {e}")

@bot.command(name='playlist', aliases=['pl'])
async def playlist(ctx, *, url: str):
    if not ctx.guild: return await ctx.send("Serveur requis.")
    if not ctx.author.voice: return await ctx.send("Vocal requis !")
    await ensure_voice(ctx)
    
    msg = await ctx.send("🔍 Analyse de la playlist... (La lecture va commencer)")
    
    try:
        params = YTDL_OPTIONS.copy()
        params['extract_flat'] = True
        
        with yt_dlp.YoutubeDL(params) as ydl:
            data = await bot.loop.run_in_executor(None, lambda: ydl.extract_info(url, download=False))
        
        if 'entries' not in data:
            return await msg.edit(content="❌ Ce lien n'est pas une playlist valide.")
            
        entries = list(data['entries'])
        total_songs = len(entries)
        
        if ctx.guild.id not in bot.queue: bot.queue[ctx.guild.id] = []
        
        first_entry = entries[0]
        song_url = first_entry.get('url') or f"https://www.youtube.com/watch?v={first_entry['id']}"
        first_song = {
            'title': first_entry.get('title') or "Chargement...",
            'url': song_url,
            'thumbnail': first_entry.get('thumbnail'),
            'filename': None
        }
        
        bot.queue[ctx.guild.id].append(first_song)
        if not ctx.voice_client.is_playing():
            await play_next(ctx)
            await msg.edit(content=f"🎶 **Lecture lancée !** Ajout de **{total_songs}** morceaux en cours...")
        else:
            await msg.edit(content=f"✅ Playlist détectée. Ajout de **{total_songs}** morceaux en cours...")

        async def add_rest_background():
            new_songs = []
            for entry in entries[1:]:
                s_url = entry.get('url') or f"https://www.youtube.com/watch?v={entry['id']}"
                new_songs.append({
                    'title': entry.get('title') or "Titre inconnu",
                    'url': s_url,
                    'thumbnail': entry.get('thumbnail'),
                    'filename': None
                })
            if ctx.guild.id in bot.queue:
                bot.queue[ctx.guild.id].extend(new_songs)
            logger.info(f"Playlist de {total_songs} morceaux ajoutée pour {ctx.guild.name}")

        asyncio.create_task(add_rest_background())

    except Exception as e:
        logger.error(f"Erreur playlist : {e}")
        await msg.edit(content=f"❌ Erreur lors de l'ajout : {e}")

@bot.command(name='commands', aliases=['h', 'help'])
async def commands_list(ctx):
    embed = discord.Embed(title="🎮 Commandes Bot & Niches (Prefix : $)", color=BOT_COLOR)
    embed.add_field(name="$play <titre/lien> (alias: $p)", value="Joue une musique YouTube.", inline=False)
    embed.add_field(name="$playlist <lien> (alias: $pl)", value="Ajoute une playlist entière.", inline=False)
    embed.add_field(name="$skip (alias: $s)", value="Passe au morceau suivant.", inline=False)
    embed.add_field(name="$queue (alias: $q)", value="Affiche la file d'attente.", inline=False)
    embed.add_field(name="$lock", value="Verrouille ta niche actuelle (la rend privée).", inline=False)
    embed.add_field(name="$unlock", value="Déverrouille ta niche actuelle (la rend publique).", inline=False)
    embed.add_field(name="$setup_niches", value="Initialise la catégorie Niches et ses générateurs.", inline=False)
    await ctx.send(embed=embed)

@bot.command(name='skip', aliases=['s'])
async def skip(ctx):
    if not ctx.voice_client or not ctx.voice_client.is_playing():
        return await ctx.send("Rien en cours de lecture.")
    ctx.voice_client.stop()
    await ctx.send("⏭️ Skippé !")

@bot.command(name='queue', aliases=['q'])
async def queue(ctx):
    guild_id = ctx.guild.id
    if guild_id not in bot.queue or not bot.queue[guild_id]:
        return await ctx.send("La file d'attente est vide.")
    desc = ""; options = []
    for i, song in enumerate(bot.queue[guild_id][:25], 1):
        desc += f"`{i}.` **{song['title']}**\n"
        options.append(discord.SelectOption(label=f"{i}. {song['title']}"[:100], value=str(i - 1)))
    embed = discord.Embed(title="📜 File d'attente", description=desc[:2000], color=BOT_COLOR)
    embed.set_footer(text=f"{len(bot.queue[guild_id])} morceau(x) en attente")
    view = View(); view.add_item(QueueSelect(bot, guild_id, options))
    await ctx.send(embed=embed, view=view)

@bot.command(name='clear', aliases=['c'])
async def clear(ctx):
    if ctx.guild.id in bot.queue:
        bot.queue[ctx.guild.id] = []
    await ctx.send("🧹 File d'attente vidée !")

@bot.command(name='volume', aliases=['vol'])
async def volume(ctx, vol: int):
    if not ctx.voice_client: return await ctx.send("Pas connecté au vocal.")
    if not 0 <= vol <= 100: return await ctx.send("Volume entre 0 et 100.")
    bot.volumes[ctx.guild.id] = vol / 100
    if ctx.voice_client.source:
        ctx.voice_client.source.volume = vol / 100
    await ctx.send(f"🔊 Volume réglé à **{vol}%**")

@bot.command(name='nowplaying', aliases=['np'])
async def nowplaying(ctx):
    guild_id = ctx.guild.id
    song = bot.current_songs.get(guild_id)
    if not song: return await ctx.send("Rien en cours de lecture.")
    embed = discord.Embed(title="🎵 En cours", description=f"[{song['title']}]({song['url']})", color=BOT_COLOR)
    if song.get('thumbnail'): embed.set_thumbnail(url=song['thumbnail'])
    await ctx.send(embed=embed)

@bot.command(name='lock')
async def lock_niche(ctx):
    """Verrouille la niche temporaire où se trouve l'utilisateur."""
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.send("❌ Tu dois être connecté dans ton salon vocal temporaire.")
    
    channel = ctx.author.voice.channel
    if channel.id not in bot.temp_channels:
        return await ctx.send("❌ Ce salon n'est pas une niche temporaire.")
    
    temp_data = bot.temp_channels[channel.id]
    if temp_data.get('owner_id') and temp_data['owner_id'] != ctx.author.id and not ctx.author.guild_permissions.manage_channels:
        return await ctx.send("❌ Seul le propriétaire de la niche peut la verrouiller.")
    
    try:
        await channel.set_permissions(ctx.guild.default_role, view_channel=False, connect=False)
        member_name = ctx.author.display_name
        await channel.edit(name=f"🔒 Niche Privée : {member_name}")
        await ctx.send("🔒 **Niche verrouillée (Privée) !**")
    except Exception as e:
        await ctx.send(f"❌ Erreur lors du verrouillage : {e}")

@bot.command(name='unlock')
async def unlock_niche(ctx):
    """Déverrouille la niche temporaire (la rend publique)."""
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.send("❌ Tu dois être connecté dans ton salon vocal temporaire.")
    
    channel = ctx.author.voice.channel
    if channel.id not in bot.temp_channels:
        return await ctx.send("❌ Ce salon n'est pas une niche temporaire.")
    
    temp_data = bot.temp_channels[channel.id]
    if temp_data.get('owner_id') and temp_data['owner_id'] != ctx.author.id and not ctx.author.guild_permissions.manage_channels:
        return await ctx.send("❌ Seul le propriétaire de la niche peut la déverrouiller.")
    
    try:
        await channel.set_permissions(ctx.guild.default_role, view_channel=True, connect=True)
        member_name = ctx.author.display_name
        await channel.edit(name=f"🔊 Niche Publique : {member_name}")
        await ctx.send("🔓 **Niche déverrouillée (Publique) !**")
    except Exception as e:
        await ctx.send(f"❌ Erreur lors du déverrouillage : {e}")

@bot.command(name='setup_niches')
@commands.has_permissions(manage_channels=True)
async def setup_niches(ctx):
    """Initialise la catégorie Niches et crée les 2 générateurs et le séparateur."""
    guild = ctx.guild
    category = guild.get_channel(CATEGORY_ID) or discord.utils.find(lambda c: "niche" in c.name.lower(), guild.categories)
    
    if not category:
        category = await guild.create_category(name="🐾・Niches", reason="Création de la catégorie de salons temporaires")
    elif category.name != "🐾・Niches":
        try: await category.edit(name="🐾・Niches")
        except Exception: pass
            
    priv_gen = discord.utils.find(lambda c: ("privé" in c.name.lower() or "private" in c.name.lower() or "🔒" in c.name) and c.category_id == category.id, category.voice_channels)
    pub_gen = discord.utils.find(lambda c: ("public" in c.name.lower() or "🌐" in c.name) and c.category_id == category.id, category.voice_channels)
    separator = guild.get_channel(SEPARATOR_ID)

    if not priv_gen:
        priv_gen = await guild.create_voice_channel(name="🔒・canichage privé", category=category, position=0)
    else:
        await priv_gen.edit(position=0)

    if not pub_gen:
        pub_gen = await guild.create_voice_channel(name="🌐・canichage public", category=category, position=1)
    else:
        await pub_gen.edit(position=1)

    if separator:
        await separator.set_permissions(guild.default_role, connect=False, view_channel=True)
        await separator.edit(position=2)

    bot.generator_ids.add(priv_gen.id)
    bot.generator_ids.add(pub_gen.id)
    bot.private_generator_ids.add(priv_gen.id)
    bot.public_generator_ids.add(pub_gen.id)
    
    await ctx.send(f"✅ Catégorie et générateurs initialisés avec séparateur dans **{category.name}** !")

@bot.command(name='setup_temp')
@commands.has_permissions(manage_channels=True)
async def setup_temp(ctx):
    bot.generator_ids.add(ctx.channel.id)
    await ctx.send(f"✅ Salon **{ctx.channel.name}** ajouté comme générateur de salons temporaires.")

bot.run(TOKEN)
