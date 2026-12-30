
import json
import math
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

# ======================= CONFIG =======================
MODE = 1
FICHIER = "bmcd-afficher-par-date.txt"
FICHIER_LIENS_REELS = "liens-reels.txt"
DOSSIER_SORTIES = "sorties_chef"
FICHIER_MEMOIRE = "ouvrir-liens-memoire.json"
DB_PATH = "bm.db"
PROFIL_CHROME = "profil 4"

fermer_onglet = 1                        # 1 = en MODE 1, ferme l'onglet FB quitté quand tu passes à un autre | 0 = OFF
OUVRIR_DES_FERMETURE = 1                 # 1 = ouvre tout de suite quand un onglet se ferme / MAX monte | 0 = attend l'intervalle

MODE_TEMPS = 1                           # 1 = ouvre toutes les X sec si place libre | 0 = mode seuil
INTERVALLE_OUVERTURE_SEC = 10            # délai entre 2 ouvertures automatiques
NB_OUVERTURE_PAR_CYCLE = 1               # nb de liens ouverts par cycle (capé par MAX)
OUVRIR_EN_ARRIERE_PLAN = 1               # 1 = ouvre via bm-tabs-ext (sur tous les profils liés) | 0 = normal

EXPIRER_PAR_SILENCE = 0
TTL_VISIBLE_SEC = 30
TTL_HIDDEN_SEC = 120
TTL_EN_ATTENTE_SEC = 60

NB_OUVERTURE_DEPART = 4
SEUIL_OUVERTURE = 3
NB_A_OUVRIR_ENSUITE = 2
MAX_ONGLETS_OUVERTS = 3

artiste_deja_en_bd = 0
ouvrir_onglet_reels = 1
ouvrir_onglet_photos = 0
ouvrir_automatique = 1

OUVRIR_LOT1_AU_LANCEMENT = 1
PORT_SUIVI_ONGLETS = 8767
LARGEUR_POPUP = 475
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

FILTRER_JAMAIS_BD = 1
FILTRER_DEJA_PRIS_RAFALES = 1
FICHIER_RAFALE_EN_COURS = ""
# ======================================================

CLE_MEMOIRE_PROFILS_EXT = "__profils_ext__"
DELAI_SCAN_DEPART_SEC = 2.0
DELAI_ALERTE_EXT_SEC = 6.0
COOLDOWN_BIND_SEC = 15.0
GRACE_FERMETURE_SEC = 2.0
COOLDOWN_AUTO_SEC = 0.5
TTL_TOMBSTONE_SEC = 0.5
TTL_ATTENTE_EXACT_SEC = 25.0
INTERVALLE_SURVEILLANCE_MS = 100

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}

if len(sys.argv) > 1:
    FICHIER = sys.argv[1]
elif MODE == 2:
    FICHIER = FICHIER_LIENS_REELS

NB_OUVERTURE_DEPART = max(1, NB_OUVERTURE_DEPART)
SEUIL_OUVERTURE = max(0, SEUIL_OUVERTURE)
NB_A_OUVRIR_ENSUITE = max(1, NB_A_OUVRIR_ENSUITE)
MAX_ONGLETS_OUVERTS = max(1, int(MAX_ONGLETS_OUVERTS))
INTERVALLE_OUVERTURE_SEC = max(2, int(INTERVALLE_OUVERTURE_SEC))
NB_OUVERTURE_PAR_CYCLE = max(1, int(NB_OUVERTURE_PAR_CYCLE))
TTL_VISIBLE_SEC = max(5, int(TTL_VISIBLE_SEC))
TTL_HIDDEN_SEC = max(10, int(TTL_HIDDEN_SEC))
TTL_EN_ATTENTE_SEC = max(5, int(TTL_EN_ATTENTE_SEC))

MODE_ONGLET_INIT = "reels" if ouvrir_onglet_reels == 1 else ("photos" if ouvrir_onglet_photos == 1 else "normal")
if ouvrir_onglet_reels == 1 and ouvrir_onglet_photos == 1:
    print("⚠️ 'ouvrir_onglet_reels' et 'ouvrir_onglet_photos' sont tous les deux à 1 -> Reels prioritaire.")

MOTIF_URL = re.compile(r"https?://[^\s<>\"']+")
MOTIF_ARTISTE = re.compile(r"^\[\d+\s*contenu\(s\)\]\s*(.+?)\s*\(", re.IGNORECASE)
MOTIF_LOT = re.compile(r"^=+\s*LOT\b.*=+$", re.IGNORECASE)
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_PROFIL_P_ID = re.compile(r"-(\d{8,})$")
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")

SEGMENTS_NON_PROFIL = {
    "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
    "stories", "groups", "marketplace", "notifications", "messages", "friends",
    "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
    "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
    "share", "permalink.php", "story.php", "video.php", "ads", "business",
}
ONGLETS_PROFIL_REMPLACABLES = {
    "reels", "reels_tab", "videos", "photos", "about", "mentions",
    "followers", "friends", "community", "map", "reviews", "shop", "live",
}


def raccourcir(texte, max_len=42):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


def enlever_accents(texte):
    if not texte:
        return ""
    s = "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))
    for k, v in {"ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"}.items():
        s = s.replace(k, v)
    return s


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", str(texte or "")).lower().strip()


def cle_profil_chrome(dossier):
    return (dossier or "Default").strip().lower()


def est_lien_video(url):
    u = url.strip().lower()
    if not u.startswith("http"):
        return False
    if re.search(r"/reel/\d+", u) or re.search(r"/videos/(?:[^/]+/)?\d+", u):
        return True
    return any(x in u for x in ("/watch", "/share/v", "/share/r", "fb.watch", "video.php", "/posts/", "permalink.php", "story.php", "youtu.be/", "youtube.com/watch", "youtube.com/shorts/", "tiktok.com/", "instagram.com/reel/"))


def cle_profil_ou_url(url):
    u = (url or "").strip()
    if not u:
        return ""
    m = MOTIF_PROFIL_ID.search(u)
    if "profile.php" in u.lower() and m:
        return "id:" + m.group(1)
    try:
        parts = urlsplit(u)
    except ValueError:
        return u.rstrip("/").lower()
    host = parts.netloc.lower()
    if host.endswith("facebook.com") or host.endswith("fb.com"):
        segs = [s for s in parts.path.rstrip("/").split("/") if s]
        if segs and segs[0].lower() == "people" and (len(segs) == 3 or (len(segs) == 4 and segs[3].lower() in ONGLETS_PROFIL_REMPLACABLES)) and segs[2].isdigit():
            return "id:" + segs[2]
        if segs and segs[0].lower() == "p" and (len(segs) == 2 or (len(segs) == 3 and segs[2].lower() in ONGLETS_PROFIL_REMPLACABLES)):
            mp = MOTIF_PROFIL_P_ID.search(segs[1])
            if mp:
                return "id:" + mp.group(1)
        if segs and segs[0].lower() not in SEGMENTS_NON_PROFIL and (len(segs) == 1 or (len(segs) == 2 and segs[1].lower() in ONGLETS_PROFIL_REMPLACABLES)):
            return "u:" + segs[0].lower()
    return u.rstrip("/").lower()


def charger_artistes_bd(db_path=DB_PATH):
    index = {"jamais": {"par_profil": set(), "par_nom_sans_lien": set()}, "tous": {"par_profil": set(), "par_nom_sans_lien": set()}}
    if not db_path or not os.path.isfile(db_path):
        return index
    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
        if not cols:
            return index
        ci = {n: i for i, n in enumerate(cols)}
        for r in cur.execute("SELECT * FROM artistes").fetchall():
            try:
                est_jamais = int(r[ci["jamais"]] or 0) == 1 if "jamais" in ci else False
            except (TypeError, ValueError):
                est_jamais = False
            cibles = [index["tous"]] + ([index["jamais"]] if est_jamais else [])
            lien = str(r[ci["lien_fb"]] or "").strip() if "lien_fb" in ci else ""
            if lien:
                kp = cle_profil_ou_url(lien)
                if kp:
                    for c in cibles:
                        c["par_profil"].add(kp)
            else:
                for col_n in ("nom", "surnom"):
                    if col_n in ci and r[ci[col_n]]:
                        v = str(r[ci[col_n]]).strip()
                        kn, kns = normaliser_texte(v), enlever_accents(v).lower().strip()
                        for c in cibles:
                            if kn:
                                c["par_nom_sans_lien"].add(kn)
                            if kns:
                                c["par_nom_sans_lien"].add(kns)
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return index


def est_artiste_dans_index_bd(nom, url, sub_index):
    if not sub_index:
        return False
    kp = cle_profil_ou_url(url)
    if kp and kp in sub_index["par_profil"]:
        return True
    if nom:
        kn, kns = normaliser_texte(nom), enlever_accents(nom).lower().strip()
        if kn in sub_index["par_nom_sans_lien"] or (kns and kns in sub_index["par_nom_sans_lien"]):
            return True
    return False


def lister_profils_chrome():
    user_data = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")
    profils = []
    if not os.path.isdir(user_data):
        return profils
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
    return profils


def resoudre_profil_chrome(cible):
    s = (cible or "").strip()
    if not s:
        return "Default"
    profils = lister_profils_chrome()
    for dossier, nom in profils:
        if nom.lower() == s.lower() or dossier.lower() == s.lower():
            return dossier
    m = re.match(r"^profil\s+(\d+)$", s, re.IGNORECASE)
    if m:
        cand = f"Profile {m.group(1)}"
        for dossier, _ in profils:
            if dossier.lower() == cand.lower():
                return dossier
        return cand
    return s


def nom_affiche_profil(dossier):
    if not dossier:
        return "Default"
    for d, nom in lister_profils_chrome():
        if d.lower() == dossier.lower():
            return f"{nom} ({d})" if nom.lower() != d.lower() else d
    return dossier


def lister_fichiers_rafales():
    return sorted(fn for fn in os.listdir(".") if os.path.isfile(fn) and fn.lower().startswith("r ") and fn.lower().endswith(".txt")) if os.path.isdir(".") else []


def deduire_rafale_en_cours(chemin_source, rafales_dispo):
    if FICHIER_RAFALE_EN_COURS.strip():
        return FICHIER_RAFALE_EN_COURS.strip()
    base = os.path.basename(chemin_source or "").lower()
    m = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", base) or re.match(r"^([a-z0-9_-]+)-afficher-par-date\.txt$", base)
    if m:
        cible = f"r {m.group(1)}.txt".lower()
        return next((fn for fn in rafales_dispo if fn.lower() == cible), f"r {m.group(1)}.txt")
    return max(rafales_dispo, key=lambda fn: os.path.getmtime(fn)) if rafales_dispo else ""


def scanner_videos_rafales(rafales_dispo):
    index = {"par_profil": {}, "par_nom": {}}
    ignores = {m.lower() for m in MODELES_A_IGNORER}
    for fn in rafales_dispo:
        if not os.path.isfile(fn):
            continue
        try:
            with open(fn, "r", encoding="utf-8-sig", errors="replace") as f:
                texte = f.read()
        except OSError:
            continue
        matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
        for i, m in enumerate(matches):
            fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
            lignes = [l.strip() for l in texte[m.end():fin].splitlines() if l.strip()]
            nom, lien, nb_videos, idx_prem_vid = "", "", 0, None
            for idx, l in enumerate(lignes):
                if l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                    continue
                if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                    if idx_prem_vid is None:
                        idx_prem_vid = idx
                    nb_videos += 1
            if nb_videos == 0:
                continue
            for idx in range(idx_prem_vid if idx_prem_vid is not None else len(lignes)):
                l = lignes[idx]
                if l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                    continue
                if idx == idx_prem_vid - 1 and not l.lower().startswith("http") and (nom or lien):
                    continue
                if l.lower().startswith("http"):
                    lien = lien or l
                elif not nom:
                    nom = l
            if lien and (kp := cle_profil_ou_url(lien)):
                index["par_profil"].setdefault(kp, []).append((fn, nb_videos))
            if nom:
                kn, kns = normaliser_texte(nom), enlever_accents(nom).lower().strip()
                if kn:
                    index["par_nom"].setdefault(kn, []).append((fn, nb_videos))
                if kns and kns != kn:
                    index["par_nom"].setdefault(kns, []).append((fn, nb_videos))
    return index


def trouver_videos_artiste(nom, url, index_rafales, rafale_en_cours):
    trouves = []
    kp = cle_profil_ou_url(url)
    if kp and kp in index_rafales["par_profil"]:
        trouves.extend(index_rafales["par_profil"][kp])
    if not trouves and nom:
        kn, kns = normaliser_texte(nom), enlever_accents(nom).lower().strip()
        trouves.extend(index_rafales["par_nom"].get(kn) or index_rafales["par_nom"].get(kns) or [])
    if not trouves:
        return None
    par_fic = {}
    for fn, nb in trouves:
        par_fic[fn] = par_fic.get(fn, 0) + nb
    rc_low = (rafale_en_cours or "").lower()
    if rc_low:
        for fn, nb in par_fic.items():
            if os.path.basename(fn).lower() == rc_low:
                return ("en_cours", fn, nb)
    for fn, nb in par_fic.items():
        return ("autre", fn, nb)
    return None


def charger_memoire():
    if not os.path.isfile(FICHIER_MEMOIRE):
        return {}
    try:
        with open(FICHIER_MEMOIRE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def sauver_memoire(data):
    try:
        tmp = FICHIER_MEMOIRE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
        os.replace(tmp, FICHIER_MEMOIRE)
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde mémoire '{FICHIER_MEMOIRE}' : {e}")


def cle_fichier_memoire(chemin):
    return os.path.normcase(os.path.abspath(chemin))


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
            for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"):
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


def trouver_fichier(nom, preferer_recent=True):
    if not nom:
        return None
    if os.path.dirname(nom) and os.path.isfile(nom):
        return nom
    base = os.path.basename(nom) if os.path.dirname(nom) else nom
    noms_cands = [base]
    m1 = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", base, re.IGNORECASE)
    m2 = re.match(r"^([a-z0-9_-]+)-afficher-par-date\.txt$", base, re.IGNORECASE)
    if m1:
        noms_cands.append(f"{m1.group(1)}-afficher-par-date.txt")
    elif m2:
        noms_cands.append(f"afficher-par-date-{m2.group(1)}.txt")
    trouves, vus = [], set()
    for n in noms_cands:
        for p in (n, os.path.join(DOSSIER_SORTIES, n)):
            if os.path.isfile(p):
                cle = os.path.normcase(os.path.abspath(p))
                if cle not in vus:
                    vus.add(cle)
                    trouves.append(p)
    return (max(trouves, key=lambda p: os.path.getmtime(p)) if preferer_recent else trouves[0]) if trouves else None


def lister_fichiers_disponibles():
    trouves, vus = [], set()
    for d in (".", DOSSIER_SORTIES):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            low = fn.lower()
            if not low.endswith(".txt"):
                continue
            chemin = fn if d == "." else os.path.join(d, fn)
            if os.path.isfile(chemin) and (low == FICHIER_LIENS_REELS.lower() or "afficher-par-date" in low or "liens-reels" in low):
                cle = os.path.normcase(os.path.abspath(chemin))
                if cle not in vus:
                    vus.add(cle)
                    trouves.append(chemin)
    return trouves


def transformer_url(url, mode_onglet):
    if mode_onglet not in ("reels", "photos"):
        return url
    cible_path = "reels" if mode_onglet == "reels" else "photos"
    cible_sk = "reels_tab" if mode_onglet == "reels" else "photos"
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url
    host = parts.netloc.lower()
    if not (host.endswith("facebook.com") or host.endswith("fb.com")):
        return url
    segs = [s for s in parts.path.rstrip("/").split("/") if s]
    if not segs:
        return url
    if segs[0].lower() == "profile.php":
        params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if k.lower() != "sk"]
        if not any(k.lower() == "id" for k, _ in params):
            return url
        params.append(("sk", cible_sk))
        return urlunsplit((parts.scheme or "https", parts.netloc, "/profile.php", urlencode(params), ""))
    if segs[0].lower() not in SEGMENTS_NON_PROFIL and (len(segs) == 1 or (len(segs) == 2 and segs[1].lower() in ONGLETS_PROFIL_REMPLACABLES)):
        return urlunsplit((parts.scheme or "https", parts.netloc, f"/{segs[0]}/{cible_path}/", "", ""))
    return url


def detecter_mode_fichier(chemin, mode_defaut):
    nom = os.path.basename(chemin).lower()
    return 2 if "liens-reels" in nom else (1 if "afficher-par-date" in nom else mode_defaut)


def extraire_liens(chemin, mode_fichier, mode_onglet):
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        lignes = f.read().splitlines()
    liens, vus = [], set()
    if mode_fichier == 2:
        nom_en_attente = ""
        for raw in lignes:
            l = raw.strip()
            if not l or MOTIF_LOT.match(l):
                nom_en_attente = ""
                continue
            urls = MOTIF_URL.findall(l)
            if urls:
                for url in urls:
                    up = transformer_url(url.rstrip(".,;)"), mode_onglet)
                    if up.lower() not in vus:
                        vus.add(up.lower())
                        liens.append((nom_en_attente, up))
                nom_en_attente = ""
            else:
                nom_en_attente = l
    else:
        dernier_nom = ""
        for raw in lignes:
            l = raw.strip()
            if not l:
                continue
            if m_art := MOTIF_ARTISTE.match(l):
                dernier_nom = m_art.group(1).strip()
                continue
            for url in MOTIF_URL.findall(l):
                up = transformer_url(url.rstrip(".,;)"), mode_onglet)
                if up.lower() not in vus:
                    vus.add(up.lower())
                    liens.append((dernier_nom, up))
    return liens


def ouvrir_lot_chrome(chrome_exe, urls, profil_chrome="", log=True):
    if not chrome_exe or not urls:
        return False
    cmd = [chrome_exe]
    if profil_chrome.strip():
        cmd.append(f"--profile-directory={profil_chrome.strip()}")
    cmd.extend(urls)
    try:
        if log:
            print(f"🚀 [CHROME] {chrome_exe} --profile-directory={profil_chrome.strip() or 'Default'} ({len(urls)} URL)")
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        print(f"❌ Erreur lancement Chrome : {e}")
        return False


class OuvrirLiensApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Ouvrir Liens — Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profil_chrome = resoudre_profil_chrome(PROFIL_CHROME)
        self.mode_fichier = MODE
        self.mode_onglet = MODE_ONGLET_INIT
        self.mode_temps = (MODE_TEMPS == 1)
        self.fermer_onglet = (fermer_onglet == 1)
        self.intervalle_ouverture = float(INTERVALLE_OUVERTURE_SEC)
        self.nb_par_cycle = int(NB_OUVERTURE_PAR_CYCLE)

        self.nb_depart = NB_OUVERTURE_DEPART
        self.seuil_ouverture = SEUIL_OUVERTURE
        self.nb_ensuite = NB_A_OUVRIR_ENSUITE
        self.max_onglets = MAX_ONGLETS_OUVERTS
        self.ttl_visible = float(TTL_VISIBLE_SEC)
        self.ttl_hidden = float(TTL_HIDDEN_SEC)
        self.ttl_attente = float(TTL_EN_ATTENTE_SEC)
        self.taille_lot = self.nb_depart
        self.ouvrir_auto = (ouvrir_automatique == 1)
        self.chemin_fichier = trouver_fichier(FICHIER) or FICHIER
        self.rafale_en_cours = ""
        self.rafale_forcee = False

        self.liens_bruts, self.cles_liens_bruts, self.cles_liens_utiles, self.liens = [], set(), set(), []
        self.sautes_autre, self.deja_signales_autre = [], set()
        self.nb_sautes_en_cours = self.nb_sautes_bd = self.idx_lot = self.nb_lots = 0
        self.en_selecteur = False
        self.memoire = charger_memoire()
        self.deja_ouverts = set()

        # Association persistante profil Chrome (ex: "profile 5") <-> ext_id unique de bm-tabs-ext v1.4
        self._lock_ext = threading.Lock()
        brut_map = self.memoire.get(CLE_MEMOIRE_PROFILS_EXT, {})
        self.profils_ext_map = {str(k).strip().lower(): str(v).strip() for k, v in brut_map.items() if k and v} if isinstance(brut_map, dict) else {}
        self.ts_ext_par_profil = {}
        self.tabs_exact_par_profil = {}
        self.dernier_bind_ts = {}
        self.urls_a_ouvrir_ext = []
        self.ts_dernier_tabs_exact = 0.0
        self.ts_dernier_hb_tm = 0.0
        self._etat_conn_affiche = None
        self._lbl_ext_badge = None
        self._lbl_alerte_ext = None
        self._frame_ctx = None

        self.queue_events = queue.Queue()
        self.http_server = None
        self.extension_connectee = False
        self.extension_exacte_active = False
        self.tabs_exact_list = []
        self.dernier_nb_exact = -1

        self.demarrage_amorce_fait = False
        self.onglets_actifs = {}
        self.tabs_fermes = {}
        self.en_attente_chargement = {}
        self.fermetures_en_cours = {}
        self.pret_auto_ts = self.dernier_auto_ts = self.prochaine_ouverture_ts = 0.0
        self._dernier_maj_compteur_sec = -1

        self.var_lot = tk.StringVar(value="1")
        self.var_depart = tk.StringVar(value=str(self.nb_depart))
        self.var_seuil = tk.StringVar(value=str(self.seuil_ouverture))
        self.var_ensuite = tk.StringVar(value=str(self.nb_ensuite))
        self.var_max_onglets = tk.StringVar(value=str(self.max_onglets))
        self.var_intervalle = tk.StringVar(value=str(int(self.intervalle_ouverture)))
        self.var_par_cycle = tk.StringVar(value=str(self.nb_par_cycle))
        self.msg_statut, self.coul_statut = "", "#d4d4d8"

        self._demarrer_serveur_suivi()
        print("👤 Profils Chrome détectés :")
        for d, n in lister_profils_chrome():
            tags = []
            if self.profil_chrome and d.lower() == self.profil_chrome.lower():
                tags.append("ACTIF")
            if cle_profil_chrome(d) in self.profils_ext_map:
                tags.append("EXT LIÉE")
            suffix = f"  <-- {', '.join(tags)}" if tags else ""
            print(f"   - {d} -> '{n}'{suffix}")
        print(f"🌐 Chrome : {self.chrome_exe or 'INTROUVABLE'}")
        print(
            f"⚙️ MAX={self.max_onglets} STRICT | "
            f"ARRIÈRE-PLAN={'ON (bm-tabs-ext v1.4 par profil)' if OUVRIR_EN_ARRIERE_PLAN == 1 else 'OFF'} | "
            f"FermerOnglet(M1)={'ON' if self.fermer_onglet else 'OFF'} | "
            f"Auto={'TEMPS (+%d/%ds)' % (self.nb_par_cycle, int(self.intervalle_ouverture)) if self.mode_temps else 'DÉTECT'} | "
            f"DèsFermeture={'ON' if OUVRIR_DES_FERMETURE == 1 else 'OFF'}"
        )

        if not self.chrome_exe:
            self.msg_statut, self.coul_statut = "❌ Chrome introuvable (renseigne CHROME_PATH)", "#fca5a5"
        else:
            self._lancer_bind_ext_si_besoin(self.profil_chrome)
            self.charger_fichier(self.chemin_fichier, reset_index=True, ouvrir_si_possible=(OUVRIR_LOT1_AU_LANCEMENT == 1), au_demarrage=True)

        self._afficher_vue_principale()
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(INTERVALLE_SURVEILLANCE_MS, self._boucle_surveillance)

    def _utiliser_memoire_ouverts(self):
        return self.mode_fichier == 1

    def _fermer_onglet_actif_effectif(self):
        return self.mode_fichier == 1 and self.fermer_onglet

    def _sauver_profils_ext_map(self):
        with self._lock_ext:
            copie = dict(self.profils_ext_map)
        self.memoire = charger_memoire()
        self.memoire[CLE_MEMOIRE_PROFILS_EXT] = copie
        sauver_memoire(self.memoire)

    def _profil_est_lie(self, dossier=None):
        pkey = cle_profil_chrome(dossier if dossier is not None else self.profil_chrome)
        with self._lock_ext:
            return pkey in self.profils_ext_map

    def _est_sur_profil_extension(self):
        return self._profil_est_lie(self.profil_chrome)

    def _resoudre_profil_depuis_ext(self, ext_id, profil_envoye):
        ext_id = str(ext_id or "").strip()
        p_norm = str(profil_envoye or "").strip().lower()
        with self._lock_ext:
            if ext_id:
                for pk, eid in self.profils_ext_map.items():
                    if eid == ext_id:
                        return pk
            if p_norm and p_norm in self.profils_ext_map:
                if not ext_id or self.profils_ext_map[p_norm] == ext_id:
                    return p_norm
        return ""

    def _lancer_bind_ext_si_besoin(self, dossier):
        if not self.chrome_exe or not dossier:
            return False
        if self._profil_est_lie(dossier):
            return False
        pkey = cle_profil_chrome(dossier)
        now = time.monotonic()
        if (now - self.dernier_bind_ts.get(pkey, 0.0)) < COOLDOWN_BIND_SEC:
            return False
        self.dernier_bind_ts[pkey] = now
        url_bind = f"http://127.0.0.1:{PORT_SUIVI_ONGLETS}/bind?profil={quote(dossier)}"
        print(f"🔗 [BIND] Association automatique de bm-tabs-ext pour '{nom_affiche_profil(dossier)}'...")
        return ouvrir_lot_chrome(self.chrome_exe, [url_bind], dossier, log=False)

    def _etat_connexion_chrome(self):
        pkey = cle_profil_chrome(self.profil_chrome)
        now = time.monotonic()
        with self._lock_ext:
            lie = pkey in self.profils_ext_map
            ts_ext = self.ts_ext_par_profil.get(pkey, 0.0)
            ts_tm = self.ts_dernier_hb_tm
        if lie and ts_ext > 0.0 and (now - ts_ext) <= DELAI_ALERTE_EXT_SEC:
            return "ext"
        if not lie:
            return "bind"
        if ts_tm > 0.0 and (now - ts_tm) <= DELAI_ALERTE_EXT_SEC:
            return "tm"
        return "off"

    def _maj_statut_ext_ui(self, forcer=False):
        if self.en_selecteur:
            return
        etat = self._etat_connexion_chrome()
        if not forcer and etat == self._etat_conn_affiche:
            return
        self._etat_conn_affiche = etat
        if self._lbl_ext_badge is not None and self._lbl_ext_badge.winfo_exists():
            if etat == "ext":
                self._lbl_ext_badge.config(text="🟢 EXT", bg="#14532d", fg="#86efac")
            elif etat == "bind":
                self._lbl_ext_badge.config(text="🔗 BIND", bg="#1e3a8a", fg="#bfdbfe")
            elif etat == "tm":
                self._lbl_ext_badge.config(text="🟡 TM", bg="#713f12", fg="#fef08a")
            else:
                self._lbl_ext_badge.config(text="🔴 EXT", bg="#7f1d1d", fg="#fecaca")
        if self._lbl_alerte_ext is not None and self._lbl_alerte_ext.winfo_exists():
            if etat == "ext":
                self._lbl_alerte_ext.pack_forget()
            elif etat == "bind":
                self._lbl_alerte_ext.config(
                    text=f"🔗 Liaison bm-tabs-ext v1.4 pour '{nom_affiche_profil(self.profil_chrome)}' — Recharge EXT (v1.4) si l'onglet reste ouvert !",
                    bg="#1e3a8a",
                    fg="#dbeafe",
                )
                if self._frame_ctx is not None and self._frame_ctx.winfo_exists():
                    self._lbl_alerte_ext.pack(fill="x", padx=12, pady=(0, 3), before=self._frame_ctx)
            elif etat == "tm":
                self._lbl_alerte_ext.config(
                    text=f"⚠️ bm-tabs-ext v1.4 inactive sur '{self.profil_chrome}' — Recharge l'extension (chrome://extensions) !",
                    bg="#854d0e",
                    fg="#fef08a",
                )
                if self._frame_ctx is not None and self._frame_ctx.winfo_exists():
                    self._lbl_alerte_ext.pack(fill="x", padx=12, pady=(0, 3), before=self._frame_ctx)
            else:
                self._lbl_alerte_ext.config(
                    text=f"⚠️ Extension bm-tabs-ext v1.4 inactive sur '{self.profil_chrome}' — Recharge l'extension ou ouvre ce profil !",
                    bg="#9a3412",
                    fg="#ffedd5",
                )
                if self._frame_ctx is not None and self._frame_ctx.winfo_exists():
                    self._lbl_alerte_ext.pack(fill="x", padx=12, pady=(0, 3), before=self._frame_ctx)
            self._placer_fenetre()

    def _ouvrir_urls(self, urls):
        """Sur tout profil lié à bm-tabs-ext v1.4 : ouvre en arrière-plan (active: false) UNIQUEMENT dans CE profil.
        Sinon (profil pas encore lié) : lance Chrome avec --profile-directory=..."""
        if not urls:
            return False, "aucune"
        if self._est_sur_profil_extension() and OUVRIR_EN_ARRIERE_PLAN == 1 and self.extension_exacte_active:
            with self._lock_ext:
                deja = {cle_profil_ou_url(u) for u in self.urls_a_ouvrir_ext}
                for u in urls:
                    if cle_profil_ou_url(u) not in deja:
                        self.urls_a_ouvrir_ext.append(u)
            return True, "bg"
        ok = ouvrir_lot_chrome(self.chrome_exe, urls, self.profil_chrome)
        return ok, "chrome"

    def _demarrer_serveur_suivi(self):
        app = self

        class SuiviHandler(BaseHTTPRequestHandler):
            def _repondre(self, code, payload):
                try:
                    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return

            def _repondre_html(self, code, html):
                try:
                    raw = html.encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return

            def do_OPTIONS(self):
                self._repondre(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/ping"):
                    self._repondre(200, {
                        "ok": True,
                        "auto": app.ouvrir_auto,
                        "max": app.max_onglets,
                        "exact": app.extension_exacte_active,
                        "fermer_onglet": app._fermer_onglet_actif_effectif(),
                    })
                    return
                if self.path.startswith("/bind"):
                    qs = dict(parse_qsl(urlsplit(self.path).query))
                    p = qs.get("profil", "?")
                    self._repondre_html(
                        200,
                        f"<html><body style='background:#18181b;color:#f4f4f5;font-family:sans-serif;padding:24px'>"
                        f"<h2>Blue Music — Liaison bm-tabs-ext ({p})</h2>"
                        f"<p>Si cet onglet ne se ferme pas tout seul, recharge <b>bm-tabs-ext v1.4</b> dans <code>chrome://extensions</code> sur ce profil puis relance <code>ouvrir-liens.py</code>.</p>"
                        f"</body></html>",
                    )
                    return
                if self.path.startswith("/cmd_ouvrir"):
                    qs = dict(parse_qsl(urlsplit(self.path).query))
                    ext_id = qs.get("ext_id", "")
                    profil_env = qs.get("profil", "")
                    pkey = app._resoudre_profil_depuis_ext(ext_id, profil_env)
                    cible_act = cle_profil_chrome(app.profil_chrome)
                    with app._lock_ext:
                        if pkey:
                            app.ts_ext_par_profil[pkey] = time.monotonic()
                        if pkey and pkey == cible_act:
                            urls = list(app.urls_a_ouvrir_ext)
                            app.urls_a_ouvrir_ext.clear()
                            app.ts_dernier_tabs_exact = time.monotonic()
                            fermer_flag = app._fermer_onglet_actif_effectif()
                        else:
                            urls = []
                            fermer_flag = False
                    self._repondre(200, {"ok": True, "urls": urls, "fermer_onglet": fermer_flag})
                    return
                self._repondre(404, {"ok": False})

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(n).decode("utf-8", errors="replace") or "{}")
                except Exception:
                    self._repondre(400, {"ok": False})
                    return
                if self.path.startswith("/bind_ext"):
                    ext_id = str(data.get("ext_id", "")).strip()
                    profil_brut = str(data.get("profil", "")).strip()
                    if not ext_id or not profil_brut:
                        self._repondre(400, {"ok": False})
                        return
                    pkey = cle_profil_chrome(profil_brut)
                    with app._lock_ext:
                        for k in [k for k, v in app.profils_ext_map.items() if v == ext_id and k != pkey]:
                            app.profils_ext_map.pop(k, None)
                        app.profils_ext_map[pkey] = ext_id
                        app.ts_ext_par_profil[pkey] = time.monotonic()
                    app.queue_events.put(("bind_ext", ext_id, profil_brut, pkey))
                    self._repondre(200, {"ok": True, "profil": profil_brut})
                    return
                if self.path.startswith("/tabs_exact"):
                    tabs = data.get("tabs")
                    ext_id = str(data.get("ext_id", "")).strip()
                    profil_env = str(data.get("profil", "")).strip()
                    pkey = app._resoudre_profil_depuis_ext(ext_id, profil_env)
                    cible_act = cle_profil_chrome(app.profil_chrome)
                    with app._lock_ext:
                        if pkey:
                            app.ts_ext_par_profil[pkey] = time.monotonic()
                        if pkey and pkey == cible_act:
                            app.ts_dernier_tabs_exact = time.monotonic()
                            urls = list(app.urls_a_ouvrir_ext)
                            app.urls_a_ouvrir_ext.clear()
                            fermer_flag = app._fermer_onglet_actif_effectif()
                        else:
                            urls = []
                            fermer_flag = False
                    if pkey and isinstance(tabs, list):
                        app.queue_events.put(("tabs_exact", pkey, ext_id, tabs))
                    self._repondre(200, {"ok": True, "ouvrir_urls": urls, "fermer_onglet": fermer_flag})
                    return
                tab_id, url, visible = str(data.get("tab_id", "")).strip(), str(data.get("url", "")).strip(), bool(data.get("visible", True))
                if self.path.startswith("/heartbeat") and tab_id and url:
                    with app._lock_ext:
                        app.ts_dernier_hb_tm = time.monotonic()
                    app.queue_events.put(("heartbeat", tab_id, url, visible))
                    self._repondre(200, {"ok": True})
                    return
                if self.path.startswith("/ferme") and (tab_id or url):
                    with app._lock_ext:
                        app.ts_dernier_hb_tm = time.monotonic()
                    app.queue_events.put(("ferme", tab_id, url, False))
                    self._repondre(200, {"ok": True})
                    return
                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SUIVI_ONGLETS), SuiviHandler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur actif sur http://127.0.0.1:{PORT_SUIVI_ONGLETS} (/bind_ext, /tabs_exact, /cmd_ouvrir, /heartbeat, /ferme)")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SUIVI_ONGLETS} occupé ({e}).")

    def _sauver_etat_memoire(self):
        if not self.chemin_fichier or not self._utiliser_memoire_ouverts():
            return
        self.memoire[cle_fichier_memoire(self.chemin_fichier)] = {
            "fichier": os.path.basename(self.chemin_fichier),
            "deja_ouverts": sorted(self.deja_ouverts),
            "dernier_lot": self.idx_lot,
        }
        sauver_memoire(self.memoire)

    def _charger_etat_memoire(self, chemin, reset_session_mode2=True):
        if not self._utiliser_memoire_ouverts():
            if reset_session_mode2:
                self.deja_ouverts = set()
            return
        self.memoire = charger_memoire()
        entree = self.memoire.get(cle_fichier_memoire(chemin), {})
        self.deja_ouverts = set(entree.get("deja_ouverts", [])) if isinstance(entree, dict) else set()

    def _message_zero_a_ouvrir(self):
        parts = []
        if self.nb_sautes_bd > 0:
            parts.append(f"{self.nb_sautes_bd} déjà en BD")
        if self.nb_sautes_en_cours > 0:
            parts.append(f"{self.nb_sautes_en_cours} dans {self.rafale_en_cours or 'raf.'}")
        if self.sautes_autre:
            parts.append(f"{len(self.sautes_autre)} autre raf.")
        return (f"ℹ️ 0 à ouvrir — {', '.join(parts)}", "#fde047") if parts else ("⚠️ Aucun lien disponible à ouvrir", "#fde047")

    def _sync_actifs(self):
        self.onglets_actifs.clear()
        self.en_attente_chargement.clear()
        self.fermetures_en_cours.clear()
        self.tabs_fermes.clear()
        with self._lock_ext:
            self.urls_a_ouvrir_ext.clear()
        delai = DELAI_SCAN_DEPART_SEC if self._est_sur_profil_extension() else 0.3
        self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + delai
        self.msg_statut, self.coul_statut = f"🧹 Sync : compteur remis à 0 ({delai}s)...", "#93c5fd"
        self._maj_affichage()

    def _reset_memoire(self):
        self.deja_ouverts.clear()
        self.deja_signales_autre.clear()
        if self._est_sur_profil_extension():
            self.en_attente_chargement.clear()
            self.fermetures_en_cours.clear()
            self.onglets_actifs.clear()
            self.tabs_fermes.clear()
            with self._lock_ext:
                self.urls_a_ouvrir_ext.clear()
        self.demarrage_amorce_fait = False
        self.idx_lot = 0
        self._sauver_etat_memoire()
        self._filtrer_liens_rafales(log_nouveaux=True)
        delai = DELAI_SCAN_DEPART_SEC if self._est_sur_profil_extension() else 0.5
        self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir() if not self.liens else ("🗑️ Mémoire réinitialisée — prêt à repartir de 1 !", "#93c5fd")
        self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + delai
        self._maj_affichage()

    def _actualiser_fichier(self):
        self.deja_signales_autre.clear()
        self.fermetures_en_cours.clear()
        chemin_cible = trouver_fichier(self.chemin_fichier, preferer_recent=True) or self.chemin_fichier
        self.charger_fichier(chemin_cible, reset_index=False, ouvrir_si_possible=False, au_demarrage=False, est_actualisation=True)
        for cle in [c for c in list(self.en_attente_chargement.keys()) if c not in self.cles_liens_bruts]:
            self.en_attente_chargement.pop(cle, None)
        if self.ouvrir_auto and any(cle_profil_ou_url(u) not in self.deja_ouverts for _, u in self.liens):
            self.demarrage_amorce_fait = False
            self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + 0.3
        self._maj_affichage()

    def _filtrer_liens_rafales(self, log_nouveaux=True):
        if self.mode_fichier == 1 or (FILTRER_JAMAIS_BD != 1 and artiste_deja_en_bd != 0 and FILTRER_DEJA_PRIS_RAFALES != 1):
            self.liens, self.cles_liens_utiles = list(self.liens_bruts), set(self.cles_liens_bruts)
            self.sautes_autre, self.nb_sautes_en_cours, self.nb_sautes_bd = [], 0, 0
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot) if self.liens else 0
            self.idx_lot = min(self.idx_lot, self.nb_lots - 1) if self.nb_lots > 0 else 0
            return []
        index_raf = None
        if FILTRER_DEJA_PRIS_RAFALES == 1:
            rafales = lister_fichiers_rafales()
            if not self.rafale_forcee or (self.rafale_en_cours and not os.path.isfile(self.rafale_en_cours)):
                self.rafale_en_cours = deduire_rafale_en_cours(self.chemin_fichier, rafales)
            index_raf = scanner_videos_rafales(rafales)
        index_bd = charger_artistes_bd(DB_PATH) if (FILTRER_JAMAIS_BD == 1 or artiste_deja_en_bd == 0) else None
        gardes, cles_utiles, sautes_autre, nb_en_cours, nb_bd, nouveaux_signales = [], set(), [], 0, 0, []
        for nom, url in self.liens_bruts:
            if FILTRER_JAMAIS_BD == 1 and index_bd is not None and est_artiste_dans_index_bd(nom, url, index_bd["jamais"]):
                continue
            if artiste_deja_en_bd == 0 and index_bd is not None and est_artiste_dans_index_bd(nom, url, index_bd["tous"]):
                nb_bd += 1
                continue
            cle = cle_profil_ou_url(url)
            if cle:
                cles_utiles.add(cle)
            if index_raf is not None and (hit := trouver_videos_artiste(nom, url, index_raf, self.rafale_en_cours)) is not None:
                if hit[0] == "en_cours":
                    nb_en_cours += 1
                else:
                    _, fn_autre, nb_v = hit
                    sautes_autre.append((nom, url, fn_autre, nb_v))
                    if (cle, fn_autre.lower()) not in self.deja_signales_autre:
                        self.deja_signales_autre.add((cle, fn_autre.lower()))
                        nouveaux_signales.append((nom, url, fn_autre, nb_v))
                        if log_nouveaux:
                            print(f"⚠️ [SAUTÉ] {nom or url} -> déjà {nb_v} vidéo(s) dans '{fn_autre}'")
                continue
            gardes.append((nom, url))
        self.liens, self.cles_liens_utiles = gardes, cles_utiles
        self.sautes_autre, self.nb_sautes_en_cours, self.nb_sautes_bd = sautes_autre, nb_en_cours, nb_bd
        self.nb_lots = math.ceil(len(self.liens) / self.taille_lot) if self.liens else 0
        self.idx_lot = min(self.idx_lot, self.nb_lots - 1) if self.nb_lots > 0 else 0
        return nouveaux_signales

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        self.root.geometry(f"{w}x{h}+{20 if POSITION_BAS_GAUCHE == 1 else max(10, sw - w - 25)}+{max(10, sh - h - 90)}")

    def _vider(self):
        for w in self.root.winfo_children():
            w.destroy()

    def charger_fichier(self, chemin, reset_index=False, ouvrir_si_possible=False, au_demarrage=False, est_actualisation=False, mode_force=None):
        trouve = trouver_fichier(chemin, preferer_recent=True)
        if not trouve:
            self.liens_bruts, self.cles_liens_bruts, self.cles_liens_utiles, self.liens, self.nb_lots, self.idx_lot = [], set(), set(), [], 0, 0
            self.nb_sautes_bd = self.nb_sautes_en_cours = 0
            self.sautes_autre = []
            self.msg_statut, self.coul_statut = f"❌ Introuvable : {raccourcir(chemin, 34)}", "#fca5a5"
            return
        ancien_debut = self.idx_lot * self.taille_lot
        meme_fichier = os.path.normcase(os.path.abspath(trouve)) == os.path.normcase(os.path.abspath(self.chemin_fichier))
        if not meme_fichier:
            self.rafale_forcee = False
            self.deja_signales_autre.clear()
        self.chemin_fichier = trouve
        self.mode_fichier = mode_force if mode_force in (1, 2) else detecter_mode_fichier(trouve, MODE)
        if not self.rafale_forcee:
            self.rafale_en_cours = deduire_rafale_en_cours(trouve, lister_fichiers_rafales())
        self._charger_etat_memoire(trouve, reset_session_mode2=(au_demarrage or reset_index or not meme_fichier))
        try:
            self.liens_bruts = extraire_liens(trouve, self.mode_fichier, self.mode_onglet)
        except OSError as e:
            self.liens_bruts, self.cles_liens_bruts, self.cles_liens_utiles, self.liens, self.nb_lots, self.idx_lot = [], set(), set(), [], 0, 0
            self.msg_statut, self.coul_statut = f"❌ Erreur lecture : {e}", "#fca5a5"
            return
        self.cles_liens_bruts = {cle_profil_ou_url(u) for _, u in self.liens_bruts}
        nouv_sautes = self._filtrer_liens_rafales(log_nouveaux=True)
        restants_non_ouverts = [u for _, u in self.liens if cle_profil_ou_url(u) not in self.deja_ouverts]
        nb_deja_mem = len(self.liens) - len(restants_non_ouverts)
        infos_log = [f"{len(self.liens)} lien(s) (MODE {self.mode_fichier})"]
        if self.mode_fichier == 1 and nb_deja_mem > 0:
            infos_log.append(f"{nb_deja_mem} déjà en mémoire JSON")
            infos_log.append(f"{len(restants_non_ouverts)} nouveau(x)")
        if self.mode_fichier == 2:
            if artiste_deja_en_bd == 0:
                infos_log.append(f"{self.nb_sautes_bd} déjà en BD")
            if FILTRER_DEJA_PRIS_RAFALES == 1:
                infos_log.append(f"{self.nb_sautes_en_cours} déjà dans '{self.rafale_en_cours or '-'}'")
                infos_log.append(f"{len(self.sautes_autre)} autre(s) rafale(s)")
        print(f"📄 [{'ACTUALISÉ' if est_actualisation else 'FICHIER'}] {os.path.basename(trouve)} : {' | '.join(infos_log)}")
        if not self.liens:
            self.nb_lots = self.idx_lot = 0
            self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir()
            return
        self.idx_lot = 0 if reset_index else min(max(0, ancien_debut // self.taille_lot), self.nb_lots - 1)

        if ouvrir_si_possible and self.chrome_exe:
            self.demarrage_amorce_fait = False
            self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + DELAI_SCAN_DEPART_SEC
            if not restants_non_ouverts:
                self.msg_statut, self.coul_statut = f"ℹ️ {len(self.liens)} liens déjà en mémoire (clique 🗑️ Reset mém)", "#fde047"
            else:
                self.msg_statut, self.coul_statut = f"🔄 Scan Chrome ({DELAI_SCAN_DEPART_SEC}s) avant d'ouvrir...", "#93c5fd"
        else:
            if not restants_non_ouverts:
                self.msg_statut, self.coul_statut = f"ℹ️ {len(self.liens)} liens déjà ouverts en mémoire (clique 🗑️ Reset mém)", "#fde047"
            else:
                if self.ouvrir_auto and not est_actualisation:
                    self.demarrage_amorce_fait = False
                    self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + 0.4
                pref = "🔄 Actualisé : " if est_actualisation else "📄 "
                self.msg_statut, self.coul_statut = (f"{pref}{len(restants_non_ouverts)}/{len(self.liens)} à ouvrir • ⚠️ {len(nouv_sautes)} autre raf.", "#fde047") if nouv_sautes else (f"{pref}{len(restants_non_ouverts)}/{len(self.liens)} à ouvrir (MODE {self.mode_fichier} | {self.mode_onglet.upper()})", "#93c5fd")

    def _lot_courant(self):
        if not self.liens:
            return 0, 0, []
        d = self.idx_lot * self.taille_lot
        return d, min(d + self.taille_lot, len(self.liens)), self.liens[d:min(d + self.taille_lot, len(self.liens))]

    def _enregistrer_ouverts(self, urls):
        maintenant = time.monotonic()
        for u in urls:
            cle = cle_profil_ou_url(u)
            if cle:
                self.en_attente_chargement[cle] = {"url": u, "ts": maintenant}
                self.fermetures_en_cours.pop(cle, None)
                if self.ouvrir_auto:
                    self.deja_ouverts.add(cle)
        if self.ouvrir_auto:
            self._sauver_etat_memoire()

    def _detail_compteur(self):
        with self._lock_ext:
            cles_file_ext = {cle_profil_ou_url(u) for u in self.urls_a_ouvrir_ext if u}
        if self._est_sur_profil_extension() and self.extension_exacte_active:
            cles_ex = {t["cle"] for t in self.tabs_exact_list if t.get("cle")}
            att_non_vus = ({c for c in self.en_attente_chargement if c not in cles_ex} | {c for c in cles_file_ext if c not in cles_ex})
            return len(self.tabs_exact_list) + len(att_non_vus), len(self.tabs_exact_list), len(att_non_vus), 0
        cles_hb = {info["cle"] for info in self.onglets_actifs.values() if info.get("cle")}
        att_non_vus = {c for c in self.en_attente_chargement if c not in cles_hb} | {c for c in cles_file_ext if c not in cles_hb}
        ferm_non_vus = {c for c in self.fermetures_en_cours if c not in cles_hb and c not in att_non_vus}
        return len(self.onglets_actifs) + len(att_non_vus) + len(ferm_non_vus), len(self.onglets_actifs), len(att_non_vus), len(ferm_non_vus)

    def _nb_onglets_ouverts_total(self):
        return self._detail_compteur()[0]

    def _cles_actives(self):
        with self._lock_ext:
            cles_file_ext = {cle_profil_ou_url(u) for u in self.urls_a_ouvrir_ext if u}
        if self._est_sur_profil_extension() and self.extension_exacte_active:
            actifs = {t["cle"] for t in self.tabs_exact_list if t.get("cle")}
            actifs.update(self.en_attente_chargement.keys())
            actifs.update(cles_file_ext)
            return actifs
        actifs = {info["cle"] for info in self.onglets_actifs.values() if info.get("cle")}
        actifs.update(self.en_attente_chargement.keys())
        actifs.update(self.fermetures_en_cours.keys())
        actifs.update(cles_file_ext)
        return actifs

    def _ouvrir_lot_courant(self, log=True):
        if not self.liens:
            self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir()
            return
        if not self.chrome_exe:
            self.msg_statut, self.coul_statut = "❌ Chrome introuvable", "#fca5a5"
            return
        nb_total, nb_ok, nb_att, _ = self._detail_compteur()
        places_libres = self.max_onglets - nb_total
        if places_libres <= 0:
            self.msg_statut, self.coul_statut = f"🛑 Max atteint ({nb_total}/{self.max_onglets} : ok={nb_ok}, att={nb_att})", "#fde047"
            if log:
                print(f"🛑 [MAX] Lot {self.idx_lot + 1}/{self.nb_lots} bloqué ({nb_total}/{self.max_onglets}, ok={nb_ok}, att={nb_att}).")
            return
        debut, _, lot = self._lot_courant()
        lot_eff = lot[:places_libres]
        urls = [u for _, u in lot_eff]
        ok, via = self._ouvrir_urls(urls)
        if not ok:
            self.msg_statut, self.coul_statut = "❌ Échec lancement Chrome (voir console)", "#fca5a5"
            return
        maintenant = time.monotonic()
        self.demarrage_amorce_fait = True
        self.dernier_auto_ts = maintenant
        self.prochaine_ouverture_ts = maintenant + self.intervalle_ouverture
        self._enregistrer_ouverts(urls)
        nb_apres, _, _, _ = self._detail_compteur()
        tag_via = " 🤫BG" if via == "bg" else f" ({self.profil_chrome or 'Def'})"
        self.msg_statut, self.coul_statut = (f"⚠️ Ouvert {len(urls)}/{len(lot)} (Max={self.max_onglets}){tag_via}", "#fde047") if len(lot_eff) < len(lot) else (f"✅ Lot {self.idx_lot + 1}/{self.nb_lots} (+{len(urls)}){tag_via} • {nb_apres}/{self.max_onglets}", "#86efac")
        if log:
            print(f"\n=== [OUVERT{' BG' if via == 'bg' else ' ' + nom_affiche_profil(self.profil_chrome)}] Lot {self.idx_lot + 1}/{self.nb_lots} ({len(urls)} lien(s), {nb_apres}/{self.max_onglets}) ===")
            for num, (nom, url) in enumerate(lot_eff, start=debut + 1):
                print(f"  {num:>2}. {nom + ' -> ' if nom else ''}{url}")

    def _ouvrir_prochains(self, nb_cible, tag="AUTO"):
        nb_demande = nb_cible
        nb_total, nb_ok, nb_att, _ = self._detail_compteur()
        places_libres = self.max_onglets - nb_total
        if places_libres <= 0:
            msg = f"🛑 Max atteint ({nb_total}/{self.max_onglets} : ok={nb_ok}, att={nb_att})"
            if self.msg_statut != msg:
                self.msg_statut, self.coul_statut = msg, "#fde047"
                self._maj_affichage()
            return 0
        nb_cible = min(nb_demande, places_libres)
        nouv_sautes = self._filtrer_liens_rafales(log_nouveaux=True)
        actifs = self._cles_actives()
        a_ouvrir, dernier_num = [], None
        for idx, (nom, url) in enumerate(self.liens):
            cle = cle_profil_ou_url(url)
            if cle in self.deja_ouverts or cle in actifs:
                continue
            a_ouvrir.append((idx, nom, url, cle))
            dernier_num = idx
            if len(a_ouvrir) >= nb_cible:
                break
        if not a_ouvrir:
            if not actifs:
                if not self.liens:
                    msg, coul = self._message_zero_a_ouvrir()
                elif len(self.deja_ouverts & self.cles_liens_utiles) >= len(self.cles_liens_utiles) and self.cles_liens_utiles:
                    msg, coul = "ℹ️ Tous déjà ouverts en mémoire (clique 🗑️ Reset mém)", "#fde047"
                else:
                    msg, coul = "🎉 Terminé ! Tous les liens restants ont été ouverts.", "#86efac"
                if self.msg_statut != msg:
                    print(f"ℹ️ [STOP] {msg}")
                    self.msg_statut, self.coul_statut = msg, coul
                    self._maj_affichage()
            return 0
        urls = [u for _, _, u, _ in a_ouvrir]
        ok, via = self._ouvrir_urls(urls)
        if not ok:
            self.msg_statut, self.coul_statut = "❌ Échec lancement Chrome (voir console)", "#fca5a5"
            self._maj_affichage()
            return 0
        maintenant = time.monotonic()
        self.demarrage_amorce_fait = True
        self.dernier_auto_ts = maintenant
        self.prochaine_ouverture_ts = maintenant + self.intervalle_ouverture
        self._enregistrer_ouverts(urls)
        if dernier_num is not None:
            self.idx_lot = min(dernier_num // self.taille_lot, self.nb_lots - 1)
        nb_apres, nb_ok2, nb_att2, _ = self._detail_compteur()
        tag_via = " 🤫BG" if via == "bg" else ""
        self.msg_statut, self.coul_statut = (f"⚡ +{len(a_ouvrir)}{tag_via} • {nb_apres}/{self.max_onglets} • ⚠️ {len(nouv_sautes)} sauté(s)", "#fde047") if nouv_sautes else (f"⚡ +{len(a_ouvrir)} ouvert(s){tag_via} • {nb_apres}/{self.max_onglets}", "#86efac")
        print(f"⚡ [{tag}{' BG' if via == 'bg' else ' ' + (self.profil_chrome or 'Def')}] +{len(a_ouvrir)}/{nb_demande} -> total={nb_apres}/{self.max_onglets} (ok={nb_ok2}, att={nb_att2}) :")
        for idx, nom, url, _ in a_ouvrir:
            print(f"  {idx + 1:>2}. {nom + ' -> ' if nom else ''}{url}")
        self._maj_affichage()
        return len(a_ouvrir)

    def _completer_onglets_auto(self):
        maintenant = time.monotonic()
        if not (self.ouvrir_auto and self.liens and self.chrome_exe) or maintenant < self.pret_auto_ts:
            return
        nb_total, nb_ok, nb_att, _ = self._detail_compteur()
        places_libres = self.max_onglets - nb_total
        if self.mode_temps:
            if not self.demarrage_amorce_fait:
                self.demarrage_amorce_fait = True
                if places_libres > 0:
                    self._ouvrir_prochains(min(self.nb_depart, places_libres), tag="DÉPART")
                else:
                    self.msg_statut, self.coul_statut = f"🛑 Max déjà atteint ({nb_total}/{self.max_onglets})", "#fde047"
                    self._maj_affichage()
                return
            if places_libres <= 0:
                msg = f"🛑 Max atteint ({nb_total}/{self.max_onglets} : ok={nb_ok}, att={nb_att})"
                if self.msg_statut != msg:
                    self.msg_statut, self.coul_statut = msg, "#fde047"
                    self._maj_affichage()
                return
            if maintenant < self.prochaine_ouverture_ts:
                return
            if self._ouvrir_prochains(min(self.nb_par_cycle, places_libres), tag="TEMPS") == 0:
                self.prochaine_ouverture_ts = maintenant + self.intervalle_ouverture
            return
        if (maintenant - self.dernier_auto_ts) < COOLDOWN_AUTO_SEC:
            return
        if places_libres <= 0:
            msg = f"🛑 Max atteint ({nb_total}/{self.max_onglets} : ok={nb_ok}, att={nb_att})"
            if self.msg_statut != msg:
                self.msg_statut, self.coul_statut = msg, "#fde047"
                self._maj_affichage()
            return
        if nb_total <= self.seuil_ouverture:
            self._ouvrir_prochains(min(self.nb_depart if nb_total == 0 else self.nb_ensuite, places_libres), tag="AUTO")

    def _boucle_surveillance(self):
        try:
            maintenant, changement = time.monotonic(), False
            for tid in [t for t, ts in self.tabs_fermes.items() if (maintenant - ts) > TTL_TOMBSTONE_SEC]:
                self.tabs_fermes.pop(tid, None)

            cible_act = cle_profil_chrome(self.profil_chrome)

            while not self.queue_events.empty():
                try:
                    kind, tab_id, url, payload = self.queue_events.get_nowait()
                except queue.Empty:
                    break
                if kind == "bind_ext":
                    ext_id, profil_brut, pkey = tab_id, url, payload
                    self._sauver_profils_ext_map()
                    print(f"🔗 [BIND] bm-tabs-ext v1.4 liée à '{nom_affiche_profil(profil_brut)}' (ext_id={ext_id})")
                    if pkey == cible_act:
                        self.pret_auto_ts = max(self.pret_auto_ts, maintenant + 0.8)
                        changement = True
                    continue
                self.extension_connectee = True
                if kind == "tabs_exact":
                    pkey = tab_id
                    nouvelle_liste, cles_presentes = [], set()
                    for t in payload:
                        if isinstance(t, dict) and t.get("url"):
                            u = str(t["url"]).strip()
                            cle = cle_profil_ou_url(u)
                            nouvelle_liste.append({"id": t.get("id"), "url": u, "cle": cle})
                            if cle:
                                cles_presentes.add(cle)
                    self.tabs_exact_par_profil[pkey] = nouvelle_liste
                    if pkey != cible_act:
                        continue
                    for cle in cles_presentes:
                        self.en_attente_chargement.pop(cle, None)
                        if self.ouvrir_auto and cle in self.cles_liens_bruts:
                            self.deja_ouverts.add(cle)
                    premiere = not self.extension_exacte_active
                    nb_avant = self.dernier_nb_exact
                    self.extension_exacte_active = True
                    self.tabs_exact_list = nouvelle_liste
                    self.onglets_actifs.clear()
                    self.fermetures_en_cours.clear()
                    if self.ouvrir_auto and cles_presentes & self.cles_liens_bruts:
                        self._sauver_etat_memoire()
                    if premiere or len(nouvelle_liste) != self.dernier_nb_exact:
                        self.dernier_nb_exact = len(nouvelle_liste)
                        print(f"🎯 [EXACT {self.profil_chrome}] {len(nouvelle_liste)} onglet(s) Facebook réellement ouvert(s) (MAX={self.max_onglets})")
                        if not premiere and OUVRIR_DES_FERMETURE == 1 and nb_avant > len(nouvelle_liste):
                            # Onglet réellement fermé : ouvre tout de suite le remplacement (MAX toujours strict)
                            self.prochaine_ouverture_ts = min(self.prochaine_ouverture_ts, maintenant)
                            self.dernier_auto_ts = 0.0
                        changement = True
                    continue
                if self._est_sur_profil_extension() and self.extension_exacte_active:
                    continue
                visible = bool(payload)
                if kind == "heartbeat":
                    if tab_id in self.tabs_fermes:
                        continue
                    cle_recue = cle_profil_ou_url(url)
                    if tab_id in self.onglets_actifs:
                        ancien_cle = self.onglets_actifs[tab_id]["cle"]
                        self.onglets_actifs[tab_id].update({"cle": cle_recue or ancien_cle, "url": url, "ts": maintenant, "visible": visible})
                        self.fermetures_en_cours.pop(ancien_cle, None)
                        if cle_recue:
                            self.fermetures_en_cours.pop(cle_recue, None)
                            self.en_attente_chargement.pop(cle_recue, None)
                    elif cle_recue:
                        self.onglets_actifs[tab_id] = {"cle": cle_recue, "url": url, "ts": maintenant, "visible": visible}
                        self.en_attente_chargement.pop(cle_recue, None)
                        self.fermetures_en_cours.pop(cle_recue, None)
                        if self.ouvrir_auto and cle_recue in self.cles_liens_bruts:
                            self.deja_ouverts.add(cle_recue)
                            self._sauver_etat_memoire()
                        changement = True
                elif kind == "ferme":
                    if tab_id:
                        self.tabs_fermes[tab_id] = maintenant
                    info = self.onglets_actifs.pop(tab_id, None)
                    cle_fermee = info["cle"] if info else cle_profil_ou_url(url)
                    if cle_fermee:
                        if not any(v["cle"] == cle_fermee for v in self.onglets_actifs.values()):
                            self.en_attente_chargement.pop(cle_fermee, None)
                            if GRACE_FERMETURE_SEC > 0:
                                self.fermetures_en_cours[cle_fermee] = maintenant
                        changement = True

            with self._lock_ext:
                cles_encore_en_file = {cle_profil_ou_url(u) for u in self.urls_a_ouvrir_ext if u}
            if self._est_sur_profil_extension() and self.extension_exacte_active:
                for cle in [c for c, v in self.en_attente_chargement.items() if c not in cles_encore_en_file and (maintenant - v["ts"]) >= TTL_ATTENTE_EXACT_SEC]:
                    self.en_attente_chargement.pop(cle, None)
                    changement = True
            elif EXPIRER_PAR_SILENCE == 1:
                for tid in list(self.onglets_actifs.keys()):
                    v = self.onglets_actifs[tid]
                    if (maintenant - v["ts"]) > (self.ttl_visible if v.get("visible", True) else self.ttl_hidden):
                        self.onglets_actifs.pop(tid, None)
                        changement = True
                for cle in [c for c, v in self.en_attente_chargement.items() if c not in cles_encore_en_file and (maintenant - v["ts"]) > self.ttl_attente]:
                    self.en_attente_chargement.pop(cle, None)
                    changement = True

            for cle in [c for c, ts in self.fermetures_en_cours.items() if (maintenant - ts) >= GRACE_FERMETURE_SEC]:
                self.fermetures_en_cours.pop(cle, None)
                changement = True

            if self.ouvrir_auto:
                self._completer_onglets_auto()

            sec_actuelle = int(maintenant)
            if not self.en_selecteur and sec_actuelle != self._dernier_maj_compteur_sec:
                self._dernier_maj_compteur_sec = sec_actuelle
                self._maj_statut_ext_ui(forcer=False)
                if self.mode_temps and self.ouvrir_auto:
                    self._maj_ligne_suivi()

            if changement and not self.en_selecteur:
                self._maj_affichage()
        except Exception as e:
            print(f"⚠️ Erreur surveillance onglets : {e}")
        finally:
            self.root.after(INTERVALLE_SURVEILLANCE_MS, self._boucle_surveillance)

    def _basculer_mode_temps(self):
        self.mode_temps = not self.mode_temps
        self.prochaine_ouverture_ts = time.monotonic() + self.intervalle_ouverture
        self.msg_statut, self.coul_statut = (f"⏱️ Mode TEMPS ON (+{self.nb_par_cycle}/{int(self.intervalle_ouverture)}s | MAX={self.max_onglets})", "#86efac") if self.mode_temps else (f"📡 Mode DÉTECT ON (Seuil≤{self.seuil_ouverture} → +{self.nb_ensuite})", "#93c5fd")
        self._afficher_vue_principale()

    def _basculer_fermer_onglet(self):
        self.fermer_onglet = not self.fermer_onglet
        if self.fermer_onglet:
            if self.mode_fichier == 1:
                self.msg_statut, self.coul_statut = "🗑️ Fermer onglet : ON (MODE 1)", "#86efac"
            else:
                self.msg_statut, self.coul_statut = "🗑️ Fermer onglet : ON (actif seulement en M1)", "#fde047"
        else:
            self.msg_statut, self.coul_statut = "🗑️ Fermer onglet : OFF", "#fca5a5"
        print(f"⚙️ [FERMER ONGLET] {'ON' if self.fermer_onglet else 'OFF'} (MODE {self.mode_fichier} -> effectif={'OUI' if self._fermer_onglet_actif_effectif() else 'NON'})")
        self._afficher_vue_principale()

    def _basculer_mode_fichier(self):
        cible_mode = 1 if self.mode_fichier == 2 else 2
        chemin_cible = self.chemin_fichier
        base_low = os.path.basename(self.chemin_fichier or "").lower()
        if cible_mode == 1 and "liens-reels" in base_low:
            cands = [p for p in lister_fichiers_disponibles() if "afficher-par-date" in os.path.basename(p).lower()]
            if cands:
                chemin_cible = max(cands, key=lambda p: os.path.getmtime(p))
        elif cible_mode == 2 and "afficher-par-date" in base_low:
            trouve = trouver_fichier(FICHIER_LIENS_REELS, preferer_recent=True)
            if trouve:
                chemin_cible = trouve
        self.rafale_forcee = False
        self.deja_signales_autre.clear()
        self.charger_fichier(chemin_cible, reset_index=True, ouvrir_si_possible=False, mode_force=cible_mode)
        self._afficher_vue_principale()

    def _basculer_auto(self):
        self.ouvrir_auto = not self.ouvrir_auto
        if self.ouvrir_auto:
            self.demarrage_amorce_fait = False
            self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + (0.3 if (self.extension_connectee or not self._est_sur_profil_extension()) else DELAI_SCAN_DEPART_SEC)
            self.msg_statut, self.coul_statut = "🟢 AUTO Activé", "#86efac"
        else:
            self.msg_statut, self.coul_statut = "🔴 AUTO Désactivé (mode manuel)", "#fca5a5"
        self._afficher_vue_principale()

    def _appliquer_regles(self):
        d, s, e, m = self.var_depart.get().strip(), self.var_seuil.get().strip(), self.var_ensuite.get().strip(), self.var_max_onglets.get().strip()
        if not (d.isdigit() and int(d) >= 1 and s.isdigit() and int(s) >= 0 and e.isdigit() and int(e) >= 1 and m.isdigit() and int(m) >= 1):
            self.var_depart.set(str(self.nb_depart))
            self.var_seuil.set(str(self.seuil_ouverture))
            self.var_ensuite.set(str(self.nb_ensuite))
            self.var_max_onglets.set(str(self.max_onglets))
            self.msg_statut, self.coul_statut = "⚠️ Valeurs invalides", "#fde047"
            self._maj_affichage()
            return
        ancien_debut = self.idx_lot * self.taille_lot
        ancien_max = self.max_onglets
        self.nb_depart, self.seuil_ouverture, self.nb_ensuite, self.max_onglets = int(d), int(s), int(e), int(m)
        if OUVRIR_DES_FERMETURE == 1 and self.max_onglets > ancien_max:
            self.prochaine_ouverture_ts = min(self.prochaine_ouverture_ts, time.monotonic())
            self.dernier_auto_ts = 0.0
        self.taille_lot = self.nb_depart
        if self.liens:
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot)
            self.idx_lot = min(ancien_debut // self.taille_lot, self.nb_lots - 1)
        self.btn_forcer_plus.config(text=f"⚡ +{self.nb_par_cycle if self.mode_temps else self.nb_ensuite}")
        self.msg_statut, self.coul_statut = f"⚙️ Dép={self.nb_depart} | Seuil≤{self.seuil_ouverture} -> +{self.nb_ensuite} | MAX={self.max_onglets}", "#93c5fd"
        print(f"⚙️ [RÈGLES] Dép={self.nb_depart} | Seuil≤{self.seuil_ouverture} | Ouv+={self.nb_ensuite} | MAX={self.max_onglets}")
        self._maj_affichage()

    def _appliquer_temps(self):
        it, cy = self.var_intervalle.get().strip(), self.var_par_cycle.get().strip()
        if not (it.isdigit() and int(it) >= 2 and cy.isdigit() and int(cy) >= 1):
            self.var_intervalle.set(str(int(self.intervalle_ouverture)))
            self.var_par_cycle.set(str(self.nb_par_cycle))
            self.msg_statut, self.coul_statut = "⚠️ Valeurs invalides (Int≥2s, Cycle≥1)", "#fde047"
            self._maj_affichage()
            return
        self.intervalle_ouverture, self.nb_par_cycle = float(it), int(cy)
        self.prochaine_ouverture_ts = min(self.prochaine_ouverture_ts, time.monotonic() + self.intervalle_ouverture)
        self.btn_forcer_plus.config(text=f"⚡ +{self.nb_par_cycle}")
        self.msg_statut, self.coul_statut = f"⏱️ +{self.nb_par_cycle} toutes les {int(self.intervalle_ouverture)}s | MAX={self.max_onglets}", "#86efac"
        self._maj_affichage()

    def _aller_lot(self, nouvel_idx, ouvrir=True):
        if not self.liens or nouvel_idx < 0 or nouvel_idx >= self.nb_lots:
            self.msg_statut, self.coul_statut = ("ℹ️ Déjà au début" if nouvel_idx < 0 else "ℹ️ Déjà à la fin"), "#fde047"
            self._maj_affichage()
            return
        self.idx_lot = nouvel_idx
        debut, fin, _ = self._lot_courant()
        if ouvrir:
            self._ouvrir_lot_courant(log=True)
        else:
            self.msg_statut, self.coul_statut = f"👁️ Aperçu lot {self.idx_lot + 1}/{self.nb_lots} ({debut + 1}→{fin} / {len(self.liens)})", "#93c5fd"
        self._maj_affichage()

    def _changer_mode_onglet(self, mode):
        if mode != self.mode_onglet:
            self.mode_onglet = mode
            self.charger_fichier(self.chemin_fichier, reset_index=False, ouvrir_si_possible=False, mode_force=self.mode_fichier)
            self._afficher_vue_principale()

    def _aller_numero_lot(self):
        brut = self.var_lot.get().strip()
        if not self.liens or not brut.isdigit() or not (1 <= int(brut) <= self.nb_lots):
            self.msg_statut, self.coul_statut = f"⚠️ Numéro invalide (1 à {self.nb_lots})", "#fde047"
            self._maj_affichage()
            return
        self._aller_lot(int(brut) - 1, ouvrir=True)

    def _ouvrir_lien_selectionne(self, _=None):
        sel = self.listbox.curselection()
        if not self.liens or not self.chrome_exe or not sel:
            return
        if (nb_total := self._nb_onglets_ouverts_total()) >= self.max_onglets:
            self.msg_statut, self.coul_statut = f"🛑 Max atteint ({nb_total}/{self.max_onglets})", "#fde047"
            self._maj_affichage(conserver_selection=sel[0])
            return
        debut, _, lot = self._lot_courant()
        idx = sel[0]
        if 0 <= idx < len(lot):
            nom, url = lot[idx]
            ok, via = self._ouvrir_urls([url])
            if not ok:
                self.msg_statut, self.coul_statut = "❌ Échec lancement Chrome (voir console)", "#fca5a5"
                self._maj_affichage(conserver_selection=idx)
                return
            self.demarrage_amorce_fait = True
            self.prochaine_ouverture_ts = time.monotonic() + self.intervalle_ouverture
            self._enregistrer_ouverts([url])
            self.msg_statut, self.coul_statut = f"✅ Ouvert{' 🤫BG' if via == 'bg' else ''} #{debut + idx + 1} : {raccourcir(nom or url, 24)}", "#86efac"
            self._maj_affichage(conserver_selection=idx)

    def _maj_ligne_suivi(self):
        if self.en_selecteur or not hasattr(self, "lbl_suivi") or not self.lbl_suivi.winfo_exists():
            return
        nb_total, nb_ok, nb_att, _ = self._detail_compteur()
        nb_traites = len(self.deja_ouverts & self.cles_liens_utiles)
        if not self._est_sur_profil_extension():
            src = f"🔗Bind:{raccourcir(self.profil_chrome or 'Def', 8)}"
        else:
            src = "🎯EXACT" if self.extension_exacte_active else ("🟢HB" if self.extension_connectee else "⏳AttExt")
        bg_tag = " 🤫BG" if (self._est_sur_profil_extension() and OUVRIR_EN_ARRIERE_PLAN == 1 and self.extension_exacte_active) else ""
        txt_bd = f" • BD:{self.nb_sautes_bd}" if self.nb_sautes_bd > 0 else ""
        txt_pris = f" • Pris:{self.nb_sautes_en_cours}" if self.nb_sautes_en_cours > 0 else ""
        if self.mode_temps:
            if not self.ouvrir_auto:
                etat_t, c_ext = "⏸️ OFF", "#fca5a5"
            elif nb_total >= self.max_onglets:
                etat_t, c_ext = "🛑 MAX", "#fde047"
            else:
                etat_t, c_ext = f"⏱️ +{self.nb_par_cycle} dans {max(0, math.ceil(self.prochaine_ouverture_ts - time.monotonic()))}s", "#86efac"
            self.lbl_suivi.config(text=f"Ouverts : {nb_total}/{self.max_onglets} ({src}{bg_tag} | {etat_t}) • Traités : {nb_traites}/{len(self.cles_liens_utiles)}{txt_bd}{txt_pris}", fg=c_ext)
        else:
            self.lbl_suivi.config(text=f"Ouverts : {nb_total}/{self.max_onglets} ({src}{bg_tag}, ok:{nb_ok}, att:{nb_att}) • Traités : {nb_traites}/{len(self.cles_liens_utiles)}{txt_bd}{txt_pris}", fg="#fde047" if nb_total >= self.max_onglets else "#86efac")

    def _maj_affichage(self, conserver_selection=None):
        if self.en_selecteur or not hasattr(self, "listbox") or not self.listbox.winfo_exists():
            return
        debut, fin, lot = self._lot_courant()
        self.lbl_fichier.config(text=f"📄 {raccourcir(os.path.basename(self.chemin_fichier), 20)} • {len(self.liens)} à ouvrir")
        self.btn_profil.config(text=f"👤 {raccourcir(nom_affiche_profil(self.profil_chrome), 18)}")
        self.btn_rafale.config(text=f"📝 {raccourcir(self.rafale_en_cours or 'Aucune', 14)}")
        nb_sa = len(self.sautes_autre)
        self.btn_sautes.config(text=f"⚠️ {nb_sa} sauté(s)", bg="#b45309" if nb_sa > 0 else "#27272a", fg="white" if nb_sa > 0 else "#71717a")
        self.lbl_lot.config(text=f"Lot {self.idx_lot + 1}/{self.nb_lots}  •  liens {debut + 1} à {fin} sur {len(self.liens)}" if self.nb_lots > 0 else "Aucun lot restant")
        self.lbl_nb_lots.config(text=f"/{self.nb_lots}")
        self.var_lot.set(str(self.idx_lot + 1) if self.nb_lots > 0 else "0")
        self._maj_ligne_suivi()
        self._maj_statut_ext_ui(forcer=False)
        self.lbl_statut.config(text=raccourcir(self.msg_statut, 68), fg=self.coul_statut)
        self.listbox.delete(0, tk.END)
        for num, (nom, url) in enumerate(lot, start=debut + 1):
            self.listbox.insert(tk.END, f"{num:>2}. {raccourcir(nom, 26)}  —  {raccourcir(url, 34)}" if nom else f"{num:>2}. {raccourcir(url, 60)}")
        self.listbox.config(height=max(3, min(10, len(lot) if lot else 3)))
        if conserver_selection is not None and 0 <= conserver_selection < len(lot):
            self.listbox.selection_set(conserver_selection)
        au_debut, a_la_fin, vide = (self.nb_lots == 0 or self.idx_lot <= 0), (self.nb_lots == 0 or self.idx_lot >= self.nb_lots - 1), (self.nb_lots == 0)
        for b, st in ((self.btn_debut, au_debut), (self.btn_prec, au_debut), (self.btn_apercu_prec, au_debut), (self.btn_suiv, a_la_fin), (self.btn_apercu_suiv, a_la_fin), (self.btn_fin, a_la_fin), (self.btn_rouvrir, vide)):
            b.config(state="disabled" if st else "normal")
        self._placer_fenetre()

    def _afficher_vue_principale(self):
        self.en_selecteur = False
        self._vider()
        self.root.title(f"🟢 AUTO {'TEMPS' if self.mode_temps else 'DÉTECT'} — Ouvrir Liens" if self.ouvrir_auto else "Ouvrir Liens — Blue Music")
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 3))
        self.lbl_fichier = tk.Label(f_top, text="", bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w")
        self.lbl_fichier.pack(side="left", fill="x", expand=True)
        self._lbl_ext_badge = tk.Label(f_top, text="🔴 EXT", bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 7, "bold"), padx=5, pady=2)
        self._lbl_ext_badge.pack(side="right", padx=(4, 0))
        tk.Button(f_top, text="🔄", command=self._actualiser_fichier, bg="#2563eb", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")
        tk.Button(f_top, text="📂 Changer", command=self._ouvrir_selecteur_fichier, bg="#3f3f46", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 4))

        self._lbl_alerte_ext = tk.Label(
            self.root,
            text="⚠️ Extension bm-tabs-ext v1.4 inactive — Recharge l'extension (chrome://extensions) !",
            bg="#9a3412",
            fg="#ffedd5",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=8,
            pady=4,
            wraplength=LARGEUR_POPUP - 36,
            justify="left",
        )

        f_ctx = tk.Frame(self.root, bg="#18181b")
        f_ctx.pack(fill="x", padx=12, pady=(0, 4))
        self._frame_ctx = f_ctx
        self.btn_profil = tk.Button(f_ctx, text="", command=self._ouvrir_selecteur_profil, bg="#3f3f46", fg="#f4f4f5", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_profil.pack(side="left", padx=(0, 4))
        self.btn_rafale = tk.Button(f_ctx, text="", command=self._ouvrir_selecteur_rafale, bg="#27272a", fg="#e4e4e7", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_rafale.pack(side="left", padx=(0, 4))
        self.btn_sautes = tk.Button(f_ctx, text="", command=self._afficher_sautes_autre, bg="#27272a", fg="#71717a", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_sautes.pack(side="right")

        f_mode = tk.Frame(self.root, bg="#18181b")
        f_mode.pack(fill="x", padx=12, pady=(0, 3))
        for code_m, label_m, coul_actif in (("reels", "🎬 Reels", "#0f766e"), ("photos", "📸 Photos", "#7c3aed"), ("normal", "🔗 Normal", "#3f3f46")):
            tk.Button(f_mode, text=label_m, command=lambda m=code_m: self._changer_mode_onglet(m), bg=coul_actif if self.mode_onglet == code_m else "#27272a", fg="white" if self.mode_onglet == code_m else "#a1a1aa", relief="flat", padx=6, pady=2, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 3))
        tk.Button(f_mode, text="⏱️ Temps" if self.mode_temps else "📡 Détect", command=self._basculer_mode_temps, bg="#0369a1" if self.mode_temps else "#52525b", fg="white", relief="flat", padx=6, pady=2, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 3))
        tk.Button(f_mode, text=f"📋 M{self.mode_fichier}", command=self._basculer_mode_fichier, bg="#6d28d9" if self.mode_fichier == 1 else "#3f3f46", fg="white", relief="flat", padx=6, pady=2, font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Button(f_mode, text="🟢 Activé" if self.ouvrir_auto else "🔴 Désactivé", command=self._basculer_auto, bg="#16a34a" if self.ouvrir_auto else "#dc2626", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_opt = tk.Frame(self.root, bg="#18181b")
        f_opt.pack(fill="x", padx=12, pady=(0, 4))
        actif_ferm = self._fermer_onglet_actif_effectif()
        if self.fermer_onglet:
            txt_f = "🗑️ Fermer onglet : ON" if actif_ferm else "🗑️ Fermer onglet : ON (M1 seul)"
            bg_f = "#16a34a" if actif_ferm else "#854d0e"
        else:
            txt_f = "🗑️ Fermer onglet : OFF"
            bg_f = "#3f3f46"
        tk.Button(
            f_opt,
            text=txt_f,
            command=self._basculer_fermer_onglet,
            bg=bg_f,
            fg="white",
            relief="flat",
            padx=8,
            pady=2,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")

        f_reg = tk.Frame(self.root, bg="#202024", padx=8, pady=3)
        f_reg.pack(fill="x", padx=12, pady=(0, 2))
        for lbl_t, var_t, coul_fg in (("Dép:", self.var_depart, "#fde047"), ("Seuil≤:", self.var_seuil, "#fde047"), ("Ouv+:", self.var_ensuite, "#fde047"), ("Max:", self.var_max_onglets, "#fca5a5")):
            tk.Label(f_reg, text=lbl_t, bg="#202024", fg="#cbd5e1", font=("Segoe UI", 8, "bold")).pack(side="left")
            e = tk.Entry(f_reg, textvariable=var_t, width=3, bg="#27272a", fg=coul_fg, insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
            e.pack(side="left", padx=(2, 7), ipady=1)
            e.bind("<Return>", lambda ev: self._appliquer_regles())
            e.bind("<KP_Enter>", lambda ev: self._appliquer_regles())
        tk.Button(f_reg, text="OK", command=self._appliquer_regles, bg="#2563eb", fg="white", relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_temps = tk.Frame(self.root, bg="#202024", padx=8, pady=3)
        f_temps.pack(fill="x", padx=12, pady=(0, 4))
        for lbl_t, var_t in (("Intervalle(s):", self.var_intervalle), ("Par cycle:", self.var_par_cycle)):
            tk.Label(f_temps, text=lbl_t, bg="#202024", fg="#93c5fd", font=("Segoe UI", 8, "bold")).pack(side="left")
            e = tk.Entry(f_temps, textvariable=var_t, width=4, bg="#27272a", fg="#86efac", insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
            e.pack(side="left", padx=(3, 10), ipady=1)
            e.bind("<Return>", lambda ev: self._appliquer_temps())
            e.bind("<KP_Enter>", lambda ev: self._appliquer_temps())
        tk.Button(f_temps, text="OK", command=self._appliquer_temps, bg="#0f766e", fg="white", relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_info = tk.Frame(self.root, bg="#27272a", padx=8, pady=5)
        f_info.pack(fill="x", padx=12, pady=(0, 3))
        self.lbl_lot = tk.Label(f_info, text="", bg="#27272a", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w")
        self.lbl_lot.pack(fill="x")
        self.lbl_suivi = tk.Label(f_info, text="", bg="#27272a", fg="#86efac", font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_suivi.pack(fill="x", pady=(1, 0))

        self.listbox = tk.Listbox(self.root, bg="#202024", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=max(3, min(10, self.taille_lot)), activestyle="none")
        self.listbox.pack(fill="x", padx=12, pady=(0, 4))
        self.listbox.bind("<Double-Button-1>", self._ouvrir_lien_selectionne)

        self.lbl_statut = tk.Label(self.root, text="", bg="#18181b", fg="#d4d4d8", font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_statut.pack(fill="x", padx=12, pady=(0, 4))

        f_nav = tk.Frame(self.root, bg="#18181b")
        f_nav.pack(fill="x", padx=12, pady=(0, 4))
        self.btn_debut = tk.Button(f_nav, text="⏮", command=lambda: self._aller_lot(0, ouvrir=True), bg="#3f3f46", fg="white", disabledforeground="#71717a", relief="flat", padx=8, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_debut.pack(side="left", padx=(0, 4))
        self.btn_prec = tk.Button(f_nav, text="◀ Précédent", command=lambda: self._aller_lot(self.idx_lot - 1, ouvrir=True), bg="#2563eb", fg="white", disabledforeground="#94a3b8", relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_prec.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_suiv = tk.Button(f_nav, text="Suivant ▶", command=lambda: self._aller_lot(self.idx_lot + 1, ouvrir=True), bg="#16a34a", fg="white", disabledforeground="#94a3b8", relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_suiv.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_fin = tk.Button(f_nav, text="⏭", command=lambda: self._aller_lot(self.nb_lots - 1, ouvrir=True), bg="#3f3f46", fg="white", disabledforeground="#71717a", relief="flat", padx=8, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_fin.pack(side="left")

        f_ap = tk.Frame(self.root, bg="#18181b")
        f_ap.pack(fill="x", padx=12, pady=(0, 6))
        self.btn_apercu_prec = tk.Button(f_ap, text="👁️ Préc", command=lambda: self._aller_lot(self.idx_lot - 1, ouvrir=False), bg="#27272a", fg="#e4e4e7", disabledforeground="#52525b", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_apercu_prec.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_apercu_suiv = tk.Button(f_ap, text="👁️ Suiv", command=lambda: self._aller_lot(self.idx_lot + 1, ouvrir=False), bg="#27272a", fg="#e4e4e7", disabledforeground="#52525b", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_apercu_suiv.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_rouvrir = tk.Button(f_ap, text="🔁 Rouvrir ce lot", command=lambda: (self._ouvrir_lot_courant(log=True), self._maj_affichage()), bg="#0f766e", fg="white", disabledforeground="#71717a", relief="flat", padx=10, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_rouvrir.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_forcer_plus = tk.Button(f_ap, text=f"⚡ +{self.nb_par_cycle if self.mode_temps else self.nb_ensuite}", command=lambda: self._ouvrir_prochains(self.nb_par_cycle if self.mode_temps else self.nb_ensuite, tag="MANUEL"), bg="#d97706", fg="white", relief="flat", padx=9, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_forcer_plus.pack(side="left")

        f_jump = tk.Frame(self.root, bg="#18181b")
        f_jump.pack(fill="x", padx=12, pady=(0, 9))
        tk.Label(f_jump, text="Lot :", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8, "bold")).pack(side="left")
        entry_lot = tk.Entry(f_jump, textvariable=self.var_lot, width=4, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
        entry_lot.pack(side="left", padx=(4, 2), ipady=2)
        entry_lot.bind("<Return>", lambda e: self._aller_numero_lot())
        entry_lot.bind("<KP_Enter>", lambda e: self._aller_numero_lot())
        self.lbl_nb_lots = tk.Label(f_jump, text="/0", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8, "bold"))
        self.lbl_nb_lots.pack(side="left", padx=(0, 4))
        tk.Button(f_jump, text="Go", command=self._aller_numero_lot, bg="#3f3f46", fg="white", relief="flat", padx=5, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        tk.Button(f_jump, text="🧹 Sync", command=self._sync_actifs, bg="#0369a1", fg="white", relief="flat", padx=7, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(f_jump, text="🗑️ Reset mém", command=self._reset_memoire, bg="#991b1b", fg="white", relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")

        def bind_nav(seq, fn):
            self.root.bind(seq, lambda e: None if isinstance(self.root.focus_get(), tk.Entry) else fn())

        bind_nav("<Right>", lambda: self._aller_lot(self.idx_lot + 1, ouvrir=True))
        bind_nav("<Left>", lambda: self._aller_lot(self.idx_lot - 1, ouvrir=True))
        bind_nav("<Return>", lambda: self._aller_lot(self.idx_lot + 1, ouvrir=True))
        bind_nav("<KP_Enter>", lambda: self._aller_lot(self.idx_lot + 1, ouvrir=True))
        bind_nav("<Home>", lambda: self._aller_lot(0, ouvrir=True))
        bind_nav("<End>", lambda: self._aller_lot(self.nb_lots - 1, ouvrir=True))
        bind_nav("s", lambda: self._aller_lot(self.idx_lot + 1, ouvrir=True))
        bind_nav("p", lambda: self._aller_lot(self.idx_lot - 1, ouvrir=True))
        bind_nav("r", lambda: (self._ouvrir_lot_courant(log=True), self._maj_affichage()))
        self._maj_statut_ext_ui(forcer=True)
        self._maj_affichage()

    def _unbind_nav(self):
        for seq in ("<Right>", "<Left>", "<Return>", "<KP_Enter>", "<Home>", "<End>", "s", "p", "r"):
            self.root.unbind(seq)

    def _ouvrir_selecteur_profil(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir un profil Chrome")
        tk.Label(self.root, text="👤 Choisis le profil Chrome :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        var_p = tk.StringVar(value=self.profil_chrome)
        ep = tk.Entry(self.root, textvariable=var_p, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 10, "bold"))
        ep.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        profils = lister_profils_chrome()
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for d, n in profils:
            tag = " [EXT]" if cle_profil_chrome(d) in self.profils_ext_map else ""
            lb.insert(tk.END, f"{d}  —  {n}{tag}")
        lb.bind("<<ListboxSelect>>", lambda e: var_p.set(profils[lb.curselection()[0]][0]) if lb.curselection() else None)

        def valider(_=None):
            nouveau = resoudre_profil_chrome(var_p.get())
            if nouveau.lower() != (self.profil_chrome or "").lower():
                self.profil_chrome = nouveau
                pkey = cle_profil_chrome(nouveau)
                self.onglets_actifs.clear()
                self.en_attente_chargement.clear()
                self.fermetures_en_cours.clear()
                self.tabs_fermes.clear()
                self.tabs_exact_list = list(self.tabs_exact_par_profil.get(pkey, []))
                self.extension_exacte_active = (pkey in self.tabs_exact_par_profil)
                self.dernier_nb_exact = len(self.tabs_exact_list) if self.extension_exacte_active else -1
                with self._lock_ext:
                    self.urls_a_ouvrir_ext.clear()
                    self.ts_dernier_tabs_exact = self.ts_ext_par_profil.get(pkey, 0.0)
                self.demarrage_amorce_fait = False
                self._lancer_bind_ext_si_besoin(nouveau)
                self.pret_auto_ts = self.prochaine_ouverture_ts = time.monotonic() + DELAI_SCAN_DEPART_SEC
            self.msg_statut, self.coul_statut = f"👤 Profil : {nom_affiche_profil(self.profil_chrome)}", "#93c5fd"
            print(f"👤 Profil Chrome changé -> {nom_affiche_profil(self.profil_chrome)} (ext_liée={'OUI' if self._est_sur_profil_extension() else 'Liaison auto...'})")
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()
        ep.focus_set()

    def _ouvrir_selecteur_rafale(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir la rafale en cours")
        tk.Label(self.root, text="📝 Fichier rafale en cours :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        items = ["(Aucun — signaler toutes les rafales)"] + lister_fichiers_rafales()
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for it in items:
            lb.insert(tk.END, it)

        def valider(_=None):
            idx = lb.curselection()[0] if lb.curselection() else 0
            self.rafale_en_cours, self.rafale_forcee = ("", False) if idx == 0 else (items[idx], True)
            self.deja_signales_autre.clear()
            self._filtrer_liens_rafales(log_nouveaux=True)
            self.msg_statut, self.coul_statut = f"📝 Rafale : {self.rafale_en_cours or '(aucune)'}", "#93c5fd"
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()

    def _afficher_sautes_autre(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Artistes sautés (autre rafale)")
        tk.Label(self.root, text=f"⚠️ Sautés (autre r *.txt) : {len(self.sautes_autre)}", bg="#18181b", fg="#fde047", font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        lb = tk.Listbox(self.root, bg="#27272a", fg="#fef08a", selectbackground="#b45309", font=("Segoe UI", 9), relief="flat", height=10)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for nom, url, fn_a, nb_v in (self.sautes_autre or []):
            lb.insert(tk.END, f"{raccourcir(nom or url, 24)} — {nb_v}v dans {fn_a}")
        if not self.sautes_autre:
            lb.insert(tk.END, "Aucun artiste sauté.")
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()

    def _ouvrir_selecteur_fichier(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir un fichier de liens")
        tk.Label(self.root, text="📂 Choisis un fichier :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        var_f = tk.StringVar(value=self.chemin_fichier)
        ef = tk.Entry(self.root, textvariable=var_f, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 10, "bold"))
        ef.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        fichiers = lister_fichiers_disponibles()
        if self.chemin_fichier not in fichiers and os.path.isfile(self.chemin_fichier):
            fichiers.insert(0, self.chemin_fichier)
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for fn in fichiers:
            lb.insert(tk.END, fn)
        lb.bind("<<ListboxSelect>>", lambda e: var_f.set(lb.get(lb.curselection()[0])) if lb.curselection() else None)

        def valider(_=None):
            if nv := var_f.get().strip():
                self.rafale_forcee = False
                self.deja_signales_autre.clear()
                self.charger_fichier(nv, reset_index=True, ouvrir_si_possible=False)
                self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Charger", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()
        ef.focus_set()
        ef.select_range(0, tk.END)

    def _quitter(self):
        if self.http_server is not None:
            try:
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
    OuvrirLiensApp().lancer()
