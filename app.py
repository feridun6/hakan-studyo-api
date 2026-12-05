import os
import re
import json
import base64
import tempfile
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

def clean_video_title(raw_title):
    if not raw_title:
        return ""
    cleaned = re.sub(r'\(.*?\)|\[.*?\]', '', raw_title)
    cleaned = re.sub(r'(?i)(official|video|clip|klip|audio|lyrics|şarkı sözleri|canlı|performans|hd|4k|full)', '', cleaned)
    if '-' in cleaned:
        parts = [p.strip() for p in cleaned.split('-') if p.strip()]
        if len(parts) >= 2:
            cleaned = parts[-1]
    return re.sub(r'\s+', ' ', cleaned).strip(" -|•")

def extract_video_id(url):
    m = re.search(r'(?:v=|\/shorts\/|youtu\.be\/)([0-9A-Za-z_-]{11})', url)
    return m.group(1) if m else None

def download_via_piped(video_id, tmpdir):
    instances = [
        "https://pipedapi.kavin.rocks",
        "https://pipedapi.adminforge.de",
        "https://api.piped.private.coffee",
        "https://pipedapi.ducks.party"
    ]
    for base in instances:
        try:
            r = requests.get(f"{base}/streams/{video_id}", timeout=12)
            if not r.ok:
                continue
            data = r.json()
            title = data.get("title") or ""
            streams = data.get("audioStreams") or []
            if not streams:
                continue
            streams.sort(key=lambda x: x.get("bitrate", 0))
            audio_url = streams[0].get("url")
            if not audio_url:
                continue
            audio_resp = requests.get(audio_url, timeout=45)
            if audio_resp.ok and len(audio_resp.content) > 10000:
                out_path = os.path.join(tmpdir, "piped_audio.m4a")
                with open(out_path, "wb") as f:
                    f.write(audio_resp.content)
                return out_path, title
        except Exception:
            continue
    return None, ""

@app.route("/", methods=["GET"])
def health():
    cookie_loaded = bool(os.environ.get("YT_COOKIES_B64") or os.environ.get("YT_COOKIES"))
    return jsonify({
        "status": "ok",
        "service": "HAKAN TOPAK Söz Stüdyosu Bulut Motoru",
        "cookies_active": cookie_loaded
    })

@app.route("/extract", methods=["POST"])
def extract_from_link():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    api_key = (data.get("apiKey") or "").strip()
    hint = (data.get("hint") or "").strip()

    if not url:
        return jsonify({"error": "Lütfen geçerli bir YouTube veya Facebook linki girin."}), 400
    if not api_key:
        return jsonify({"error": "Gemini API anahtarı bulunamadı. Ayarlardan kaydedin."}), 400

    with tempfile.TemporaryDirectory() as tmpdir:
        downloaded_file = None
        raw_title = ""
        last_err = ""

        # Çerez okuma (hem Base64 hem düz metin destekli)
        cookie_path = None
        b64_env = os.environ.get("YT_COOKIES_B64", "").strip()
        raw_env = os.environ.get("YT_COOKIES", "").strip()

        if b64_env:
            try:
                decoded = base64.b64decode(b64_env).decode("utf-8", errors="ignore")
                cookie_path = os.path.join(tmpdir, "cookies.txt")
                with open(cookie_path, "w", encoding="utf-8", newline="\n") as cf:
                    cf.write(decoded)
            except Exception:
                cookie_path = None
        elif raw_env:
            # Tek satıra sıkışmış çerezleri otomatik düzelt
            fixed_lines = []
            for line in raw_env.splitlines():
                line = line.strip()
                if line:
                    fixed_lines.append(line)
            cookie_path = os.path.join(tmpdir, "cookies.txt")
            with open(cookie_path, "w", encoding="utf-8", newline="\n") as cf:
                cf.write("\n".join(fixed_lines) + "\n")

        out_tmpl = os.path.join(tmpdir, "audio.%(ext)s")
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "max_filesize": 45 * 1024 * 1024,
        }
        if cookie_path:
            ydl_opts["cookiefile"] = cookie_path

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                raw_title = info.get("title") or ""
                candidate = ydl.prepare_filename(info)
                if os.path.exists(candidate):
                    downloaded_file = candidate
                else:
                    files = [f for f in os.listdir(tmpdir) if not f.endswith(".txt")]
                    if files:
                        downloaded_file = os.path.join(tmpdir, files[0])
        except Exception as e:
            last_err = str(e)

        # Yedek Motor: yt-dlp engellenirse YouTube ID üzerinden doğrudan ses aynası kullan
        if not downloaded_file:
            vid = extract_video_id(url)
            if vid:
                downloaded_file, raw_title = download_via_piped(vid, tmpdir)

        if not downloaded_file or not os.path.exists(downloaded_file):
            return jsonify({"error": f"Videodan ses alınamadı: {last_err}"}), 400

        ext = os.path.splitext(downloaded_file)[1].lower()
        mime_map = {
            ".m4a": "audio/mp4",
            ".mp4": "audio/mp4",
            ".webm": "audio/webm",
            ".mp3": "audio/mpeg",
            ".ogg": "audio/ogg",
            ".wav": "audio/wav"
        }
        mime_type = mime_map.get(ext, "audio/mp4")

        with open(downloaded_file, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")

        guessed_title = clean_video_title(raw_title)

        prompt = f"""Sen uzman bir Türk Halk Müziği ve Anadolu sahne repertuarı transkripsiyon asistanısın.
Bu ses kaydını dikkatlice dinle. Arka plandaki bağlama, davul, zurna, org ve ortam gürültülerini tamamen yok say; yalnızca solistin söylediği şarkı/türkü sözlerini yazıya dök.
Ayrıca dinlediğin eserin bilinen adını (veya sözlerinden geçen ana adını) belirle.

Sadece aşağıdaki JSON formatında yanıt ver, başka hiçbir açıklama ekleme:
{{
  "song_title": "Tespit edilen şarkı / türkü adı",
  "category": "Türkü veya Oyun Havası veya Halay veya Slow / Damar veya Pop / Fantazi",
  "lyrics": "Kıta kıta düzenlenmiş şarkı sözleri"
}}

Kurallar:
1. Yöresel şive ve ağız özelliklerini (örneğin 'gidem', 'eyledün', 'geliyom') bozmadan duyduğun gibi yaz.
2. Enstrümantal ara nağmeleri [Ara Nağme] veya boşlukla ayır, sahnede kolay okunacak şekilde kıta kıta düzenle.
3. Video başlığı ipucu: {raw_title}
{f"Yöre / Sanatçı ipucu: {hint}" if hint else ""}"""

        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
        payload = {
            "contents": [{
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": audio_b64}}
                ]
            }],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json"
            }
        }

        try:
            resp = requests.post(endpoint, json=payload, timeout=120)
            res_json = resp.json()
            if not resp.ok:
                err_msg = res_json.get("error", {}).get("message", "Gemini API hatası")
                return jsonify({"error": err_msg}), 400

            raw_text = res_json["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(raw_text)

            final_title = (parsed.get("song_title") or guessed_title or "İsimsiz Eser").strip()
            final_lyrics = (parsed.get("lyrics") or "").strip()
            final_category = (parsed.get("category") or "Türkü").strip()

            return jsonify({
                "title": final_title,
                "category": final_category,
                "lyrics": final_lyrics
            })
        except Exception as e:
            return jsonify({"error": f"Söz çözümleme hatası: {str(e)}"}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
