# Ranking Shorts Automation (Local RankReel + Competitor Analyzer)

Ücretsiz, aboneliğe bağlı olmayan, uçtan uca **9:16 YouTube Ranking Shorts** üretim otomasyonu.

## Özellikler
1. **Rakip Analizi & Fikir Üretici (`analyze`)**: YouTube kanallarının `/shorts` sekmesini `yt-dlp` ile tarar; medyan izlenmeye göre **outlier (patlama yapan)** videoları, tekrar eden başlık kalıplarını ve yeni İngilizce 2 satırlık sıralama konularını çıkarır (`reports/` altına JSON + Markdown rapor yazar).
2. **İndirme & Akıllı 9:16 Ölçekleme (`clip_fetcher` + `video_builder`)**: TikTok, YouTube Shorts, Instagram Reels linklerini veya yerel MP4 dosyalarını otomatik alır; dikey klipleri tam doldurur, yatay kliplerin arkasına bulanık arka plan koyar.
3. **RankReel Tarzı Katman (`overlay_renderer`)**:
   - Üst güvenli alanda **2 satır**, anahtar kelimesi turkuaz (`#00E5FF`) vurgulu başlık.
   - Sol kenarda **1'den N'e** sıralama listesi (1 numarayı gizli tutup sadece sırası gelen klibin etiketini açar).
   - `shuffle` modu: 2..N sıralarını karıştırır, **1 numarayı her zaman en sona saklar** (izleyici tutma/retention taktiği).
4. **Çift Mod Desteği (`pure` / `voiceover`)**:
   - `pure`: Saf RankReel formatı (seslendirme yok, hızlı akış).
   - `voiceover`: Tek tutarlı sesle (`edge-tts` `en-US-AndrewNeural` veya `GEMINI_API_KEY` varsa `Sadaltager`) klip yorumu + kelime kelime parlayan karaoke `.ass` altyazı (YouTube *Reused Content* riskini düşürür).

## Kurulum
```bash
pip install -r requirements.txt
```
*(Sistemde `ffmpeg` ve `ffprobe` kurulu olmalıdır.)*

## Kullanım

### 1. Sentetik Demo Testi
```bash
python cli.py demo --mode pure
python cli.py demo --mode voiceover
```

### 2. Rakip Kanal Analizi
```bash
python cli.py analyze @KanalAdi --limit 30
```

### 3. Yeni Proje Oluşturma ve Render Alma
```bash
python cli.py init football_moments --mode voiceover
# projects/football_moments.json içindeki source linklerini ve etiketleri düzenleyin
python cli.py render projects/football_moments.json --mode voiceover --order shuffle
```
Çıktılar `output/` klasörüne kaydedilir.
