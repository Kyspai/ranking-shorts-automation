# Peak Reflexes — Günlük CEO & Sistem Raporu

## 2026-12-22 (08:01 UTC · HATA)

- **Tetikleyen:** `workflow_run` | **Son Autopilot Run:** [50962132900](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50962132900) (`failure`, deneme `2`, `2026-12-22T03:20:10Z`)
- **Konu & Video:** `clever_animals (RANKING GENIUS / ANIMAL MOVES)` | Süre: `—` | YouTube: — (Atlandı (run başarısız))
- **Klipler & Müzik:** `Selected 2/4 clips (HD=2, SD fallback=0)` | BGM: `—`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Uyarı (`atılmadı`)
- **Kanal Stoku:** `10` yayınlanmış Shorts · `48` benzersiz klip kullanıldı
- **Auto-Healer:** Kalıcı hata veya tekrar başarısızlığı — kullanıcı/kod müdahalesi gerekiyor.

### Gemini Kök Neden & Hotfix Önerisi
Selam Mühendis. Loglara ve hataya baktığımızda sistemin tam bir **"Veri Kıtlığı ve Katı Doğrulama (Strict Validation)"** duvarına çarptığını görüyoruz. 

İşte kök neden ve 3 maddelik net hotfix aksiyon planı:

1. **Kök Neden (Data & Validation Mismatches):**
   `yt-dlp` sorguları (`genius animal smart moment...` vb.) hedeflenen adet/süre/kalite kriterlerine uyan yeterli sayıda video indirememiş veya indirilen videolar FFmpeg ön işleminden geçerken filtrelere takılarak elenmiştir. Kod, talep edilen 4 klip yerine sadece 2 adet bulduğu için emniyet sibopunu (`RuntimeError`) tetikleyip pipeline'ı durdurmuştur.

2. **Aksiyon 1: Esnek Hata Toleransı (Fallback & Soft-Fail):**
   Python kodundaki `RuntimeError` fırlatan katı kontrol bloğunu yumuşat. İstenen sayı (4) bulunamasa bile, eldeki minimum miktar (örn: 2 veya 3) ile Shorts oluşturmaya devam edecek bir **fallback mekanizması** veya **dinamik sorgu genişletme** ekle.

3. **Aksiyon 2: Sorgu Çeşitlendirmesi ve `yt-dlp` Parametreleri:**
   Arama sorgularındaki `#shorts` zorunluluğunu kaldır veya alternatif anahtar kelimeler ekle. `yt-dlp` indirme filtrelerinde (duration, min-resolution) esneklik sağlayarak havuzdaki geçerli klip oranını

## 2026-12-21 (22:11 UTC · HATA)

- **Tetikleyen:** `workflow_run` | **Son Autopilot Run:** [50910225989](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50910225989) (`failure`, deneme `1`, `2026-12-21T22:05:01Z`)
- **Konu & Video:** `clever_animals (RANKING GENIUS / ANIMAL MOVES)` | Süre: `—` | YouTube: — (Atlandı (run başarısız))
- **Klipler & Müzik:** `Selected 2/4 clips (HD=2, SD fallback=0)` | BGM: `—`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Uyarı (`atılmadı`)
- **Kanal Stoku:** `10` yayınlanmış Shorts · `48` benzersiz klip kullanıldı
- **Auto-Healer:** Geçici hata/timeout olasılığına karşı `run 50910225989` otomatik yeniden tetiklendi (`rerun-failed-jobs`).

## 2026-12-20 (14:57 UTC · HATA)

- **Tetikleyen:** `workflow_run` | **Son Autopilot Run:** [50640390955](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50640390955) (`failure`, deneme `1`, `2026-12-20T14:55:48Z`)
- **Konu & Video:** `good_samaritans (RANKING BEST / KINDNESS MOMENTS)` | Süre: `—` | YouTube: — (Atlandı (run başarısız))
- **Klipler & Müzik:** `Selected 3/4 clips (HD=3, SD fallback=0)` | BGM: `—`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Uyarı (`atılmadı`)
- **Kanal Stoku:** `8` yayınlanmış Shorts · `40` benzersiz klip kullanıldı
- **Auto-Healer:** Geçici hata/timeout olasılığına karşı `run 50640390955` otomatik yeniden tetiklendi (`rerun-failed-jobs`).

## 2026-12-19 (07:43 UTC · SAĞLIKLI)

- **Tetikleyen:** `schedule` | **Son Autopilot Run:** [50404128448](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50404128448) (`success`, deneme `1`, `2026-12-18T22:44:03Z`)
- **Konu & Video:** `dog_reactions (RANKING FUNNIEST / DOG REACTIONS)` | Süre: `44.03s` | YouTube: https://www.youtube.com/shorts/06MPj2ii1Cc (Aktif (`200 OK` · RANKING FUNNIEST PET REACTIONS #shorts))
- **Klipler & Müzik:** `Selected 5/5 clips (HD=5, SD fallback=0)` | BGM: `funk_1003.mp3 (vol=0.18, duck=on)`
- **Gemini Vision Kesim:** Aktif (`Gemini Vision (gemini-3.5-flash) directed cuts: #5=clip1[18.2..27.2s], #4=clip3[49.0..57.5s], #3=clip4[5.2..14.2s], #2=clip2[4.2..13.2s], #1=clip0[18.0..26.5s]`)
- **Hook Yorum:** Atıldı (`No way #1 was even a dog, but that reaction was unbeatable! Did #2 actually fool them? 😂`)
- **Kanal Stoku:** `6` yayınlanmış Shorts · `30` benzersiz klip kullanıldı
- **Auto-Healer:** Müdahale gerekmedi.

## 2026-12-18 (14:57 UTC · HATA)

- **Tetikleyen:** `workflow_run` | **Son Autopilot Run:** [50320669537](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50320669537) (`failure`, deneme `1`, `2026-12-18T14:55:58Z`)
- **Konu & Video:** `trick_shots (RANKING UNREAL / TRICK SHOTS)` | Süre: `—` | YouTube: — (Atlandı (run başarısız))
- **Klipler & Müzik:** `Selected 4/5 clips (HD=4, SD fallback=0)` | BGM: `—`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Uyarı (`atılmadı`)
- **Kanal Stoku:** `4` yayınlanmış Shorts · `20` benzersiz klip kullanıldı
- **Auto-Healer:** Geçici hata/timeout olasılığına karşı `run 50320669537` otomatik yeniden tetiklendi (`rerun-failed-jobs`).

## 2026-12-17 (23:10 UTC · HATA)

- **Tetikleyen:** `workflow_run` | **Son Autopilot Run:** [50175979041](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/50175979041) (`cancelled`, deneme `1`, `2026-12-17T22:44:39Z`)
- **Konu & Video:** `trick_shots (RANKING UNREAL / TRICK SHOTS)` | Süre: `—` | YouTube: — (Atlandı (run başarısız))
- **Klipler & Müzik:** `Selected 5/5 clips (HD=5, SD fallback=0)` | BGM: `—`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Uyarı (`atılmadı`)
- **Kanal Stoku:** `4` yayınlanmış Shorts · `20` benzersiz klip kullanıldı
- **Auto-Healer:** Müdahale gerekmedi.

## 2026-12-16 (07:54 UTC · SAĞLIKLI)

- **Tetikleyen:** `schedule` | **Son Autopilot Run:** [49674222893](https://github.com/Kyspai/ranking-shorts-automation/actions/runs/49674222893) (`success`, deneme `1`, `2026-12-15T23:29:22Z`)
- **Konu & Video:** `last_second_saves (RANKING CRAZIEST / LAST SECOND SAVES)` | Süre: `32.83s` | YouTube: https://www.youtube.com/shorts/joqLaWB1Nzs (Aktif (`200 OK` · Ranking Craziest Last Second Saves Ever Caught 🤯 #shorts))
- **Klipler & Müzik:** `Selected 5/5 clips (HD=5, SD fallback=0)` | BGM: `funk_1003.mp3 (vol=0.15, duck=on)`
- **Gemini Vision Kesim:** UNKNOWN (`bilgi yok`)
- **Hook Yorum:** Atıldı (`Replayed Unreal Save three times already. What’s your honest #1?`)
- **Kanal Stoku:** `2` yayınlanmış Shorts · `10` benzersiz klip kullanıldı
- **Auto-Healer:** Müdahale gerekmedi.
