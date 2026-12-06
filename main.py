import discord
import os
import asyncio
import yt_dlp
import logging
import sys
import json
from logging.handlers import RotatingFileHandler
from pathlib import Path
from discord.ext import commands
from discord.ui import View, Select
from dotenv import load_dotenv

# ─── CHEMINS ─────────────────────────────────────────────────────
# Tout est relatif au dossier du script : le bot marche quel que soit
# le dossier courant (PM2 le lance depuis /home/dono par exemple).
BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)

# ─── CONFIGURATION LOGGING ───────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler(BASE_DIR / "bot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("MusicBot")

load_dotenv(BASE_DIR / ".env")


def env_int(name, default=0):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def env_ids(name):
    raw = os.getenv(name, "")
    return {int(x) for x in raw.replace(" ", "").split(",") if x.isdigit()}


TOKEN = os.getenv('DISCORD_TOKEN')
PREFIX = os.getenv('PREFIX', '$')
BOT_COLOR = 0x00AEFF

# IDs propres au serveur (voir .env.example)
CATEGORY_ID = env_int('NICHE_CATEGORY_ID')
SEPARATOR_ID = env_int('NICHE_SEPARATOR_ID')
GENERATOR_IDS = env_ids('NICHE_GENERATOR_IDS')

HEALTH_HOST = os.getenv('HEALTH_HOST', '0.0.0.0')
HEALTH_PORT = env_int('HEALTH_PORT', 8002)

MAX_FAILURES = 3  # échecs de lecture consécutifs avant d'arrêter la file

CATEGORY_NAME = "🐾・Niches"
PRIVATE_PREFIX = "🔒 Niche Privée : "
PUBLIC_PREFIX = "🔊 Niche Publique : "

YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'outtmpl': str(DOWNLOAD_DIR / '%(id)s.%(ext)s'),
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

# ─── OUTILS ──────────────────────────────────────────────────────


def in_same_voice(member, guild):
    """Vrai si le membre est dans le même salon vocal que le bot (ou si le bot n'est nulle part)."""
    vc = guild.voice_client
    if not vc or not vc.channel:
        return True
    return bool(member.voice and member.voice.channel == vc.channel)


def is_niche_category(category):
    if category is None:
        return False
    if CATEGORY_ID:
        return category.id == CATEGORY_ID
    return "niche" in category.name.lower()


def find_niche_category(guild):
    if CATEGORY_ID:
        cat = guild.get_channel(CATEGORY_ID)
        if cat:
            return cat
    return discord.utils.find(lambda c: "niche" in c.name.lower(), guild.categories)


def is_private_gen_name(name):
    n = name.lower()
    return "privé" in n or "private" in n or "🔒" in name


def is_public_gen_name(name):
    n = name.lower()
    return "public" in n or "🌐" in name


def is_temp_niche_name(name):
    return name.startswith(PRIVATE_PREFIX) or name.startswith(PUBLIC_PREFIX)


def find_generators(category):
    priv = discord.utils.find(lambda c: is_private_gen_name(c.name) and not is_temp_niche_name(c.name), category.voice_channels)
    pub = discord.utils.find(lambda c: is_public_gen_name(c.name) and not is_temp_niche_name(c.name), category.voice_channels)
    return priv, pub


async def reset_guild_audio(guild_id):
    bot.queue[guild_id] = []
    bot.current_songs[guild_id] = None
    bot.failures[guild_id] = 0

# ─── COMPOSANTS INTERACTIFS ──────────────────────────────────────


class QueueSelect(Select):
    def __init__(self, bot, guild_id, options):
        super().__init__(placeholder="Sélectionne une chanson à jouer...", options=options)
        self.bot = bot
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        if not in_same_voice(interaction.user, interaction.guild):
            return await interaction.response.send_message("❌ Rejoins le salon vocal du bot d'abord.", ephemeral=True)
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
        self.bot = bot
        self.ctx = ctx
        if queue_options:
            self.add_item(QueueSelect(bot, ctx.guild.id, queue_options))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Seuls les membres présents dans le vocal du bot peuvent utiliser les boutons
        if in_same_voice(interaction.user, interaction.guild):
            return True
        await interaction.response.send_message("❌ Rejoins le salon vocal du bot pour utiliser les boutons.", ephemeral=True)
        return False

    @discord.ui.button(label="⏯️ Pause", style=discord.ButtonStyle.secondary)
    async def pause_resume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        vc = self.ctx.voice_client
        if not vc:
            return
        if vc.is_playing():
            vc.pause()
        elif vc.is_paused():
            vc.resume()

    @discord.ui.button(label="⏭️ Skip", style=discord.ButtonStyle.primary)
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        if self.ctx.voice_client:
            self.ctx.voice_client.stop()

    @discord.ui.button(label="📜 Queue", style=discord.ButtonStyle.secondary)
    async def queue_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = self.ctx.guild.id
        if not self.bot.queue.get(guild_id):
            return await interaction.response.send_message("File vide.", ephemeral=True)
        embed, view = build_queue(guild_id)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="🗑️ Clear", style=discord.ButtonStyle.secondary)
    async def clear_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.bot.queue.get(self.ctx.guild.id):
            self.bot.queue[self.ctx.guild.id] = []
            await interaction.response.send_message("🧹 File vidée !", ephemeral=True)
        else:
            await interaction.response.send_message("File déjà vide.", ephemeral=True)

    @discord.ui.button(label="🛑 Stop", style=discord.ButtonStyle.danger)
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.ctx.voice_client:
            await reset_guild_audio(self.ctx.guild.id)
            await self.ctx.voice_client.disconnect()
            await interaction.response.send_message("🛑 Stop", ephemeral=True)
        else:
            await interaction.response.send_message("Le bot n'est pas connecté.", ephemeral=True)


def build_queue(guild_id):
    desc = ""
    options = []
    songs = bot.queue[guild_id]
    for i, song in enumerate(songs[:25], 1):
        desc += f"`{i}.` **{song['title']}**\n"
        options.append(discord.SelectOption(label=f"{i}. {song['title']}"[:100], value=str(i - 1)))
    embed = discord.Embed(title="📜 File d'attente", description=desc[:4000], color=BOT_COLOR)
    embed.set_footer(text=f"{len(songs)} morceau(x) en attente")
    view = View()
    view.add_item(QueueSelect(bot, guild_id, options))
    return embed, view

# ─── HEALTH CHECK SERVER ─────────────────────────────────────────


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


class MusicBot(commands.Bot):
    _instance = None

    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        intents.guilds = True
        intents.members = True
        intents.dm_messages = True
        super().__init__(command_prefix=PREFIX, intents=intents, help_command=None, case_insensitive=True)
        self.queue = {}
        self.volumes = {}
        self.current_songs = {}
        self.temp_channels = {}
        self.failures = {}
        self.loading = set()  # serveurs dont un morceau est en cours de téléchargement
        self.generator_ids = set(GENERATOR_IDS)
        self.private_generator_ids = set()
        self.public_generator_ids = set()
        self.niches_initialized = False
        MusicBot._instance = self

    async def setup_hook(self):
        server = await asyncio.start_server(health_handler, HEALTH_HOST, HEALTH_PORT)
        asyncio.create_task(server.serve_forever())
        logger.info(f"Health check démarré sur {HEALTH_HOST}:{HEALTH_PORT}")

        for file_path in DOWNLOAD_DIR.iterdir():
            try:
                if file_path.is_file():
                    file_path.unlink()
            except Exception as e:
                logger.error(f"Erreur nettoyage initial {file_path} : {e}")

    def is_busy(self, guild):
        vc = guild.voice_client
        return bool(
            guild.id in self.loading
            or (vc and (vc.is_playing() or vc.is_paused()))
        )


bot = MusicBot()


@bot.event
async def on_ready():
    logger.info(f"Bot connecté en tant que {bot.user.name} (ID: {bot.user.id})")

    # on_ready est rappelé à chaque reconnexion : on ne réorganise les Niches qu'une fois
    if bot.niches_initialized:
        return
    bot.niches_initialized = True

    count = 0
    for guild in bot.guilds:
        category = find_niche_category(guild)
        if not category:
            continue

        if category.name != CATEGORY_NAME:
            try:
                await category.edit(name=CATEGORY_NAME, reason="Renommage de la catégorie avec émoji")
                logger.info(f"Catégorie mise à jour vers '{CATEGORY_NAME}'")
            except Exception as e:
                logger.error(f"Impossible de renommer la catégorie : {e}")

        # Ordre fixe : 0=Privé, 1=Public, 2=Séparateur
        priv_gen, pub_gen = find_generators(category)
        separator = guild.get_channel(SEPARATOR_ID) if SEPARATOR_ID else None

        if priv_gen:
            bot.generator_ids.add(priv_gen.id)
            bot.private_generator_ids.add(priv_gen.id)
            try:
                await priv_gen.edit(position=0)
            except Exception:
                pass
        if pub_gen:
            bot.generator_ids.add(pub_gen.id)
            bot.public_generator_ids.add(pub_gen.id)
            try:
                await pub_gen.edit(position=1)
            except Exception:
                pass
        if separator:
            try:
                await separator.set_permissions(guild.default_role, connect=False, view_channel=True)
                await separator.edit(position=2)
            except Exception:
                pass

        # Seuls les salons créés par le bot (nom « Niche Privée/Publique ») sont des niches temporaires :
        # les autres vocaux de la catégorie ne sont jamais supprimés.
        for channel in category.voice_channels:
            if not is_temp_niche_name(channel.name):
                continue
            if len(channel.members) == 0:
                try:
                    await channel.delete()
                    logger.info(f"Nettoyage salon temporaire orphelin au démarrage : {channel.name}")
                except Exception as e:
                    logger.error(f"Erreur nettoyage orphelin {channel.name} : {e}")
            else:
                bot.temp_channels[channel.id] = {'category': category, 'voice': channel, 'owner_id': None}
                count += 1

    if count > 0:
        logger.info(f"Reconstruit {count} salon(s) temporaire(s) actif(s) après redémarrage.")

# ─── GESTION DES SALONS TEMPORAIRES ──────────────────────────────


def is_generator(channel):
    if channel.id in bot.generator_ids:
        return True
    # Détection par nom limitée à la catégorie Niches (évite de créer des niches
    # depuis n'importe quel salon contenant « créer » sur un autre serveur)
    if not is_niche_category(channel.category) or is_temp_niche_name(channel.name):
        return False
    n = channel.name.lower()
    return "canichage" in n or "créer" in n or "generator" in n


@bot.event
async def on_voice_state_update(member, before, after):
    # 0. Personne ne reste dans le séparateur
    if SEPARATOR_ID and after.channel and after.channel.id == SEPARATOR_ID:
        try:
            await member.move_to(None)
            logger.info(f"{member.display_name} déconnecté du salon séparateur.")
        except Exception as e:
            logger.error(f"Erreur lors de la déconnexion du séparateur : {e}")
        return

    # 1. Création d'un salon temporaire lorsqu'un membre rejoint un générateur
    if after.channel and not member.bot and is_generator(after.channel):
        guild = member.guild
        category = after.channel.category or find_niche_category(guild)
        bot.generator_ids.add(after.channel.id)

        is_private = after.channel.id in bot.private_generator_ids or (
            after.channel.id not in bot.public_generator_ids and is_private_gen_name(after.channel.name)
        )

        owner_perms = discord.PermissionOverwrite(
            manage_channels=True, manage_permissions=True, view_channel=True,
            connect=True, speak=True, mute_members=True, deafen_members=True, move_members=True
        )
        if is_private:
            overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False), member: owner_perms}
            voice_name = f"{PRIVATE_PREFIX}{member.display_name}"
        else:
            overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True), member: owner_perms}
            voice_name = f"{PUBLIC_PREFIX}{member.display_name}"

        try:
            voice = await guild.create_voice_channel(name=voice_name, category=category, overwrites=overwrites)
            bot.temp_channels[voice.id] = {'category': category, 'voice': voice, 'owner_id': member.id, 'is_private': is_private}
            await member.move_to(voice)

            # Hiérarchie : 0=Privé, 1=Public, 2=Séparateur, 3=nouvelle niche
            if category:
                priv_gen, pub_gen = find_generators(category)
                separator = guild.get_channel(SEPARATOR_ID) if SEPARATOR_ID else None
                if priv_gen:
                    await priv_gen.edit(position=0)
                if pub_gen:
                    await pub_gen.edit(position=1)
                if separator:
                    await separator.edit(position=2)
                await voice.edit(position=3)

            logger.info(f"Niche {'privée' if is_private else 'publique'} créée pour {member.display_name} ({voice.name}).")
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
            if not [m for m in before.channel.members if not m.bot]:
                await reset_guild_audio(before.channel.guild.id)
                await voice_client.disconnect()
                logger.info(f"Déconnexion automatique de {before.channel.name} car vide.")

# ─── LOGIQUE MUSIQUE ──────────────────────────────────────────────


async def play_next(ctx):
    guild_id = ctx.guild.id
    vc = ctx.voice_client

    if not bot.queue.get(guild_id):
        bot.current_songs[guild_id] = None
        return
    if not vc or not vc.is_connected():
        logger.warning(f"Lecture annulée : Bot non connecté au vocal dans {ctx.guild.name}")
        return
    if bot.is_busy(ctx.guild):
        # Un morceau joue déjà ou se télécharge : il enchaînera tout seul
        return

    song = bot.queue[guild_id].pop(0)
    bot.loading.add(guild_id)
    try:
        if not song.get('filename') or not os.path.exists(song['filename']):
            data = await bot.loop.run_in_executor(None, lambda: ytdl.extract_info(song['url'], download=True))
            song['filename'] = ytdl.prepare_filename(data)
            if song.get('title') in ["Chargement...", "Titre inconnu", None]:
                song['title'] = data.get('title') or song.get('title') or "Titre inconnu"
            if not song.get('thumbnail'):
                song['thumbnail'] = data.get('thumbnail')

        if not ctx.voice_client or not ctx.voice_client.is_connected():
            # Le bot a été déconnecté pendant le téléchargement
            return

        bot.current_songs[guild_id] = song
        source = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(song['filename'], executable='ffmpeg', **FFMPEG_OPTIONS))
        source.volume = bot.volumes.get(guild_id, 0.5)

        def after_playing(error):
            if error:
                logger.error(f"Erreur après lecture : {error}")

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
                bot.current_songs[guild_id] = None
                await play_next(ctx)

            bot.loop.call_soon_threadsafe(lambda: bot.loop.create_task(cleanup_and_next()))

        bot.loading.discard(guild_id)
        ctx.voice_client.play(source, after=after_playing)
        bot.failures[guild_id] = 0

        embed = discord.Embed(title="▶️ Lecture", description=f"[{song['title']}]({song['url']})", color=0x00FF00)
        if song.get('thumbnail'):
            embed.set_thumbnail(url=song['thumbnail'])
        await ctx.send(embed=embed, view=MusicControlView(bot, ctx))

    except Exception as e:
        logger.error(f"Erreur dans play_next : {e}")
        bot.loading.discard(guild_id)
        bot.failures[guild_id] = bot.failures.get(guild_id, 0) + 1
        try:
            await ctx.send(f"❌ Erreur lors de la lecture de **{song.get('title', 'inconnu')}** : `{str(e)[:150]}`")
        except Exception as send_err:
            logger.error(f"Impossible d'envoyer le message d'erreur : {send_err}")

        if bot.failures[guild_id] >= MAX_FAILURES:
            remaining = len(bot.queue.get(guild_id, []))
            bot.queue[guild_id] = []
            bot.failures[guild_id] = 0
            logger.warning(f"{MAX_FAILURES} échecs consécutifs dans {ctx.guild.name} : file vidée ({remaining} morceaux).")
            try:
                await ctx.send(
                    f"⚠️ {MAX_FAILURES} échecs de suite : j'arrête la file ({remaining} morceau(x) retiré(s)). "
                    "YouTube bloque peut-être les téléchargements : il faut sans doute mettre à jour yt-dlp."
                )
            except Exception:
                pass
        elif "Not connected to voice" not in str(e):
            await asyncio.sleep(2)
            await play_next(ctx)
    finally:
        bot.loading.discard(guild_id)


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


def same_voice_check():
    """Refuse les commandes de contrôle aux membres hors du vocal du bot."""
    async def predicate(ctx):
        if not ctx.guild:
            raise commands.CheckFailure("Serveur requis.")
        if not in_same_voice(ctx.author, ctx.guild):
            raise commands.CheckFailure("Rejoins le salon vocal du bot d'abord.")
        return True
    return commands.check(predicate)


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.MissingRequiredArgument):
        return await ctx.send(f"❌ Argument manquant : `{error.param.name}`. Tape `{PREFIX}help`.")
    if isinstance(error, commands.BadArgument):
        return await ctx.send("❌ Argument invalide.")
    if isinstance(error, commands.MissingPermissions):
        return await ctx.send("❌ Tu n'as pas la permission d'utiliser cette commande.")
    if isinstance(error, commands.CheckFailure):
        return await ctx.send(f"❌ {error}")
    logger.error(f"Erreur commande {ctx.command} : {error}")
    await ctx.send(f"❌ Erreur : {str(error)[:150]}")

# ─── COMMANDES ───


@bot.command(name='play', aliases=['p'])
async def play(ctx, *, search: str):
    if not ctx.guild:
        return await ctx.send("Serveur requis.")
    if not ctx.author.voice:
        return await ctx.send("Vocal requis !")
    if not in_same_voice(ctx.author, ctx.guild) and bot.is_busy(ctx.guild):
        return await ctx.send("❌ Le bot joue déjà dans un autre salon.")
    await ensure_voice(ctx)
    async with ctx.typing():
        try:
            params = YTDL_OPTIONS.copy()
            params['noplaylist'] = True
            with yt_dlp.YoutubeDL(params) as ydl:
                data = await bot.loop.run_in_executor(None, lambda: ydl.extract_info(search, download=False))
            if 'entries' in data:
                entries = [e for e in data['entries'] if e]
                if not entries:
                    return await ctx.send("❌ Aucun résultat.")
                data = entries[0]
            song = {'title': data.get('title'), 'url': data.get('webpage_url'), 'thumbnail': data.get('thumbnail'), 'filename': None}
            bot.queue.setdefault(ctx.guild.id, [])
            if bot.is_busy(ctx.guild):
                bot.queue[ctx.guild.id].append(song)
                await ctx.send(embed=discord.Embed(title="📑 Ajouté", description=song['title'], color=BOT_COLOR), view=MusicControlView(bot, ctx))
            else:
                bot.queue[ctx.guild.id].insert(0, song)
                await play_next(ctx)
        except Exception as e:
            logger.error(f"Erreur play : {e}")
            await ctx.send(f"❌ Erreur : {str(e)[:150]}")


@bot.command(name='playlist', aliases=['pl'])
async def playlist(ctx, *, url: str):
    if not ctx.guild:
        return await ctx.send("Serveur requis.")
    if not ctx.author.voice:
        return await ctx.send("Vocal requis !")
    if not in_same_voice(ctx.author, ctx.guild) and bot.is_busy(ctx.guild):
        return await ctx.send("❌ Le bot joue déjà dans un autre salon.")
    await ensure_voice(ctx)

    msg = await ctx.send("🔍 Analyse de la playlist... (La lecture va commencer)")

    try:
        params = YTDL_OPTIONS.copy()
        params['extract_flat'] = True

        with yt_dlp.YoutubeDL(params) as ydl:
            data = await bot.loop.run_in_executor(None, lambda: ydl.extract_info(url, download=False))

        if 'entries' not in data:
            return await msg.edit(content="❌ Ce lien n'est pas une playlist valide.")

        entries = [e for e in data['entries'] if e]
        if not entries:
            return await msg.edit(content="❌ Playlist vide.")

        songs = []
        for entry in entries:
            songs.append({
                'title': entry.get('title') or "Titre inconnu",
                'url': entry.get('url') or f"https://www.youtube.com/watch?v={entry['id']}",
                'thumbnail': entry.get('thumbnail'),
                'filename': None,
            })

        bot.queue.setdefault(ctx.guild.id, []).extend(songs)
        logger.info(f"Playlist de {len(songs)} morceaux ajoutée pour {ctx.guild.name}")

        if not bot.is_busy(ctx.guild):
            await msg.edit(content=f"🎶 **Lecture lancée !** {len(songs)} morceaux ajoutés.")
            await play_next(ctx)
        else:
            await msg.edit(content=f"✅ Playlist ajoutée : **{len(songs)}** morceaux.")

    except Exception as e:
        logger.error(f"Erreur playlist : {e}")
        await msg.edit(content=f"❌ Erreur lors de l'ajout : {str(e)[:150]}")


@bot.command(name='commands', aliases=['h', 'help'])
async def commands_list(ctx):
    p = PREFIX
    embed = discord.Embed(title=f"🎮 Commandes Bot & Niches (préfixe : {p})", color=BOT_COLOR)
    embed.add_field(name="🎵 Musique", value=(
        f"`{p}play <titre/lien>` (`{p}p`) : joue une musique YouTube\n"
        f"`{p}playlist <lien>` (`{p}pl`) : ajoute une playlist entière\n"
        f"`{p}pause` / `{p}resume` : pause / reprise\n"
        f"`{p}skip` (`{p}s`) : morceau suivant\n"
        f"`{p}stop` (`{p}leave`) : arrête tout et quitte le vocal\n"
        f"`{p}queue` (`{p}q`) : file d'attente\n"
        f"`{p}clear` (`{p}c`) : vide la file\n"
        f"`{p}volume <0-100>` (`{p}vol`) : volume\n"
        f"`{p}nowplaying` (`{p}np`) : morceau en cours"
    ), inline=False)
    embed.add_field(name="🐾 Niches", value=(
        f"`{p}lock` : rend ta niche privée\n"
        f"`{p}unlock` : rend ta niche publique\n"
        f"`{p}setup_niches` : initialise la catégorie et les générateurs (admin)\n"
        f"`{p}setup_temp` : fait du salon actuel un générateur (admin)"
    ), inline=False)
    await ctx.send(embed=embed)


@bot.command(name='skip', aliases=['s'])
@same_voice_check()
async def skip(ctx):
    if not ctx.voice_client or not (ctx.voice_client.is_playing() or ctx.voice_client.is_paused()):
        return await ctx.send("Rien en cours de lecture.")
    ctx.voice_client.stop()
    await ctx.send("⏭️ Skippé !")


@bot.command(name='pause')
@same_voice_check()
async def pause(ctx):
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.pause()
        return await ctx.send("⏸️ Pause.")
    await ctx.send("Rien en cours de lecture.")


@bot.command(name='resume', aliases=['r'])
@same_voice_check()
async def resume(ctx):
    if ctx.voice_client and ctx.voice_client.is_paused():
        ctx.voice_client.resume()
        return await ctx.send("▶️ Reprise.")
    await ctx.send("Rien en pause.")


@bot.command(name='stop', aliases=['leave', 'disconnect'])
@same_voice_check()
async def stop(ctx):
    if not ctx.voice_client:
        return await ctx.send("Le bot n'est pas connecté.")
    await reset_guild_audio(ctx.guild.id)
    await ctx.voice_client.disconnect()
    await ctx.send("🛑 Stop, à plus !")


@bot.command(name='queue', aliases=['q'])
async def queue(ctx):
    if not ctx.guild:
        return
    if not bot.queue.get(ctx.guild.id):
        return await ctx.send("La file d'attente est vide.")
    embed, view = build_queue(ctx.guild.id)
    await ctx.send(embed=embed, view=view)


@bot.command(name='clear', aliases=['c'])
@same_voice_check()
async def clear(ctx):
    bot.queue[ctx.guild.id] = []
    await ctx.send("🧹 File d'attente vidée !")


@bot.command(name='volume', aliases=['vol'])
@same_voice_check()
async def volume(ctx, vol: int):
    if not ctx.voice_client:
        return await ctx.send("Pas connecté au vocal.")
    if not 0 <= vol <= 100:
        return await ctx.send("Volume entre 0 et 100.")
    bot.volumes[ctx.guild.id] = vol / 100
    if ctx.voice_client.source:
        ctx.voice_client.source.volume = vol / 100
    await ctx.send(f"🔊 Volume réglé à **{vol}%**")


@bot.command(name='nowplaying', aliases=['np'])
async def nowplaying(ctx):
    if not ctx.guild:
        return
    song = bot.current_songs.get(ctx.guild.id)
    if not song:
        return await ctx.send("Rien en cours de lecture.")
    embed = discord.Embed(title="🎵 En cours", description=f"[{song['title']}]({song['url']})", color=BOT_COLOR)
    if song.get('thumbnail'):
        embed.set_thumbnail(url=song['thumbnail'])
    await ctx.send(embed=embed)


async def set_niche_privacy(ctx, private: bool):
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.send("❌ Tu dois être connecté dans ton salon vocal temporaire.")

    channel = ctx.author.voice.channel
    if channel.id not in bot.temp_channels:
        return await ctx.send("❌ Ce salon n'est pas une niche temporaire.")

    temp_data = bot.temp_channels[channel.id]
    if temp_data.get('owner_id') and temp_data['owner_id'] != ctx.author.id and not ctx.author.guild_permissions.manage_channels:
        return await ctx.send("❌ Seul le propriétaire de la niche peut la modifier.")

    try:
        await channel.set_permissions(ctx.guild.default_role, view_channel=not private, connect=not private)
        prefix = PRIVATE_PREFIX if private else PUBLIC_PREFIX
        await channel.edit(name=f"{prefix}{ctx.author.display_name}")
        temp_data['is_private'] = private
        await ctx.send("🔒 **Niche verrouillée (Privée) !**" if private else "🔓 **Niche déverrouillée (Publique) !**")
    except Exception as e:
        await ctx.send(f"❌ Erreur : {e}")


@bot.command(name='lock')
async def lock_niche(ctx):
    """Verrouille la niche temporaire où se trouve l'utilisateur."""
    await set_niche_privacy(ctx, True)


@bot.command(name='unlock')
async def unlock_niche(ctx):
    """Déverrouille la niche temporaire (la rend publique)."""
    await set_niche_privacy(ctx, False)


@bot.command(name='setup_niches')
@commands.has_permissions(manage_channels=True)
async def setup_niches(ctx):
    """Initialise la catégorie Niches et crée les 2 générateurs (+ le séparateur s'il est configuré)."""
    guild = ctx.guild
    category = find_niche_category(guild)

    if not category:
        category = await guild.create_category(name=CATEGORY_NAME, reason="Création de la catégorie de salons temporaires")
    elif category.name != CATEGORY_NAME:
        try:
            await category.edit(name=CATEGORY_NAME)
        except Exception:
            pass

    priv_gen, pub_gen = find_generators(category)
    separator = guild.get_channel(SEPARATOR_ID) if SEPARATOR_ID else None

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

    bot.generator_ids.update({priv_gen.id, pub_gen.id})
    bot.private_generator_ids.add(priv_gen.id)
    bot.public_generator_ids.add(pub_gen.id)

    await ctx.send(f"✅ Catégorie et générateurs initialisés dans **{category.name}** !\n"
                   f"Astuce : mets `NICHE_CATEGORY_ID={category.id}` dans le `.env` du bot.")


@bot.command(name='setup_temp')
@commands.has_permissions(manage_channels=True)
async def setup_temp(ctx):
    target = ctx.author.voice.channel if ctx.author.voice else ctx.channel
    bot.generator_ids.add(target.id)
    await ctx.send(f"✅ Salon **{target.name}** ajouté comme générateur de salons temporaires "
                   f"(ajoute `{target.id}` à `NICHE_GENERATOR_IDS` dans le `.env` pour le garder après redémarrage).")


if __name__ == "__main__":
    if not TOKEN:
        sys.exit("DISCORD_TOKEN manquant dans .env")
    bot.run(TOKEN, log_handler=None)
