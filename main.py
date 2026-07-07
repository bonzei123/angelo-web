import os
import csv
import urllib.parse
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

AUDIO_CACHE_DIR = "audio_cache"
CSV_FILE_PATH = "songs.csv"
# Highscores werden in den gemounteten Ordner gelegt für 100% Persistenz
HIGHSCORE_FILE = "audio_cache/highscores.csv"
SUPPORTED_EXTENSIONS = [".mp3", ".m4a", ".webm", ".ogg", ".wav"]

cache_task = None
stop_event = asyncio.Event()
cache_state = {
    "status": "idle",
    "total": 0,
    "current": 0,
    "song": "",
    "mode": ""
}

app = FastAPI(title="Music Scanner API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for directory in [AUDIO_CACHE_DIR, "static", "templates"]:
    if not os.path.exists(directory):
        os.makedirs(directory)


class PlayRequest(BaseModel):
    code: str
    force_redownload: bool = False  # <-- Neues Flag für defekte Files


class CacheRequest(BaseModel):
    force_overwrite: bool = False


class SongItem(BaseModel):
    title: str
    artist: str
    year: str
    Album: str
    YouTube: str
    code: str
    image: str
    edition: str


class BulkSongUpdate(BaseModel):
    songs: list[SongItem]


class Highscore(BaseModel):
    name: str
    score: int


def force_yt_music(link_or_id: str) -> str:
    if not link_or_id.startswith("http"):
        return f"https://music.youtube.com/watch?v={link_or_id}"
    parsed = urllib.parse.urlparse(link_or_id)
    if "youtu.be" in parsed.netloc:
        video_id = parsed.path.lstrip('/')
        return f"https://music.youtube.com/watch?v={video_id}"
    if "youtube.com" in parsed.netloc:
        query = urllib.parse.parse_qs(parsed.query)
        if "v" in query:
            return f"https://music.youtube.com/watch?v={query['v'][0]}"
    return link_or_id


def get_song_metadata(code: str) -> dict:
    if not os.path.exists(CSV_FILE_PATH):
        raise FileNotFoundError(f"Source of Truth '{CSV_FILE_PATH}' fehlt.")
    with open(CSV_FILE_PATH, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("code") == code:
                return row
    return None


def check_local_file(edition: str, code: str) -> str:
    edition_dir = os.path.join(AUDIO_CACHE_DIR, edition)
    if not os.path.exists(edition_dir): return None
    for ext in SUPPORTED_EXTENSIONS:
        file_path = os.path.join(edition_dir, f"{code}{ext}")
        if os.path.exists(file_path):
            return f"/audio/{edition}/{code}{ext}"
    return None


async def download_audio(link: str, edition: str, code: str) -> str:
    import yt_dlp
    music_link = force_yt_music(link)
    edition_dir = os.path.join(AUDIO_CACHE_DIR, edition)
    if not os.path.exists(edition_dir): os.makedirs(edition_dir)
    filename_base = os.path.join(edition_dir, code)

    ydl_opts = {
        'format': 'bestaudio/best',
        'outtmpl': filename_base + '.%(ext)s',
        'quiet': True,
        'nocheckcertificate': True,
        'js_runtime': 'node'
    }

    def run_yt_dlp():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(music_link, download=True)
            return ydl.prepare_filename(info)

    downloaded_filepath = await asyncio.to_thread(run_yt_dlp)
    return f"/audio/{edition}/{os.path.basename(downloaded_filepath)}"


async def cache_worker(force_overwrite: bool):
    global cache_state
    stop_event.clear()

    if not os.path.exists(CSV_FILE_PATH):
        cache_state["status"] = "error"
        return

    rows = []
    with open(CSV_FILE_PATH, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    cache_state["total"] = len(rows)
    cache_state["status"] = "running"
    cache_state["mode"] = "Erneuern" if force_overwrite else "Aktualisieren"

    for idx, row in enumerate(rows):
        if stop_event.is_set():
            cache_state["status"] = "stopped"
            return

        code = row.get("code")
        edition = row.get("edition")
        link = row.get("YouTube")

        cache_state["current"] = idx + 1
        cache_state["song"] = code

        file_exists = check_local_file(edition, code)

        if file_exists and not force_overwrite:
            continue

        if link:
            try:
                if force_overwrite and file_exists:
                    old_path = file_exists.replace("/audio/", f"{AUDIO_CACHE_DIR}/")
                    if os.path.exists(old_path):
                        os.remove(old_path)

                await download_audio(link, edition, code)

                for _ in range(10):
                    if stop_event.is_set():
                        cache_state["status"] = "stopped"
                        return
                    await asyncio.sleep(1)

            except Exception as e:
                print(f"Cache-Fehler bei {code}: {e}")

    cache_state["status"] = "finished"


@app.get("/api/songs")
def get_all_songs():
    if not os.path.exists(CSV_FILE_PATH):
        return []
    with open(CSV_FILE_PATH, mode='r', encoding='utf-8') as f:
        return list(csv.DictReader(f))


@app.post("/api/songs/bulk")
def update_all_songs(payload: BulkSongUpdate):
    temp_file = CSV_FILE_PATH + ".tmp"
    try:
        with open(temp_file, mode='w', encoding='utf-8', newline='') as f:
            fieldnames = ["title", "artist", "year", "Album", "YouTube", "code", "image", "edition"]
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for song in payload.songs:
                writer.writerow(song.model_dump())

        os.replace(temp_file, CSV_FILE_PATH)
        return {"success": True, "message": "Datenbank erfolgreich aktualisiert."}
    except Exception as e:
        if os.path.exists(temp_file):
            os.remove(temp_file)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/cache/stats")
def get_cache_stats():
    if not os.path.exists(CSV_FILE_PATH):
        return {"error": "CSV nicht gefunden"}

    stats = {}
    with open(CSV_FILE_PATH, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            ed = row.get("edition", "Unknown")
            code = row.get("code")

            if ed not in stats:
                stats[ed] = {"total": 0, "cached": 0, "missing": []}

            stats[ed]["total"] += 1
            if check_local_file(ed, code):
                stats[ed]["cached"] += 1
            else:
                stats[ed]["missing"].append(code)
    return stats


@app.get("/api/cache/progress")
def get_cache_progress():
    return cache_state


@app.post("/api/cache/start")
async def start_cache(req: CacheRequest):
    global cache_task
    if cache_state["status"] == "running":
        return {"message": "Cache-Prozess läuft bereits."}

    cache_task = asyncio.create_task(cache_worker(req.force_overwrite))
    return {"message": "Gestartet"}


@app.post("/api/cache/stop")
async def stop_cache():
    if cache_state["status"] == "running":
        stop_event.set()
        return {"message": "Stopp-Signal gesendet"}
    return {"message": "Kein aktiver Prozess"}


@app.post("/api/play")
async def play_audio(request: PlayRequest):
    metadata = get_song_metadata(request.code)
    if not metadata: raise HTTPException(status_code=404, detail="Code nicht gefunden.")

    edition, link = metadata.get("edition"), metadata.get("YouTube")

    # NEU: Fehlerhafte Cache-Datei löschen, falls Reparatur gefordert
    if request.force_redownload:
        existing_file = check_local_file(edition, request.code)
        if existing_file:
            abs_path = existing_file.replace("/audio/", f"{AUDIO_CACHE_DIR}/")
            if os.path.exists(abs_path):
                os.remove(abs_path)

    local_url = check_local_file(edition, request.code)
    if local_url:
        return {"success": True, "audio_url": local_url, "source": "local"}

    if not link:
        raise HTTPException(status_code=400, detail="Kein Link vorhanden.")

    downloaded_url = await download_audio(link, edition, request.code)
    return {"success": True, "audio_url": downloaded_url, "source": "youtube"}


@app.post("/api/solo/highscore")
def save_highscore(hs: Highscore):
    try:
        with open(HIGHSCORE_FILE, mode='a', encoding='utf-8', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([hs.name, hs.score])
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/solo/highscores")
def get_highscores():
    if not os.path.exists(HIGHSCORE_FILE):
        return []
    scores = []
    with open(HIGHSCORE_FILE, mode='r', encoding='utf-8') as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) == 2:
                scores.append({"name": row[0], "score": int(row[1])})
    return sorted(scores, key=lambda x: x["score"], reverse=True)[:10]


app.mount("/audio", StaticFiles(directory=AUDIO_CACHE_DIR), name="audio")
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_index():
    return FileResponse("templates/index.html")


@app.get("/settings")
def serve_settings():
    return FileResponse("templates/settings.html")


@app.get("/solo")
def serve_solo():
    return FileResponse("templates/solo.html")