# 🐩 DJ-CANICHE - Le Bot Discord Ultime

**DJ-CANICHE** est un bot Discord polyvalent conçu pour offrir une expérience musicale de haute qualité et une gestion automatisée de serveurs.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![discord.py](https://img.shields.io/badge/discord.py-bot-5865F2?logo=discord&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-pr%C3%AAt-2496ED?logo=docker&logoColor=white)

🌐 **Site du bot :** https://arthurecodage.github.io/DJ-CANICHE/

> Installation avec Docker : remplis `.env` (voir plus bas) puis `docker compose up -d`.

## 🚀 Caractéristiques

### 🎵 Musique Haute Fidélité
- **Qualité Fibre** : Flux audio optimisé (192kbps / 48kHz) pour une fluidité parfaite.
- **Playlists Instantanées** : Ajout de playlists entières en quelques secondes via `$pl`.
- **Interface Interactive** : Contrôle total par boutons (Pause, Skip, Queue, Clear, Stop).
- **Gestion Avancée** : Menu déroulant dans la file d'attente pour sélectionner un morceau précis.
- **Zéro Lag** : Téléchargement "juste à temps" local pour éviter les saccades réseau.

### 🌟 Salons Temporaires (Auto-Voice)
- **Génération Automatique** : Crée une catégorie, un vocal et un textuel dès qu'un utilisateur rejoint le salon "Générateur".
- **Auto-Nettoyage** : Supprime les salons dès qu'ils sont vides.
- **Positionnement Intelligent** : S'insère proprement dans la hiérarchie de ton serveur.

## 🛠️ Installation (Local Windows)

1. **Prérequis** :
   - [Python 3.11+](https://www.python.org/)
   - [FFmpeg](https://ffmpeg.org/download.html) installé et ajouté au PATH Windows.

2. **Cloner le projet** :
   ```bash
   git clone https://github.com/ArthureCodage/DJ-CANICHE.git
   cd DJ-CANICHE
   ```

3. **Installer les dépendances** :
   ```bash
   pip install -r requirements.txt
   ```

4. **Configuration** :
   - Renomme `.env.example` en `.env`.
   - Remplis ton `DISCORD_TOKEN` (et ajuste `PREFIX` si besoin).

5. **Lancer le bot** :
   - En mode visible : `python main.py`
   - En arrière-plan (sans terminal) :
     ```powershell
     Start-Process pythonw -ArgumentList "main.py" -WorkingDirectory "C:\chemin\vers\le\dossier"
     ```

## 🐧 Linux (PM2)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
pm2 start main.py --name DJ-CANICHE2 --interpreter .venv/bin/python
pm2 save
```

Le bot écrit `bot.log` (avec rotation) et `downloads/` dans son propre dossier, quel que soit le dossier de lancement.
Quand YouTube renvoie des erreurs 403, mets à jour yt-dlp : `.venv/bin/pip install -U yt-dlp` puis `pm2 restart DJ-CANICHE2`.

## ⚙️ Configuration (`.env`)

| Variable | Rôle |
| :--- | :--- |
| `DISCORD_TOKEN` | Token du bot (obligatoire) |
| `PREFIX` | Préfixe des commandes (`$` par défaut) |
| `HEALTH_HOST` / `HEALTH_PORT` | Health check HTTP pour Uptime Kuma (`0.0.0.0:8002` par défaut) |

## 🐾 Niches

Dans un salon texte de la catégorie voulue, un admin tape `$setup_niches`. Le bot crée « 🔒・canichage privé » et « 🌐・canichage public » : rejoindre l'un crée ta niche privée ou publique, supprimée dès qu'elle est vide. La config est propre à chaque serveur et enregistrée dans `niches.json`.

## 🎮 Commandes (Prefix : `$`)

| Commande | Alias | Description |
| :--- | :--- | :--- |
| `$play <titre/lien>` | `$p` | Joue une musique YouTube. |
| `$playlist <lien>` | `$pl` | Ajoute une playlist entière. |
| `$pause` / `$resume` | `$r` | Met en pause / reprend. |
| `$skip` | `$s` | Passe au morceau suivant. |
| `$stop` | `$leave` | Arrête tout et quitte le vocal. |
| `$queue` | `$q` | Affiche la file et le menu de sélection. |
| `$clear` | `$c` | Vide toute la file d'attente. |
| `$volume <0-100>` | `$vol` | Règle le volume. |
| `$nowplaying` | `$np` | Affiche les infos du son actuel. |
| `$lock` / `$unlock` | | Rend ta niche privée / publique. |
| `$niches` | | Affiche la configuration des Niches du serveur. |
| `$setup_niches [id]` | | Configure les Niches dans la catégorie du salon (ou celle de l'ID) et crée les 2 vocaux générateurs (admin). |

Les commandes de contrôle (et les boutons) ne marchent que si tu es dans le même salon vocal que le bot.

---
*Développé avec passion pour la gang ! 🐩🔥🎶*