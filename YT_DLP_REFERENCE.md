# yt-dlp — Référence complète

Source : https://github.com/yt-dlp/yt-dlp

---

## Sites supportés

Des milliers de sites : YouTube, Twitch, Vimeo, Twitter/X, TikTok, Instagram, SoundCloud, Dailymotion, Reddit, etc.
Liste complète : https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md

---

## Extraction audio

```bash
# Extraire l'audio en MP3
yt-dlp -x --audio-format mp3 URL

# Preset intégré (raccourci équivalent)
yt-dlp -t mp3 URL

# Formats supportés : mp3, aac, flac, m4a, opus, vorbis, wav, alac
# Qualité : 0 (meilleure) à 10 (pire), ou bitrate fixe ex: 192K
yt-dlp -x --audio-format mp3 --audio-quality 192K URL
```

Presets disponibles :

| Preset | Équivalent |
|--------|-----------|
| `-t mp3` | `-f 'ba[acodec^=mp3]/ba/b' -x --audio-format mp3` |
| `-t aac` | `-f 'ba[acodec^=aac]/ba/b' -x --audio-format aac` |
| `-t mp4` | `--merge-output-format mp4 --remux-video mp4 -S vcodec:h264,...` |
| `-t mkv` | `--merge-output-format mkv --remux-video mkv` |

---

## Sélection de format vidéo

```bash
# Meilleure qualité disponible (défaut)
yt-dlp URL

# Meilleure vidéo + meilleur audio fusionnés
yt-dlp -f "bv*+ba/b" URL

# Limiter à 720p
yt-dlp -S "res:720" URL

# Codec h264 uniquement
yt-dlp -f "(bv*[vcodec~='^((he|a)vc|h26[45])']+ba) / (bv*+ba/b)" URL

# Remuxer dans un autre conteneur sans réencoder
yt-dlp --remux-video mp4 URL

# Réencoder dans un autre format
yt-dlp --recode-video mp4 URL
```

Critères de tri (`-S`) : `res`, `fps`, `codec`, `br` (bitrate), `size`, `proto`, `hdr`, `quality`.

---

## Playlists et chaînes

```bash
# Télécharger une playlist entière
yt-dlp https://youtube.com/playlist?list=...

# Items spécifiques (index, plages)
yt-dlp --playlist-items 1,3,5-10 URL

# Ordre aléatoire
yt-dlp --playlist-random URL

# Ne pas télécharger la playlist, seulement la vidéo
yt-dlp --no-playlist URL

# Arrêter après N erreurs dans une playlist
yt-dlp --skip-playlist-after-errors 3 URL
```

---

## Télécharger une section précise

```bash
# De 1min30 à 3min
yt-dlp --download-sections "*1:30-3:00" URL

# Par titre de chapitre (regex)
yt-dlp --download-sections "intro" URL
```

---

## Sous-titres

```bash
# Écrire les sous-titres
yt-dlp --write-subs URL

# Sous-titres auto-générés (YouTube)
yt-dlp --write-auto-subs URL

# Intégrer dans le fichier vidéo (mp4, webm, mkv)
yt-dlp --embed-subs URL

# Convertir en srt
yt-dlp --convert-subs srt URL

# Formats supportés : ass, lrc, srt, vtt
```

---

## Thumbnails

```bash
# Écrire la miniature sur le disque
yt-dlp --write-thumbnail URL

# Intégrer dans le fichier comme cover art
yt-dlp --embed-thumbnail URL

# Convertir en jpg/png/webp
yt-dlp --convert-thumbnails jpg URL
```

---

## Métadonnées

```bash
# Écrire un fichier .info.json complet
yt-dlp --write-info-json URL

# Écrire la description dans un .description
yt-dlp --write-description URL

# Intégrer les métadonnées dans le fichier (titre, artiste, date, genre...)
yt-dlp --embed-metadata URL

# Intégrer les chapitres
yt-dlp --embed-chapters URL

# Modifier les métadonnées avant écriture
yt-dlp --parse-metadata "title:%(artist)s - %(title)s" URL
yt-dlp --replace-in-metadata "title,uploader" "[ _]" "-" URL

# Écrire les commentaires
yt-dlp --write-comments URL
```

Champs écrits automatiquement dans le fichier :

| Champ fichier | Source |
|---------------|--------|
| `title` | `track` ou `title` |
| `date` | `upload_date` |
| `artist` | `artist`, `uploader` ou `uploader_id` |
| `album` | `album` ou `series` |
| `genre` | `genre`, `categories` ou `tags` |
| `description` | `description` |

---

## SponsorBlock

Suppression automatique des segments sponsorisés sur YouTube.

```bash
# Marquer les segments comme chapitres
yt-dlp --sponsorblock-mark all URL

# Supprimer les segments de la vidéo finale
yt-dlp --sponsorblock-remove sponsor,intro,outro URL

# Catégories disponibles :
# sponsor, intro, outro, selfpromo, preview, filler,
# interaction, music_offtopic, hook, poi_highlight, chapter, all
```

---

## Cookies et authentification

```bash
# Importer les cookies depuis un navigateur
yt-dlp --cookies-from-browser chrome URL
yt-dlp --cookies-from-browser firefox URL

# Fichier cookies Netscape
yt-dlp --cookies cookies.txt URL

# Authentification via netrc
yt-dlp --netrc URL
```

---

## Templates de nommage de fichiers

```bash
yt-dlp -o "%(title)s.%(ext)s" URL
yt-dlp -o "%(artist)s/%(album)s/%(title)s.%(ext)s" URL
yt-dlp -o "%(playlist_index)s - %(title)s.%(ext)s" URL
```

Variables disponibles (sélection) :

| Variable | Description |
|----------|-------------|
| `%(title)s` | Titre de la vidéo |
| `%(id)s` | ID de la vidéo |
| `%(ext)s` | Extension du fichier |
| `%(uploader)s` | Nom de la chaîne |
| `%(upload_date)s` | Date YYYYMMDD |
| `%(duration)s` | Durée en secondes |
| `%(resolution)s` | Ex: 1920x1080 |
| `%(playlist_index)s` | Position dans la playlist |
| `%(playlist_title)s` | Titre de la playlist |
| `%(artist)s` | Artiste (si dispo) |
| `%(album)s` | Album (si dispo) |
| `%(track)s` | Titre de la piste |

---

## Post-processing

```bash
# Splitter par chapitres
yt-dlp --split-chapters URL

# Supprimer des chapitres (regex sur le titre)
yt-dlp --remove-chapters "sponsor.*" URL

# Exécuter une commande après le téléchargement
yt-dlp --exec "echo %(filepath)q" URL

# Concaténer les vidéos d'une playlist
yt-dlp --concat-playlist always URL
```

---

## Téléchargeurs externes

```bash
# Utiliser aria2c pour le téléchargement
yt-dlp --downloader aria2c URL

# Passer des arguments à aria2c
yt-dlp --downloader aria2c --downloader-args "aria2c:-x 16 -k 1M" URL

# Autres : curl, wget, axel, httpie, ffmpeg
```

---

## Options réseau

```bash
# Proxy
yt-dlp --proxy socks5://127.0.0.1:1080 URL

# Rate limit
yt-dlp --rate-limit 1M URL

# Retries
yt-dlp --retries 10 URL

# Ignorer les erreurs SSL
yt-dlp --no-check-certificates URL
```

---

## API Python (embedding)

### Téléchargement basique

```python
from yt_dlp import YoutubeDL

with YoutubeDL() as ydl:
    ydl.download(['https://www.youtube.com/watch?v=...'])
```

### Extraction audio en MP3

```python
from yt_dlp import YoutubeDL

ydl_opts = {
    'format': 'm4a/bestaudio/best',
    'postprocessors': [{
        'key': 'FFmpegExtractAudio',
        'preferredcodec': 'mp3',
        'preferredquality': '192',
    }],
    'outtmpl': '%(title)s.%(ext)s',
    'embed_thumbnail': True,
    'add_metadata': True,
}

with YoutubeDL(ydl_opts) as ydl:
    ydl.download(['https://www.youtube.com/watch?v=...'])
```

### Extraire les infos sans télécharger

```python
import json
from yt_dlp import YoutubeDL

with YoutubeDL() as ydl:
    info = ydl.extract_info('https://www.youtube.com/watch?v=...', download=False)
    print(json.dumps(ydl.sanitize_info(info), indent=2))
```

### Hook de progression

```python
from yt_dlp import YoutubeDL

def progress_hook(d):
    if d['status'] == 'downloading':
        print(f"Téléchargement : {d['_percent_str']}")
    if d['status'] == 'finished':
        print('Terminé, post-processing...')

ydl_opts = {
    'progress_hooks': [progress_hook],
}

with YoutubeDL(ydl_opts) as ydl:
    ydl.download(['URL'])
```

### Filtre personnalisé

```python
from yt_dlp import YoutubeDL

def only_long_videos(info, *, incomplete):
    duration = info.get('duration')
    if duration and duration < 60:
        return 'Vidéo trop courte'

ydl_opts = {
    'match_filter': only_long_videos,
}

with YoutubeDL(ydl_opts) as ydl:
    ydl.download(['URL'])
```

### Post-processeur custom

```python
from yt_dlp import YoutubeDL
from yt_dlp.postprocessor import PostProcessor

class MonPostProcesseur(PostProcessor):
    def run(self, info):
        self.to_screen(f"Traitement : {info['title']}")
        return [], info

with YoutubeDL() as ydl:
    ydl.add_post_processor(MonPostProcesseur(), when='post_process')
    ydl.download(['URL'])
```

---

## Dépendances

| Dépendance | Usage | Obligatoire |
|------------|-------|-------------|
| `ffmpeg` + `ffprobe` | Fusion vidéo/audio, conversion, post-processing | Fortement recommandé |
| `yt-dlp-ejs` + runtime JS (deno/node/bun) | Support complet YouTube | Fortement recommandé |
| `certifi` | Certificats SSL | Optionnel |
| `websockets` | Streams websocket | Optionnel |
| `requests` | Proxy HTTPS, connexions persistantes | Optionnel |
| `curl_cffi` | Impersonation navigateur (TLS fingerprint) | Optionnel |
| `mutagen` | Embed thumbnail dans certains formats | Optionnel |
| `pycryptodomex` | Déchiffrement AES-128 HLS | Optionnel |
| `secretstorage` | Cookies Chromium sur Linux (Gnome keyring) | Optionnel |

---

## Pertinent pour ce projet (`yt-mp3`)

Le flow minimal :

```python
from yt_dlp import YoutubeDL

def download_mp3(url: str, output_dir: str = '.') -> None:
    ydl_opts = {
        'format': 'm4a/bestaudio/best',
        'outtmpl': f'{output_dir}/%(title)s.%(ext)s',
        'postprocessors': [
            {
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            },
            {'key': 'FFmpegMetadata'},       # embed métadonnées
            {'key': 'EmbedThumbnail'},        # embed cover art
        ],
        'writethumbnail': True,
    }
    with YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
```

Dépendance système requise : **ffmpeg** (à installer séparément, pas via pip).
