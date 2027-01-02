import difflib
import glob
import json
import os
import queue
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import tkinter as tk
import unicodedata
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

# ======================= CONFIG =======================
DB_PATH = "bm.db"
LIENS_DB_PATH = "liens.bd"
HISTO_DB_PATH = "histo.db"
FICHIER_LIENS = "liens.txt"
FICHIER_ANCIEN_JSON = "filtre-artistes.json"

PORT_SERVER = 8770
LARGEUR_POPUP = 480
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

# --- Migration / nettoyage (0 ou 1) ---
MIGRER_JSON_VERS_BD = 1             # 1 = importe automatiquement filtre-artistes.json dans liens.bd (sans doublon)
SUPPRIMER_TABLE_SANS_BIO_HISTO = 0  # 1 = supprime la table 'artistes_sans_bio' dans histo.db (sans toucher aux autres)

# --- Filtres d'ouverture (0 ou 1) ---
IGNORER_DEJA_EN_BD = 1              # 1 = n'ouvre pas les liens déjà présents dans bm.db
IGNORER_DEJA_RAFALES = 1            # 1 = n'ouvre pas les liens déjà présents dans r *.txt
IGNORER_DEJA_DANS_LIENS_BD = 1      # 1 = n'ouvre pas les liens déjà vérifiés dans liens.bd
REOUVRIR_SANS_BIO = 0               # 0 = ignore ceux sans bio | 1 = les revérifie (1 seule fois par session)
REOUVRIR_ERREURS = 0                # 0 = ignore les erreurs/indispo | 1 = les retente (1 seule fois par session)

# --- Comportement navigateur ---
AUTO_FERMER_ONGLET = 1              # 1 = ferme l'onglet d'arrière-plan après lecture | 0 = le laisse ouvert
DEBUG_BIO_CONSOLE = 1               # 1 = affiche les lignes vues quand aucune bio n'est trouvée | 0 = sobre
DELAI_ENTRE_LIENS_SEC = 1.5         # pause entre deux profils (en secondes)
DELAI_TIMEOUT_LECTURE_SEC = 55.0    # timeout max pour lire une page
DELAI_ATTENTE_CHARGEMENT_SEC = 2.5
DELAI_ALERTE_EXT_SEC = 5.0
DELAI_TIMEOUT_BIND_SEC = 10.0

# --- Détection d'incohérences ---
SEUIL_SIMILARITE_NOM = 0.45         # alerte si le nom FB diffère trop du nom dans liens.txt
# ======================================================

SEGMENTS_NON_PROFIL = {
    "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
    "stories", "groups", "marketplace", "notifications", "messages", "friends",
    "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
    "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
    "share", "permalink.php", "story.php", "video.php", "ads", "business",
}
ONGLETS_PROFIL = {"reels", "reels_tab", "videos", "photos", "about", "followers", "mentions"}
REGEX_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def raccourcir(texte, max_len=48):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


def normaliser_texte(texte):
    s = str(texte or "").strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def nettoyer_nom_artiste(nom):
    s = str(nom or "").replace("\u00a0", " ").strip()
    s = re.sub(r"[\s:.,;|/\\-]+$", "", s).strip()
    return s


def normaliser_lien_fb(raw_url):
    """Normalise une URL Facebook pour servir de clé unique fiable."""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    if s.startswith("www.") or s.startswith("facebook.com") or s.startswith("m.facebook.com"):
        s = "https://" + s
    try:
        u = urlparse(s)
    except Exception:
        return ""
    host = (u.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in ("m.facebook.com", "web.facebook.com", "mbasic.facebook.com", "touch.facebook.com"):
        host = "facebook.com"
    if host == "fb.watch":
        seg = [p for p in u.path.split("/") if p]
        return f"https://fb.watch/{seg[0].lower()}" if seg else ""
    if host != "facebook.com" and not host.endswith(".facebook.com"):
        return ""
    path = u.path.rstrip("/")
    if path.lower() == "/profile.php":
        qs = parse_qs(u.query)
        pid = (qs.get("id", [""])[0] or "").strip()
        if pid.isdigit():
            return f"https://facebook.com/profile.php?id={pid}"
        return ""
    segs = [p for p in path.split("/") if p]
    if not segs:
        return ""
    if segs[0].lower() in SEGMENTS_NON_PROFIL:
        return ""
    if len(segs) >= 2 and segs[1].lower() in ONGLETS_PROFIL:
        return f"https://facebook.com/{segs[0].lower()}"
    return f"https://facebook.com/{segs[0].lower()}"


def noms_incoherents(nom_fichier, nom_fb):
    nf = normaliser_texte(nettoyer_nom_artiste(nom_fichier))
    nb = normaliser_texte(nom_fb)
    if not nf or not nb:
        return False, ""
    if nf == nb or nf in nb or nb in nf:
        return False, ""
    toks_f = {t for t in nf.split() if len(t) >= 2}
    toks_b = {t for t in nb.split() if len(t) >= 2}
    if toks_f and toks_b and (toks_f & toks_b):
        return False, ""
    ratio = difflib.SequenceMatcher(None, nf, nb).ratio()
    if ratio < SEUIL_SIMILARITE_NOM:
        return True, f"Nom différent : fichier='{nom_fichier}' vs FB='{nom_fb}'"
    return False, ""


def trouver_chrome():
    if CHROME_PATH and os.path.isfile(CHROME_PATH):
        return CHROME_PATH
    if p := (shutil.which("chrome") or shutil.which("chrome.exe")):
        return p
    for c in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ):
        if c and os.path.isfile(c):
            return c
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
            ):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val, _ = winreg.QueryValueEx(k, None)
                        if val and os.path.isfile(val):
                            return val
                except OSError:
                    continue
    except ImportError:
        pass
    return None


def lister_profils_chrome():
    user_data = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")
    profils = []
    if not os.path.isdir(user_data):
        return [("Default", "Default")]
    info_cache = {}
    local_state = os.path.join(user_data, "Local State")
    if os.path.isfile(local_state):
        try:
            with open(local_state, "r", encoding="utf-8", errors="replace") as f:
                info_cache = (json.load(f).get("profile", {}).get("info_cache", {}) or {})
        except Exception:
            info_cache = {}
    if info_cache:
        for dossier, meta in sorted(info_cache.items()):
            profils.append((dossier, str(meta.get("name", "")).strip() or dossier))
    else:
        for ent in sorted(os.listdir(user_data)):
            if os.path.isdir(os.path.join(user_data, ent)) and (ent == "Default" or ent.startswith("Profile ")):
                profils.append((ent, ent))
    return profils if profils else [("Default", "Default")]


def assurer_liens_bd(db_path=LIENS_DB_PATH):
    """Crée la table unique 'liens' (1 nom, 1 lien) et 2 vues pratiques dans liens.bd."""
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS liens (
                lien TEXT PRIMARY KEY,
                nom TEXT DEFAULT '',
                bio TEXT DEFAULT '',
                a_bio INTEGER DEFAULT 0,
                statut TEXT DEFAULT '',
                categorie TEXT DEFAULT '',
                nb_followers INTEGER DEFAULT 0,
                nb_videos INTEGER DEFAULT 0,
                alerte TEXT DEFAULT '',
                raison TEXT DEFAULT '',
                date_scan TEXT DEFAULT ''
            )
            """
        )
        conn.execute("CREATE VIEW IF NOT EXISTS vue_avec_bio AS SELECT * FROM liens WHERE a_bio = 1")
        conn.execute("CREATE VIEW IF NOT EXISTS vue_sans_bio AS SELECT * FROM liens WHERE a_bio = 0")
        conn.commit()
    finally:
        conn.close()


def migrer_ancien_json_vers_bd(json_path=FICHIER_ANCIEN_JSON, db_path=LIENS_DB_PATH):
    """Importe une seule fois (INSERT OR IGNORE) filtre-artistes.json dans liens.bd."""
    if MIGRER_JSON_VERS_BD != 1 or not os.path.isfile(json_path):
        return 0
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"⚠️ Lecture impossible de '{json_path}' pour migration : {e}")
        return 0

    resultats = data.get("resultats", {}) if isinstance(data, dict) else {}
    if not isinstance(resultats, dict) or not resultats:
        return 0

    assurer_liens_bd(db_path)
    nb_ajoutes = 0
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        for cle, r in resultats.items():
            if not isinstance(r, dict):
                continue
            lien = normaliser_lien_fb(r.get("url_norm") or r.get("url") or cle)
            if not lien:
                continue
            nom = str(r.get("nom_fb") or "").strip() or str(r.get("nom") or "").strip()
            bio = str(r.get("bio") or "").strip()
            a_bio = 1 if bio else 0
            st_raw = str(r.get("statut") or "").strip()
            if st_raw == "ok" or a_bio == 1:
                statut = "avec_bio"
            elif st_raw == "sans_bio":
                statut = "sans_bio"
            else:
                statut = st_raw or "erreur"
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO liens
                    (lien, nom, bio, a_bio, statut, categorie, nb_followers, nb_videos, alerte, raison, date_scan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lien,
                    nom,
                    bio,
                    a_bio,
                    statut,
                    str(r.get("categorie") or "").strip(),
                    int(r.get("nb_followers", 0) or 0),
                    int(r.get("nb_videos", 0) or 0),
                    str(r.get("alerte") or "").strip(),
                    str(r.get("raison") or "").strip(),
                    str(r.get("date_scan") or datetime.now().strftime("%d-%m-%Y %H:%M:%S")),
                ),
            )
            if cur.rowcount > 0:
                nb_ajoutes += 1
        conn.commit()
    finally:
        conn.close()

    if nb_ajoutes > 0:
        print(f"📦 Migration auto : {nb_ajoutes} entrée(s) importée(s) depuis '{json_path}' vers '{db_path}'.")
    return nb_ajoutes


def supprimer_table_sans_bio_histo_si_demande():
    if SUPPRIMER_TABLE_SANS_BIO_HISTO != 1 or not os.path.isfile(HISTO_DB_PATH):
        return
    try:
        conn = sqlite3.connect(HISTO_DB_PATH, timeout=5.0)
        ex = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artistes_sans_bio'"
        ).fetchone()
        if ex:
            conn.execute("DROP TABLE artistes_sans_bio")
            conn.commit()
            print("🗑 Table 'artistes_sans_bio' supprimée de histo.db.")
        conn.close()
    except Exception as e:
        print(f"⚠️ Impossible de supprimer 'artistes_sans_bio' dans histo.db : {e}")


def charger_liens_verifies(db_path=LIENS_DB_PATH):
    """Retourne {lien: {'nom', 'statut', 'a_bio', ...}} depuis liens.bd."""
    assurer_liens_bd(db_path)
    res = {}
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        rows = conn.execute(
            "SELECT lien, nom, bio, a_bio, statut, categorie, nb_followers, nb_videos, alerte, raison, date_scan FROM liens"
        ).fetchall()
        conn.close()
        for lien, nom, bio, a_bio, statut, cat, foll, vid, alerte, raison, dt in rows:
            res[str(lien)] = {
                "lien": str(lien),
                "nom": str(nom or ""),
                "bio": str(bio or ""),
                "a_bio": int(a_bio or 0),
                "statut": str(statut or ""),
                "categorie": str(cat or ""),
                "nb_followers": int(foll or 0),
                "nb_videos": int(vid or 0),
                "alerte": str(alerte or ""),
                "raison": str(raison or ""),
                "date_scan": str(dt or ""),
            }
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    return res


def sauver_lien_bd(lien, nom, bio, a_bio, statut, categorie, nb_followers, nb_videos, alerte="", raison="", db_path=LIENS_DB_PATH):
    assurer_liens_bd(db_path)
    dt = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute(
            """
            INSERT INTO liens
                (lien, nom, bio, a_bio, statut, categorie, nb_followers, nb_videos, alerte, raison, date_scan)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lien) DO UPDATE SET
                nom = excluded.nom,
                bio = excluded.bio,
                a_bio = excluded.a_bio,
                statut = excluded.statut,
                categorie = excluded.categorie,
                nb_followers = excluded.nb_followers,
                nb_videos = excluded.nb_videos,
                alerte = excluded.alerte,
                raison = excluded.raison,
                date_scan = excluded.date_scan
            """,
            (
                str(lien),
                str(nom or ""),
                str(bio or ""),
                int(a_bio),
                str(statut or ""),
                str(categorie or ""),
                int(nb_followers or 0),
                int(nb_videos or 0),
                str(alerte or ""),
                str(raison or ""),
                dt,
            ),
        )
        conn.commit()
        conn.close()
        return dt
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde '{db_path}' : {e}")
        return ""


def charger_liens_bm_bd(db_path=DB_PATH):
    liens = set()
    if not os.path.isfile(db_path):
        print(f"⚠️ Base '{db_path}' introuvable.")
        return liens
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        cols = {c[1] for c in conn.execute("PRAGMA table_info(artistes)").fetchall()}
        if "lien_fb" in cols:
            for (lien,) in conn.execute("SELECT lien_fb FROM artistes").fetchall():
                ln = normaliser_lien_fb(lien)
                if ln:
                    liens.add(ln)
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    return liens


def charger_liens_rafales():
    liens = set()
    for chemin in sorted(glob.glob("r *.txt")):
        try:
            with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
                for raw in f:
                    for m in REGEX_URL.finditer(raw):
                        ln = normaliser_lien_fb(m.group(0))
                        if ln:
                            liens.add(ln)
        except Exception as e:
            print(f"⚠️ Erreur lecture '{chemin}' : {e}")
    return liens


def parser_liens_txt(chemin=FICHIER_LIENS):
    entrees = []
    alertes = []
    if not os.path.isfile(chemin):
        alertes.append(f"Fichier '{chemin}' introuvable.")
        return entrees, alertes

    vus = {}
    nom_courant = ""
    ligne_nom_courant = 0

    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        lignes = f.readlines()

    for num, raw in enumerate(lignes, start=1):
        txt = raw.replace("\u00a0", " ").strip()
        if not txt:
            continue

        m = REGEX_URL.search(txt)
        if m:
            url_raw = m.group(0).strip().rstrip(").,;")
            url_norm = normaliser_lien_fb(url_raw)
            if not url_norm:
                alertes.append(f"[liens.txt L{num}] URL invalide ignorée : {url_raw}")
                nom_courant = ""
                continue

            nom_clean = nettoyer_nom_artiste(nom_courant)
            if not nom_clean:
                alertes.append(f"[liens.txt L{num}] Lien sans nom : {url_raw}")

            if url_norm in vus:
                ancien_nom, ancienne_ligne = vus[url_norm]
                if normaliser_texte(ancien_nom) != normaliser_texte(nom_clean):
                    alertes.append(
                        f"[liens.txt L{num}] Doublon avec nom différent : '{nom_clean}' vs '{ancien_nom}' (L{ancienne_ligne}) → {url_raw}"
                    )
                else:
                    alertes.append(
                        f"[liens.txt L{num}] Doublon ignoré : '{nom_clean}' déjà vu L{ancienne_ligne}"
                    )
                nom_courant = ""
                continue

            vus[url_norm] = (nom_clean, num)
            entrees.append({
                "index": len(entrees) + 1,
                "nom_txt": nom_clean,
                "url": url_raw,
                "lien": url_norm,
            })
            nom_courant = ""
            ligne_nom_courant = 0
        else:
            if nom_courant:
                alertes.append(f"[liens.txt L{ligne_nom_courant}] Nom sans lien avant L{num} : '{nom_courant}'")
            nom_courant = txt
            ligne_nom_courant = num

    if nom_courant:
        alertes.append(f"[liens.txt L{ligne_nom_courant}] Dernier nom sans lien : '{nom_courant}'")

    return entrees, alertes


class FiltreArtistesApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Filtre Artistes")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.profil_actif = self.profils[0][0] if self.profils else "Default"

        self.reouvrir_sans_bio_var = tk.IntVar(value=REOUVRIR_SANS_BIO)
        self.fermer_onglet_var = tk.IntVar(value=AUTO_FERMER_ONGLET)

        self._lock = threading.Lock()
        self.exts_actives = {}
        self.cmd_par_ext = {}
        self.action_en_attente = None
        self.etape_en_cours = None
        self.ext_etait_actif = None

        self.en_cours_auto = False
        self.mode_pas_a_pas = False
        self.prochain_scan_ts = 0.0
        self.entree_en_cours = None
        self.deja_tentes_session = set()

        self.queue_events = queue.Queue()
        self.http_server = None

        self.entrees = []
        self.alertes_fichier = []
        self.alertes_runtime = []
        self.liens_bm = set()
        self.liens_rafales = set()
        self.liens_verifies = {}

        self.msg_statut = "Prêt."
        self.coul_statut = "#d4d4d8"
        self.msg_preview = ""

        self.lbl_prog = None
        self.lbl_badge_ext = None
        self.lbl_statut = None
        self.lbl_preview = None
        self.btn_auto = None

        assurer_liens_bd(LIENS_DB_PATH)
        migrer_ancien_json_vers_bd(FICHIER_ANCIEN_JSON, LIENS_DB_PATH)
        supprimer_table_sans_bio_histo_si_demande()
        self._charger_tout()
        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(200, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _charger_tout(self):
        self.entrees, self.alertes_fichier = parser_liens_txt(FICHIER_LIENS)
        self.liens_bm = charger_liens_bm_bd(DB_PATH)
        self.liens_rafales = charger_liens_rafales()
        self.liens_verifies = charger_liens_verifies(LIENS_DB_PATH)

        print(f"📄 Liens chargés depuis '{FICHIER_LIENS}'.")
        print(f"🗄️ Base '{LIENS_DB_PATH}' prête (table 'liens', vues 'vue_avec_bio' / 'vue_sans_bio').")
        if self.alertes_fichier:
            print(f"⚠️ Incohérences dans '{FICHIER_LIENS}' :")
            for a in self.alertes_fichier:
                print(f"   - {a}")

    def _maj_progression(self, position=None):
        if not self.lbl_prog or not self.lbl_prog.winfo_exists():
            return
        total = len(self.entrees)
        if total == 0:
            self.lbl_prog.config(text="0/0 liens")
            return
        if position is None:
            pos = sum(1 for e in self.entrees if self._doit_ignorer(e))
        else:
            pos = max(0, min(int(position), total))
        self.lbl_prog.config(text=f"{pos}/{total} liens")

    def _ajouter_alerte(self, texte):
        t = str(texte or "").strip()
        if not t:
            return
        if t not in self.alertes_runtime:
            self.alertes_runtime.append(t)
            print(f"   ⚠️ [INCOHÉRENCE] {t}")

    def _afficher_alertes_console(self):
        alertes = list(self.alertes_fichier) + list(self.alertes_runtime)
        for row in self.liens_verifies.values():
            if row.get("alerte"):
                txt = f"{row['alerte']} | {row['lien']}"
                if txt not in alertes:
                    alertes.append(txt)

        print("\n" + "=" * 70)
        print("⚠️ INCOHÉRENCES & ALERTES")
        print("=" * 70)
        if not alertes:
            print("Aucune incohérence détectée.")
        else:
            for a in alertes:
                print(f" - {a}")
        print("=" * 70)

    def _afficher_bilan_console(self):
        rows = list(self.liens_verifies.values())
        avec_bio = [r for r in rows if r.get("a_bio") == 1]
        sans_bio = [r for r in rows if r.get("statut") == "sans_bio"]
        autres = [r for r in rows if r.get("a_bio") == 0 and r.get("statut") != "sans_bio"]

        print("\n" + "=" * 70)
        print("📋 BILAN (liens.bd)")
        print("=" * 70)

        if avec_bio:
            print("\n--- AVEC BIO ---")
            for r in avec_bio:
                print(f"• {r['nom']} | cat={r['categorie'] or '—'} | followers={r['nb_followers']} | vidéos={r['nb_videos']}")
                print(f"  {r['lien']}")
                print(f"  BIO : {r['bio'].replace(chr(10), ' / ')}")

        if sans_bio:
            print("\n--- SANS BIO (a_bio = 0) ---")
            for r in sans_bio:
                print(f"• {r['nom']} | cat={r['categorie'] or '—'} | followers={r['nb_followers']} — {r['lien']}")

        if autres:
            print("\n--- ERREURS / INDISPONIBLES ---")
            for r in autres:
                print(f"• {r['nom']} [{r['statut']}] — {r['lien']} : {r['raison']}")

        print("=" * 70)

    def _doit_ignorer(self, entree):
        ln = entree["lien"]
        if ln in self.deja_tentes_session:
            return True
        if IGNORER_DEJA_EN_BD == 1 and ln in self.liens_bm:
            return True
        if IGNORER_DEJA_RAFALES == 1 and ln in self.liens_rafales:
            return True
        if IGNORER_DEJA_DANS_LIENS_BD == 1 and ln in self.liens_verifies:
            st = self.liens_verifies[ln].get("statut", "")
            if st == "sans_bio" and self.reouvrir_sans_bio_var.get() == 1:
                return False
            if st not in ("avec_bio", "sans_bio") and REOUVRIR_ERREURS == 1:
                return False
            return True
        return False

    def _prochaine_entree(self):
        for e in self.entrees:
            if not self._doit_ignorer(e):
                return e
        return None

    def _maj_statut(self, texte, couleur="#d4d4d8"):
        self.msg_statut = texte
        self.coul_statut = couleur
        if self.lbl_statut and self.lbl_statut.winfo_exists():
            self.lbl_statut.config(text=texte, fg=couleur)

    def _maj_preview(self, texte):
        self.msg_preview = texte
        if self.lbl_preview and self.lbl_preview.winfo_exists():
            self.lbl_preview.config(text=texte)

    def _maj_btn_auto(self):
        if self.btn_auto and self.btn_auto.winfo_exists():
            if self.en_cours_auto:
                self.btn_auto.config(text="⏸ Pause", bg="#d97706")
            else:
                self.btn_auto.config(text="▶ Démarrer", bg="#16a34a")

    def _nom_affiche_profil_dir(self, profil_dir):
        for d, nom in self.profils:
            if d.lower() == profil_dir.lower():
                return nom
        return profil_dir

    def _trouver_ext_pour_profil(self, profil_dir):
        now = time.time()
        target_dir = profil_dir.strip().lower()
        target_name = self._nom_affiche_profil_dir(profil_dir).strip().lower()
        with self._lock:
            vivants = [
                (eid, info) for eid, info in self.exts_actives.items()
                if (now - info.get("last_seen", 0.0)) <= DELAI_ALERTE_EXT_SEC
            ]
        for eid, info in vivants:
            if str(info.get("profil_dir", "")).strip().lower() == target_dir:
                return eid, info
        for eid, info in vivants:
            p = str(info.get("profil", "")).strip().lower()
            if p and (p == target_dir or p == target_name):
                return eid, info
        return None, None

    def _ouvrir_url_profil(self, url, profil):
        if not self.chrome_exe:
            print("❌ Chrome introuvable.")
            return False
        cmd = [self.chrome_exe]
        if profil and profil.strip():
            cmd.append(f"--profile-directory={profil.strip()}")
        cmd.append(url)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception as e:
            print(f"❌ Erreur Chrome : {e}")
            return False

    def _lancer_bind_auto(self):
        url = f"http://127.0.0.1:{PORT_SERVER}/bind?profil={quote(self.profil_actif)}"
        self.action_en_attente = {"profil_dir": self.profil_actif, "ts": time.time()}
        if self._ouvrir_url_profil(url, self.profil_actif):
            self._maj_statut("⏳ Connexion à bm-tabs-ext...", "#fde047")
        else:
            self.action_en_attente = None
            self.en_cours_auto = False
            self._maj_btn_auto()
            self._maj_statut("❌ Chrome introuvable.", "#fca5a5")

    def _demarrer_ou_pause(self):
        if self.en_cours_auto:
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut("⏸ En pause.", "#fde047")
            return
        self.en_cours_auto = True
        self.mode_pas_a_pas = False
        self._maj_btn_auto()
        self.prochain_scan_ts = 0.0
        self._lancer_suivant()

    def _un_seul(self):
        self.en_cours_auto = False
        self.mode_pas_a_pas = True
        self._maj_btn_auto()
        self._lancer_suivant()

    def _lancer_suivant(self):
        if self.etape_en_cours is not None:
            return
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._lancer_bind_auto()
            return

        entree = self._prochaine_entree()
        if not entree:
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_progression(len(self.entrees))
            self._maj_statut("✅ Terminé ! Plus aucun lien à vérifier.", "#86efac")
            print("\n✅ [FIN] Plus aucun lien à vérifier.")
            return

        self.deja_tentes_session.add(entree["lien"])
        self.entree_en_cours = entree
        self._maj_progression(entree["index"])
        token = secrets.token_hex(6)
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "ts": time.time()}
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "lire_bio",
                "url": entree["url"],
                "nom": entree["nom_txt"],
                "fermer_onglet": bool(self.fermer_onglet_var.get()),
                "attente_chargement_ms": int(DELAI_ATTENTE_CHARGEMENT_SEC * 1000),
                "debug_bio": bool(DEBUG_BIO_CONSOLE == 1),
                "sent": False,
                "ts": time.time(),
            }
        nom_aff = entree["nom_txt"] or "(sans nom)"
        print(f"\n🔍 [{entree['index']}/{len(self.entrees)}] {nom_aff} → {entree['lien']}")
        self._maj_statut(f"⏳ Lecture : {raccourcir(nom_aff, 38)}...", "#fde047")

    def _traiter_resultat_bio(self, data):
        entree = self.entree_en_cours
        self.entree_en_cours = None
        if not entree:
            return

        ok = bool(data.get("ok", False))
        status = str(data.get("status", "")).strip()
        nom_fb = str(data.get("nom_fb", "")).strip()
        bio = str(data.get("bio", "")).strip()
        categorie = str(data.get("categorie", "")).strip()
        nb_followers = int(data.get("nb_followers", 0) or 0)
        nb_videos = int(data.get("nb_videos", 0) or 0)
        raison = str(data.get("message", "")).strip()
        debug_info = str(data.get("debug_info", "")).strip()

        if status == "blocked":
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._ajouter_alerte(f"BLOCUS Facebook sur {entree['lien']} : {raison}")
            self._maj_statut("🛑 BLOCUS FACEBOOK — arrêt.", "#fca5a5")
            return

        # 1 seul nom : celui lu sur Facebook (repli sur liens.txt uniquement si vide)
        nom_final = nom_fb or entree["nom_txt"] or ""
        lien_final = entree["lien"]

        alerte_txt = ""
        if nom_fb and entree["nom_txt"]:
            incoh, msg_incoh = noms_incoherents(entree["nom_txt"], nom_fb)
            if incoh:
                alerte_txt = msg_incoh
                self._ajouter_alerte(f"{msg_incoh} | {lien_final}")

        if ok and bio:
            a_bio = 1
            statut_final = "avec_bio"
            print(f"   ✅ {nom_final or '(nom vide)'} | cat={categorie or '—'} | followers={nb_followers} | vidéos={nb_videos}")
            print(f"      BIO : {bio.replace(chr(10), ' / ')}")
            self._maj_statut(f"✅ {raccourcir(nom_final, 32)} — Bio OK", "#86efac")
            self._maj_preview(raccourcir(bio, 140))
        elif ok and not bio:
            a_bio = 0
            statut_final = "sans_bio"
            print(f"   ∅ {nom_final or '(nom vide)'} | SANS BIO | cat={categorie or '—'} | followers={nb_followers} | vidéos={nb_videos}")
            if debug_info and DEBUG_BIO_CONSOLE == 1:
                print(f"      🔎 Debug : {debug_info}")
            self._maj_statut(f"∅ {raccourcir(nom_final, 32)} — Sans bio", "#d4d4d8")
            self._maj_preview(f"Catégorie : {categorie or '—'}")
        else:
            a_bio = 0
            statut_final = status or "erreur"
            self._ajouter_alerte(f"Erreur sur {nom_final or lien_final} : [{statut_final}] {raison}")
            self._maj_statut(f"⚠ {raccourcir(nom_final or 'Profil', 28)} — {statut_final}", "#fdba74")
            self._maj_preview(raccourcir(raison, 140))

        if alerte_txt:
            self._maj_statut(f"⚠ INCOHÉRENCE : {raccourcir(alerte_txt, 42)}", "#fdba74")

        dt = sauver_lien_bd(
            lien=lien_final,
            nom=nom_final,
            bio=bio,
            a_bio=a_bio,
            statut=statut_final,
            categorie=categorie,
            nb_followers=nb_followers,
            nb_videos=nb_videos,
            alerte=alerte_txt,
            raison=raison,
        )
        self.liens_verifies[lien_final] = {
            "lien": lien_final,
            "nom": nom_final,
            "bio": bio,
            "a_bio": a_bio,
            "statut": statut_final,
            "categorie": categorie,
            "nb_followers": nb_followers,
            "nb_videos": nb_videos,
            "alerte": alerte_txt,
            "raison": raison,
            "date_scan": dt,
        }

        if self.mode_pas_a_pas:
            self.mode_pas_a_pas = False
            return
        if self.en_cours_auto:
            self.prochain_scan_ts = time.time() + DELAI_ENTRE_LIENS_SEC

    def _demarrer_serveur(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def _repondre(self, code, payload):
                try:
                    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.end_headers()
                    self.wfile.write(raw)
                except Exception:
                    pass

            def _lire_json(self):
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
                    data = json.loads(body)
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}

            def do_OPTIONS(self):
                self._repondre(200, {"ok": True})

            def do_GET(self):
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)

                if parsed.path == "/bind":
                    self._repondre(200, {"ok": True, "binding": True})
                    return

                if parsed.path == "/cmd_filtre":
                    ext_id = (params.get("ext_id", [""])[0] or "").strip()
                    profil_dir = (params.get("profil_dir", [""])[0] or "").strip()
                    profil = (params.get("profil", [""])[0] or "").strip()
                    cmd_out = None
                    if ext_id:
                        with app._lock:
                            ex = app.exts_actives.get(ext_id, {})
                            app.exts_actives[ext_id] = {
                                "profil_dir": profil_dir or ex.get("profil_dir", ""),
                                "profil": profil or ex.get("profil", ""),
                                "last_seen": time.time(),
                            }
                            cmd = app.cmd_par_ext.get(ext_id)
                            if cmd and not cmd.get("sent"):
                                cmd["sent"] = True
                                cmd_out = dict(cmd)
                    self._repondre(200, {"ok": True, "cmd": cmd_out})
                    return

                self._repondre(200, {"ok": True, "service": "filtre-artistes"})

            def do_POST(self):
                parsed = urlparse(self.path)
                data = self._lire_json()

                if parsed.path == "/log_ext":
                    msg = str(data.get("msg", "")).strip()
                    if msg and "Frame with ID 0 was removed" not in msg:
                        print(f"🧩 [FILTRE] {msg}")
                    with app._lock:
                        if app.etape_en_cours is not None:
                            app.etape_en_cours["ts"] = time.time()
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/bind_ext":
                    ext_id = str(data.get("ext_id", "")).strip()
                    profil_dir = str(data.get("profil_dir", "")).strip()
                    profil = str(data.get("profil", "")).strip()
                    if ext_id and profil_dir:
                        with app._lock:
                            app.exts_actives[ext_id] = {
                                "profil_dir": profil_dir,
                                "profil": profil,
                                "last_seen": time.time(),
                            }
                        app.queue_events.put(("bound", profil_dir))
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/done":
                    token = str(data.get("token", "")).strip()
                    accepte = False
                    with app._lock:
                        for eid, cmd in list(app.cmd_par_ext.items()):
                            if cmd.get("token") == token:
                                del app.cmd_par_ext[eid]
                                break
                        # Anti-décalage : n'accepte QUE le token de l'étape en cours !
                        if app.etape_en_cours and app.etape_en_cours.get("token") == token:
                            accepte = True
                    if accepte:
                        app.queue_events.put(("done", data))
                    else:
                        print("⏭ [IGNORÉ] Retour tardif d'un ancien onglet.")
                    self._repondre(200, {"ok": True})
                    return

                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SERVER), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur Filtre Artistes actif sur http://127.0.0.1:{PORT_SERVER}")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SERVER} occupé ({e}).")

    def _boucle_events(self):
        while True:
            try:
                ev = self.queue_events.get_nowait()
            except queue.Empty:
                break

            kind = ev[0]
            if kind == "bound":
                _, pdir = ev
                if self.action_en_attente and self.action_en_attente["profil_dir"].lower() == pdir.lower():
                    self.action_en_attente = None
                    if self.en_cours_auto or self.mode_pas_a_pas:
                        self._lancer_suivant()
            elif kind == "done":
                data = ev[1]
                tok = str(data.get("token", "")).strip()
                with self._lock:
                    valide = bool(self.etape_en_cours and self.etape_en_cours.get("token") == tok)
                    if valide:
                        self.etape_en_cours = None
                if valide:
                    self._traiter_resultat_bio(data)

        now = time.time()

        if self.action_en_attente and (now - self.action_en_attente["ts"]) > DELAI_TIMEOUT_BIND_SEC:
            self.action_en_attente = None
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut("🛑 bm-tabs-ext absent ou port 8770 manquant !", "#fca5a5")

        if self.etape_en_cours and (now - self.etape_en_cours["ts"]) > DELAI_TIMEOUT_LECTURE_SEC:
            entree = self.entree_en_cours
            with self._lock:
                self.etape_en_cours = None
            if entree:
                self._traiter_resultat_bio({"ok": False, "status": "timeout", "message": "Délai dépassé"})

        if (
            self.en_cours_auto
            and self.etape_en_cours is None
            and self.action_en_attente is None
            and now >= self.prochain_scan_ts
        ):
            self._lancer_suivant()

        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        est_pret = ext_id is not None
        if self.lbl_badge_ext and self.lbl_badge_ext.winfo_exists() and est_pret != self.ext_etait_actif:
            self.ext_etait_actif = est_pret
            if est_pret:
                self.lbl_badge_ext.config(text="🟢 EXT", fg="#86efac", bg="#14532d")
            else:
                self.lbl_badge_ext.config(text="⚪ EXT", fg="#d4d4d8", bg="#3f3f46")

        self.root.after(200, self._boucle_events)

    def _recharger(self):
        self.deja_tentes_session.clear()
        self._charger_tout()
        self._maj_progression()
        self._maj_statut("🔄 Rechargé.", "#86efac")

    def _reset_session(self):
        self.en_cours_auto = False
        self.mode_pas_a_pas = False
        self._maj_btn_auto()
        self.deja_tentes_session.clear()
        self.alertes_runtime.clear()
        self._maj_progression()
        self._maj_statut("🗑 Session réinitialisée (liens.bd conservé).", "#fde047")
        print("🗑 Session réinitialisée (liens.bd conservé).")

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        self.root.geometry(
            f"{w}x{h}+{20 if POSITION_BAS_GAUCHE == 1 else max(10, sw - w - 25)}+{max(10, sh - h - 90)}"
        )

    def _vider(self):
        for w in self.root.winfo_children():
            w.destroy()

    def _ouvrir_profil_selecteur(self):
        self._vider()
        tk.Label(
            self.root, text="👤 Choisis le profil Chrome :", bg="#18181b", fg="#f4f4f5",
            font=("Segoe UI", 10, "bold"), anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 4))

        lb = tk.Listbox(
            self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb",
            font=("Segoe UI", 9), relief="flat", height=min(10, max(4, len(self.profils))),
        )
        lb.pack(fill="x", padx=12, pady=(0, 8))
        idx_actif = 0
        for i, (dossier, nom) in enumerate(self.profils):
            if dossier.lower() == self.profil_actif.lower():
                idx_actif = i
            lb.insert(tk.END, f"{dossier} — {nom}")
        if self.profils:
            lb.selection_set(idx_actif)
            lb.see(idx_actif)
            lb.focus_set()

        def valider(_=None):
            sel = lb.curselection()
            if sel:
                self.profil_actif = self.profils[sel[0]][0]
                self.ext_etait_actif = None
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="Choisir", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self._placer_fenetre()

    def _nom_profil_affiche(self):
        for d, nom in self.profils:
            if d.lower() == self.profil_actif.lower():
                return f"{nom} ({d})" if nom.lower() != d.lower() else d
        return self.profil_actif

    def _afficher_vue_principale(self):
        self._vider()
        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 6))

        self.lbl_prog = tk.Label(
            f_top, text="", bg="#27272a", fg="#93c5fd",
            padx=7, pady=3, font=("Consolas", 8, "bold"),
        )
        self.lbl_prog.pack(side="left", padx=(0, 4))

        tk.Button(
            f_top, text=f"👤 {raccourcir(self._nom_profil_affiche(), 18)}",
            command=self._ouvrir_profil_selecteur, bg="#3f3f46", fg="#f4f4f5",
            relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.ext_etait_actif = None
        self.lbl_badge_ext = tk.Label(
            f_top, text="⚪ EXT", bg="#3f3f46", fg="#d4d4d8",
            padx=7, pady=3, font=("Segoe UI", 8, "bold"),
        )
        self.lbl_badge_ext.pack(side="left", padx=(0, 4))

        tk.Button(
            f_top, text="🔄", command=self._recharger,
            bg="#2563eb", fg="white", relief="flat", padx=8, pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        f_opts = tk.Frame(self.root, bg="#18181b")
        f_opts.pack(fill="x", padx=12, pady=(0, 6))
        tk.Checkbutton(
            f_opts, text="Réouvrir sans bio",
            variable=self.reouvrir_sans_bio_var,
            command=lambda: self._maj_progression(self.entree_en_cours["index"] if self.entree_en_cours else None),
            bg="#18181b", fg="#d4d4d8", selectcolor="#27272a",
            activebackground="#18181b", activeforeground="#f4f4f5", font=("Segoe UI", 8),
        ).pack(side="left")
        tk.Checkbutton(
            f_opts, text="Fermer l'onglet après lecture",
            variable=self.fermer_onglet_var,
            bg="#18181b", fg="#d4d4d8", selectcolor="#27272a",
            activebackground="#18181b", activeforeground="#f4f4f5", font=("Segoe UI", 8),
        ).pack(side="right")

        f_btn = tk.Frame(self.root, bg="#18181b")
        f_btn.pack(fill="x", padx=12, pady=(0, 6))

        self.btn_auto = tk.Button(
            f_btn, text="▶ Démarrer", command=self._demarrer_ou_pause,
            bg="#16a34a", fg="white", relief="flat", padx=10, pady=6,
            font=("Segoe UI", 9, "bold"),
        )
        self.btn_auto.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._maj_btn_auto()

        tk.Button(
            f_btn, text="⏭ +1", command=self._un_seul,
            bg="#2563eb", fg="white", relief="flat", padx=10, pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 4))

        tk.Button(
            f_btn, text="📋 Bilan", command=self._afficher_bilan_console,
            bg="#3f3f46", fg="white", relief="flat", padx=8, pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 4))

        tk.Button(
            f_btn, text="⚠ Alertes", command=self._afficher_alertes_console,
            bg="#3f3f46", fg="white", relief="flat", padx=8, pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 4))

        tk.Button(
            f_btn, text="🗑 Reset", command=self._reset_session,
            bg="#7f1d1d", fg="white", relief="flat", padx=8, pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        self.lbl_statut = tk.Label(
            self.root, text=self.msg_statut, bg="#18181b", fg=self.coul_statut,
            font=("Segoe UI", 8, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left",
        )
        self.lbl_statut.pack(fill="x", padx=12, pady=(2, 2))

        self.lbl_preview = tk.Label(
            self.root, text=self.msg_preview, bg="#18181b", fg="#a1a1aa",
            font=("Segoe UI", 8), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left",
        )
        self.lbl_preview.pack(fill="x", padx=12, pady=(0, 8))

        self._maj_progression(self.entree_en_cours["index"] if self.entree_en_cours else None)
        self._placer_fenetre()

    def _quitter(self):
        self.en_cours_auto = False
        if self.http_server is not None:
            try:
                self.http_server.shutdown()
                self.http_server.server_close()
            except Exception:
                pass
        self.root.destroy()

    def lancer(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self._quitter()


if __name__ == "__main__":
    FiltreArtistesApp().lancer()