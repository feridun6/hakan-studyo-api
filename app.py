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

def is_youtube_url(url):
    return bool(re.search(r'(youtube\.com|youtu\.be)', url, re.IGNORECASE))

def normalize_youtube_url(url):
    m = re.search(r'(?:v=|\/shorts\/|youtu\.be\/)([0-9A-Za-z_-]{11})', url)
    if m:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return url

@app.route("/", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "HAKAN TOPAK Söz Stüdyosu Bulut Motoru"})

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

    prompt = f"""Sen uzman bir Türk Halk Müziği ve Anadolu sahne repertuarı transkripsiyon asistanısın.
Bu kaydı dikkatlice dinle. Arka plandaki bağlama, davul, zurna, org ve ortam gürültülerini tamamen yok say; yalnızca solistin söylediği şarkı/türkü sözlerini yazıya dök.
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
{f"Yöre / Sanatçı ipucu: {hint}" if hint else ""}"""

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={api_key}"

    # 1. DURUM: YOUTUBE LİNKİ -> İndirme yok, çerez yok, bot hatası yok! Doğrudan Gemini'ye gider.
    if is_youtube_url(url):
        clean_yt = normalize_youtube_url(url)
        payload = {
            "contents": [{
                "parts": [
                    {"file_data": {"file_uri": clean_yt}},
                    {"text": prompt}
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
                err_msg = res_json.get("error", {}).get("message", "Gemini YouTube çözümleme hatası")
                return jsonify({"error": err_msg}), 400

            raw_text = res_json["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(raw_text)
            return jsonify({
                "title": (parsed.get("song_title") or "İsimsiz Eser").strip(),
                "category": (parsed.get("category") or "Türkü").strip(),
                "lyrics": (parsed.get("lyrics") or "").strip()
            })
        except Exception as e:
            return jsonify({"error": f"YouTube çözümleme hatası: {str(e)}"}), 500

    # 2. DURUM: FACEBOOK VEYA DİĞER LİNKLER -> yt-dlp ile indirip Gemini'ye gönderir
    with tempfile.TemporaryDirectory() as tmpdir:
        cookie_path = None
        b64_env = os.environ.get("YT_COOKIES_B64", "").strip()
        if b64_env:
            try:
                decoded = base64.b64decode(b64_env).decode("utf-8", errors="ignore")
                cookie_path = os.path.join(tmpdir, "cookies.txt")
                with open(cookie_path, "w", encoding="utf-8", newline="\n") as cf:
                    cf.write(decoded)
            except Exception:
                cookie_path = None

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
                downloaded_file = ydl.prepare_filename(info)
        except Exception as e:
            return jsonify({"error": f"Videodan ses alınamadı: {str(e)}"}), 400

        if not os.path.exists(downloaded_file):
            files = [f for f in os.listdir(tmpdir) if not f.endswith(".txt")]
            if not files:
                return jsonify({"error": "Ses dosyası indirilemedi."}), 400
            downloaded_file = os.path.join(tmpdir, files[0])

        with open(downloaded_file, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "contents": [{
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "audio/mp4", "data": audio_b64}}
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
            return jsonify({
                "title": (parsed.get("song_title") or "İsimsiz Eser").strip(),
                "category": (parsed.get("category") or "Türkü").strip(),
                "lyrics": (parsed.get("lyrics") or "").strip()
            })
        except Exception as e:
            return jsonify({"error": f"Söz çözümleme hatası: {str(e)}"}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
