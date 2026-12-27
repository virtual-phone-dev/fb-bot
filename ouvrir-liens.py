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
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ======================= CONFIG =======================
MODE = 1                                 # 1 = afficher-par-date | 2 = liens-reels.txt
FICHIER = "tm-afficher-par-date.txt"   # utilisé si MODE = 1 (ou en argument CLI)
FICHIER_LIENS_REELS = "liens-reels.txt"  # utilisé si MODE = 2
DOSSIER_SORTIES = "sorties_chef"         # dossier secondaire vérifié automatiquement si absent à la racine
FICHIER_MEMOIRE = "ouvrir-liens-memoire.json"
DB_PATH = "bm.db"                        # base SQLite principale pour filtrer jamais=1 / déjà en bd (MODE 2)
PROFIL_CHROME = "profil 4"                   # nom affiché (ex: "jeff", "profil 4") OU dossier ("Default", "Profile 4")

NB_OUVERTURE_DEPART = 4                  # nombre de liens ouverts au départ (et taille d'un lot manuel)
SEUIL_OUVERTURE = 3                      # quand il reste <= ce nombre d'onglets ouverts...
NB_A_OUVRIR_ENSUITE = 2                  # ...il ouvre ce nombre de nouveaux liens
MAX_ONGLETS_OUVERTS = 7                  # MAXIMUM ABSOLU d'onglets ouverts en même temps (modifiable aussi dans la popup)

artiste_deja_en_bd = 0                   # MODE 2 : 1 = peut ouvrir aussi les artistes en bd | 0 = ne doit pas les ouvrir
ouvrir_onglet_reels = 1                  # 1 = ouvre l'onglet Reels | 0 = ouvre le lien tel quel
ouvrir_onglet_photos = 0                 # 1 = ouvre l'onglet Photos | 0 = ouvre le lien tel quel
ouvrir_automatique = 1                   # 1 = surveille et ouvre auto (Activé) | 0 = mode manuel classique

# Temps d'expiration (en secondes) si Chrome n'envoie pas /ferme — modifiables aussi dans la popup !
TTL_VISIBLE_SEC = 18                     # onglet visible sans signal
TTL_HIDDEN_SEC = 90                      # onglet en arrière-plan sans signal (mets 240 ou 300 si Chrome met en veille)
TTL_EN_ATTENTE_SEC = 60                  # lien ouvert qui n'a jamais donné signe de vie (ex: 404/redirection)

OUVRIR_LOT1_AU_LANCEMENT = 1             # 1 = ouvre le lot de départ au lancement | 0 = aperçu seul
PORT_SUIVI_ONGLETS = 8767                # port local (8765=recevoir-liens, 8766=aspirateur, 8767=ouvrir-liens)
LARGEUR_POPUP = 475                      # largeur fixe de la popup
POSITION_BAS_GAUCHE = 1                  # 1 = bas-gauche (ne chevauche pas l'aspirateur à droite) | 0 = bas-droite
CHROME_PATH = ""                         # vide = détection auto de ton vrai Chrome

FILTRER_JAMAIS_BD = 1                    # MODE 2 : 1 = ignore silencieusement les artistes jamais=1 de bm.db | 0 = non
FILTRER_DEJA_PRIS_RAFALES = 1            # MODE 2 : 1 = saute les artistes qui ont déjà des vidéos dans r *.txt | 0 = non
FICHIER_RAFALE_EN_COURS = ""             # vide = auto (r {page}.txt ou r *.txt le plus récent) | ex: "r tmcg.txt"
# ======================================================

GRACE_FERMETURE_SEC = 0.0                # réaction immédiate quand /ferme arrive
COOLDOWN_AUTO_SEC = 0.35                 # anti-rafale entre deux ouvertures automatiques
TTL_TOMBSTONE_SEC = 15.0                 # ignore les heartbeats fantômes d'un onglet déjà fermé
INTERVALLE_SURVEILLANCE_MS = 150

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
TTL_VISIBLE_SEC = max(5, int(TTL_VISIBLE_SEC))
TTL_HIDDEN_SEC = max(5, int(TTL_HIDDEN_SEC))
TTL_EN_ATTENTE_SEC = max(5, int(TTL_EN_ATTENTE_SEC))

if ouvrir_onglet_reels == 1 and ouvrir_onglet_photos == 1:
    print("⚠️ 'ouvrir_onglet_reels' et 'ouvrir_onglet_photos' sont tous les deux à 1 -> Reels prioritaire.")
    MODE_ONGLET_INIT = "reels"
elif ouvrir_onglet_reels == 1:
    MODE_ONGLET_INIT = "reels"
elif ouvrir_onglet_photos == 1:
    MODE_ONGLET_INIT = "photos"
else:
    MODE_ONGLET_INIT = "normal"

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
        if segs and segs[0].lower() == "people":
            if (len(segs) == 3 or (len(segs) == 4 and segs[3].lower() in ONGLETS_PROFIL_REMPLACABLES)) and segs[2].isdigit():
                return "id:" + segs[2]
        if segs and segs[0].lower() == "p":
            if len(segs) == 2 or (len(segs) == 3 and segs[2].lower() in ONGLETS_PROFIL_REMPLACABLES):
                mp = MOTIF_PROFIL_P_ID.search(segs[1])
                if mp:
                    return "id:" + mp.group(1)
        if segs and segs[0].lower() not in SEGMENTS_NON_PROFIL:
            if len(segs) == 1 or (len(segs) == 2 and segs[1].lower() in ONGLETS_PROFIL_REMPLACABLES):
                return "u:" + segs[0].lower()
    return u.rstrip("/").lower()


def charger_artistes_bd(db_path=DB_PATH):
    """Charge depuis bm.db les index 'jamais' (jamais=1) et 'tous' (tous les artistes existants).
    Priorité au lien_fb normalisé ; repli sur nom/surnom si lien_fb est vide."""
    index = {
        "jamais": {"par_profil": set(), "par_nom_sans_lien": set()},
        "tous": {"par_profil": set(), "par_nom_sans_lien": set()},
    }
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
            est_jamais = False
            if "jamais" in ci:
                try:
                    est_jamais = int(r[ci["jamais"]] or 0) == 1
                except (TypeError, ValueError):
                    est_jamais = False

            cibles = [index["tous"]]
            if est_jamais:
                cibles.append(index["jamais"])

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
                        kn = normaliser_texte(v)
                        kns = enlever_accents(v).lower().strip()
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
        kn = normaliser_texte(nom)
        kns = enlever_accents(nom).lower().strip()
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
        return ""
    profils = lister_profils_chrome()
    for dossier, nom in profils:
        if nom.lower() == s.lower():
            return dossier
    for dossier, nom in profils:
        if dossier.lower() == s.lower():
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
    if not os.path.isdir("."):
        return []
    return sorted(fn for fn in os.listdir(".") if os.path.isfile(fn) and fn.lower().startswith("r ") and fn.lower().endswith(".txt"))


def deduire_rafale_en_cours(chemin_source, rafales_dispo):
    if FICHIER_RAFALE_EN_COURS.strip():
        return FICHIER_RAFALE_EN_COURS.strip()
    base = os.path.basename(chemin_source or "").lower()
    m = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", base) or re.match(r"^([a-z0-9_-]+)-afficher-par-date\.txt$", base)
    if m:
        cible = f"r {m.group(1)}.txt".lower()
        for fn in rafales_dispo:
            if fn.lower() == cible:
                return fn
        return f"r {m.group(1)}.txt"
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
            limite = idx_prem_vid if idx_prem_vid is not None else len(lignes)
            for idx in range(limite):
                l = lignes[idx]
                if l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                    continue
                if idx == idx_prem_vid - 1 and not l.lower().startswith("http") and (nom or lien):
                    continue
                if l.lower().startswith("http"):
                    if not lien:
                        lien = l
                elif not nom:
                    nom = l
            if lien:
                kp = cle_profil_ou_url(lien)
                if kp:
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
        if kn in index_rafales["par_nom"]:
            trouves.extend(index_rafales["par_nom"][kn])
        elif kns in index_rafales["par_nom"]:
            trouves.extend(index_rafales["par_nom"][kns])
    if not trouves:
        return None
    rc_low = (rafale_en_cours or "").lower()
    par_fic = {}
    for fn, nb in trouves:
        par_fic[fn] = par_fic.get(fn, 0) + nb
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
            os.fsync(f.fileno())
        os.replace(tmp, FICHIER_MEMOIRE)
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde mémoire '{FICHIER_MEMOIRE}' : {e}")


def cle_fichier_memoire(chemin):
    return os.path.normcase(os.path.abspath(chemin))


def trouver_chrome():
    if CHROME_PATH and os.path.isfile(CHROME_PATH):
        return CHROME_PATH
    pour_which = shutil.which("chrome") or shutil.which("chrome.exe")
    if pour_which:
        return pour_which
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


def trouver_fichier(nom, preferer_recent=True):
    """Trouve le fichier (racine, sorties_chef, ou nom alternatif afficher-par-date). Préfère la copie la plus récente."""
    if not nom:
        return None
    if os.path.dirname(nom):
        if os.path.isfile(nom):
            return nom
        base = os.path.basename(nom)
    else:
        base = nom

    noms_cands = [base]
    m1 = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", base, re.IGNORECASE)
    m2 = re.match(r"^([a-z0-9_-]+)-afficher-par-date\.txt$", base, re.IGNORECASE)
    if m1:
        noms_cands.append(f"{m1.group(1)}-afficher-par-date.txt")
    elif m2:
        noms_cands.append(f"afficher-par-date-{m2.group(1)}.txt")

    trouves = []
    vus = set()
    for n in noms_cands:
        for p in (n, os.path.join(DOSSIER_SORTIES, n)):
            if os.path.isfile(p):
                cle = os.path.normcase(os.path.abspath(p))
                if cle not in vus:
                    vus.add(cle)
                    trouves.append(p)
    if not trouves:
        return None
    return max(trouves, key=lambda p: os.path.getmtime(p)) if preferer_recent else trouves[0]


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
            if not os.path.isfile(chemin):
                continue
            if low == FICHIER_LIENS_REELS.lower() or "afficher-par-date" in low or "liens-reels" in low:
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
    if segs[0].lower() in SEGMENTS_NON_PROFIL:
        return url
    if len(segs) == 1 or (len(segs) == 2 and segs[1].lower() in ONGLETS_PROFIL_REMPLACABLES):
        return urlunsplit((parts.scheme or "https", parts.netloc, f"/{segs[0]}/{cible_path}/", "", ""))
    return url


def detecter_mode_fichier(chemin, mode_defaut):
    nom = os.path.basename(chemin).lower()
    if "liens-reels" in nom:
        return 2
    if "afficher-par-date" in nom:
        return 1
    return mode_defaut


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
                    url_propre = transformer_url(url.rstrip(".,;)"), mode_onglet)
                    cle = url_propre.lower()
                    if cle not in vus:
                        vus.add(cle)
                        liens.append((nom_en_attente, url_propre))
                nom_en_attente = ""
            else:
                nom_en_attente = l
    else:
        dernier_nom = ""
        for raw in lignes:
            l = raw.strip()
            if not l:
                continue
            m_art = MOTIF_ARTISTE.match(l)
            if m_art:
                dernier_nom = m_art.group(1).strip()
                continue
            for url in MOTIF_URL.findall(l):
                url_propre = transformer_url(url.rstrip(".,;)"), mode_onglet)
                cle = url_propre.lower()
                if cle not in vus:
                    vus.add(cle)
                    liens.append((dernier_nom, url_propre))
    return liens


def ouvrir_lot_chrome(chrome_exe, urls, profil_chrome=""):
    if not chrome_exe or not urls:
        return False
    cmd = [chrome_exe]
    if profil_chrome.strip():
        cmd.append(f"--profile-directory={profil_chrome.strip()}")
    cmd.extend(urls)
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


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

        self.liens_bruts = []
        self.cles_liens_bruts = set()
        self.cles_liens_utiles = set()  # hors jamais=1 et déjà en BD (MODE 2 uniquement)
        self.liens = []
        self.sautes_autre = []
        self.deja_signales_autre = set()
        self.nb_sautes_en_cours = 0
        self.nb_sautes_bd = 0

        self.idx_lot = 0
        self.nb_lots = 0
        self.en_selecteur = False

        self.memoire = charger_memoire()
        self.deja_ouverts = set()

        self.queue_events = queue.Queue()
        self.http_server = None
        self.extension_connectee = False
        self.demarrage_amorce_fait = False
        self.onglets_actifs = {}
        self.tabs_fermes = {}
        self.en_attente_chargement = {}
        self.fermetures_en_cours = {}
        self.pret_auto_ts = 0.0
        self.dernier_auto_ts = 0.0

        self.var_lot = tk.StringVar(value="1")
        self.var_depart = tk.StringVar(value=str(self.nb_depart))
        self.var_seuil = tk.StringVar(value=str(self.seuil_ouverture))
        self.var_ensuite = tk.StringVar(value=str(self.nb_ensuite))
        self.var_max_onglets = tk.StringVar(value=str(self.max_onglets))
        self.var_ttl_vis = tk.StringVar(value=str(int(self.ttl_visible)))
        self.var_ttl_hid = tk.StringVar(value=str(int(self.ttl_hidden)))
        self.var_ttl_att = tk.StringVar(value=str(int(self.ttl_attente)))
        self.msg_statut = ""
        self.coul_statut = "#d4d4d8"

        self._demarrer_serveur_suivi()
        print("👤 Profils Chrome détectés :")
        for d, n in lister_profils_chrome():
            marque = "  <-- ACTIF" if self.profil_chrome and d.lower() == self.profil_chrome.lower() else ""
            print(f"   - {d} -> '{n}'{marque}")
        mem_txt = "ON (persistant)" if self._utiliser_memoire_ouverts() else "OFF (session seule)"
        filtres_txt = "OFF (MODE 1 : ouvre tout le fichier)" if self.mode_fichier == 1 else f"ON (artiste_deja_en_bd={artiste_deja_en_bd}, rafales={FILTRER_DEJA_PRIS_RAFALES})"
        print(
            f"⚙️ MODE={self.mode_fichier} | mém_disque={mem_txt} | filtres={filtres_txt} | "
            f"Départ={self.nb_depart} | Seuil<={self.seuil_ouverture} -> +{self.nb_ensuite} | MAX={self.max_onglets} | "
            f"TTL vis={int(self.ttl_visible)}s, caché={int(self.ttl_hidden)}s, att={int(self.ttl_attente)}s"
        )

        if not self.chrome_exe:
            self.msg_statut, self.coul_statut = "❌ Chrome introuvable (renseigne CHROME_PATH)", "#fca5a5"
        else:
            self.charger_fichier(
                self.chemin_fichier,
                reset_index=True,
                ouvrir_si_possible=(OUVRIR_LOT1_AU_LANCEMENT == 1),
                au_demarrage=True,
            )

        self._afficher_vue_principale()
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(INTERVALLE_SURVEILLANCE_MS, self._boucle_surveillance)

    def _utiliser_memoire_ouverts(self):
        """En MODE 1 (afficher-par-date), mémorise sur disque les liens déjà ouverts pour ne plus les rouvrir.
        En MODE 2 (liens-reels.txt), n'utilise pas la mémoire disque : tout ce qui n'est ni en BD ni dans r *.txt s'ouvre toujours."""
        return self.mode_fichier == 1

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

            def do_OPTIONS(self):
                self._repondre(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/ping"):
                    self._repondre(200, {"ok": True, "auto": app.ouvrir_auto, "max": app.max_onglets})
                    return
                self._repondre(404, {"ok": False})

            def do_POST(self):
                try:
                    longueur = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(longueur).decode("utf-8", errors="replace") or "{}")
                except Exception:
                    self._repondre(400, {"ok": False})
                    return
                tab_id = str(data.get("tab_id", "")).strip()
                url = str(data.get("url", "")).strip()
                visible = bool(data.get("visible", True))
                if self.path.startswith("/heartbeat") and tab_id and url:
                    app.queue_events.put(("heartbeat", tab_id, url, visible))
                    self._repondre(200, {"ok": True})
                    return
                if self.path.startswith("/ferme") and (tab_id or url):
                    app.queue_events.put(("ferme", tab_id, url, False))
                    self._repondre(200, {"ok": True})
                    return
                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SUIVI_ONGLETS), SuiviHandler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Suivi onglets actif sur http://127.0.0.1:{PORT_SUIVI_ONGLETS} (/heartbeat, /ferme)")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SUIVI_ONGLETS} occupé — suivi auto indisponible ({e}).")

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
        """Message honnête quand aucun lien n'est restant à ouvrir."""
        parts = []
        if self.nb_sautes_bd > 0:
            parts.append(f"{self.nb_sautes_bd} déjà en BD")
        if self.nb_sautes_en_cours > 0:
            parts.append(f"{self.nb_sautes_en_cours} dans {self.rafale_en_cours or 'raf.'}")
        if self.sautes_autre:
            parts.append(f"{len(self.sautes_autre)} autre raf.")
        if parts:
            return f"ℹ️ 0 à ouvrir — {', '.join(parts)}", "#fde047"
        return "⚠️ Aucun lien disponible à ouvrir", "#fde047"

    def _sync_actifs(self):
        self.onglets_actifs.clear()
        self.en_attente_chargement.clear()
        self.fermetures_en_cours.clear()
        self.tabs_fermes.clear()
        self.pret_auto_ts = time.monotonic() + 2.5
        self.msg_statut, self.coul_statut = "🧹 Sync actifs en cours (2,5s)...", "#93c5fd"
        print("🧹 [SYNC] Compteur d'actifs remis à zéro — re-détection en cours (2,5s)...")
        self._maj_affichage()

    def _reset_memoire(self):
        self.deja_ouverts.clear()
        self.en_attente_chargement.clear()
        self.fermetures_en_cours.clear()
        self.onglets_actifs.clear()
        self.tabs_fermes.clear()
        self.deja_signales_autre.clear()
        self.demarrage_amorce_fait = False
        self.idx_lot = 0
        self._sauver_etat_memoire()
        self._filtrer_liens_rafales(log_nouveaux=True)
        if not self.liens:
            self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir()
        else:
            self.msg_statut, self.coul_statut = "🗑️ Mémoire réinitialisée — prêt à repartir de 1 !", "#93c5fd"
        self.pret_auto_ts = time.monotonic() + 0.3
        self._maj_affichage()

    def _actualiser_fichier(self):
        """Recharge complètement le fichier courant (et rafales/bm.db/mémoire selon le mode)."""
        self.deja_signales_autre.clear()
        self.fermetures_en_cours.clear()
        chemin_cible = trouver_fichier(self.chemin_fichier, preferer_recent=True) or self.chemin_fichier
        self.charger_fichier(
            chemin_cible,
            reset_index=False,
            ouvrir_si_possible=False,
            au_demarrage=False,
            est_actualisation=True,
        )
        # Nettoie les clés en attente qui ne sont plus dans le fichier rechargé
        for cle in [c for c in list(self.en_attente_chargement.keys()) if c not in self.cles_liens_bruts]:
            self.en_attente_chargement.pop(cle, None)
        # Si de nouveaux liens non ouverts sont apparus, réarme l'ouverture auto
        if self.ouvrir_auto and any(cle_profil_ou_url(u) not in self.deja_ouverts for _, u in self.liens):
            self.demarrage_amorce_fait = False
            self.pret_auto_ts = time.monotonic() + 0.1
        self._maj_affichage()

    def _filtrer_liens_rafales(self, log_nouveaux=True):
        """MODE 1 : aucun filtre BD ni rafale — ouvre uniquement tout le contenu du fichier.
        MODE 2 : filtre silencieusement jamais=1, bm.db (si artiste_deja_en_bd=0), et r *.txt (si FILTRER_DEJA_PRIS_RAFALES=1)."""
        if self.mode_fichier == 1:
            self.liens = list(self.liens_bruts)
            self.cles_liens_utiles = set(self.cles_liens_bruts)
            self.sautes_autre, self.nb_sautes_en_cours, self.nb_sautes_bd = [], 0, 0
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot) if self.liens else 0
            if self.nb_lots > 0 and self.idx_lot >= self.nb_lots:
                self.idx_lot = self.nb_lots - 1
            elif self.nb_lots == 0:
                self.idx_lot = 0
            return []

        filtrer_jamais = (FILTRER_JAMAIS_BD == 1)
        filtrer_bd_existants = (artiste_deja_en_bd == 0)
        filtrer_rafales = (FILTRER_DEJA_PRIS_RAFALES == 1)

        if not filtrer_rafales and not filtrer_jamais and not filtrer_bd_existants:
            self.liens = list(self.liens_bruts)
            self.cles_liens_utiles = set(self.cles_liens_bruts)
            self.sautes_autre, self.nb_sautes_en_cours, self.nb_sautes_bd = [], 0, 0
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot) if self.liens else 0
            return []

        index_raf = None
        if filtrer_rafales:
            rafales = lister_fichiers_rafales()
            if not self.rafale_forcee or (self.rafale_en_cours and not os.path.isfile(self.rafale_en_cours)):
                self.rafale_en_cours = deduire_rafale_en_cours(self.chemin_fichier, rafales)
            index_raf = scanner_videos_rafales(rafales)

        index_bd = charger_artistes_bd(DB_PATH) if (filtrer_jamais or filtrer_bd_existants) else None

        gardes, cles_utiles, sautes_autre, nb_en_cours, nb_bd, nouveaux_signales = [], set(), [], 0, 0, []
        for nom, url in self.liens_bruts:
            # Filtre silencieux jamais=1 (aucun log, aucun compteur)
            if filtrer_jamais and index_bd is not None and est_artiste_dans_index_bd(nom, url, index_bd["jamais"]):
                continue

            # Filtre artistes déjà présents en BD (MODE 2 uniquement si artiste_deja_en_bd == 0)
            if filtrer_bd_existants and index_bd is not None and est_artiste_dans_index_bd(nom, url, index_bd["tous"]):
                nb_bd += 1
                continue

            cle = cle_profil_ou_url(url)
            if cle:
                cles_utiles.add(cle)

            if index_raf is not None:
                hit = trouver_videos_artiste(nom, url, index_raf, self.rafale_en_cours)
                if hit is not None:
                    if hit[0] == "en_cours":
                        nb_en_cours += 1
                    else:
                        _, fn_autre, nb_v = hit
                        sautes_autre.append((nom, url, fn_autre, nb_v))
                        cle_sig = (cle, fn_autre.lower())
                        if cle_sig not in self.deja_signales_autre:
                            self.deja_signales_autre.add(cle_sig)
                            nouveaux_signales.append((nom, url, fn_autre, nb_v))
                            if log_nouveaux:
                                print(f"⚠️ [SAUTÉ] {nom or url} -> déjà {nb_v} vidéo(s) dans '{fn_autre}'")
                    continue

            gardes.append((nom, url))

        self.liens = gardes
        self.cles_liens_utiles = cles_utiles
        self.sautes_autre = sautes_autre
        self.nb_sautes_en_cours = nb_en_cours
        self.nb_sautes_bd = nb_bd
        self.nb_lots = math.ceil(len(self.liens) / self.taille_lot) if self.liens else 0
        if self.nb_lots > 0 and self.idx_lot >= self.nb_lots:
            self.idx_lot = self.nb_lots - 1
        elif self.nb_lots == 0:
            self.idx_lot = 0
        return nouveaux_signales

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        x = 20 if POSITION_BAS_GAUCHE == 1 else max(10, sw - w - 25)
        self.root.geometry(f"{w}x{h}+{x}+{max(10, sh - h - 90)}")

    def _vider(self):
        for w in self.root.winfo_children():
            w.destroy()

    def charger_fichier(self, chemin, reset_index=False, ouvrir_si_possible=False, au_demarrage=False, est_actualisation=False):
        trouve = trouver_fichier(chemin, preferer_recent=True)
        if not trouve:
            self.liens_bruts, self.cles_liens_bruts, self.cles_liens_utiles, self.liens, self.nb_lots, self.idx_lot = [], set(), set(), [], 0, 0
            self.nb_sautes_bd, self.nb_sautes_en_cours, self.sautes_autre = 0, 0, []
            self.msg_statut, self.coul_statut = f"❌ Introuvable : {raccourcir(chemin, 34)}", "#fca5a5"
            return

        ancien_debut = self.idx_lot * self.taille_lot
        meme_fichier = os.path.normcase(os.path.abspath(trouve)) == os.path.normcase(os.path.abspath(self.chemin_fichier))
        if not meme_fichier:
            self.rafale_forcee = False
            self.deja_signales_autre.clear()

        self.chemin_fichier = trouve
        self.mode_fichier = detecter_mode_fichier(trouve, MODE)
        if not self.rafale_forcee:
            self.rafale_en_cours = deduire_rafale_en_cours(trouve, lister_fichiers_rafales())
        self._charger_etat_memoire(trouve, reset_session_mode2=(au_demarrage or reset_index or not meme_fichier))

        try:
            self.liens_bruts = extraire_liens(trouve, self.mode_fichier, self.mode_onglet)
        except OSError as e:
            self.liens_bruts, self.cles_liens_bruts, self.cles_liens_utiles, self.liens, self.nb_lots, self.idx_lot = [], set(), set(), [], 0, 0
            self.nb_sautes_bd, self.nb_sautes_en_cours, self.sautes_autre = 0, 0, []
            self.msg_statut, self.coul_statut = f"❌ Erreur lecture : {e}", "#fca5a5"
            return

        self.cles_liens_bruts = {cle_profil_ou_url(u) for _, u in self.liens_bruts}
        nouv_sautes = self._filtrer_liens_rafales(log_nouveaux=True)

        tag_log = "ACTUALISÉ" if est_actualisation else "FICHIER"
        infos_log = [f"{len(self.liens)} à ouvrir"]
        if self.mode_fichier == 2:
            if artiste_deja_en_bd == 0:
                infos_log.append(f"{self.nb_sautes_bd} déjà en BD")
            if FILTRER_DEJA_PRIS_RAFALES == 1:
                infos_log.append(f"{self.nb_sautes_en_cours} déjà dans '{self.rafale_en_cours or '-'}'")
                infos_log.append(f"{len(self.sautes_autre)} autre(s) rafale(s)")
        else:
            infos_log.append("filtres BD/rafales OFF (MODE 1)")
        print(f"📄 [{tag_log}] {os.path.basename(trouve)} : {' | '.join(infos_log)}")

        if not self.liens:
            self.nb_lots, self.idx_lot = 0, 0
            self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir()
            return

        self.idx_lot = 0 if reset_index else min(max(0, ancien_debut // self.taille_lot), self.nb_lots - 1)

        if ouvrir_si_possible and self.chrome_exe:
            if self.ouvrir_auto and au_demarrage and self._utiliser_memoire_ouverts() and self.deja_ouverts:
                self.demarrage_amorce_fait = False
                self.pret_auto_ts = time.monotonic() + 2.0
                self.msg_statut, self.coul_statut = "🔄 Reprise : détection des onglets (2s)...", "#93c5fd"
            else:
                self._ouvrir_lot_courant(log=True)
                self.demarrage_amorce_fait = True
                if nouv_sautes:
                    self.msg_statut += f" | ⚠️ {len(nouv_sautes)} sauté(s) autre rafale"
        else:
            pref = "🔄 Actualisé : " if est_actualisation else "📄 "
            self.msg_statut, self.coul_statut = (
                f"{pref}{len(self.liens)} à ouvrir • ⚠️ {len(nouv_sautes)} autre raf.", "#fde047"
            ) if nouv_sautes else (
                f"{pref}{len(self.liens)} lien(s) à ouvrir — onglet : {self.mode_onglet.upper()}", "#93c5fd"
            )

    def _lot_courant(self):
        if not self.liens:
            return 0, 0, []
        debut = self.idx_lot * self.taille_lot
        fin = min(debut + self.taille_lot, len(self.liens))
        return debut, fin, self.liens[debut:fin]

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

    def _cles_actives(self):
        actifs = set()
        for info in self.onglets_actifs.values():
            if info["cle"] in self.cles_liens_bruts:
                actifs.add(info["cle"])
        for cle in self.en_attente_chargement:
            if cle in self.cles_liens_bruts:
                actifs.add(cle)
        for cle in self.fermetures_en_cours:
            if cle in self.cles_liens_bruts:
                actifs.add(cle)
        return actifs

    def _nb_onglets_ouverts_total(self):
        """Nombre d'onglets considérés ouverts sans double-compter les redirections."""
        return max(len(self.onglets_actifs), len(self._cles_actives()))

    def _ouvrir_lot_courant(self, log=True):
        if not self.liens:
            self.msg_statut, self.coul_statut = self._message_zero_a_ouvrir()
            return
        if not self.chrome_exe:
            self.msg_statut, self.coul_statut = "❌ Chrome introuvable (renseigne CHROME_PATH)", "#fca5a5"
            return
        nb_total = self._nb_onglets_ouverts_total()
        places_libres = self.max_onglets - nb_total
        if places_libres <= 0:
            self.msg_statut, self.coul_statut = f"🛑 Max atteint ({nb_total}/{self.max_onglets}) — 🧹 Sync si fermés", "#fde047"
            print(f"🛑 [LOT BLOQUÉ] {self.msg_statut}")
            return
        debut, fin, lot = self._lot_courant()
        lot_eff = lot[:places_libres]
        urls = [u for _, u in lot_eff]
        ouvrir_lot_chrome(self.chrome_exe, urls, self.profil_chrome)
        self.demarrage_amorce_fait = True
        self.dernier_auto_ts = time.monotonic()
        self._enregistrer_ouverts(urls)
        nb_apres = self._nb_onglets_ouverts_total()
        if len(lot_eff) < len(lot):
            self.msg_statut, self.coul_statut = f"⚠️ Ouvert {len(urls)}/{len(lot)} (cap Max={self.max_onglets}, déjà {nb_total})", "#fde047"
            print(f"⚠️ [LOT CAPÉ] Demandé {len(lot)}, ouvert {len(urls)} (déjà {nb_total}/{self.max_onglets} — clique 🧹 Sync si des onglets sont déjà fermés)")
        else:
            self.msg_statut, self.coul_statut = f"✅ Lot {self.idx_lot + 1}/{self.nb_lots} (+{len(urls)}) • {nb_apres}/{self.max_onglets} ouverts", "#86efac"
        if log:
            print(f"\n=== [OUVERT] Lot {self.idx_lot + 1}/{self.nb_lots} ({len(urls)} lien(s), {nb_apres}/{self.max_onglets} ouverts | Dép={self.nb_depart}, Ouv+={self.nb_ensuite}, Max={self.max_onglets}) [{self.mode_onglet.upper()} | {nom_affiche_profil(self.profil_chrome)}] ===")
            for num, (nom, url) in enumerate(lot_eff, start=debut + 1):
                print(f"  {num:>2}. {nom + ' -> ' if nom else ''}{url}")

    def _ouvrir_prochains(self, nb_cible, tag="AUTO"):
        nb_demande = nb_cible
        nb_total = self._nb_onglets_ouverts_total()
        places_libres = self.max_onglets - nb_total
        if places_libres <= 0:
            msg = f"🛑 Max atteint ({nb_total}/{self.max_onglets}) — 🧹 Sync si fermés"
            if self.msg_statut != msg:
                self.msg_statut, self.coul_statut = msg, "#fde047"
                print(f"🛑 [{tag}] Demandé {nb_demande}, bloqué : {msg}")
                self._maj_affichage()
            return 0
        cape_par_max = nb_demande > places_libres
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
                    if self.msg_statut != msg:
                        self.msg_statut, self.coul_statut = msg, coul
                        self._maj_affichage()
                elif "terminé" not in self.msg_statut.lower():
                    self.msg_statut, self.coul_statut = "🎉 Terminé ! Tous les liens restants ont été ouverts.", "#86efac"
                    self._maj_affichage()
            elif nouv_sautes:
                self.msg_statut, self.coul_statut = f"⚠️ {len(nouv_sautes)} sauté(s) ({nouv_sautes[0][2]})", "#fde047"
                self._maj_affichage()
            elif "reprise" in self.msg_statut.lower():
                self.msg_statut, self.coul_statut = "✅ Tous les liens ont déjà été ouverts (Reset mém pour repartir)", "#fde047"
                self._maj_affichage()
            return 0

        urls = [u for _, _, u, _ in a_ouvrir]
        ouvrir_lot_chrome(self.chrome_exe, urls, self.profil_chrome)
        self.demarrage_amorce_fait = True
        self.dernier_auto_ts = time.monotonic()
        self._enregistrer_ouverts(urls)
        if dernier_num is not None:
            self.idx_lot = min(dernier_num // self.taille_lot, self.nb_lots - 1)
        nb_apres = self._nb_onglets_ouverts_total()

        if cape_par_max and len(a_ouvrir) < nb_demande:
            self.msg_statut, self.coul_statut = f"⚠️ Ouvert {len(a_ouvrir)}/{nb_demande} (Max={self.max_onglets}, déjà {nb_total})", "#fde047"
        elif len(a_ouvrir) < nb_demande:
            self.msg_statut, self.coul_statut = f"ℹ️ +{len(a_ouvrir)}/{nb_demande} (plus de non-ouverts — Reset mém si besoin)", "#fde047"
        elif nouv_sautes:
            self.msg_statut, self.coul_statut = f"⚡ +{len(a_ouvrir)} • {nb_apres}/{self.max_onglets} • ⚠️ {len(nouv_sautes)} sauté(s)", "#fde047"
        else:
            self.msg_statut, self.coul_statut = f"⚡ +{len(a_ouvrir)} ouvert(s) • {nb_apres}/{self.max_onglets} (seuil ≤ {self.seuil_ouverture})", "#86efac"

        print(f"⚡ [{tag}] +{len(a_ouvrir)}/{nb_demande} lien(s) ouvert(s) (total: {nb_apres}/{self.max_onglets}, seuil <= {self.seuil_ouverture} | {nom_affiche_profil(self.profil_chrome)}) :")
        for idx, nom, url, _ in a_ouvrir:
            print(f"  {idx + 1:>2}. {nom + ' -> ' if nom else ''}{url}")
        self._maj_affichage()
        return len(a_ouvrir)

    def _completer_onglets_auto(self):
        maintenant = time.monotonic()
        if not (self.ouvrir_auto and self.liens and self.chrome_exe) or maintenant < self.pret_auto_ts:
            return
        if (maintenant - self.dernier_auto_ts) < COOLDOWN_AUTO_SEC:
            return

        if not self.extension_connectee:
            if not self.demarrage_amorce_fait:
                self._ouvrir_prochains(self.nb_depart, tag="DÉPART")
                self.demarrage_amorce_fait = True
            elif "Tampermonkey" not in self.msg_statut:
                self.msg_statut, self.coul_statut = f"⚠️ En attente Tampermonkey (port {PORT_SUIVI_ONGLETS})", "#fde047"
                self._maj_affichage()
            return

        nb_total = self._nb_onglets_ouverts_total()
        if nb_total >= self.max_onglets:
            msg = f"🛑 Max atteint ({nb_total}/{self.max_onglets}) — 🧹 Sync si fermés"
            if self.msg_statut != msg:
                self.msg_statut, self.coul_statut = msg, "#fde047"
                self._maj_affichage()
            return

        actifs = self._cles_actives()
        if len(actifs) <= self.seuil_ouverture:
            nb_voulu = self.nb_depart if len(actifs) == 0 else self.nb_ensuite
            places_libres = self.max_onglets - nb_total
            if places_libres > 0:
                self._ouvrir_prochains(min(nb_voulu, places_libres), tag="AUTO")

    def _boucle_surveillance(self):
        try:
            maintenant, changement = time.monotonic(), False
            for tid in [t for t, ts in self.tabs_fermes.items() if (maintenant - ts) > TTL_TOMBSTONE_SEC]:
                self.tabs_fermes.pop(tid, None)

            while not self.queue_events.empty():
                try:
                    kind, tab_id, url, visible = self.queue_events.get_nowait()
                except queue.Empty:
                    break
                self.extension_connectee = True
                if kind == "heartbeat":
                    if tab_id in self.tabs_fermes:
                        continue
                    cle_recue = cle_profil_ou_url(url)
                    if tab_id in self.onglets_actifs:
                        self.onglets_actifs[tab_id]["ts"] = maintenant
                        self.onglets_actifs[tab_id]["visible"] = visible
                        self.fermetures_en_cours.pop(self.onglets_actifs[tab_id]["cle"], None)
                    elif cle_recue:
                        self.onglets_actifs[tab_id] = {"cle": cle_recue, "url": url, "ts": maintenant, "visible": visible}
                        self.en_attente_chargement.pop(cle_recue, None)
                        self.fermetures_en_cours.pop(cle_recue, None)
                        if cle_recue in self.cles_liens_bruts:
                            print(f"🟢 [HB] Onglet détecté : {cle_recue} (vis={visible}, total={self._nb_onglets_ouverts_total()}/{self.max_onglets})")
                        if self.ouvrir_auto and cle_recue in self.cles_liens_bruts:
                            self.deja_ouverts.add(cle_recue)
                            self._sauver_etat_memoire()
                        changement = True
                elif kind == "ferme":
                    if tab_id:
                        self.tabs_fermes[tab_id] = maintenant
                    info = self.onglets_actifs.pop(tab_id, None)
                    cle_fermee = info["cle"] if info else cle_profil_ou_url(url)
                    if cle_fermee and cle_fermee in self.cles_liens_bruts:
                        if not any(v["cle"] == cle_fermee for v in self.onglets_actifs.values()):
                            self.en_attente_chargement.pop(cle_fermee, None)
                            if GRACE_FERMETURE_SEC > 0:
                                self.fermetures_en_cours[cle_fermee] = maintenant
                            else:
                                self.fermetures_en_cours.pop(cle_fermee, None)
                        print(f"🔴 [FERME] {cle_fermee} -> total={self._nb_onglets_ouverts_total()}/{self.max_onglets} (seuil<={self.seuil_ouverture})")
                        changement = True

            for tid in list(self.onglets_actifs.keys()):
                v = self.onglets_actifs[tid]
                ttl = self.ttl_visible if v.get("visible", True) else self.ttl_hidden
                if (maintenant - v["ts"]) > ttl:
                    self.onglets_actifs.pop(tid, None)
                    if v["cle"] in self.cles_liens_bruts:
                        print(f"⌛ [EXPIRE] {v['cle']} (muet {int(ttl)}s, vis={v.get('visible', True)}) -> total={self._nb_onglets_ouverts_total()}/{self.max_onglets}")
                    changement = True

            if self.extension_connectee:
                for cle in [c for c, v in self.en_attente_chargement.items() if (maintenant - v["ts"]) > self.ttl_attente]:
                    print(f"⌛ [ATTENTE] {cle} muet {int(self.ttl_attente)}s -> place libérée")
                    self.en_attente_chargement.pop(cle, None)
                    changement = True

            for cle in [c for c, ts in self.fermetures_en_cours.items() if (maintenant - ts) >= GRACE_FERMETURE_SEC]:
                self.fermetures_en_cours.pop(cle, None)
                changement = True

            if self.ouvrir_auto:
                self._completer_onglets_auto()
            if changement and not self.en_selecteur:
                self._maj_affichage()
        except Exception as e:
            print(f"⚠️ Erreur surveillance onglets : {e}")
        finally:
            self.root.after(INTERVALLE_SURVEILLANCE_MS, self._boucle_surveillance)

    def _basculer_auto(self):
        self.ouvrir_auto = not self.ouvrir_auto
        if self.ouvrir_auto:
            self.demarrage_amorce_fait = False
            self.pret_auto_ts = time.monotonic() + (0.1 if self.extension_connectee else 0.0)
            self.msg_statut, self.coul_statut = "🟢 Surveillance AUTO Activée", "#86efac"
        else:
            self.msg_statut, self.coul_statut = "🔴 Surveillance AUTO Désactivée (mode manuel)", "#fca5a5"
        self._afficher_vue_principale()

    def _appliquer_regles(self):
        d = self.var_depart.get().strip()
        s = self.var_seuil.get().strip()
        e = self.var_ensuite.get().strip()
        m = self.var_max_onglets.get().strip()
        if not (d.isdigit() and int(d) >= 1 and s.isdigit() and int(s) >= 0 and e.isdigit() and int(e) >= 1 and m.isdigit() and int(m) >= 1):
            self.var_depart.set(str(self.nb_depart))
            self.var_seuil.set(str(self.seuil_ouverture))
            self.var_ensuite.set(str(self.nb_ensuite))
            self.var_max_onglets.set(str(self.max_onglets))
            self.msg_statut, self.coul_statut = "⚠️ Valeurs invalides (Dép≥1, Seuil≥0, Ouv+≥1, Max≥1)", "#fde047"
            self._maj_affichage()
            return
        ancien_debut = self.idx_lot * self.taille_lot
        self.nb_depart = int(d)
        self.seuil_ouverture = int(s)
        self.nb_ensuite = int(e)
        self.max_onglets = int(m)
        self.taille_lot = self.nb_depart
        if self.liens:
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot)
            self.idx_lot = min(ancien_debut // self.taille_lot, self.nb_lots - 1)
        self.btn_forcer_plus.config(text=f"⚡ +{self.nb_ensuite}")
        if self.nb_ensuite > self.max_onglets or self.nb_depart > self.max_onglets:
            self.msg_statut, self.coul_statut = f"⚠️ Dép/Ouv+ > Max ({self.max_onglets}) — sera capé à {self.max_onglets}", "#fde047"
        else:
            self.msg_statut, self.coul_statut = f"⚙️ Dép={self.nb_depart} | Seuil≤{self.seuil_ouverture} -> +{self.nb_ensuite} | MAX={self.max_onglets}", "#93c5fd"
        print(f"⚙️ Règles modifiées : Départ={self.nb_depart} | Seuil<={self.seuil_ouverture} -> +{self.nb_ensuite} | MAX={self.max_onglets}")
        self._maj_affichage()

    def _appliquer_ttls(self):
        tv = self.var_ttl_vis.get().strip()
        th = self.var_ttl_hid.get().strip()
        ta = self.var_ttl_att.get().strip()
        if not (tv.isdigit() and int(tv) >= 5 and th.isdigit() and int(th) >= 5 and ta.isdigit() and int(ta) >= 5):
            self.var_ttl_vis.set(str(int(self.ttl_visible)))
            self.var_ttl_hid.set(str(int(self.ttl_hidden)))
            self.var_ttl_att.set(str(int(self.ttl_attente)))
            self.msg_statut, self.coul_statut = "⚠️ TTL minimum 5 secondes (évite le spam)", "#fde047"
            self._maj_affichage()
            return
        self.ttl_visible, self.ttl_hidden, self.ttl_attente = float(tv), float(th), float(ta)
        self.msg_statut, self.coul_statut = f"⏱️ TTL : Vis={int(self.ttl_visible)}s | Caché={int(self.ttl_hidden)}s | Att={int(self.ttl_attente)}s", "#93c5fd"
        print(f"⏱️ TTL modifiés : Vis={int(self.ttl_visible)}s | Caché={int(self.ttl_hidden)}s | Att={int(self.ttl_attente)}s")
        self._maj_affichage()

    def _aller_lot(self, nouvel_idx, ouvrir=True):
        if not self.liens:
            return
        if nouvel_idx < 0:
            self.msg_statut, self.coul_statut = f"ℹ️ Déjà au début de la liste (lot 1/{self.nb_lots})", "#fde047"
            self._maj_affichage()
            return
        if nouvel_idx >= self.nb_lots:
            self.msg_statut, self.coul_statut = f"ℹ️ Déjà à la fin de la liste (lot {self.nb_lots}/{self.nb_lots})", "#fde047"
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
        if mode == self.mode_onglet:
            return
        self.mode_onglet = mode
        self.charger_fichier(self.chemin_fichier, reset_index=False, ouvrir_si_possible=False)
        self._afficher_vue_principale()

    def _aller_numero_lot(self):
        if not self.liens:
            return
        brut = self.var_lot.get().strip()
        if not brut.isdigit() or not (1 <= int(brut) <= self.nb_lots):
            self.msg_statut, self.coul_statut = f"⚠️ Numéro invalide (1 à {self.nb_lots})", "#fde047"
            self._maj_affichage()
            return
        self._aller_lot(int(brut) - 1, ouvrir=True)

    def _ouvrir_lien_selectionne(self, _=None):
        if not self.liens or not self.chrome_exe:
            return
        sel = self.listbox.curselection()
        if not sel:
            return
        nb_total = self._nb_onglets_ouverts_total()
        if nb_total >= self.max_onglets:
            self.msg_statut, self.coul_statut = f"🛑 Max atteint ({nb_total}/{self.max_onglets}) — 🧹 Sync si fermés", "#fde047"
            self._maj_affichage(conserver_selection=sel[0])
            return
        debut, _, lot = self._lot_courant()
        idx = sel[0]
        if 0 <= idx < len(lot):
            nom, url = lot[idx]
            ouvrir_lot_chrome(self.chrome_exe, [url], self.profil_chrome)
            self.demarrage_amorce_fait = True
            self._enregistrer_ouverts([url])
            self.msg_statut, self.coul_statut = f"✅ Ouvert #{debut + idx + 1} : {raccourcir(nom or url, 28)}", "#86efac"
            self._maj_affichage(conserver_selection=idx)

    def _maj_affichage(self, conserver_selection=None):
        if self.en_selecteur or not hasattr(self, "listbox") or not self.listbox.winfo_exists():
            return
        debut, fin, lot = self._lot_courant()
        self.lbl_fichier.config(text=f"📄 {raccourcir(os.path.basename(self.chemin_fichier), 22)} • {len(self.liens)} à ouvrir")
        self.btn_profil.config(text=f"👤 {raccourcir(nom_affiche_profil(self.profil_chrome), 18)}")
        self.btn_rafale.config(text=f"📝 {raccourcir(self.rafale_en_cours or 'Aucune', 14)}")
        nb_sa = len(self.sautes_autre)
        self.btn_sautes.config(text=f"⚠️ {nb_sa} sauté(s)", bg="#b45309" if nb_sa > 0 else "#27272a", fg="white" if nb_sa > 0 else "#71717a")
        if self.nb_lots > 0:
            self.lbl_lot.config(text=f"Lot {self.idx_lot + 1}/{self.nb_lots}  •  liens {debut + 1} à {fin} sur {len(self.liens)}")
            self.lbl_nb_lots.config(text=f"/{self.nb_lots}")
            self.var_lot.set(str(self.idx_lot + 1))
        else:
            self.lbl_lot.config(text="Aucun lot restant")
            self.lbl_nb_lots.config(text="/0")
            self.var_lot.set("0")

        nb_total = self._nb_onglets_ouverts_total()
        nb_traites = len(self.deja_ouverts & self.cles_liens_utiles)
        txt_bd = f" • BD : {self.nb_sautes_bd}" if self.nb_sautes_bd > 0 else ""
        txt_pris = f" • Pris : {self.nb_sautes_en_cours}" if self.nb_sautes_en_cours > 0 else ""
        tag_ext, c_ext = ("🟢 Ext OK", "#86efac") if self.extension_connectee else ("⏳ Attente Ext", "#fbbf24")
        if nb_total >= self.max_onglets and self.extension_connectee:
            c_ext = "#fde047"
        self.lbl_suivi.config(
            text=f"Ouverts : {nb_total}/{self.max_onglets} (≤{self.seuil_ouverture}→+{self.nb_ensuite}) • Traités : {nb_traites}/{len(self.cles_liens_utiles)}{txt_bd}{txt_pris} • {tag_ext}",
            fg=c_ext,
        )
        self.lbl_statut.config(text=raccourcir(self.msg_statut, 68), fg=self.coul_statut)

        self.listbox.delete(0, tk.END)
        for num, (nom, url) in enumerate(lot, start=debut + 1):
            self.listbox.insert(tk.END, f"{num:>2}. {raccourcir(nom, 26)}  —  {raccourcir(url, 34)}" if nom else f"{num:>2}. {raccourcir(url, 60)}")
        self.listbox.config(height=max(3, min(10, len(lot) if lot else 3)))
        if conserver_selection is not None and 0 <= conserver_selection < len(lot):
            self.listbox.selection_set(conserver_selection)

        au_debut = self.nb_lots == 0 or self.idx_lot <= 0
        a_la_fin = self.nb_lots == 0 or self.idx_lot >= self.nb_lots - 1
        vide = self.nb_lots == 0
        self.btn_debut.config(state="disabled" if au_debut else "normal")
        self.btn_prec.config(state="disabled" if au_debut else "normal")
        self.btn_apercu_prec.config(state="disabled" if au_debut else "normal")
        self.btn_suiv.config(state="disabled" if a_la_fin else "normal")
        self.btn_apercu_suiv.config(state="disabled" if a_la_fin else "normal")
        self.btn_fin.config(state="disabled" if a_la_fin else "normal")
        self.btn_rouvrir.config(state="disabled" if vide else "normal")
        self._placer_fenetre()

    def _afficher_vue_principale(self):
        self.en_selecteur = False
        self._vider()
        self.root.title("🟢 AUTO Activé — Ouvrir Liens" if self.ouvrir_auto else "Ouvrir Liens — Blue Music")
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 3))
        self.lbl_fichier = tk.Label(f_top, text="", bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w")
        self.lbl_fichier.pack(side="left", fill="x", expand=True)
        tk.Button(f_top, text="🔄", command=self._actualiser_fichier, bg="#2563eb", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")
        tk.Button(f_top, text="📂 Changer", command=self._ouvrir_selecteur_fichier, bg="#3f3f46", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 4))

        f_ctx = tk.Frame(self.root, bg="#18181b")
        f_ctx.pack(fill="x", padx=12, pady=(0, 4))
        self.btn_profil = tk.Button(f_ctx, text="", command=self._ouvrir_selecteur_profil, bg="#3f3f46", fg="#f4f4f5", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_profil.pack(side="left", padx=(0, 4))
        self.btn_rafale = tk.Button(f_ctx, text="", command=self._ouvrir_selecteur_rafale, bg="#27272a", fg="#e4e4e7", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_rafale.pack(side="left", padx=(0, 4))
        self.btn_sautes = tk.Button(f_ctx, text="", command=self._afficher_sautes_autre, bg="#27272a", fg="#71717a", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold"))
        self.btn_sautes.pack(side="right")

        f_mode = tk.Frame(self.root, bg="#18181b")
        f_mode.pack(fill="x", padx=12, pady=(0, 4))
        for code_m, label_m, coul_actif in (("reels", "🎬 Reels", "#0f766e"), ("photos", "📸 Photos", "#7c3aed"), ("normal", "🔗 Normal", "#3f3f46")):
            actif = self.mode_onglet == code_m
            tk.Button(f_mode, text=label_m, command=lambda m=code_m: self._changer_mode_onglet(m), bg=coul_actif if actif else "#27272a", fg="white" if actif else "#a1a1aa", relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(f_mode, text="🟢 Activé" if self.ouvrir_auto else "🔴 Désactivé", command=self._basculer_auto, bg="#16a34a" if self.ouvrir_auto else "#dc2626", fg="white", relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_reg = tk.Frame(self.root, bg="#202024", padx=8, pady=3)
        f_reg.pack(fill="x", padx=12, pady=(0, 2))
        for lbl_t, var_t, coul_fg in (
            ("Dép:", self.var_depart, "#fde047"),
            ("Seuil≤:", self.var_seuil, "#fde047"),
            ("Ouv+:", self.var_ensuite, "#fde047"),
            ("Max:", self.var_max_onglets, "#fca5a5"),
        ):
            tk.Label(f_reg, text=lbl_t, bg="#202024", fg="#cbd5e1", font=("Segoe UI", 8, "bold")).pack(side="left")
            e = tk.Entry(f_reg, textvariable=var_t, width=3, bg="#27272a", fg=coul_fg, insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
            e.pack(side="left", padx=(2, 7), ipady=1)
            e.bind("<Return>", lambda ev: self._appliquer_regles())
            e.bind("<KP_Enter>", lambda ev: self._appliquer_regles())
        tk.Button(f_reg, text="OK", command=self._appliquer_regles, bg="#2563eb", fg="white", relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")

        # Ligne TTL modifiables en direct (secondes)
        f_ttl = tk.Frame(self.root, bg="#202024", padx=8, pady=3)
        f_ttl.pack(fill="x", padx=12, pady=(0, 4))
        for lbl_t, var_t in (("Vis(s):", self.var_ttl_vis), ("Caché(s):", self.var_ttl_hid), ("Att(s):", self.var_ttl_att)):
            tk.Label(f_ttl, text=lbl_t, bg="#202024", fg="#93c5fd", font=("Segoe UI", 8, "bold")).pack(side="left")
            e = tk.Entry(f_ttl, textvariable=var_t, width=4, bg="#27272a", fg="#86efac", insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
            e.pack(side="left", padx=(3, 8), ipady=1)
            e.bind("<Return>", lambda ev: self._appliquer_ttls())
            e.bind("<KP_Enter>", lambda ev: self._appliquer_ttls())
        tk.Button(f_ttl, text="OK", command=self._appliquer_ttls, bg="#0f766e", fg="white", relief="flat", padx=8, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")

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
        self.btn_forcer_plus = tk.Button(f_ap, text=f"⚡ +{self.nb_ensuite}", command=lambda: self._ouvrir_prochains(self.nb_ensuite, tag="MANUEL"), bg="#d97706", fg="white", relief="flat", padx=9, pady=3, font=("Segoe UI", 8, "bold"))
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

        self._maj_affichage()

    def _unbind_nav(self):
        for seq in ("<Right>", "<Left>", "<Return>", "<KP_Enter>", "<Home>", "<End>", "s", "p", "r"):
            self.root.unbind(seq)

    def _ouvrir_selecteur_profil(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir un profil Chrome")
        tk.Label(self.root, text="👤 Choisis le profil Chrome (nom ou dossier) :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        var_p = tk.StringVar(value=self.profil_chrome)
        ep = tk.Entry(self.root, textvariable=var_p, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 10, "bold"))
        ep.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        profils = lister_profils_chrome()
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for dossier, nom in profils:
            lb.insert(tk.END, f"{dossier}  —  {nom}")

        def sur_sel(_=None):
            sel = lb.curselection()
            if sel and 0 <= sel[0] < len(profils):
                var_p.set(profils[sel[0]][0])

        def valider(_=None):
            self.profil_chrome = resoudre_profil_chrome(var_p.get())
            aff = nom_affiche_profil(self.profil_chrome)
            self.msg_statut, self.coul_statut = f"👤 Profil Chrome : {aff}", "#93c5fd"
            print(f"👤 Profil Chrome changé -> {aff}")
            self._afficher_vue_principale()

        lb.bind("<<ListboxSelect>>", sur_sel)
        lb.bind("<Double-Button-1>", lambda e: (sur_sel(), valider()))
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir (Entrée)", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour (Échap)", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<KP_Enter>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self.root.protocol("WM_DELETE_WINDOW", self._afficher_vue_principale)
        self._placer_fenetre()
        ep.focus_set()

    def _ouvrir_selecteur_rafale(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir la rafale en cours")
        tk.Label(self.root, text="📝 Fichier rafale en cours (sauté sans alerte) :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        items = ["(Aucun — signaler toutes les rafales)"] + lister_fichiers_rafales()
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for it in items:
            lb.insert(tk.END, it)

        def valider(_=None):
            sel = lb.curselection()
            idx = sel[0] if sel else 0
            if idx == 0:
                self.rafale_en_cours = ""
                self.rafale_forcee = False
            else:
                self.rafale_en_cours = items[idx]
                self.rafale_forcee = True
            self.deja_signales_autre.clear()
            self._filtrer_liens_rafales(log_nouveaux=True)
            self.msg_statut, self.coul_statut = f"📝 Rafale en cours : {self.rafale_en_cours or '(aucune)'}", "#93c5fd"
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour (Échap)", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self.root.protocol("WM_DELETE_WINDOW", self._afficher_vue_principale)
        self._placer_fenetre()

    def _afficher_sautes_autre(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Artistes sautés (autre rafale)")
        tk.Label(self.root, text=f"⚠️ Sautés (déjà des vidéos dans un autre r *.txt) : {len(self.sautes_autre)}", bg="#18181b", fg="#fde047", font=("Segoe UI", 9, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left").pack(fill="x", padx=12, pady=(10, 4))
        lb = tk.Listbox(self.root, bg="#27272a", fg="#fef08a", selectbackground="#b45309", font=("Segoe UI", 9), relief="flat", height=10)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        if not self.sautes_autre:
            lb.insert(tk.END, "Aucun artiste sauté dans les autres rafales.")
        else:
            for nom, url, fn_a, nb_v in self.sautes_autre:
                lb.insert(tk.END, f"{raccourcir(nom or url, 24)} — {nb_v}v dans {fn_a}")
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="Retour (Échap)", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="right")
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self.root.protocol("WM_DELETE_WINDOW", self._afficher_vue_principale)
        self._placer_fenetre()

    def _ouvrir_selecteur_fichier(self):
        self.en_selecteur = True
        self._vider()
        self._unbind_nav()
        self.root.title("Choisir un fichier de liens")
        tk.Label(self.root, text="📂 Choisis un fichier (ou tape son chemin) :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        var_f = tk.StringVar(value=self.chemin_fichier)
        entry_f = tk.Entry(self.root, textvariable=var_f, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 10, "bold"))
        entry_f.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        fichiers = lister_fichiers_disponibles()
        if self.chemin_fichier not in fichiers and os.path.isfile(self.chemin_fichier):
            fichiers.insert(0, self.chemin_fichier)
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 9), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for fn in fichiers:
            lb.insert(tk.END, fn)

        def sur_sel(_=None):
            sel = lb.curselection()
            if sel:
                var_f.set(lb.get(sel[0]))

        def valider(_=None):
            nouveau = var_f.get().strip()
            if not nouveau:
                return
            self.rafale_forcee = False
            self.deja_signales_autre.clear()
            self.charger_fichier(nouveau, reset_index=True, ouvrir_si_possible=False)
            self._afficher_vue_principale()

        lb.bind("<<ListboxSelect>>", sur_sel)
        lb.bind("<Double-Button-1>", lambda e: (sur_sel(), valider()))
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Charger (Entrée)", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour (Échap)", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<KP_Enter>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self.root.protocol("WM_DELETE_WINDOW", self._afficher_vue_principale)
        self._placer_fenetre()
        entry_f.focus_set()
        entry_f.select_range(0, tk.END)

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