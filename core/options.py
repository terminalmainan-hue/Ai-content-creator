"""Semua pilihan yang tampil di menu. Ubah di sini untuk menambah opsi."""

# Model pertama dipakai dulu; berikutnya cadangan bila sibuk atau kuota habis.
TEXT_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
TTS_MODELS = {
    "Kualitas terbaik": "gemini-3.8-flash-tts",
    "Lebih cepat dan hemat": "gemini-3.8-flash-lite-tts",
}

# label -> (nama bahasa untuk AI, batas laju bicara)
_WORDS = "2.2 words per second"
LANGUAGES = {
    "Indonesia": ("Indonesian", _WORDS),
    "Jawa": ("Javanese", _WORDS),
    "Bali": ("Balinese", _WORDS),
    "Bugis": ("Buginese", _WORDS),
    "Melayu": ("Standard Malay", _WORDS),
    "Inggris": ("English", "2.4 words per second"),
    "Arab": ("Modern Standard Arabic", "1.9 words per second"),
    "Mandarin": ("Mandarin Chinese (simplified)", "4 characters per second"),
    "Jepang": ("Japanese", "6 characters per second"),
    "Korea": ("Korean", "4.5 syllables per second"),
    "Hindi": ("Hindi", _WORDS),
    "Vietnam": ("Vietnamese", "3 words per second"),
    "Filipino": ("Filipino", _WORDS),
    "Spanyol": ("Spanish", "2.5 words per second"),
    "Portugis": ("Portuguese", "2.4 words per second"),
    "Prancis": ("French", "2.5 words per second"),
    "Jerman": ("German", "2 words per second"),
    "Turki": ("Turkish", "1.9 words per second"),
}

VOICES = {
    "Perempuan": {
        "Sulafat": "hangat", "Kore": "tegas", "Leda": "muda",
        "Aoede": "ringan", "Zephyr": "cerah", "Autonoe": "cerah",
        "Callirrhoe": "santai", "Despina": "halus", "Erinome": "jernih",
        "Laomedeia": "bersemangat", "Achernar": "lembut", "Gacrux": "dewasa",
        "Pulcherrima": "lugas", "Vindemiatrix": "lembut dan tenang",
    },
    "Laki-laki": {
        "Charon": "informatif", "Puck": "ceria", "Orus": "tegas",
        "Fenrir": "menggebu", "Enceladus": "berdesah", "Iapetus": "jernih",
        "Umbriel": "santai", "Algieba": "halus", "Algenib": "serak",
        "Rasalgethi": "informatif", "Alnilam": "tegas", "Schedar": "datar dan stabil",
        "Achird": "ramah", "Zubenelgenubi": "kasual", "Sadachbia": "lincah",
        "Sadaltager": "berwawasan",
    },
}

# Petunjuk gaya dikirim terpisah dari naskah, jadi tidak ikut dibacakan.
TONES = {
    "Natural": "",
    "Ceria dan energik": "cheerful, energetic",
    "Hangat dan ramah": "warm, friendly",
    "Profesional": "confident, professional, clear",
    "Persuasif (jualan)": "persuasive, enthusiastic",
    "Tenang": "calm, relaxed, soft",
    "Dramatis (bercerita)": "dramatic, suspenseful storytelling",
    "Lucu": "playful, humorous",
    "Inspiratif": "inspiring, heartfelt",
    "Dokumenter": "measured, authoritative documentary narration",
}

CONTENT_TYPES = [
    "Promosi produk", "Edukasi", "Bercerita", "Review", "Tutorial",
    "Berita / informasi", "Wisata / vlog", "Motivasi",
]

SIZES = {
    ("9:16", "720p"): (720, 1280), ("9:16", "1080p"): (1080, 1920),
    ("16:9", "720p"): (1280, 720), ("16:9", "1080p"): (1920, 1080),
}

# Susunan 5 bagian: (nama di menu, petunjuk singkat, tugas untuk AI)
PARTS = [
    ("Opening", "Pembuka yang memancing perhatian", "opening: a strong hook in the first words"),
    ("Pengenalan", "Perkenalkan topik, produk, atau masalah", "introduction: present the topic, product or problem"),
    ("Isi utama", "Bagian terpenting video", "main content: the key point or demonstration"),
    ("Manfaat", "Keunggulan, hasil, atau bukti", "benefit: why it matters to the viewer, only from what is visible or in the notes"),
    ("Closing", "Kesimpulan dan ajakan", "closing: wrap up and give a clear call to action"),
]
MAX_VIDEOS = 10  # batas video per permintaan Gemini

# Transisi antaradegan: nama di menu -> efek ffmpeg xfade (kosong = potong langsung)
TRANSITIONS = {
    "Halus (larut)": "fade",
    "Geser lembut": "smoothleft",
    "Lewat hitam": "fadeblack",
    "Tanpa transisi": "",
}

# Pola judul: nama di menu -> (rumus untuk AI, contoh gaya). Contoh hanya ditiru strukturnya.
AUTO_PATTERN = "Otomatis (campuran pola)"
TITLE_PATTERNS = {
    "Review": ("[quality word] + [product] + Review", "Luxury Miniature Model Cars Review"),
    "Produk spesifik": ("[brand and model] + [detail shown] + [scale or year]", "Nissan X-Trail 2018 Door Quality"),
    "Larangan + rahasia": ("Never [common action]! + The Secret [group] Know",
                           "Never Tear a Hot Wheels Car Package! 😱 The Secret Collectors Know 🚗🔥"),
    "Pertanyaan": ("Is This The Perfect [product]?", "Is This The Perfect Diecast Display?"),
    "Kontras": ("[striking claim], But There's a Catch", "This Model Car Looks Real, But There’s a Catch"),
    "Peluncuran": ("[product] is here", "Balkanic Diorama is here 🔥"),
    "Proses pembuatan": ("My custom [product] build process", "My custom Supra MK4 build process 🏎️💨"),
    "Kagum": ("WOW! + [quality word] + [product] + [scale]", "WOW! Realistic Modification Mustang GT 1/18 Scale"),
}
