# Desain Fitur: Mode Otomatis "Mulai Kalibrasi" (Opsional)

**Tanggal:** 2026-12-05  
**Status:** Disetujui melalui `/grill-me` (Siap untuk Implementation Plan)  
**Ukuran Perubahan:** Fitur Tambahan Terfokus (4 Task)

---

## 1. Tujuan & Konteks (Intent & Why)

Memudahkan **uji coba sendirian** (1 orang yang harus berjalan 2,5–4 meter dari laptop ke depan kamera) sekaligus memberikan kenyamanan bagi operator yang lebih memilih alur *hands-free* dibanding klik manual pada tombol `Mulai Kalibrasi`.

Fitur bersifat **opsional**: pengguna dapat memilih **Manual** (default aman saat aplikasi dibuka) atau **Otomatis** langsung di layar `2. Persiapan`.

---

## 2. Keputusan Desain dari `/grill-me`

1. **Syarat Pemicu & Stabilitas:** Mode Otomatis menghitung mundur **3,0 detik** hanya ketika seluruh indikator pra-tes (`PrecheckStatus.ready`) **hijau stabil** **DAN** peserta **berdiri diam** (pergeseran titik tengah bahu/pinggul relatif terhadap tinggi tubuh di bawah ambang toleransi `0.04`). Jika ada indikator menjadi tidak siap atau peserta bergerak, hitung mundur langsung reset ke 0.
2. **Penempatan UI & Default:** Kontrol pilihan **Mode Mulai: `Manual` | `Otomatis (Tahan Diam 3 Detik)`** diletakkan langsung di layar `2. Persiapan`, dengan default **`Manual`** saat aplikasi dibuka. Tombol `Mulai Kalibrasi` tetap dapat diklik manual kapan saja bahkan saat hitung mundur otomatis sedang berjalan.
3. **Umpan Balik Visual & Audio:** Selama hitung mundur 3 detik, layar preview video menampilkan **overlay besar** (`"SIAP! Kalibrasi otomatis dalam 3... 2... 1..."` menggunakan gaya `#CountdownOverlay` agar terbaca dari jarak 3–4 meter) disertai **bunyi beep pendek** (`app/assets/audio/siap_beep.wav`) sekali per detik (`3`, `2`, `1`) yang ikut mematuhi tombol *Mute*.
4. **Anti Infinite-Loop (Step-Out-to-Rearm + Tombol Manual):** Setelah `Kalibrasi Gagal`, `Batalkan / Ulangi`, atau `Buang & Ulangi Tes`, pemicu otomatis langsung masuk status **Dijeda (`DISARMED`)** agar tidak mengulang terus-menerus sementara peserta masih berdiri di depan kamera. Mode otomatis kembali aktif (`ARMED`) apabila:
   - Peserta melangkah keluar frame (`not precheck_ready` / tubuh tidak terdeteksi) secara kontinu minimal **1,0 detik** lalu masuk kembali (*hands-free* untuk uji coba sendirian), **ATAU**
   - Operator menekan tombol **`Aktifkan Auto-Start Lagi`** di layar `2. Persiapan`.

---

## 3. Pendekatan Arsitektur yang Dipertimbangkan

- **Pendekatan A (Ditolak) — Timer di UI (`QTimer` di `PrepScreen`):** Hanya mengamati boolean `PrecheckStatus.ready` dari `PrepScreen`. Kelemahannya: `PrepScreen` tidak memiliki koordinat `PoseFrame`, sehingga tidak dapat mengecek apakah peserta benar-benar berdiri diam atau baru berjalan melintas di tengah frame.
- **Pendekatan B (DIPILIH) — State Machine Murni `AutoStartTracker` (`app/core/auto_start.py`) dijalankan oleh `VisionWorker` + Double-Guard di `MainWindow`:**
  - `AutoStartTracker` menerima `(precheck_ready, pose, now_s)` di `VisionWorker` (100% deterministik, tanpa ketergantungan Qt, mudah diuji unit-test).
  - `MainWindow` menerapkan pengaman ganda di UI thread: memblokir pemicu otomatis ketika `Mode Darurat` (`override_checkbox`) aktif, dialog `Pengaturan` terbuka, user mengubah setelan kamera/sensor, atau layar aktif bukan `PrepScreen`.

---

## 4. Batasan & Pengaman Wajib

- **Mode Darurat (`override_checkbox`):** Tidak pernah memicu kalibrasi otomatis; mencentang Mode Darurat otomatis menjeda auto-start dan menyembunyikan overlay hitung mundur.
- **Perubahan Kamera/Rotasi/Mirror/Sensor & Dialog Pengaturan:** Langsung mereset hitung mundur otomatis agar layar tidak berpindah mendadak saat operator masih mengatur kamera.
- **Kompatibilitas Patch `< 100 KB`:** `siap_beep.wav` (~5 KB) dibundel di `app/assets/audio/` (masuk ke `FukudaFST-Full.zip`). Jika patch kode `< 100 KB` diterapkan pada instalasi lama yang belum memiliki `siap_beep.wav`, `AudioCuePlayer.play("siap_beep")` secara aman mengembalikan `False` tanpa error sehingga countdown visual dan pemicu otomatis tetap berjalan normal.
