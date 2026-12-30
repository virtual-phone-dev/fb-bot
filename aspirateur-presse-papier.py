

import ctypes
import json
import os
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DB_PATH = "bm.db"
FICHIER_CODES_PHRASES = "danse2.txt"
FICHIER_SORTIE = "r bmfr.txt"
FICHIER_TRANSIT = "aspirateur.txt"
FICHIER_MEMOIRE = "aspirateur-memoire.json"

# ======================= CONFIG =======================
MODE_TRI_LANGUES = 1
LANGUE_DEFAUT = "fr"
LANGUES_TRI = ["fr", "fr_b", "pt", "pt_b", "es", "es_b", "mg", "tm", "ls", "de", "fi", "it", "en", "en_b", ]
MAINTENIR_LANGUE = 0                    # 0 = retour auto sur LANGUE_DEFAUT après chaque artiste | 1 = garde la langue

MODE_EQUILIBRE = 0
TABLE_PHRASES_EQUILIBRE = "phrases"
PALIER_EQUILIBRE = 10
ORDRE_GROUPES_EQUILIBRE = ["bm", "tm"]
OBJECTIF_ARTISTES_JOUR = 500

une_seule_video = 1
BLOQUER_VIDEO_EXISTANTE = 1
NB_VIDEOS_PAR_DEFAUT = 0
AUTO_FERMER_ONGLET_COMPLET = 1
NB_VIDEOS_FERMER_ONGLET = 3
AUTO_NETTOYER_QUAND_QUITTE = 1
RESTAURER_SI_RETOUR_ONGLET = 1
DUREE_RESTAURATION_SEC = 180
VERIFIER_CODE_DANSE2 = 1
VERIFIER_LIEN_BD = 1
INTERVALLE_MS = 250
INTERVALLE_EVENTS_MS = 40
DELAI_ALERTE_TM_SEC = 6.0               # affiche le bandeau "recharge la page (F5)" si TM 8766 est muet > 6s
LARGEUR_POPUP = 440
AUTO_VISITE_CHROME = 1
PORT_AUTO_VISITE = 8766
FILTRER_SOURCE_COPIE = 1
MODE_FACEBOOK_SEULEMENT = 1
APPS_BLOQUEES = [
    "notepad++.exe", "notepad.exe",
    "cmd.exe", "conemu64.exe", "powershell.exe", "windowsterminal.exe",
]
NAVIGATEURS = ["chrome.exe", "firefox.exe", "msedge.exe", "brave.exe", "opera.exe"]
SITES_AUTORISES = ["facebook"]
SITES_BLOQUES = []
TEXTE_BOUTON_JAMAIS = "🚫 jamais"
# ======================================================

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")
INVISIBLES_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
TITRE_NON_FB_RE = re.compile(
    r"(?:recherche google|google search|chatgpt|youtube|bing|duckduckgo|yahoo|wikipedia|github|stackoverflow|reddit|twitter|instagram|tiktok)$"
)

HWND_TOPMOST = ctypes.c_void_p(-1)
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_user32.OpenClipboard.argtypes = [ctypes.c_void_p]
_user32.OpenClipboard.restype = ctypes.c_bool
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = ctypes.c_bool
_user32.GetClipboardOwner.argtypes = []
_user32.GetClipboardOwner.restype = ctypes.c_void_p
_user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
_user32.IsClipboardFormatAvailable.restype = ctypes.c_bool
_user32.GetClipboardData.argtypes = [ctypes.c_uint]
_user32.GetClipboardData.restype = ctypes.c_void_p
_user32.GetClipboardSequenceNumber.argtypes = []
_user32.GetClipboardSequenceNumber.restype = ctypes.c_uint
_kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
_kernel32.GlobalUnlock.restype = ctypes.c_bool
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = ctypes.c_void_p
_user32.GetParent.argtypes = [ctypes.c_void_p]
_user32.GetParent.restype = ctypes.c_void_p
_user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
_user32.SetForegroundWindow.restype = ctypes.c_bool
_user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
_user32.BringWindowToTop.restype = ctypes.c_bool
_user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
_user32.ShowWindow.restype = ctypes.c_bool
_user32.AttachThreadInput.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_bool]
_user32.AttachThreadInput.restype = ctypes.c_bool
_user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
_user32.SetWindowLongW.restype = ctypes.c_long
_user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_user32.SetWindowPos.restype = ctypes.c_bool
_user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ulong, ctypes.c_void_p]
_user32.keybd_event.restype = None
_user32.IsIconic.argtypes = [ctypes.c_void_p]
_user32.IsIconic.restype = ctypes.c_bool
_user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
_user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = ctypes.c_ulong
_kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
_kernel32.OpenProcess.restype = ctypes.c_void_p
_kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
_kernel32.QueryFullProcessImageNameW.restype = ctypes.c_bool
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = ctypes.c_bool

NAVIGATEURS_LOW = {n.lower() for n in NAVIGATEURS}
_CACHE_COMPTE_FICHIERS = {}


def fichier_rafale_pour_langue(langue):
    code = str(langue or "").strip().lower().replace("_", "-")
    return f"r {code}.txt" if code else "r fr.txt"


def fichier_codes_pour_langue(langue, fichier_defaut=FICHIER_CODES_PHRASES):
    code = str(langue or "").strip().lower()
    if not code:
        return fichier_defaut
    code_tiret = code.replace("_", "-")
    base = code.split("_", 1)[0]
    candidats = [f"p {code_tiret}.txt", f"p {base}.txt"]
    if base == "fr":
        candidats.append(fichier_defaut)
    for c in candidats:
        if os.path.isfile(c):
            return c
    if base == "fr":
        return fichier_defaut
    return f"p {base}.txt"


def raccourcir(texte, max_len=40):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


def formater_duree(secondes):
    h, r = divmod(max(0, int(round(secondes))), 3600)
    m, s = divmod(r, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h else (f"{m}m {s:02d}s" if m else f"{s}s")


def trier_pages_selon_ordre(pages, ordre_groupes):
    ordre_low = [str(g).strip().lower() for g in (ordre_groupes or []) if str(g).strip()]

    def cle_tri(pg):
        p = str(pg).lower()
        for idx, pref in enumerate(ordre_low):
            if p == pref:
                return (idx, 0, p)
            if p.startswith(pref):
                return (idx, 1, p)
        return (len(ordre_low), 0, p)

    return sorted(pages, key=cle_tri)


def charger_pages_par_table_phrases(db_path):
    par_table = {}
    if not os.path.isfile(db_path):
        return par_table
    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        cols = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
        if "page_code" not in cols:
            return par_table
        if "table_phrases" in cols:
            rows = cur.execute("SELECT page_code, COALESCE(NULLIF(TRIM(table_phrases), ''), 'phrases') FROM pages").fetchall()
        else:
            rows = [(r[0], "phrases") for r in cur.execute("SELECT page_code FROM pages").fetchall()]
        vus = set()
        for pg, tbl in rows:
            pg_s = str(pg or "").strip()
            tbl_s = str(tbl or "phrases").strip() or "phrases"
            if not pg_s or pg_s.lower() in vus:
                continue
            vus.add(pg_s.lower())
            par_table.setdefault(tbl_s, []).append(pg_s)
    except Exception as e:
        print(f"⚠️ Erreur lecture table pages dans '{db_path}' : {e}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return par_table


def obtenir_exe_hwnd(hwnd):
    if not hwnd:
        return ""
    try:
        pid = ctypes.c_ulong(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        hproc = _kernel32.OpenProcess(0x1000, False, pid.value)
        if not hproc:
            return ""
        try:
            sz = ctypes.c_ulong(1024)
            pbuf = ctypes.create_unicode_buffer(sz.value)
            if _kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(sz)):
                return os.path.basename(pbuf.value).lower()
        finally:
            _kernel32.CloseHandle(hproc)
    except Exception:
        pass
    return ""


def infos_fenetre_active():
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return "", ""
        longueur = _user32.GetWindowTextLengthW(hwnd)
        titre = ""
        if longueur > 0:
            buf = ctypes.create_unicode_buffer(longueur + 1)
            _user32.GetWindowTextW(hwnd, buf, longueur + 1)
            titre = buf.value or ""
        return obtenir_exe_hwnd(hwnd), titre
    except Exception:
        return "", ""


def hwnd_navigateur_actif():
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd or _user32.IsIconic(hwnd):
            return None
        exe, _ = infos_fenetre_active()
        return hwnd if exe in NAVIGATEURS_LOW else None
    except Exception:
        return None


def titre_est_facebook(titre):
    t = INVISIBLES_RE.sub("", titre or "").strip().lower()
    if not t:
        return False
    suffixes = (
        r"\s*[-—–]\s*(?:google chrome|mozilla firefox|microsoft\s*edge|brave|opera(?:\s*gx)?|vivaldi|chromium)\s*$",
        r"\s*[-—–]\s*(?:et\s+\d+\s+autres?\s+pages?|and\s+\d+\s+more\s+pages?)\s*[-—–]\s*[^\-—–]+$",
        r"\s*[-—–]\s*(?:audio playing|audio en cours|lecture audio|en lecture audio|audio muted|en sourdine|son activ[ée]|son coup[ée]|haut-parleur actif)\s*$",
        r"\s*[-—–]\s*(?:high memory usage|utilisation [ée]lev[ée]e de la m[ée]moire|utilisation de la m[ée]moire [ée]lev[ée]e|m[ée]moire [ée]lev[ée]e)\s*$",
        r"\s*[-—–]\s*(?:incognito|navigation priv[ée]e|inprivate|guest|invit[ée])\s*$",
        r"\s*[-—–]\s*(?:personnel|personal|travail|work|profil\s+\d+|profile\s+\d+)\s*$",
    )
    for _ in range(5):
        avant = t
        for pat in suffixes:
            t = re.sub(pat, "", t).strip()
        if t == avant:
            break
    t = re.sub(r"^\(\d+\+?\)\s*", "", t).strip()
    if not t or TITRE_NON_FB_RE.search(t):
        return False
    if re.search(r"(?:^|[|\-–—•·]\s*)facebook(?:\s+(?:reels|watch|gaming|marketplace|videos|vid[ée]os|live|meta))?$", t):
        return True
    if re.search(r"[|\-–—•·]\s*facebook\s+[-–—]\s+[^|\-–—]{1,28}$", t):
        return True
    return False


def source_copie_autorisee(texte=""):
    if FILTRER_SOURCE_COPIE != 1:
        return True, ""
    apps_bloq = {a.lower() for a in APPS_BLOQUEES}
    owner_hwnd = _user32.GetClipboardOwner()
    owner_exe = obtenir_exe_hwnd(owner_hwnd) if owner_hwnd else ""
    if owner_exe:
        if owner_exe in apps_bloq:
            return False, f"copie depuis {owner_exe}"
        if MODE_FACEBOOK_SEULEMENT == 1 and owner_exe not in NAVIGATEURS_LOW:
            return False, f"copie hors navigateur ({owner_exe})"
    exe, titre = infos_fenetre_active()
    tl = (titre or "").lower()
    if not exe or exe in apps_bloq or "notepad++" in tl:
        return False, f"appli bloquée ({exe or 'inconnue'})"
    for mot in SITES_BLOQUES:
        if mot.strip() and mot.lower() in tl:
            return False, f"site bloqué ({mot})"
    if MODE_FACEBOOK_SEULEMENT == 1:
        if exe not in NAVIGATEURS_LOW:
            return False, f"hors navigateur ({exe})"
        if not titre_est_facebook(titre):
            return False, f"onglet hors Facebook ({raccourcir(titre, 35)})"
    return True, ""


def nettoyer_texte_clipboard(txt):
    return INVISIBLES_RE.sub("", txt).strip() if txt else ""


def lire_presse_papier(root=None):
    for _ in range(8):
        if _user32.OpenClipboard(None):
            try:
                if _user32.IsClipboardFormatAvailable(13):
                    h = _user32.GetClipboardData(13)
                    if h:
                        p = _kernel32.GlobalLock(h)
                        if p:
                            try:
                                return nettoyer_texte_clipboard(ctypes.wstring_at(p))
                            finally:
                                _kernel32.GlobalUnlock(h)
                if _user32.IsClipboardFormatAvailable(1):
                    h = _user32.GetClipboardData(1)
                    if h:
                        p = _kernel32.GlobalLock(h)
                        if p:
                            try:
                                return nettoyer_texte_clipboard(ctypes.string_at(p).decode("mbcs", errors="replace"))
                            finally:
                                _kernel32.GlobalUnlock(h)
                return ""
            except Exception:
                pass
            finally:
                _user32.CloseClipboard()
        time.sleep(0.015)
    if root is not None:
        try:
            return nettoyer_texte_clipboard(root.clipboard_get())
        except Exception:
            pass
    return None


def obtenir_hwnd_fenetre(win):
    try:
        win.update_idletasks()
        wid = win.winfo_id()
        return _user32.GetParent(wid) or wid
    except Exception:
        return None


def obtenir_fenetre_active():
    try:
        return _user32.GetForegroundWindow()
    except Exception:
        return None


def forcer_focus_windows(win, cible_hwnd=None):
    try:
        hwnd = obtenir_hwnd_fenetre(win) if cible_hwnd is None else cible_hwnd
        if not hwnd:
            return False
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, SW_RESTORE)
        fg = _user32.GetForegroundWindow()
        if fg == hwnd:
            if cible_hwnd is None:
                win.lift()
                win.focus_force()
            return True
        cur_tid = _kernel32.GetCurrentThreadId()
        fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tgt_tid = _user32.GetWindowThreadProcessId(hwnd, None)
        attached_fg = attached_tgt = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and tgt_tid != cur_tid and tgt_tid != fg_tid:
                attached_tgt = bool(_user32.AttachThreadInput(cur_tid, tgt_tid, True))
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
        finally:
            if attached_tgt:
                _user32.AttachThreadInput(cur_tid, tgt_tid, False)
            if attached_fg:
                _user32.AttachThreadInput(cur_tid, fg_tid, False)
        if _user32.GetForegroundWindow() != hwnd and cible_hwnd is None:
            _user32.keybd_event(VK_MENU, 0, 0, None)
            try:
                _user32.BringWindowToTop(hwnd)
                _user32.SetForegroundWindow(hwnd)
            finally:
                _user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, None)
        ok = (_user32.GetForegroundWindow() == hwnd)
        if cible_hwnd is None and ok:
            win.lift()
            win.focus_force()
        return ok
    except Exception:
        return False


def enlever_accents(texte):
    if not texte:
        return ""
    s = "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))
    for k, v in {"ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"}.items():
        s = s.replace(k, v)
    return s


def nettoyer_id(texte):
    texte = enlever_accents(texte).lower().strip()
    texte = re.sub(r"[^a-z0-9_-]+", "-", texte.replace(" ", "-")).strip("-_")
    return texte or "artiste"


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def normaliser_code(code):
    return " ".join(normaliser_texte(re.sub(r"\([^)]*\)", " ", code)).split())


def cle_lien_contenu(url):
    if not url:
        return ""
    u = url.strip()
    for pat, pref in ((r"/reel/(\d+)", "reel:"), (r"/videos/(?:[^/]+/)?(\d+)", "video:"), (r"[?&]v=([^&]+)", "v:")):
        m = re.search(pat, u, re.IGNORECASE)
        if m:
            return pref + m.group(1)
    return u.rstrip("/").lower()


def cle_lien_profil(url):
    if not url:
        return None
    m = MOTIF_PROFIL_ID.search(url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() != "profile.php":
        seg = m.group(1).lower()
        if seg not in {"reel", "reels", "watch", "videos", "video", "posts", "photo", "photos", "stories", "groups", "marketplace", "notifications", "messages", "friends", "bookmarks", "settings", "search", "gaming", "events", "pages", "saved", "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php", "share", "permalink.php", "story.php", "video.php", "ads", "business"}:
            return "u:" + seg
    return None


def nettoyer_lien_profil(url):
    u = url.strip()
    m_id = MOTIF_PROFIL_ID.search(u)
    if "profile.php" in u.lower() and m_id:
        return f"https://www.facebook.com/profile.php?id={m_id.group(1)}"
    u = re.sub(r"/(?:reels|reels_tab|videos|photos|about|mentions|followers)/?(?:[?#].*)?$", "", u, flags=re.IGNORECASE)
    return re.sub(r"[?#].*$", "", u).rstrip("/")


def est_lien_video(url):
    u = url.strip().lower()
    if not u.startswith("http"):
        return False
    if re.search(r"/reel/\d+", u) or re.search(r"/videos/(?:[^/]+/)?\d+", u):
        return True
    return any(x in u for x in ("/watch", "/share/v", "/share/r", "fb.watch", "video.php", "/posts/", "permalink.php", "story.php", "youtu.be/", "youtube.com/watch", "youtube.com/shorts/", "tiktok.com/", "instagram.com/reel/"))


def charger_transit(chemin=FICHIER_TRANSIT):
    if not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            lignes = [l.strip() for l in f.read().splitlines() if l.strip()]
    except OSError:
        return []
    videos, code_att = [], ""
    for l in lignes:
        if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
            videos.append((code_att, l))
            code_att = ""
        elif not l.startswith("#"):
            code_att = l
    return videos


def sauver_transit(videos, chemin=FICHIER_TRANSIT):
    try:
        data = b"" if not videos else ("\r\n\r\n".join(f"{c}\r\n{u}" if c else u for c, u in videos) + "\r\n").encode("utf-8")
        with open(chemin, "wb") as f:
            f.write(data)
            f.flush()
    except Exception as e:
        print(f"⚠️ Erreur écriture '{chemin}' : {e}")


def ajouter_video_transit(code, url, chemin=FICHIER_TRANSIT):
    try:
        sep = b""
        if os.path.isfile(chemin) and os.path.getsize(chemin) > 0:
            t = os.path.getsize(chemin)
            with open(chemin, "rb") as fr:
                fr.seek(-min(4, t), os.SEEK_END)
                fin = fr.read().replace(b"\r\n", b"\n")
            sep = b"" if fin.endswith(b"\n\n") else (b"\r\n" if fin.endswith(b"\n") else b"\r\n\r\n")
        with open(chemin, "ab") as fa:
            fa.write(sep + (f"{code}\r\n{url}\r\n" if code else f"{url}\r\n").encode("utf-8"))
            fa.flush()
    except Exception as e:
        print(f"⚠️ Erreur ajout '{chemin}' : {e}")


def vider_transit(chemin=FICHIER_TRANSIT):
    sauver_transit([], chemin)


def compter_artistes_avec_videos(chemin):
    if not chemin:
        return 0
    cle = os.path.normcase(os.path.abspath(chemin))
    try:
        st = os.stat(chemin)
    except OSError:
        _CACHE_COMPTE_FICHIERS.pop(cle, None)
        return 0
    sig = (st.st_mtime_ns, st.st_size)
    cache = _CACHE_COMPTE_FICHIERS.get(cle)
    if cache is not None and cache[0] == sig:
        return cache[1]
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            texte = f.read()
    except OSError:
        return 0
    matches, ignores, total = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte)), {m.lower() for m in MODELES_A_IGNORER}, 0
    for i, m in enumerate(matches):
        fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        for raw in texte[m.end():fin].splitlines():
            l = raw.strip()
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                total += 1
                break
    _CACHE_COMPTE_FICHIERS[cle] = (sig, total)
    return total


def lire_blocs_fichier(chemin):
    if not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "rb") as fb:
            raw = fb.read()
    except OSError:
        return []
    texte = (raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8", errors="replace").replace("\r\n", "\n")
    matches, ignores, blocs = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte)), {m.lower() for m in MODELES_A_IGNORER}, []
    for i, m in enumerate(matches):
        fin_bloc = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        lignes_info, cur = [], m.end()
        for ligne_nl in texte[m.end():fin_bloc].splitlines(keepends=True):
            ligne = ligne_nl.rstrip("\n")
            lignes_info.append((ligne.strip(), cur + len(ligne)))
            cur += len(ligne_nl)
        idx_prem_vid, videos_bloc, pos_fin_contenu = None, [], m.end()
        for idx, (l, fin_pos) in enumerate(lignes_info):
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            pos_fin_contenu = fin_pos
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                if idx_prem_vid is None:
                    idx_prem_vid = idx
                code_v = ""
                for j in range(idx - 1, -1, -1):
                    lj = lignes_info[j][0]
                    if lj:
                        if not lj.lower().startswith("http"):
                            code_v = lj
                        break
                videos_bloc.append((code_v, l))
        idx_code_av = None
        if idx_prem_vid is not None:
            for j in range(idx_prem_vid - 1, -1, -1):
                if lignes_info[j][0]:
                    if not lignes_info[j][0].lower().startswith("http"):
                        idx_code_av = j
                    break
        nom, lien, pos_fin_entete = "", "", m.end()
        limite = idx_prem_vid if idx_prem_vid is not None else len(lignes_info)
        for idx in range(limite):
            l, fin_pos = lignes_info[idx]
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if idx == idx_code_av and (nom or (idx > 0 and lignes_info[idx - 1][0] == "")):
                continue
            if l.lower().startswith("http"):
                if not lien:
                    lien, pos_fin_entete = nettoyer_lien_profil(l), fin_pos
            elif not nom:
                nom, pos_fin_entete = l, fin_pos
        blocs.append({"idx": i, "nom": nom, "lien": lien, "videos": videos_bloc, "pos_fin_entete": pos_fin_entete, "pos_fin_contenu": pos_fin_contenu})
    return blocs


def lister_fichiers_rafales(fichier_sortie_actuel=None):
    fichiers, vus = [], set()
    if fichier_sortie_actuel and os.path.isfile(fichier_sortie_actuel):
        bn = os.path.basename(fichier_sortie_actuel)
        vus.add(bn.lower())
        fichiers.append(fichier_sortie_actuel)
    try:
        for f in sorted(os.listdir(".")):
            if os.path.isfile(f) and f.lower().startswith("r ") and f.lower().endswith(".txt"):
                fl = f.lower()
                if fl not in vus:
                    vus.add(fl)
                    fichiers.append(f)
    except OSError:
        pass
    return fichiers


def chercher_video_dans_rafales(cle_v, fichier_sortie_actuel=None):
    if not cle_v:
        return None
    for chemin in lister_fichiers_rafales(fichier_sortie_actuel):
        try:
            for b in reversed(lire_blocs_fichier(chemin)):
                for code_v, url_v in reversed(b["videos"]):
                    if url_v and est_lien_video(url_v) and cle_lien_contenu(url_v) == cle_v:
                        return {"fichier": os.path.basename(chemin), "bloc": b, "code": (code_v or "").strip(), "url": url_v}
        except Exception:
            continue
    return None


def charger_liens_rafales(fichier_sortie_actuel=None):
    liens = {}
    for chemin in lister_fichiers_rafales(fichier_sortie_actuel):
        nom_f = os.path.basename(chemin)
        try:
            for b in lire_blocs_fichier(chemin):
                nom_art = b["nom"] or b["lien"] or ""
                for _, url in b["videos"]:
                    if url and est_lien_video(url):
                        cle = cle_lien_contenu(url)
                        if cle and cle not in liens:
                            liens[cle] = (nom_f, nom_art)
        except Exception:
            continue
    return liens


def extraire_artistes_fichier(chemin):
    par_cle, ordre = {}, []
    for b in lire_blocs_fichier(chemin):
        nom, lien, nb = b["nom"], b["lien"], len(b["videos"])
        if not nom and not lien:
            continue
        cle = normaliser_texte(nom) if nom else (cle_lien_profil(lien) or lien.lower())
        if cle not in par_cle:
            par_cle[cle] = [nom, lien, nb]
            ordre.append(cle)
        else:
            if nom and not par_cle[cle][0]:
                par_cle[cle][0] = nom
            if lien and not par_cle[cle][1]:
                par_cle[cle][1] = lien
            par_cle[cle][2] += nb
    return [(par_cle[c][0], par_cle[c][1], par_cle[c][2]) for c in ordre]


def charger_codes_danse2(chemin):
    banque = {}
    if not os.path.isfile(chemin):
        return banque
    codes, phrases, ph, ignores = None, [], None, {m.lower() for m in MODELES_A_IGNORER}

    def clore_ph():
        nonlocal ph
        if ph is not None:
            t = "\n".join(x for x in ph if x).strip()
            if t:
                phrases.append(t)
        ph = None

    def clore_bl():
        nonlocal codes, phrases
        clore_ph()
        if codes is not None and phrases:
            for c in codes:
                banque.setdefault(normaliser_code(c), list(phrases))
        codes, phrases = None, []

    with open(chemin, "r", encoding="utf-8-sig") as f:
        for raw in f:
            l = raw.strip()
            if not l or l.startswith("#") or l.lower() in ignores:
                continue
            if l.startswith("-"):
                if codes is not None:
                    clore_ph()
                    ph = [l[1:].strip()]
            elif ph is not None and (l.startswith("🎶") or "@" in l):
                ph.append(l)
            else:
                clore_bl()
                codes = [x.strip() for x in l.split("=") if x.strip()] or None
    clore_bl()
    return banque


def charger_donnees_bd(db_path):
    idx_n, idx_e, idx_p, liens_ct, liste_art = {}, {}, {}, {}, []
    jamais_ids, jamais_profils = set(), set()
    if not os.path.isfile(db_path):
        return idx_n, idx_e, idx_p, liens_ct, liste_art, jamais_ids, jamais_profils
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    ci = {n: i for i, n in enumerate(cols)}
    counts = dict(cur.execute("SELECT artiste_id, COUNT(*) FROM contenus GROUP BY artiste_id").fetchall())
    for r in cur.execute("SELECT * FROM artistes").fetchall():
        aid, anom, apg = r[ci["id"]], r[ci["nom"]], r[ci["page_code"]]
        alien = r[ci["lien_fb"]] if "lien_fb" in ci and r[ci["lien_fb"]] else ""
        est_jamais = int(r[ci["jamais"]] or 0) == 1 if "jamais" in ci else False
        info, cles = (aid, anom, apg, counts.get(aid, 0), alien), set()
        if est_jamais:
            jamais_ids.add(aid)
        for c in ("id", "nom", "surnom"):
            if c in ci and r[ci[c]]:
                v = str(r[ci[c]])
                k, ksa = normaliser_texte(v), enlever_accents(v).lower().strip()
                idx_n.setdefault(k, []).append(info)
                cles.add(k)
                if ksa != k:
                    idx_n.setdefault(ksa, []).append(info)
                    cles.add(ksa)
        for c in ("ecriture", "ecriture2", "ecriture3"):
            if c in ci and r[ci[c]] and str(r[ci[c]]).strip() not in ("", "0"):
                v = str(r[ci[c]])
                k, ksa = normaliser_texte(v), enlever_accents(v).lower().strip()
                idx_e.setdefault(k, []).append(info)
                cles.add(k)
                if ksa != k:
                    idx_e.setdefault(ksa, []).append(info)
                    cles.add(ksa)
        kp = cle_lien_profil(alien)
        if kp:
            idx_p.setdefault(kp, []).append(info)
            if est_jamais:
                jamais_profils.add(kp)
        liste_art.append((info, tuple(cles)))
    for _, cart_id, cf, cl, cn, cp in cur.execute("""
        SELECT c.id, c.artiste_id, c.fichier, COALESCE(c.lien_contenu, ''),
               COALESCE(a.nom, c.artiste_id), COALESCE(a.page_code, '')
        FROM contenus c LEFT JOIN artistes a ON a.id = c.artiste_id
        WHERE COALESCE(c.lien_contenu, '') != ''
    """).fetchall():
        liens_ct[cle_lien_contenu(cl)] = (cart_id, os.path.basename(cf) if cf else "?", cn, cp)
    conn.close()
    return idx_n, idx_e, idx_p, liens_ct, liste_art, jamais_ids, jamais_profils


class AspirateurApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Aspirateur Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        # Tri multi-langues
        self.mode_tri_langues = (MODE_TRI_LANGUES == 1)
        self.langues_tri = [str(l).strip().lower() for l in (LANGUES_TRI or ["fr"]) if str(l).strip()] or ["fr"]
        def_l = str(LANGUE_DEFAUT or "").strip().lower()
        self.langue_defaut = def_l if def_l in self.langues_tri else self.langues_tri[0]
        self.langue_active = self.langue_defaut
        self.maintenir_langue = (MAINTENIR_LANGUE == 1)
        self._banques_par_fichier = {}
        self._cache_counts_langues = {}
        self._cache_counts_langues_ts = 0.0

        self.fichier_sortie = fichier_rafale_pour_langue(self.langue_active) if self.mode_tri_langues else (FICHIER_SORTIE.strip() or "liste.txt")
        self.mode_equilibre = False if self.mode_tri_langues else (MODE_EQUILIBRE == 1)
        self.table_phrases_equilibre = TABLE_PHRASES_EQUILIBRE.strip() or "phrases"
        self.palier_equilibre = max(1, int(PALIER_EQUILIBRE))
        self.pages_par_table = charger_pages_par_table_phrases(DB_PATH)

        if self.mode_tri_langues:
            self._creer_fichier_si_absent(self.fichier_sortie)

        self.banque_codes, self.index_nom, self.index_ecriture = {}, {}, {}
        self.index_profil, self.liens_contenus, self.liste_artistes_bd, self.liens_session = {}, {}, [], {}
        self.liens_rafales = {}
        self._cache_liens_bd = {}
        self._cache_obj_total = 0
        self._cache_obj_ts = 0.0
        self.jamais_ids, self.jamais_profils = set(), set()

        self.artiste_nom, self.artiste_bd, self.nom_auto_bd, self.lien_profil = None, None, False, ""
        self.videos, self.videos_existantes_bloc = [], []
        self.videos_transit = charger_transit(FICHIER_TRANSIT)
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.en_saisie, self.aspiration_active = False, True
        self.nb_blocs_ecrits = 0
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        self.dernier_temps_termine = time.monotonic()

        self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
        self.video_active_reel_tab_id = self.video_active_url_reel = ""
        self.video_active_source = ""
        self.video_active_conflit, self.video_active_dans_transit = None, False
        self.video_active_num, self.video_active_ts = 1, 0.0
        self.video_remplacement_en_attente = False
        self.video_remplacer_ancien_url = ""
        self.video_remplacer_ancien_code = ""

        # Suivi des onglets profils ET des onglets reels
        self.tabs_profils = {}
        self.tabs_reels = {}

        # Suivi live connexion Tampermonkey (8766) & extension bm-tabs-ext
        self._lock_tm = threading.Lock()
        self.dernier_signal_tm_ts = 0.0
        self.dernier_signal_ext_ts = 0.0
        self._etat_tm_affiche = None
        self._dernier_check_tm_sec = -1
        self._lbl_tm_badge = None
        self._lbl_alerte_tm = None
        self._lbl_artiste = None

        # Mémoire persistante (aspirateur-memoire.json) + anti-spam retour reel
        self._lock_corbeille = threading.RLock()
        self.corbeille_videos_sans_code = []
        self._dernier_log_restore_ts = 0.0
        self._dernier_cmd_restore = {}
        self._dernier_reel_traite_key = ""
        self._charger_memoire_disque()

        self._lock_cmd = threading.Lock()
        self.tabs_a_fermer = set()
        self.onglet_visible_tab_id = ""
        self.onglet_visible_url = ""
        self.onglet_visible_ts = 0.0
        self._version_liens = 0
        self._cache_liens_bytes = b'{"ok": true, "bloquer": true, "version": 0, "liens": {}}'
        self._focus_token = 0

        self._toast_win = self._toast_timer = self._autosave_timer = self._autosave_cb = None
        self.var_pv, self.var_pp = tk.IntVar(value=0), tk.IntVar(value=0)
        self.var_recherche_artiste = tk.StringVar(value="")
        self.var_code_actif = tk.StringVar(value="")
        self.var_nom_video_actif = tk.StringVar(value="")
        self.var_palier_eq = tk.StringVar(value=str(self.palier_equilibre))

        self.queue_events, self.http_server = queue.Queue(), None
        self.recharger_references(silent=True)

        if self.mode_equilibre:
            self._basculer_vers_fichier_equilibre(log=True, toast=False)

        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self.dernier_clip = lire_presse_papier(self.root) or ""
        self.dernier_clip_ts, self._essais_vide, self._hwnd_retour = 0.0, 0, None

        if AUTO_VISITE_CHROME == 1:
            self._demarrer_serveur_visites()

        mode_vid = "1 SEULE VIDÉO (remplacement sécurisé)" if une_seule_video == 1 else "PLUSIEURS VIDÉOS"
        mode_bloq = "BLOCAGE ACTIF (BD + r *.txt)" if BLOQUER_VIDEO_EXISTANTE == 1 else "ALERTE SEULE"
        print("⚡ ASPIRATEUR BLUE MUSIC ACTIF (TRI LANGUES + CLIC RAPIDE EXT + ALERTE TM/F5 + RESTAURATION + JAMAIS) !")
        print(f"🎬 Mode : {mode_vid} | Doublons : {mode_bloq} | Restauration retour : {'ON' if RESTAURER_SI_RETOUR_ONGLET == 1 else 'OFF'} ({len(self.corbeille_videos_sans_code)} en mémoire)")
        if self.mode_tri_langues:
            print(f"🌍 Tri langues ACTIF | Défaut='{self.langue_defaut}' ({self.fichier_sortie}) | Langues: {', '.join(self.langues_tri)} | Maintenir={'ON' if self.maintenir_langue else 'OFF'}")
        elif self.mode_equilibre:
            pgs = self._pages_ordonnees_table()
            print(f"⚖️ Mode ÉQUILIBRÉ ACTIF | table_phrases='{self.table_phrases_equilibre}' | palier={self.palier_equilibre} | ordre: {', '.join(pgs) or '(aucune page)'}")
        print(f"📄 Sortie : {self.fichier_sortie} ({self.nb_artistes_fichier} artiste(s)) | Codes ({self._fichier_codes_actif()}): {len(self.banque_codes)} | Vidéos connues : {len(self.liens_contenus)} BD + {len(self.liens_rafales)} rafales")
        self._afficher_vue_attente()
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(INTERVALLE_EVENTS_MS, self._boucle_events)
        self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    # =================== LABEL ARTISTE LIVE (sans vol de focus) ===================
    def _texte_couleur_artiste(self):
        if not self.artiste_nom and not self.lien_profil:
            if self.videos_transit:
                return f"⏳ Transit : {len(self.videos_transit)} vidéo(s)", "#fde047"
            return f"👤 En attente... (finis : {self.nb_blocs_ecrits})", "#f4f4f5"
        na = raccourcir(self.artiste_nom, 22) if self.artiste_nom else "⚠️ Nom manquant"
        if self._est_jamais(self.artiste_bd, self.lien_profil):
            ib, ca = "🚫 JAMAIS EN BD", "#fca5a5"
        elif self.artiste_bd:
            ib, ca = f"BD: {self.artiste_bd[2]}, {self.artiste_bd[3]}v", "#86efac"
        else:
            ib, ca = ("NOUVEAU | Profil OK" if self.lien_profil else "NOUVEAU | Lien manquant", "#00ff7f" if self.lien_profil else "#fca5a5")
        tf = f" | Fic:{len(self.videos_existantes_bloc) + len(self.videos)}v" if self.bloc_cible_idx is not None else ""
        return f"👤 {na} [{ib}{tf}]", ca

    def _maj_label_artiste_ui(self):
        if self.en_saisie or self._lbl_artiste is None or not self._lbl_artiste.winfo_exists():
            return
        ta, ca = self._texte_couleur_artiste()
        self._lbl_artiste.config(text=ta, fg=ca)

    # =================== TRI MULTI-LANGUES ===================
    def _fichier_codes_actif(self, langue=None):
        if not self.mode_tri_langues:
            return FICHIER_CODES_PHRASES
        return fichier_codes_pour_langue(langue or self.langue_active, FICHIER_CODES_PHRASES)

    def _obtenir_banque_codes(self, langue=None):
        chemin = self._fichier_codes_actif(langue)
        cle = chemin.lower()
        if cle not in self._banques_par_fichier:
            self._banques_par_fichier[cle] = charger_codes_danse2(chemin)
        return self._banques_par_fichier[cle]

    def _langue_depuis_fichier(self, chemin):
        base = os.path.basename(chemin or "").lower()
        for l in self.langues_tri:
            if fichier_rafale_pour_langue(l).lower() == base:
                return l
        return ""

    def _counts_langues(self, forcer=False):
        counts = {}
        for l in self.langues_tri:
            fn = fichier_rafale_pour_langue(l)
            counts[l] = compter_artistes_avec_videos(fn)
        self._cache_counts_langues = counts
        self._cache_counts_langues_ts = time.monotonic()
        return counts

    def _basculer_maintenir_langue(self):
        self.maintenir_langue = not self.maintenir_langue
        msg = "🔒 Maintenir langue : ON" if self.maintenir_langue else f"🔓 Maintenir langue : OFF (retour auto → {self.langue_defaut})"
        print(msg)
        self._afficher_toast(msg, bg="#0f766e" if self.maintenir_langue else "#52525b")
        self._afficher_vue_attente(msg, coul_extra="#86efac" if self.maintenir_langue else "#fde047", focus_code=bool(self.video_active_url and not self.video_active_code))

    def _revenir_langue_defaut_si_auto(self):
        if not self.mode_tri_langues or self.maintenir_langue:
            return False
        if self.langue_active == self.langue_defaut and self.fichier_sortie.lower() == fichier_rafale_pour_langue(self.langue_defaut).lower():
            return False
        self.langue_active = self.langue_defaut
        self.fichier_sortie = fichier_rafale_pour_langue(self.langue_defaut)
        self._creer_fichier_si_absent(self.fichier_sortie)
        self.banque_codes = self._obtenir_banque_codes(self.langue_defaut)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        return True

    def _ajouter_au_fichier_chemin(self, chemin, texte, avant_nouveau_bloc=False):
        try:
            sep = b""
            if avant_nouveau_bloc and os.path.isfile(chemin) and os.path.getsize(chemin) > 0:
                t = os.path.getsize(chemin)
                with open(chemin, "rb") as fr:
                    fr.seek(-min(6, t), os.SEEK_END)
                    fin = fr.read().replace(b"\r\n", b"\n")
                sep = b"" if fin.endswith(b"\n\n\n") else (b"\r\n" if fin.endswith(b"\n\n") else (b"\r\n\r\n" if fin.endswith(b"\n") else b"\r\n\r\n\r\n"))
            with open(chemin, "ab") as fa:
                fa.write(sep + texte.replace("\n", "\r\n").encode("utf-8"))
                fa.flush()
            return True
        except Exception as e:
            print(f"⚠️ Erreur ajout '{chemin}' : {e}")
            return False

    def _deplacer_bloc_actif_vers_fichier(self, nouveau_fichier):
        ancien_fichier = self.fichier_sortie
        self._creer_fichier_si_absent(nouveau_fichier)
        if os.path.basename(ancien_fichier).lower() == os.path.basename(nouveau_fichier).lower():
            return True, False

        bloc = self._localiser_bloc_cible() or self._trouver_bloc_dans_fichier(nom=self.artiste_nom or None, lien=self.lien_profil or None, info_bd=self.artiste_bd, chemin=ancien_fichier)
        if not bloc:
            self.fichier_sortie = nouveau_fichier
            self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
            return True, False

        try:
            with open(ancien_fichier, "rb") as fb:
                raw = fb.read()
            texte = (raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8", errors="replace").replace("\r\n", "\n")
            matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
            if not (0 <= bloc["idx"] < len(matches)):
                return False, False
            debut = matches[bloc["idx"]].start()
            fin = matches[bloc["idx"] + 1].start() if (bloc["idx"] + 1) < len(matches) else len(texte)
            raw_bloc = texte[debut:fin].strip("\n") + "\n"
        except Exception as e:
            print(f"⚠️ Erreur lecture bloc à déplacer : {e}")
            return False, False

        bloc_dest = self._trouver_bloc_dans_fichier(nom=bloc["nom"] or self.artiste_nom or None, lien=bloc["lien"] or self.lien_profil or None, info_bd=self.artiste_bd, chemin=nouveau_fichier)
        if bloc_dest is not None:
            cles_dest = {cle_lien_contenu(u) for _, u in bloc_dest["videos"] if u}
            a_ajouter = [(c, u) for c, u in bloc["videos"] if u and cle_lien_contenu(u) not in cles_dest]
            if a_ajouter:
                insertion = "".join(f"\n\n{c}\n{u}" if c else f"\n\n{u}" for c, u in a_ajouter)
                res_dest = self._lire_fichier_lignes_raw(nouveau_fichier)
                if res_dest is not None:
                    try:
                        with open(nouveau_fichier, "rb") as fb2:
                            r2 = fb2.read()
                        a_bom2 = r2.startswith(b"\xef\xbb\xbf")
                        b2 = (r2[3:] if a_bom2 else r2).decode("utf-8", errors="replace")
                        nl2, t2 = ("\r\n" if "\r\n" in b2 else "\n"), b2.replace("\r\n", "\n")
                        pos = bloc_dest["pos_fin_contenu"]
                        data2 = (b"\xef\xbb\xbf" if a_bom2 else b"") + (t2[:pos] + insertion + t2[pos:]).replace("\n", nl2).encode("utf-8")
                        tmp2 = nouveau_fichier + ".tmp"
                        with open(tmp2, "wb") as ft2:
                            ft2.write(data2)
                            ft2.flush()
                        os.replace(tmp2, nouveau_fichier)
                    except Exception as e:
                        print(f"⚠️ Erreur fusion bloc vers '{nouveau_fichier}' : {e}")
                        return False, False
        else:
            if not self._ajouter_au_fichier_chemin(nouveau_fichier, raw_bloc, avant_nouveau_bloc=True):
                return False, False

        self._supprimer_bloc_fichier_par_idx(bloc["idx"], chemin=ancien_fichier)
        self.fichier_sortie = nouveau_fichier
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)

        bloc_nv = self._trouver_bloc_dans_fichier(nom=bloc["nom"] or self.artiste_nom or None, lien=bloc["lien"] or self.lien_profil or None, info_bd=self.artiste_bd, chemin=nouveau_fichier)
        if bloc_nv:
            self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bloc_nv["idx"], bloc_nv["nom"], bloc_nv["lien"]
            self.bloc_ouvert_disque, self.nom_ecrit_disque, self.profil_ecrit_disque = True, bool(bloc_nv["nom"]), bool(bloc_nv["lien"])

        for tid in (self.video_active_tab_id, self.video_active_reel_tab_id):
            if tid and tid in self.tabs_reels:
                self.tabs_reels[tid]["fichier_sortie"] = nouveau_fichier
        if self.video_active_url:
            cle_act = cle_lien_contenu(self.video_active_url)
            with self._lock_corbeille:
                mod = False
                for s in self.corbeille_videos_sans_code:
                    if s.get("cle_video") == cle_act:
                        s["fichier_sortie"] = nouveau_fichier
                        mod = True
                if mod:
                    self._sauver_memoire_disque()

        self._rafraichir_liens_rafales(en_arriere_plan=True)
        return True, True

    def _selectionner_langue(self, langue):
        langue = str(langue or "").strip().lower()
        if not langue:
            return
        self._flush_autosave_si_pret()
        nouveau_fichier = fichier_rafale_pour_langue(langue)
        self._creer_fichier_si_absent(nouveau_fichier)
        self.mode_equilibre = False
        self.langue_active = langue
        self.banque_codes = self._obtenir_banque_codes(langue)
        fic_codes = self._fichier_codes_actif(langue)

        a_bloc_actif = bool((self.artiste_nom or self.lien_profil or self.bloc_ouvert_disque or self.videos) and not self.video_active_dans_transit)
        deplace = False
        if nouveau_fichier.lower() != self.fichier_sortie.lower():
            if a_bloc_actif:
                ok, deplace = self._deplacer_bloc_actif_vers_fichier(nouveau_fichier)
                if not ok:
                    self._afficher_toast(f"⚠️ Erreur déplacement vers {nouveau_fichier}", bg="#b91c1c")
                    return
            else:
                self.fichier_sortie = nouveau_fichier
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self._rafraichir_liens_rafales(en_arriere_plan=True)
        self._invalider_cache_obj()

        focus_code = bool(self.video_active_url and not self.video_active_code)
        if not os.path.isfile(fic_codes):
            msg = f"🌐 {langue} → {nouveau_fichier} (⚠️ {fic_codes} introuvable !)"
            coul, bg_t = "#fca5a5", "#991b1b"
        elif deplace:
            msg = f"📦 Déplacé → {langue} ({nouveau_fichier} | {fic_codes})"
            coul, bg_t = "#86efac", "#0f766e"
        else:
            msg = f"🌐 {langue} → {nouveau_fichier} ({fic_codes} : {len(self.banque_codes)} codes)"
            coul, bg_t = "#86efac", "#0f766e"
        print(msg)
        self._afficher_toast(msg, bg=bg_t)
        self._afficher_vue_attente(msg, coul_extra=coul, focus_code=focus_code)

    # =================== STATUT TAMPERMONKEY / EXT ===================
    def _marquer_signal_tm(self):
        with self._lock_tm:
            self.dernier_signal_tm_ts = time.monotonic()

    def _marquer_signal_ext(self):
        with self._lock_tm:
            self.dernier_signal_ext_ts = time.monotonic()

    def _tm_est_connecte(self):
        with self._lock_tm:
            ts = self.dernier_signal_tm_ts
        return ts > 0.0 and (time.monotonic() - ts) <= DELAI_ALERTE_TM_SEC

    def _maj_statut_tm_ui(self, forcer=False):
        if self.en_saisie:
            return
        actif = self._tm_est_connecte()
        if not forcer and actif == self._etat_tm_affiche:
            return
        self._etat_tm_affiche = actif
        if self._lbl_tm_badge is not None and self._lbl_tm_badge.winfo_exists():
            if actif:
                self._lbl_tm_badge.config(text="🟢 TM", bg="#14532d", fg="#86efac")
            else:
                self._lbl_tm_badge.config(text="🔴 TM", bg="#7f1d1d", fg="#fecaca")
        if self._lbl_alerte_tm is not None and self._lbl_alerte_tm.winfo_exists():
            if actif:
                self._lbl_alerte_tm.pack_forget()
            else:
                self._lbl_alerte_tm.pack(fill="x", padx=12, pady=(2, 2), before=self._frame_artiste)
            self._placer_en_bas_a_droite()

    # =================== MÉMOIRE PERSISTANTE (aspirateur-memoire.json) ===================
    def _charger_memoire_disque(self):
        with self._lock_corbeille:
            if not os.path.isfile(FICHIER_MEMOIRE):
                self.corbeille_videos_sans_code = []
                return
            try:
                with open(FICHIER_MEMOIRE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, list):
                    self.corbeille_videos_sans_code = []
                    return
                now = time.time()
                charges = []
                for item in data:
                    if not isinstance(item, dict) or not item.get("video_url"):
                        continue
                    ts = float(item.get("ts") or 0.0)
                    if ts <= 0 or (now - ts) > DUREE_RESTAURATION_SEC:
                        continue
                    info_bd = item.get("info_bd")
                    item["info_bd"] = tuple(info_bd) if isinstance(info_bd, list) and len(info_bd) == 5 else None
                    charges.append(item)
                self.corbeille_videos_sans_code = charges[:20]
                if len(charges) != len(data):
                    self._sauver_memoire_disque()
                if self.corbeille_videos_sans_code:
                    print(f"🛟 [MÉMOIRE CHARGÉE] {len(self.corbeille_videos_sans_code)} vidéo(s) depuis {FICHIER_MEMOIRE}")
            except Exception as e:
                print(f"⚠️ Erreur lecture '{FICHIER_MEMOIRE}' : {e}")
                self.corbeille_videos_sans_code = []

    def _sauver_memoire_disque(self):
        with self._lock_corbeille:
            try:
                export = []
                for s in self.corbeille_videos_sans_code[:20]:
                    copie = dict(s)
                    if isinstance(copie.get("info_bd"), tuple):
                        copie["info_bd"] = list(copie["info_bd"])
                    export.append(copie)
                tmp = FICHIER_MEMOIRE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(export, f, ensure_ascii=False, indent=2)
                    f.flush()
                os.replace(tmp, FICHIER_MEMOIRE)
            except Exception as e:
                print(f"⚠️ Erreur écriture '{FICHIER_MEMOIRE}' : {e}")

    def _purger_corbeille(self):
        with self._lock_corbeille:
            if not self.corbeille_videos_sans_code:
                return
            now = time.time()
            avant = len(self.corbeille_videos_sans_code)
            self.corbeille_videos_sans_code = [
                s for s in self.corbeille_videos_sans_code
                if (now - float(s.get("ts") or 0.0)) <= DUREE_RESTAURATION_SEC
            ][:20]
            if len(self.corbeille_videos_sans_code) != avant:
                self._sauver_memoire_disque()

    def _sauver_snapshot_corbeille(self):
        if RESTAURER_SI_RETOUR_ONGLET != 1 or not self.video_active_url:
            return
        if self.video_active_code and not self.video_remplacement_en_attente:
            return
        self._purger_corbeille()
        nom_s = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        lien_s = self.lien_profil or (nettoyer_lien_profil(self.artiste_bd[4]) if self.artiste_bd and self.artiste_bd[4] else "")
        cle_v = cle_lien_contenu(self.video_active_url)
        cle_v_reel = cle_lien_contenu(self.video_active_url_reel) if self.video_active_url_reel else ""
        kp = cle_lien_profil(lien_s) if lien_s else None
        snap = {
            "tab_id": self.video_active_tab_id or "",
            "reel_tab_id": self.video_active_reel_tab_id or "",
            "nom": nom_s,
            "lien": lien_s,
            "cle_profil": kp,
            "info_bd": self.artiste_bd,
            "fichier_sortie": self.fichier_sortie,
            "video_url": self.video_active_url,
            "video_url_reel": self.video_active_url_reel or "",
            "cle_video": cle_v,
            "cle_video_reel": cle_v_reel,
            "video_num": self.video_active_num,
            "conflit": self.video_active_conflit,
            "dans_transit": self.video_active_dans_transit,
            "pv": self.var_pv.get(),
            "pp": self.var_pp.get(),
            "est_remplacement": self.video_remplacement_en_attente,
            "ancien_url": self.video_remplacer_ancien_url,
            "ancien_code": self.video_remplacer_ancien_code,
            "ts": time.time(),
        }
        with self._lock_corbeille:
            self.corbeille_videos_sans_code = [
                s for s in self.corbeille_videos_sans_code
                if not (
                    (s.get("cle_video") and s.get("cle_video") == cle_v)
                    or (cle_v_reel and s.get("cle_video_reel") == cle_v_reel)
                    or (snap["reel_tab_id"] and s.get("reel_tab_id") == snap["reel_tab_id"])
                )
            ]
            self.corbeille_videos_sans_code.insert(0, snap)
            self.corbeille_videos_sans_code = self.corbeille_videos_sans_code[:20]
            self._sauver_memoire_disque()
        print(f"🛟 [SAUVEGARDE RETOUR] {raccourcir(nom_s or lien_s or 'transit', 22)} | cle={raccourcir(cle_v_reel or cle_v, 28)} | reel_tab={snap['reel_tab_id'][:8] or '-'}")

    def _snapshot_correspond(self, s, tab_id="", url="", now=None, min_age_sec=0.0):
        if now is None:
            now = time.time()
        age = now - float(s.get("ts") or 0.0)
        if age < min_age_sec or age > DUREE_RESTAURATION_SEC:
            return False, "age"
        cle_v = cle_lien_contenu(url) if url and est_lien_video(url) else ""
        kp = cle_lien_profil(url) if url else None
        if tab_id and s.get("reel_tab_id") and tab_id == s.get("reel_tab_id"):
            return True, "reel_tab_id"
        if cle_v and s.get("cle_video") and cle_v == s.get("cle_video"):
            return True, "cle_video"
        if cle_v and s.get("cle_video_reel") and cle_v == s.get("cle_video_reel"):
            return True, "cle_video_reel"
        if tab_id and s.get("tab_id") and tab_id == s.get("tab_id"):
            return True, "tab_id"
        if kp and s.get("cle_profil") and kp == s.get("cle_profil"):
            return True, "cle_profil"
        return False, "aucun_match"

    def _trouver_snapshot_corbeille(self, tab_id="", url="", min_age_sec=0.0):
        if RESTAURER_SI_RETOUR_ONGLET != 1:
            return None
        self._purger_corbeille()
        with self._lock_corbeille:
            if not self.corbeille_videos_sans_code:
                return None
            now = time.time()
            for s in self.corbeille_videos_sans_code:
                ok, raison = self._snapshot_correspond(s, tab_id=tab_id, url=url, now=now, min_age_sec=min_age_sec)
                if ok and raison in ("reel_tab_id", "cle_video", "cle_video_reel"):
                    return s
            for s in self.corbeille_videos_sans_code:
                ok, _ = self._snapshot_correspond(s, tab_id=tab_id, url=url, now=now, min_age_sec=min_age_sec)
                if ok:
                    return s
        return None

    def _a_candidat_retour_reel(self, tab_id="", url=""):
        if RESTAURER_SI_RETOUR_ONGLET != 1:
            return False
        cle_v = cle_lien_contenu(url) if url and est_lien_video(url) else ""
        if cle_v:
            if VERIFIER_LIEN_BD == 1 and cle_v in self.liens_contenus:
                return True
            if cle_v in self.liens_rafales:
                return True
            if any(cle_lien_contenu(u) == cle_v for _, u in list(self.videos_transit)):
                return True
        return self._trouver_snapshot_corbeille(tab_id=tab_id, url=url, min_age_sec=0.3) is not None

    def _retirer_corbeille_pour(self, tab_id="", url=""):
        cle_v = cle_lien_contenu(url) if url and est_lien_video(url) else ""
        kp = cle_lien_profil(url) if url else None
        with self._lock_corbeille:
            if not self.corbeille_videos_sans_code:
                return
            avant = len(self.corbeille_videos_sans_code)
            self.corbeille_videos_sans_code = [
                s for s in self.corbeille_videos_sans_code
                if not (
                    (tab_id and s.get("tab_id") and s.get("tab_id") == tab_id)
                    or (tab_id and s.get("reel_tab_id") and s.get("reel_tab_id") == tab_id)
                    or (cle_v and s.get("cle_video") == cle_v)
                    or (cle_v and s.get("cle_video_reel") == cle_v)
                    or (kp and s.get("cle_profil") == kp)
                )
            ]
            if len(self.corbeille_videos_sans_code) != avant:
                self._sauver_memoire_disque()

    def _log_restore_ignore(self, message):
        now = time.monotonic()
        if (now - self._dernier_log_restore_ts) >= 1.5:
            self._dernier_log_restore_ts = now
            print(f"⏭️ [RESTAURER IGNORÉ] {message}")

    def _sauver_tab_reel(self, tab_id, nom="", lien="", info_bd=None, video_url="", fichier_sortie=""):
        if not tab_id:
            return
        ancien = self.tabs_reels.get(tab_id, {})
        hwnd_actuel = hwnd_navigateur_actif()
        hwnd_tab = hwnd_actuel if hwnd_actuel is not None else ancien.get("hwnd")
        self.tabs_reels[tab_id] = {
            "nom": nom or ancien.get("nom", ""),
            "lien": lien or ancien.get("lien", ""),
            "info_bd": info_bd or ancien.get("info_bd"),
            "video_url": video_url or ancien.get("video_url", ""),
            "cle_video": cle_lien_contenu(video_url) if video_url else ancien.get("cle_video", ""),
            "fichier_sortie": fichier_sortie or ancien.get("fichier_sortie", self.fichier_sortie),
            "hwnd": hwnd_tab,
        }

    def _lier_onglet_reel_si_nouveau(self, tab_id="", url=""):
        if not tab_id or not url or not est_lien_video(url):
            return
        if not self.video_active_url or (self.video_active_code and not self.video_remplacement_en_attente):
            return
        if tab_id == self.video_active_tab_id:
            if not self.video_active_url_reel and cle_lien_contenu(url) != cle_lien_contenu(self.video_active_url):
                self.video_active_url_reel = url
            self._sauver_tab_reel(tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)
            return
        cle_u = cle_lien_contenu(url)
        cle_act = cle_lien_contenu(self.video_active_url)
        recent = (time.monotonic() - self.video_active_ts) < 8.0
        if cle_u == cle_act or (recent and not self.video_active_reel_tab_id):
            self.video_active_reel_tab_id = tab_id
            if cle_u != cle_act:
                self.video_active_url_reel = url
                print(f"🔗 [REEL LIÉ] tab={tab_id[:8]} | alias={raccourcir(cle_u, 28)}")
            else:
                print(f"🔗 [REEL LIÉ] tab={tab_id[:8]} | {raccourcir(cle_u, 28)}")
            self._sauver_tab_reel(tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)

    # =====================================================================================

    def _pages_ordonnees_table(self):
        pages = list(self.pages_par_table.get(self.table_phrases_equilibre, []))
        return trier_pages_selon_ordre(pages, ORDRE_GROUPES_EQUILIBRE)

    def _table_phrases_courante(self):
        if self.mode_equilibre:
            return self.table_phrases_equilibre
        m = re.match(r"^r\s+([a-z0-9_-]+)\.txt$", os.path.basename(self.fichier_sortie).strip(), re.IGNORECASE)
        if m:
            pg_low = m.group(1).lower()
            for tbl, pgs in self.pages_par_table.items():
                if any(str(p).lower() == pg_low for p in pgs):
                    return tbl
        return self.table_phrases_equilibre

    def _compter_artistes_table_phrases(self, forcer=False):
        if self.mode_tri_langues:
            total = sum(self._counts_langues(forcer=forcer).values())
        else:
            tbl = self._table_phrases_courante()
            pages = self.pages_par_table.get(tbl, [])
            if not pages:
                total = compter_artistes_avec_videos(self.fichier_sortie)
            else:
                vus, total = set(), 0
                for pg in pages:
                    fn = f"r {pg}.txt"
                    if fn.lower() in vus:
                        continue
                    vus.add(fn.lower())
                    total += compter_artistes_avec_videos(fn)
        self._cache_obj_total = total
        self._cache_obj_ts = time.monotonic()
        return total

    def _invalider_cache_obj(self):
        self._cache_obj_ts = 0.0
        self._cache_counts_langues_ts = 0.0

    def _infos_compteur_objectif(self, forcer=False):
        total = self._compter_artistes_table_phrases(forcer=forcer)
        obj = max(0, int(OBJECTIF_ARTISTES_JOUR))
        if total >= 250:
            fg, bg = "#ffffff", "#16a34a"
        elif total >= 150:
            fg, bg = "#ffffff", "#0284c7"
        elif total >= 50:
            fg, bg = "#ffffff", "#ea580c"
        else:
            fg, bg = "#fecaca", "#991b1b"
        return f"{total}/{obj}", fg, bg

    def _calculer_cible_equilibre(self):
        pages = self._pages_ordonnees_table()
        if not pages:
            return None
        step = max(1, int(self.palier_equilibre))
        counts = [(pg, f"r {pg}.txt", compter_artistes_avec_videos(f"r {pg}.txt")) for pg in pages]
        min_c = min(c for _, _, c in counts)
        palier = ((min_c // step) + 1) * step
        for pg, fn, c in counts:
            if c < palier:
                return (fn, pg, c, palier, len(counts))
        pg, fn, c = counts[0]
        return (fn, pg, c, palier + step, len(counts))

    def _creer_fichier_si_absent(self, chemin):
        if not os.path.isfile(chemin):
            try:
                with open(chemin, "ab"):
                    pass
                print(f"📄 Fichier créé : {chemin}")
            except Exception as e:
                print(f"⚠️ Erreur création '{chemin}' : {e}")

    def _basculer_vers_fichier_equilibre(self, log=True, toast=True):
        if not self.mode_equilibre:
            return False, ""
        res = self._calculer_cible_equilibre()
        if res is None:
            msg = f"⚠️ Aucune page trouvée pour table_phrases='{self.table_phrases_equilibre}'"
            if log:
                print(msg)
            return False, msg
        fn, pg, cnt, palier, _ = res
        self._creer_fichier_si_absent(fn)
        if fn.lower() != self.fichier_sortie.lower():
            ancien = self.fichier_sortie
            self.fichier_sortie = fn
            self.nb_artistes_fichier = cnt
            self._rafraichir_liens_rafales()
            msg = f"⚖️ [{self.table_phrases_equilibre}] {raccourcir(ancien, 14)} → {fn} ({cnt}/{palier})"
            if log:
                print(msg)
            if toast:
                self._afficher_toast(msg, bg="#0f766e")
            return True, msg
        self.nb_artistes_fichier = cnt
        return False, ""

    def _basculer_mode_equilibre(self):
        self.mode_equilibre = not self.mode_equilibre
        if self.mode_equilibre:
            self._flush_autosave_si_pret()
            self._nettoyer_video_active_sans_code(sauver_corbeille=False)
            self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=False)
            self.pages_par_table = charger_pages_par_table_phrases(DB_PATH)
            self._invalider_cache_obj()
            change, msg = self._basculer_vers_fichier_equilibre(log=True, toast=True)
            if not change:
                res = self._calculer_cible_equilibre()
                msg = f"⚖️ Équilibré ON [{self.table_phrases_equilibre}] : {self.fichier_sortie} ({res[2]}/{res[3]})" if res else (msg or "⚖️ Équilibré ON")
            self._afficher_vue_attente(msg, coul_extra="#86efac")
        else:
            self._afficher_vue_attente(f"📂 Mode manuel : {self.fichier_sortie}", coul_extra="#fde047")

    def _appliquer_palier_eq(self):
        val = self.var_palier_eq.get().strip()
        if not (val.isdigit() and int(val) >= 1):
            self.var_palier_eq.set(str(self.palier_equilibre))
            self._afficher_toast("⚠️ Palier invalide (minimum 1)", bg="#b45309")
            return
        self.palier_equilibre = int(val)
        if self.mode_equilibre and not self.bloc_ouvert_disque:
            self._basculer_vers_fichier_equilibre(log=True, toast=True)
        msg = f"⚖️ Palier équilibré : {self.palier_equilibre} artistes / fichier"
        print(msg)
        self._afficher_toast(msg, bg="#0f766e")
        self._afficher_vue_attente(msg, coul_extra="#86efac")

    def _ouvrir_selecteur_table_phrases(self, on_retour):
        et = self.en_saisie
        if not et:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._focus_token += 1
        self._vider_fenetre()
        self.pages_par_table = charger_pages_par_table_phrases(DB_PATH)
        tables = sorted(self.pages_par_table.keys(), key=lambda t: (t != "phrases", t.lower()))
        tk.Label(self.root, text="🗂️ Choisir la table_phrases (mode équilibré) :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(self.root, text="Le script ne change JAMAIS de table_phrases tout seul.", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8), anchor="w").pack(fill="x", padx=12, pady=(0, 6))
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#0f766e", font=("Segoe UI", 9), relief="flat", height=max(4, min(8, len(tables) or 4)), activestyle="none")
        lb.pack(fill="x", padx=12, pady=(0, 8))
        idx_sel = 0
        for i, tbl in enumerate(tables):
            pgs = trier_pages_selon_ordre(self.pages_par_table[tbl], ORDRE_GROUPES_EQUILIBRE)
            lb.insert(tk.END, f"{'✔ ' if tbl == self.table_phrases_equilibre else ''}{tbl} ({len(pgs)}p : {raccourcir(', '.join(pgs), 28)})")
            if tbl == self.table_phrases_equilibre:
                idx_sel = i
        if tables:
            lb.selection_set(idx_sel)

        def q_sel():
            self.en_saisie = et
            on_retour()
            if not et:
                self._restaurer_fenetre_precedente()

        def val(_=None):
            if not tables:
                q_sel()
                return
            sel = lb.curselection()
            choisie = tables[sel[0] if sel else 0]
            self.en_saisie = et
            self.table_phrases_equilibre = choisie
            self.mode_equilibre = True
            self._invalider_cache_obj()
            self._flush_autosave_si_pret()
            self._nettoyer_video_active_sans_code(sauver_corbeille=False)
            self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=False)
            self._basculer_vers_fichier_equilibre(log=True, toast=True)
            res = self._calculer_cible_equilibre()
            msg = f"🗂️ table_phrases='{choisie}' → {self.fichier_sortie} ({res[2]}/{res[3]})" if res else f"🗂️ table_phrases='{choisie}'"
            print(msg)
            self._afficher_vue_attente(msg, coul_extra="#86efac")
            if not et:
                self._restaurer_fenetre_precedente()

        lb.bind("<Double-Button-1>", val)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir", command=val, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=q_sel, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", val)
        self.root.bind("<Escape>", lambda e: q_sel())
        self.root.protocol("WM_DELETE_WINDOW", q_sel)
        self._placer_en_bas_a_droite()
        forcer_focus_windows(self.root)

    def _reconstruire_cache_liens(self):
        liens = dict(self._cache_liens_bd) if VERIFIER_LIEN_BD == 1 else {}
        for _, url in list(self.videos_transit):
            if url and est_lien_video(url):
                cle = cle_lien_contenu(url)
                if cle and cle not in liens:
                    liens[cle] = f"Transit ({FICHIER_TRANSIT})"
        for cle, nm in self.liens_session.items():
            if cle and cle not in liens:
                liens[cle] = f"Session ({raccourcir(nm, 22)})"
        for cle, (nf, na) in self.liens_rafales.items():
            if cle and cle not in liens:
                liens[cle] = f"{nf} ({raccourcir(na, 22)})" if na else nf
        with self._lock_cmd:
            self._version_liens += 1
            payload = {"ok": True, "bloquer": BLOQUER_VIDEO_EXISTANTE == 1, "version": self._version_liens, "liens": liens}
            self._cache_liens_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _rafraichir_liens_rafales(self, en_arriere_plan=False):
        self._invalider_cache_obj()

        def _travail():
            nouveaux = charger_liens_rafales(self.fichier_sortie)
            self.liens_rafales = nouveaux
            self._reconstruire_cache_liens()

        if en_arriere_plan:
            threading.Thread(target=_travail, daemon=True).start()
        else:
            _travail()

    def _trouver_conflit_existant(self, cle_v):
        if not cle_v:
            return None, None
        if VERIFIER_LIEN_BD == 1 and cle_v in self.liens_contenus:
            cid, cf, cn, cp = self.liens_contenus[cle_v]
            if self.artiste_bd and self.artiste_bd[0] == cid:
                return "bd", f"BD ({cp}, {cf} - CET artiste)"
            return "bd", f"BD ({cp}, {cf} - {raccourcir(cn, 22)})"
        if cle_v in self.liens_rafales:
            nf, na = self.liens_rafales[cle_v]
            return "rafale", f"{nf} ({raccourcir(na, 22)})" if na else nf
        if cle_v in self.liens_session:
            return "session", f"Session ({raccourcir(self.liens_session[cle_v], 22)})"
        return None, None

    def _est_jamais(self, info_bd=None, lien=""):
        if info_bd and info_bd[0] in self.jamais_ids:
            return True
        kp = cle_lien_profil(lien) if lien else None
        return bool(kp and kp in self.jamais_profils)

    def _sauver_tab_profil(self, tab_id, nom, lien, info_bd):
        if not tab_id:
            return
        ancien = self.tabs_profils.get(tab_id, {})
        hwnd_actuel = hwnd_navigateur_actif()
        hwnd_tab = hwnd_actuel if hwnd_actuel is not None else ancien.get("hwnd")
        self.tabs_profils[tab_id] = {"nom": nom, "lien": lien, "info_bd": info_bd, "hwnd": hwnd_tab}

    def _page_code_depuis_fichier_sortie(self, cur):
        nom_f = os.path.basename(self.fichier_sortie).strip()
        m = re.match(r"^r\s+([a-z0-9_-]+)\.txt$", nom_f, re.IGNORECASE)
        page_cand = m.group(1).lower() if m else ""
        if page_cand:
            row = cur.execute("SELECT page_code FROM pages WHERE LOWER(page_code) = ? LIMIT 1", (page_cand,)).fetchone()
            if row:
                return row[0]
        row = cur.execute("SELECT page_code FROM pages ORDER BY rowid ASC LIMIT 1").fetchone()
        return row[0] if row else (page_cand or "")

    def _mettre_artiste_jamais_bd(self, nom, lien, info_bd=None):
        if not os.path.isfile(DB_PATH):
            return False, "erreur", "", "", "", f"❌ Base introuvable : {DB_PATH}"
        lien_propre = nettoyer_lien_profil(lien) if lien and lien.lower().startswith("http") else ""
        kp_cible = cle_lien_profil(lien_propre) if lien_propre else None
        nom_clean = next((l.strip() for l in (nom or "").splitlines() if l.strip()), "")
        if not nom_clean and not lien_propre and not info_bd:
            return False, "vide", "", "", "", "⚠️ Aucun artiste sélectionné"
        conn = sqlite3.connect(DB_PATH)
        try:
            cur = conn.cursor()
            cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
            if "jamais" not in cols:
                cur.execute("ALTER TABLE artistes ADD COLUMN jamais INTEGER DEFAULT 0")
                conn.commit()
                cols.append("jamais")
            a_surnom, a_ecriture, a_pv, a_pp = "surnom" in cols, "ecriture" in cols, "plus_de_videos" in cols, "plus_de_photos" in cols
            existant = None
            if kp_cible:
                for aid_r, nom_r, lien_r, jamais_r in cur.execute("SELECT id, nom, COALESCE(lien_fb, ''), COALESCE(jamais, 0) FROM artistes WHERE COALESCE(lien_fb, '') != ''").fetchall():
                    if cle_lien_profil(lien_r) == kp_cible:
                        existant = (aid_r, nom_r, lien_r.strip(), int(jamais_r or 0))
                        break
            if existant is None and info_bd:
                row = cur.execute("SELECT id, nom, COALESCE(lien_fb, ''), COALESCE(jamais, 0) FROM artistes WHERE id = ? LIMIT 1", (info_bd[0],)).fetchone()
                if row:
                    kp_row = cle_lien_profil(row[2]) if row[2] else None
                    if not kp_cible or not kp_row or kp_row == kp_cible:
                        existant = (row[0], row[1], row[2].strip(), int(row[3] or 0))
            if existant is None and nom_clean:
                id_base = nettoyer_id(nom_clean)
                sql = "SELECT id, nom, COALESCE(lien_fb, ''), COALESCE(jamais, 0) FROM artistes WHERE LOWER(id) = ? OR LOWER(nom) = ?" + (" OR LOWER(surnom) = ?" if a_surnom else "")
                params = (id_base, nom_clean.lower(), nom_clean.lower()) if a_surnom else (id_base, nom_clean.lower())
                for row in cur.execute(sql, params).fetchall():
                    kp_row = cle_lien_profil(row[2]) if row[2] else None
                    if not kp_cible or not kp_row or kp_row == kp_cible:
                        existant = (row[0], row[1], row[2].strip(), int(row[3] or 0))
                        break
            if existant is not None:
                aid, nom_eff, lien_bd, deja_j = existant
                sets, vals = ["jamais = 1", "serieux = 0", "ancien = 0"], []
                if lien_propre and not lien_bd:
                    sets.append("lien_fb = ?")
                    vals.append(lien_propre)
                    lien_eff = lien_propre
                else:
                    lien_eff = lien_bd or lien_propre
                vals.append(aid)
                cur.execute(f"UPDATE artistes SET {', '.join(sets)} WHERE id = ?", vals)
                conn.commit()
                self._maj_cache_jamais(aid, nom_eff, lien_eff, info_bd=info_bd)
                msg = f"🚫 Déjà jamais=1 en BD : {raccourcir(nom_eff, 24)}" if deja_j == 1 else f"🚫 Mis jamais=1 (BD) : {raccourcir(nom_eff, 24)}"
                return True, ("deja_jamais" if deja_j == 1 else "update"), aid, nom_eff, lien_eff, msg

            page_eff = self._page_code_depuis_fichier_sortie(cur)
            nom_final = nom_clean or (kp_cible.replace("id:", "fb-").replace("u:", "") if kp_cible else "")
            if not nom_final:
                return False, "vide", "", "", "", "⚠️ Nom et lien introuvables"
            id_base = artiste_id = nettoyer_id(nom_final)
            if cur.execute("SELECT 1 FROM artistes WHERE LOWER(id) = ?", (artiste_id.lower(),)).fetchone():
                suffixe = kp_cible.split(":", 1)[1] if kp_cible and kp_cible.startswith("id:") else (nettoyer_id(kp_cible.split(":", 1)[1]) if kp_cible and kp_cible.startswith("u:") else "")
                if suffixe and not cur.execute("SELECT 1 FROM artistes WHERE LOWER(id) = ?", (f"{id_base}-{suffixe}".lower(),)).fetchone():
                    artiste_id = f"{id_base}-{suffixe}"
                else:
                    n = 2
                    while cur.execute("SELECT 1 FROM artistes WHERE LOWER(id) = ?", (f"{id_base}-{n}",)).fetchone():
                        n += 1
                    artiste_id = f"{id_base}-{n}"
            insert_cols = ["id", "page_code", "nom", "lien_fb", "serieux", "ancien", "jamais"]
            insert_vals = [artiste_id, page_eff, nom_final, lien_propre, 0, 0, 1]
            for flag, col, val in ((a_pv, "plus_de_videos", 0), (a_pp, "plus_de_photos", 0), (a_surnom, "surnom", nom_final), (a_ecriture, "ecriture", "0")):
                if flag:
                    insert_cols.append(col)
                    insert_vals.append(val)
            cur.execute(f"INSERT INTO artistes ({', '.join(insert_cols)}) VALUES ({', '.join('?' for _ in insert_cols)})", insert_vals)
            conn.commit()
            self._maj_cache_jamais(artiste_id, nom_final, lien_propre, page_code=page_eff, nouveau=True)
            return True, "insert", artiste_id, nom_final, lien_propre, f"🚫 Ajouté en BD (jamais=1) : {raccourcir(nom_final, 24)}"
        except Exception as e:
            print(f"⚠️ Erreur jamais=1 BD : {e}")
            return False, "erreur", "", "", "", f"❌ Erreur BD : {raccourcir(e, 38)}"
        finally:
            conn.close()

    def _maj_cache_jamais(self, aid, nom, lien, page_code="", info_bd=None, nouveau=False):
        self.jamais_ids.add(aid)
        kp = cle_lien_profil(lien) if lien else None
        if kp:
            self.jamais_profils.add(kp)
        if nouveau:
            info, cles = (aid, nom, page_code, 0, lien), set()
            for v in (aid, nom):
                if v:
                    k, ksa = normaliser_texte(str(v)), enlever_accents(str(v)).lower().strip()
                    self.index_nom.setdefault(k, []).append(info)
                    cles.add(k)
                    if ksa != k:
                        self.index_nom.setdefault(ksa, []).append(info)
                        cles.add(ksa)
            if kp:
                self.index_profil.setdefault(kp, []).append(info)
            self.liste_artistes_bd.append((info, tuple(cles)))
        elif kp and info_bd and kp not in self.index_profil:
            self.index_profil.setdefault(kp, []).append((aid, nom, info_bd[2], info_bd[3], lien))

    def _cliquer_jamais(self):
        self._annuler_autosave()
        nom = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        lien = self.lien_profil or (nettoyer_lien_profil(self.artiste_bd[4]) if self.artiste_bd and self.artiste_bd[4] else "")
        info_bd = self.artiste_bd
        if not nom and not lien and not info_bd:
            msg = "⚠️ Aucun artiste sélectionné"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#b45309")
            return

        cles_videos_cibles = set()
        if self.video_active_url:
            cles_videos_cibles.add(cle_lien_contenu(self.video_active_url))
        if self.video_active_url_reel:
            cles_videos_cibles.add(cle_lien_contenu(self.video_active_url_reel))
        for _, u_v in (self.videos + self.videos_existantes_bloc):
            if u_v:
                cles_videos_cibles.add(cle_lien_contenu(u_v))
        cles_videos_cibles.discard("")
        tab_act_cible = self.video_active_tab_id
        reel_tab_cible = self.video_active_reel_tab_id

        ok, _, aid, nom_eff, lien_eff, msg = self._mettre_artiste_jamais_bd(nom, lien, info_bd=info_bd)
        if not ok:
            self._afficher_vue_attente(msg, coul_extra="#fca5a5")
            self._afficher_toast(msg, bg="#b91c1c")
            return
        self._retirer_corbeille_pour(tab_id=reel_tab_cible or tab_act_cible, url=self.video_active_url_reel or self.video_active_url)
        self._retirer_corbeille_pour(tab_id=tab_act_cible, url=lien_eff or lien)

        supprimes = 0
        for _ in range(5):
            b = self._trouver_bloc_dans_fichier(nom=nom_eff or nom or None, lien=lien_eff or lien or None, info_bd=(aid, nom_eff, "", 0, lien_eff))
            if not b:
                break
            for _, u_b in b.get("videos", []):
                if u_b:
                    cles_videos_cibles.add(cle_lien_contenu(u_b))
            if not self._supprimer_bloc_fichier_par_idx(b["idx"]):
                break
            supprimes += 1
        cles_videos_cibles.discard("")

        fermer_tab = False
        kp_cible = cle_lien_profil(lien_eff or lien)
        with self._lock_cmd:
            tab_vis, url_vis = self.onglet_visible_tab_id, self.onglet_visible_url
            kp_vis = cle_lien_profil(url_vis) if url_vis else None
            cle_vis = cle_lien_contenu(url_vis) if (url_vis and est_lien_video(url_vis)) else ""
            est_meme_profil = bool(kp_cible and kp_vis and kp_cible == kp_vis)
            est_meme_reel = bool(cle_vis and cle_vis in cles_videos_cibles)
            est_meme_tab = bool(tab_vis and tab_vis in {t for t in (tab_act_cible, reel_tab_cible) if t})
            if tab_vis and (est_meme_profil or est_meme_reel or est_meme_tab):
                self.tabs_a_fermer.add(tab_vis)
                self.onglet_visible_tab_id = self.onglet_visible_url = ""
                self.tabs_profils.pop(tab_vis, None)
                self.tabs_reels.pop(tab_vis, None)
                fermer_tab = True

        self._reset_etat_actif_memoire()
        self._revenir_langue_defaut_si_auto()
        self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
        details = ([f"retiré de {self.fichier_sortie}"] if supprimes else []) + (["onglet fermé"] if fermer_tab else [])
        msg_final = msg + (f" ({', '.join(details)})" if details else "")
        print(f"🚫 [JAMAIS] {msg_final} [id={aid}]")
        self._afficher_vue_attente(msg_final, coul_extra="#fca5a5")
        self._afficher_toast(msg_final, bg="#991b1b")

    def _afficher_toast(self, message, bg="#15803d", fg="#ffffff", duree_ms=2500):
        try:
            if self._toast_timer is not None:
                try:
                    self.root.after_cancel(self._toast_timer)
                except Exception:
                    pass
                self._toast_timer = None
            if self._toast_win is not None:
                try:
                    self._toast_win.destroy()
                except Exception:
                    pass
                self._toast_win = None
            self.root.update_idletasks()
            tw = tk.Toplevel(self.root)
            tw.withdraw()
            tw.overrideredirect(True)
            tw.configure(bg=bg)
            tk.Label(tw, text=message, bg=bg, fg=fg, font=("Segoe UI", 10, "bold"), padx=14, pady=8, wraplength=LARGEUR_POPUP - 20, justify="left").pack()
            tw.update_idletasks()
            tw_w, tw_h = tw.winfo_reqwidth(), tw.winfo_reqheight()
            rx, ry, rw = self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width() or LARGEUR_POPUP
            tx, ty = max(10, rx + rw - tw_w), max(10, ry - tw_h - 8)
            tw.geometry(f"{tw_w}x{tw_h}+{tx}+{ty}")
            tw_hwnd = obtenir_hwnd_fenetre(tw)
            if tw_hwnd:
                ex = _user32.GetWindowLongW(tw_hwnd, GWL_EXSTYLE)
                _user32.SetWindowLongW(tw_hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
                tw.deiconify()
                _user32.SetWindowPos(tw_hwnd, HWND_TOPMOST, tx, ty, tw_w, tw_h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            else:
                tw.attributes("-topmost", True)
                tw.deiconify()
            self._toast_win = tw

            def fermer():
                try:
                    if self._toast_win is tw:
                        self._toast_win = self._toast_timer = None
                    tw.destroy()
                except Exception:
                    pass

            self._toast_timer = self.root.after(duree_ms, fermer)
        except Exception:
            pass
            


    def _demarrer_serveur_visites(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def _json_raw(self, code, raw):
                try:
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

            def _json(self, code, payload):
                self._json_raw(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

            def do_OPTIONS(self):
                self._json(200, {"ok": True})

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/ping":
                    app._marquer_signal_tm()
                    self._json(200, {"ok": True, "actif": app.aspiration_active, "fichier": app.fichier_sortie})
                    return
                if parsed.path == "/liens_existants":
                    app._marquer_signal_tm()
                    qs = parse_qs(parsed.query)
                    try:
                        v_client = int((qs.get("v") or ["-1"])[0])
                    except ValueError:
                        v_client = -1
                    with app._lock_cmd:
                        if v_client == app._version_liens:
                            self._json(200, {"ok": True, "bloquer": BLOQUER_VIDEO_EXISTANTE == 1, "version": app._version_liens, "inchange": True})
                            return
                        raw = app._cache_liens_bytes
                    self._json_raw(200, raw)
                    return
                if parsed.path == "/cmd":
                    app._marquer_signal_tm()
                    qs = parse_qs(parsed.query)
                    tab_id = nettoyer_texte_clipboard((qs.get("tab_id") or [""])[0])
                    url = nettoyer_texte_clipboard((qs.get("url") or [""])[0])
                    focus = (qs.get("focus") or ["0"])[0] == "1"
                    fermer = demander_restaurer = False
                    with app._lock_cmd:
                        if tab_id and tab_id in app.tabs_a_fermer:
                            app.tabs_a_fermer.discard(tab_id)
                            if app.onglet_visible_tab_id == tab_id:
                                app.onglet_visible_tab_id = app.onglet_visible_url = ""
                            fermer = True
                        elif tab_id and focus:
                            change_tab = (tab_id != app.onglet_visible_tab_id) or (url != app.onglet_visible_url)
                            app.onglet_visible_tab_id = tab_id
                            app.onglet_visible_url = url
                            app.onglet_visible_ts = time.monotonic()
                            if change_tab and app.aspiration_active and RESTAURER_SI_RETOUR_ONGLET == 1:
                                demander_restaurer = True
                    if demander_restaurer and app._a_candidat_retour_reel(tab_id=tab_id, url=url):
                        cle_cmd = f"{tab_id}|{cle_lien_contenu(url)}"
                        now_m = time.monotonic()
                        with app._lock_cmd:
                            if (now_m - app._dernier_cmd_restore.get(cle_cmd, 0.0)) >= 0.7:
                                app._dernier_cmd_restore[cle_cmd] = now_m
                                if len(app._dernier_cmd_restore) > 60:
                                    app._dernier_cmd_restore = {k: v for k, v in app._dernier_cmd_restore.items() if (now_m - v) < 10.0}
                                app.queue_events.put(("restaurer", {"tab_id": tab_id, "url": url, "source": "cmd"}, None, None))
                    self._json(200, {"ok": True, "fermer_onglet": fermer})
                    return
                self._json(404, {"ok": False})

            def _enfiler(self, kind, data):
                ev, res = threading.Event(), {}
                app.queue_events.put((kind, data, ev, res))
                if ev.wait(timeout=1.5):
                    self._json(200, res)
                else:
                    self._json(200, {"ok": True, "en_attente": True})

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(n).decode("utf-8", errors="replace") or "{}")
                except Exception:
                    self._json(400, {"ok": False})
                    return
                if self.path.startswith("/visite"):
                    app._marquer_signal_tm()
                    url = nettoyer_texte_clipboard(str(data.get("url", "")))
                    if not url or not url.lower().startswith("http"):
                        self._json(400, {"ok": False})
                        return
                    self._enfiler("visite", {"nom": nettoyer_texte_clipboard(str(data.get("nom", ""))), "url": url, "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", "")))})
                elif self.path.startswith("/video"):
                    src = nettoyer_texte_clipboard(str(data.get("source", ""))) or "clic"
                    if src == "ext":
                        app._marquer_signal_ext()
                    else:
                        app._marquer_signal_tm()
                    url = nettoyer_texte_clipboard(str(data.get("url", "")))
                    if not url or not est_lien_video(url):
                        self._json(400, {"ok": False})
                        return
                    print(f"{'⚡ [CLIC EXT]' if src == 'ext' else '🎬 [CLIC]'} {raccourcir(url, 60)}")
                    self._enfiler("video", {
                        "url": url,
                        "nom": nettoyer_texte_clipboard(str(data.get("nom", ""))),
                        "profil_url": nettoyer_texte_clipboard(str(data.get("profil_url", ""))),
                        "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", ""))),
                        "forcer": bool(data.get("forcer", False)),
                        "source": src,
                    })
                elif self.path.startswith("/onglet"):
                    app._marquer_signal_tm()
                    self._enfiler("onglet", {"url": nettoyer_texte_clipboard(str(data.get("url", ""))), "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", "")))})
                elif self.path.startswith("/quitte"):
                    app._marquer_signal_tm()
                    time.sleep(0.25)
                    self._enfiler("quitte", {"url": nettoyer_texte_clipboard(str(data.get("url", ""))), "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", "")))})
                else:
                    self._json(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_AUTO_VISITE), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur actif sur http://127.0.0.1:{PORT_AUTO_VISITE} (/visite, /video, /onglet, /quitte, /cmd, /liens_existants)")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_AUTO_VISITE} occupé ({e}).")

    def _traiter_queue_events(self):
        while not self.queue_events.empty():
            try:
                kind, data, ev, res = self.queue_events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "visite":
                    res.update(self._enregistrer_visite_auto(data["nom"], data["url"], tab_id=data.get("tab_id", "")))
                elif kind == "video":
                    res.update(self._enregistrer_video_auto(
                        data["url"],
                        nom=data["nom"],
                        profil_url=data["profil_url"],
                        tab_id=data["tab_id"],
                        forcer=data.get("forcer", False),
                        source=data.get("source", "clic"),
                    ))
                elif kind == "onglet":
                    res.update(self._traiter_changement_onglet(url=data["url"], tab_id=data["tab_id"]))
                elif kind == "quitte":
                    res.update(self._traiter_quitte_onglet(url=data["url"], tab_id=data["tab_id"]))
                elif kind == "restaurer":
                    self._tenter_restaurer_corbeille(tab_id=data.get("tab_id", ""), url=data.get("url", ""), source=data.get("source", "cmd"), autoriser_retry=True)
            except Exception as e:
                print(f"⚠️ Erreur ({kind}) : {e}")
                if res is not None:
                    res.update({"ok": False})
            finally:
                if ev is not None:
                    ev.set()

    def _preparer_bascule_pour_restauration(self, nom="", lien="", info_bd=None, cle_cible=""):
        if self.video_active_url and (not self.video_active_code or self.video_remplacement_en_attente):
            if cle_lien_contenu(self.video_active_url) != cle_cible:
                self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        elif self.videos and (self.artiste_nom or self.lien_profil):
            if not self._blocs_correspondent({"nom": nom, "lien": lien}, nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd):
                self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=False)

    def _synchroniser_langue_avec_fichier_sortie(self):
        if not self.mode_tri_langues:
            return
        lg = self._langue_depuis_fichier(self.fichier_sortie)
        if lg:
            self.langue_active = lg
            self.banque_codes = self._obtenir_banque_codes(lg)

    def _tenter_restaurer_corbeille(self, tab_id="", url="", source="onglet", autoriser_retry=True):
        if not self.aspiration_active or RESTAURER_SI_RETOUR_ONGLET != 1:
            return {"restaure": False, "deja_bd": False, "message": ""}

        cle_v = cle_lien_contenu(url) if url and est_lien_video(url) else ""
        cle_evenement = f"{tab_id}|{cle_v}" if (tab_id or cle_v) else ""

        # 1) Déjà dans bm.db -> NE restaure PAS, signale seulement !
        if cle_v and VERIFIER_LIEN_BD == 1 and cle_v in self.liens_contenus:
            cid, cf, cn, cp = self.liens_contenus[cle_v]
            self._retirer_corbeille_pour(tab_id=tab_id, url=url)
            if source == "onglet" or cle_evenement != self._dernier_reel_traite_key:
                self._dernier_reel_traite_key = cle_evenement
                msg_bd = f"🚫 Déjà en BD ({cp}, {cf} - {raccourcir(cn, 22)}) — non restaurée"
                print(f"🚫 [RETOUR REEL BD] {msg_bd}")
                self._afficher_toast(msg_bd, bg="#991b1b")
                return {"restaure": False, "deja_bd": True, "message": msg_bd}
            return {"restaure": False, "deja_bd": True, "message": ""}

        if cle_v and self.video_active_url and cle_v in (cle_lien_contenu(self.video_active_url), cle_lien_contenu(self.video_active_url_reel)):
            if tab_id:
                self._sauver_tab_reel(tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)
            return {"restaure": False, "deja_bd": False, "message": ""}

        # 2) Déjà dans un fichier rafale r *.txt -> restaure vidéo + artiste + signale !
        trouve_raf = chercher_video_dans_rafales(cle_v, self.fichier_sortie) if cle_v else None
        if trouve_raf:
            fg_exe, _ = infos_fenetre_active()
            if fg_exe not in NAVIGATEURS_LOW:
                if autoriser_retry:
                    self.root.after(220, lambda t=tab_id, u=url, s=source: self._tenter_restaurer_corbeille(tab_id=t, url=u, source=s + "+retry", autoriser_retry=False))
                else:
                    self._log_restore_ignore(f"fenêtre active = {fg_exe or 'inconnue'} (rafale)")
                return {"restaure": False, "deja_bd": False, "message": ""}

            nom_f = trouve_raf["fichier"]
            bloc_raf = trouve_raf["bloc"]
            code_ex, url_ex = trouve_raf["code"], trouve_raf["url"]
            nom_b, lien_b = bloc_raf["nom"], bloc_raf["lien"]
            info_bd = (self._trouver_artiste_par_profil(lien_b) if lien_b else None) or (self._trouver_artiste_par_nom(nom_b) if nom_b else None)

            self._retirer_corbeille_pour(tab_id=tab_id, url=url_ex)
            self._preparer_bascule_pour_restauration(nom=nom_b, lien=lien_b, info_bd=info_bd, cle_cible=cle_v)

            if nom_f.lower() != os.path.basename(self.fichier_sortie).lower():
                self.fichier_sortie = nom_f
                self._synchroniser_langue_avec_fichier_sortie()
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self._rafraichir_liens_rafales(en_arriere_plan=True)

            bloc_act = self._trouver_bloc_dans_fichier(nom=nom_b or None, lien=lien_b or None, info_bd=info_bd, chemin=nom_f) or bloc_raf
            self._attacher_bloc_fichier(bloc_act, info_bd=info_bd)
            self.video_active_url, self.video_active_url_reel, self.video_active_code = url_ex, url, code_ex
            self.video_active_dans_transit = False
            self.video_active_num = max(1, len(self.videos_existantes_bloc))
            self.video_active_tab_id = self.video_active_reel_tab_id = tab_id
            self.video_active_source = "rafale"
            self.video_active_ts = time.monotonic()
            self.video_remplacement_en_attente = False
            self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
            etat_txt = f"code : '{code_ex}'" if code_ex else "sans code"
            self.video_active_conflit = f"⚠️ DÉJÀ DANS {nom_f} ({etat_txt})"
            self._sauver_tab_reel(tab_id, self.artiste_nom or nom_b, self.lien_profil or lien_b, self.artiste_bd, url_ex, self.fichier_sortie)
            self._dernier_reel_traite_key = cle_evenement

            nom_aff = raccourcir(self.artiste_nom or self.lien_profil or "artiste", 22)
            msg_r = f"⚠️ Déjà dans {nom_f} ({etat_txt}) — {nom_aff} restauré !"
            print(f"♻️ [RESTAURÉ RAFALE] {msg_r} (source={source})")
            if not code_ex:
                self._sauvegarder_fenetre_precedente()
            self._afficher_vue_attente(msg_r, coul_extra="#fde047", focus_code=(not bool(code_ex)))
            self._afficher_toast(msg_r, bg="#b45309" if code_ex else "#0f766e")
            return {"restaure": True, "deja_bd": False, "deja_present": True, "message": msg_r}

        # 3) Déjà dans aspirateur.txt (transit) -> restaure + signale !
        if cle_v:
            idx_tr = next((i for i in range(len(self.videos_transit) - 1, -1, -1) if cle_lien_contenu(self.videos_transit[i][1]) == cle_v), None)
            if idx_tr is not None:
                fg_exe, _ = infos_fenetre_active()
                if fg_exe not in NAVIGATEURS_LOW:
                    if autoriser_retry:
                        self.root.after(220, lambda t=tab_id, u=url, s=source: self._tenter_restaurer_corbeille(tab_id=t, url=u, source=s + "+retry", autoriser_retry=False))
                    return {"restaure": False, "deja_bd": False, "message": ""}
                code_tr, url_tr = self.videos_transit[idx_tr]
                self._retirer_corbeille_pour(tab_id=tab_id, url=url_tr)
                self._preparer_bascule_pour_restauration(cle_cible=cle_v)
                self.artiste_nom = self.artiste_bd = None
                self.lien_profil = ""
                self.video_active_url, self.video_active_url_reel = url_tr, url
                self.video_active_code = (code_tr or "").strip()
                self.video_active_dans_transit = True
                self.video_active_num = idx_tr + 1
                self.video_active_tab_id = self.video_active_reel_tab_id = tab_id
                self.video_active_source = "transit"
                self.video_active_ts = time.monotonic()
                self.video_active_conflit = f"⚠️ DÉJÀ DANS {FICHIER_TRANSIT} ({'code : ' + code_tr if code_tr else 'sans code'})"
                self._dernier_reel_traite_key = cle_evenement
                msg_r = f"⚠️ Déjà dans {FICHIER_TRANSIT} — vidéo restaurée !"
                print(f"♻️ [RESTAURÉ TRANSIT] {msg_r} (source={source})")
                if not code_tr:
                    self._sauvegarder_fenetre_precedente()
                self._afficher_vue_attente(msg_r, coul_extra="#fde047", focus_code=(not bool(code_tr)))
                self._afficher_toast(msg_r, bg="#b45309")
                return {"restaure": True, "deja_bd": False, "deja_present": True, "message": msg_r}

        # 4) Snapshot dans aspirateur-memoire.json -> restaure artiste + vidéo !
        snap = self._trouver_snapshot_corbeille(tab_id=tab_id, url=url, min_age_sec=0.3)
        if not snap:
            if est_lien_video(url) and self.corbeille_videos_sans_code:
                self._log_restore_ignore(f"aucun snapshot pour tab={tab_id[:8] or '-'} url={raccourcir(url, 42)}")
            return {"restaure": False, "deja_bd": False, "message": ""}

        fg_exe, _ = infos_fenetre_active()
        if fg_exe not in NAVIGATEURS_LOW:
            if autoriser_retry:
                self.root.after(220, lambda t=tab_id, u=url, s=source: self._tenter_restaurer_corbeille(tab_id=t, url=u, source=s + "+retry", autoriser_retry=False))
            else:
                self._log_restore_ignore(f"fenêtre active = {fg_exe or 'inconnue'} (pas navigateur)")
            return {"restaure": False, "deja_bd": False, "message": ""}

        cle_snap = snap.get("cle_video", "")
        self._preparer_bascule_pour_restauration(nom=snap.get("nom", ""), lien=snap.get("lien", ""), info_bd=snap.get("info_bd"), cle_cible=cle_snap)
        with self._lock_corbeille:
            self.corbeille_videos_sans_code = [s for s in self.corbeille_videos_sans_code if s is not snap]
            self._sauver_memoire_disque()

        if snap.get("fichier_sortie") and snap["fichier_sortie"].lower() != self.fichier_sortie.lower():
            self.fichier_sortie = snap["fichier_sortie"]
            self._synchroniser_langue_avec_fichier_sortie()
            self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
            self._rafraichir_liens_rafales(en_arriere_plan=True)

        nom_aff = raccourcir(snap.get("nom") or snap.get("lien") or "transit", 24)
        self.var_pv.set(snap.get("pv", 0))
        self.var_pp.set(snap.get("pp", 0))

        if snap.get("est_remplacement"):
            bloc = self._trouver_bloc_dans_fichier(nom=snap.get("nom") or None, lien=snap.get("lien") or None, info_bd=snap.get("info_bd"))
            if bloc:
                self._attacher_bloc_fichier(bloc, info_bd=snap.get("info_bd"))
            else:
                self.artiste_nom, self.lien_profil, self.artiste_bd = snap.get("nom", ""), snap.get("lien", ""), snap.get("info_bd")
            self.video_remplacement_en_attente = True
            self.video_remplacer_ancien_url, self.video_remplacer_ancien_code = snap.get("ancien_url", ""), snap.get("ancien_code", "")
            self.video_active_url = snap["video_url"]
            self.video_active_url_reel = snap.get("video_url_reel", "") or (url if est_lien_video(url) else "")
            self.video_active_code = ""
            self.video_active_conflit = snap.get("conflit")
            self.video_active_num = 1
            self.video_active_tab_id = snap.get("tab_id", "") or tab_id
            self.video_active_reel_tab_id = tab_id if est_lien_video(url) else snap.get("reel_tab_id", "")
            self.video_active_source = "memoire"
            self.video_active_ts = time.monotonic()
            self.video_active_dans_transit = snap.get("dans_transit", False)
            self._sauver_tab_profil(self.video_active_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd)
            if self.video_active_reel_tab_id:
                self._sauver_tab_reel(self.video_active_reel_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)
            self._dernier_reel_traite_key = cle_evenement
            msg_r = f"♻️ Restaurée : remplacer '{raccourcir(self.video_remplacer_ancien_code, 14)}' ?"
            print(f"♻️ [RESTAURÉ] {nom_aff} | {raccourcir(snap['video_url'], 50)} (source={source}, remplacement)")
            self._sauvegarder_fenetre_precedente()
            self._afficher_vue_attente(msg_r, coul_extra="#86efac", focus_code=True)
            self._afficher_toast(msg_r, bg="#0f766e")
            return {"restaure": True, "deja_bd": False, "message": msg_r}

        if snap.get("dans_transit"):
            self.artiste_nom = self.artiste_bd = None
            self.lien_profil = ""
            if not any(cle_lien_contenu(v[1]) == cle_snap for v in self.videos_transit):
                self.videos_transit.append(("", snap["video_url"]))
                ajouter_video_transit("", snap["video_url"], FICHIER_TRANSIT)
                self._reconstruire_cache_liens()
            self.video_active_dans_transit = True
        else:
            bloc = self._trouver_bloc_dans_fichier(nom=snap.get("nom") or None, lien=snap.get("lien") or None, info_bd=snap.get("info_bd"))
            if bloc:
                self._attacher_bloc_fichier(bloc, info_bd=snap.get("info_bd"))
            else:
                self.artiste_nom, self.lien_profil, self.artiste_bd = snap.get("nom", ""), snap.get("lien", ""), snap.get("info_bd")
                self.nom_auto_bd = False
                self.videos, self.videos_existantes_bloc = [], []
                self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
                self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
            self.var_pv.set(snap.get("pv", 0))
            self.var_pp.set(snap.get("pp", 0))
            if not any(cle_lien_contenu(v[1]) == cle_snap for v in (self.videos_existantes_bloc + self.videos)):
                self._ecrire_video_disque("", snap["video_url"])
                if self.bloc_cible_idx is None:
                    bc = self._trouver_bloc_dans_fichier(nom=self.artiste_nom or None, lien=self.lien_profil or None, info_bd=self.artiste_bd)
                    if bc:
                        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bc["idx"], bc["nom"], bc["lien"]
            self.video_active_dans_transit = False

        self.video_active_url = snap["video_url"]
        self.video_active_url_reel = snap.get("video_url_reel", "") or (url if est_lien_video(url) else "")
        self.video_active_code = ""
        self.video_active_conflit = snap.get("conflit")
        self.video_active_num = snap.get("video_num", 1)
        self.video_active_tab_id = snap.get("tab_id", "") or tab_id
        self.video_active_reel_tab_id = tab_id if est_lien_video(url) else snap.get("reel_tab_id", "")
        self.video_active_source = "memoire"
        self.video_active_ts = time.monotonic()
        self.video_remplacement_en_attente = False
        self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
        self._sauver_tab_profil(self.video_active_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd)
        if self.video_active_reel_tab_id:
            self._sauver_tab_reel(self.video_active_reel_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)
        self._dernier_reel_traite_key = cle_evenement

        msg_r = f"♻️ Restaurée : {nom_aff} — tape le code !"
        print(f"♻️ [RESTAURÉ] {nom_aff} | {raccourcir(snap['video_url'], 50)} (source={source})")
        self._sauvegarder_fenetre_precedente()
        self._afficher_vue_attente(msg_r, coul_extra="#86efac", focus_code=True)
        self._afficher_toast(msg_r, bg="#0f766e")
        return {"restaure": True, "deja_bd": False, "message": msg_r}

    def _lire_fichier_lignes_raw(self, chemin):
        if not os.path.isfile(chemin):
            return None
        with open(chemin, "rb") as fb:
            raw = fb.read()
        a_bom = raw.startswith(b"\xef\xbb\xbf")
        brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
        return a_bom, ("\r\n" if "\r\n" in brut else "\n"), brut.replace("\r\n", "\n").split("\n")

    def _ecrire_fichier_lignes_atomique(self, chemin, a_bom, nl, lignes):
        data = (b"\xef\xbb\xbf" if a_bom else b"") + nl.join(lignes).encode("utf-8")
        tmp = chemin + ".tmp"
        with open(tmp, "wb") as ft:
            ft.write(data)
            ft.flush()
        os.replace(tmp, chemin)

    def _supprimer_bloc_fichier_par_idx(self, bloc_idx, chemin=None):
        cible = chemin or self.fichier_sortie
        if not os.path.isfile(cible):
            return False
        try:
            with open(cible, "rb") as fb:
                raw = fb.read()
            a_bom = raw.startswith(b"\xef\xbb\xbf")
            brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
            nl = "\r\n" if "\r\n" in brut else "\n"
            texte = brut.replace("\r\n", "\n")
            matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
            if not (0 <= bloc_idx < len(matches)):
                return False
            debut = matches[bloc_idx].start()
            fin = matches[bloc_idx + 1].start() if (bloc_idx + 1) < len(matches) else len(texte)
            nouveau = texte[:debut] + texte[fin:]
            nouveau = ((nouveau.rstrip("\n") + "\n") if nouveau.strip() else "") if fin == len(texte) else re.sub(r"\n{4,}", "\n\n\n", nouveau)
            data = (b"\xef\xbb\xbf" if a_bom else b"") + nouveau.replace("\n", nl).encode("utf-8")
            tmp = cible + ".tmp"
            with open(tmp, "wb") as ft:
                ft.write(data)
                ft.flush()
            os.replace(tmp, cible)
            if os.path.basename(cible).lower() == os.path.basename(self.fichier_sortie).lower():
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
            self._rafraichir_liens_rafales(en_arriere_plan=True)
            return True
        except Exception as e:
            print(f"⚠️ Erreur suppression bloc : {e}")
            return False

    def _supprimer_videos_sans_code_du_bloc(self, bloc_idx, urls_sans_code, chemin=None):
        cible = chemin or self.fichier_sortie
        cles = {cle_lien_contenu(u) for u in urls_sans_code if u}
        if not cles or not os.path.isfile(cible):
            return 0
        try:
            with open(cible, "rb") as fb:
                raw = fb.read()
            a_bom = raw.startswith(b"\xef\xbb\xbf")
            brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
            nl = "\r\n" if "\r\n" in brut else "\n"
            texte = brut.replace("\r\n", "\n")
            matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
            if not (0 <= bloc_idx < len(matches)):
                return 0
            debut = matches[bloc_idx].start()
            fin = matches[bloc_idx + 1].start() if (bloc_idx + 1) < len(matches) else len(texte)
            lignes = texte[debut:fin].split("\n")
            nb_suppr, i = 0, len(lignes) - 1
            while i >= 0:
                l = lignes[i].strip()
                if l and l.lower().startswith("http") and cle_lien_contenu(l) in cles:
                    if i == 0 or lignes[i - 1].strip() == "" or lignes[i - 1].strip().lower().startswith("http"):
                        del lignes[i]
                        if i > 0 and lignes[i - 1].strip() == "" and (i >= len(lignes) or lignes[i].strip() == ""):
                            del lignes[i - 1]
                            i -= 1
                        nb_suppr += 1
                i -= 1
            if nb_suppr == 0:
                return 0
            data = (b"\xef\xbb\xbf" if a_bom else b"") + (texte[:debut] + "\n".join(lignes) + texte[fin:]).replace("\n", nl).encode("utf-8")
            tmp = cible + ".tmp"
            with open(tmp, "wb") as ft:
                ft.write(data)
                ft.flush()
            os.replace(tmp, cible)
            if os.path.basename(cible).lower() == os.path.basename(self.fichier_sortie).lower():
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
            self._rafraichir_liens_rafales(en_arriere_plan=True)
            return nb_suppr
        except Exception as e:
            print(f"⚠️ Erreur suppression vidéos sans code : {e}")
            return 0

    def _analyser_et_nettoyer_bloc(self, nom="", lien="", info_bd=None, autoriser_nettoyage=True, chemin=None):
        fichier_eff = chemin or self.fichier_sortie
        meme_fichier = os.path.basename(fichier_eff).lower() == os.path.basename(self.fichier_sortie).lower()
        res = {"trouve": False, "supprime_bloc": False, "supprimes_sans_code": 0, "nb_avec_code": 0, "fermer_onglet": False, "message": ""}
        if not nom and not lien and not info_bd:
            return res
        bloc = self._trouver_bloc_dans_fichier(nom=nom or None, lien=lien or None, info_bd=info_bd, chemin=fichier_eff)
        if not bloc:
            return res
        res["trouve"] = True
        avec_code = [(c, u) for c, u in bloc["videos"] if (c or "").strip()]
        sans_code = [(c, u) for c, u in bloc["videos"] if not (c or "").strip()]
        res["nb_avec_code"] = len(avec_code)
        nom_aff = raccourcir(bloc["nom"] or nom or lien, 24)
        est_actif = meme_fichier and self._blocs_correspondent(bloc, nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)

        if autoriser_nettoyage and AUTO_NETTOYER_QUAND_QUITTE == 1:
            if len(avec_code) == 0:
                if est_actif and self.video_active_url and not self.video_active_code:
                    self._sauver_snapshot_corbeille()
                if self._supprimer_bloc_fichier_par_idx(bloc["idx"], chemin=fichier_eff):
                    res["supprime_bloc"], res["supprimes_sans_code"] = True, len(sans_code)
                    res["message"] = f"🗑️ Artiste supprimé ({'vidéo sans code' if sans_code else 'aucune vidéo'}) : {nom_aff}"
                    print(f"🗑️ [QUITTE] {res['message']}")
                    if est_actif:
                        self._reset_etat_actif_memoire()
                    return res
            elif sans_code:
                if est_actif and self.video_active_url and not self.video_active_code:
                    self._sauver_snapshot_corbeille()
                nb_s = self._supprimer_videos_sans_code_du_bloc(bloc["idx"], [u for _, u in sans_code], chemin=fichier_eff)
                if nb_s > 0:
                    res["supprimes_sans_code"] = nb_s
                    res["message"] = f"🧹 {nb_s} vidéo(s) sans code retirée(s) ({nom_aff} gardé)"
                    print(f"🧹 [QUITTE] {res['message']}")
                    if est_actif:
                        cles_s = {cle_lien_contenu(u) for _, u in sans_code}
                        self.videos_existantes_bloc = [v for v in self.videos_existantes_bloc if cle_lien_contenu(v[1]) not in cles_s]
                        if self.video_active_url and not self.video_active_code and not self.video_remplacement_en_attente and cle_lien_contenu(self.video_active_url) in cles_s:
                            self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                            self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
                            self.video_active_conflit, self.video_active_ts = None, 0.0

        seuil_fermer = 1 if une_seule_video == 1 else NB_VIDEOS_FERMER_ONGLET
        if AUTO_FERMER_ONGLET_COMPLET == 1 and len(avec_code) >= seuil_fermer:
            res["fermer_onglet"] = True
            print(f"🚪 [QUITTE] {nom_aff} ({os.path.basename(fichier_eff)}) a déjà {len(avec_code)} vidéo(s) -> fermeture auto de l'onglet !")
        return res

    def _reset_etat_actif_memoire(self):
        self._annuler_autosave()
        self._focus_token += 1
        self.artiste_nom, self.artiste_bd, self.nom_auto_bd, self.lien_profil = None, None, False, ""
        self.videos, self.videos_existantes_bloc = [], []
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
        self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
        self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
        self.video_remplacement_en_attente = False
        self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _video_codee_a_remplacer(self):
        if une_seule_video != 1:
            return None
        if self.artiste_nom or self.artiste_bd or self.lien_profil:
            for code, url in reversed(self.videos):
                if (code or "").strip():
                    return (code.strip(), url, False)
            for code, url in reversed(self.videos_existantes_bloc):
                if (code or "").strip():
                    return (code.strip(), url, False)
            return None
        for code, url in reversed(self.videos_transit):
            if (code or "").strip():
                return (code.strip(), url, True)
        return None

    def _remplacer_video_codee_sur_disque(self, ancien_url, ancien_code, nouveau_url, nouveau_code, dans_transit=False):
        cle_anc = cle_lien_contenu(ancien_url)
        if not cle_anc:
            return False
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                if cle_lien_contenu(self.videos_transit[idx][1]) == cle_anc:
                    self.videos_transit[idx] = (nouveau_code, nouveau_url)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
                    self._reconstruire_cache_liens()
                    return True
            return False
        if not os.path.isfile(self.fichier_sortie):
            return False
        try:
            with open(self.fichier_sortie, "rb") as fb:
                raw = fb.read()
            a_bom = raw.startswith(b"\xef\xbb\xbf")
            brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
            nl = "\r\n" if "\r\n" in brut else "\n"
            texte = brut.replace("\r\n", "\n")
            debut, fin = 0, len(texte)
            bloc_cible = self._localiser_bloc_cible()
            if bloc_cible:
                matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
                if 0 <= bloc_cible["idx"] < len(matches):
                    debut = matches[bloc_cible["idx"]].start()
                    fin = matches[bloc_cible["idx"] + 1].start() if (bloc_cible["idx"] + 1) < len(matches) else len(texte)
            lignes = texte[debut:fin].split("\n")
            for i in range(len(lignes) - 1, -1, -1):
                l = lignes[i].strip()
                if l and l.lower().startswith("http") and cle_lien_contenu(l) == cle_anc:
                    lignes[i] = nouveau_url
                    code_remplace = False
                    if ancien_code:
                        for j in range(i - 1, -1, -1):
                            lj = lignes[j].strip()
                            if not lj:
                                continue
                            if lj == ancien_code.strip():
                                lignes[j] = nouveau_code
                                code_remplace = True
                            break
                    if not code_remplace:
                        lignes.insert(i, nouveau_code)
                    nouveau = texte[:debut] + "\n".join(lignes) + texte[fin:]
                    data = (b"\xef\xbb\xbf" if a_bom else b"") + nouveau.replace("\n", nl).encode("utf-8")
                    tmp = self.fichier_sortie + ".tmp"
                    with open(tmp, "wb") as ft:
                        ft.write(data)
                        ft.flush()
                    os.replace(tmp, self.fichier_sortie)
                    self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                    self.liens_session.pop(cle_anc, None)
                    self._rafraichir_liens_rafales(en_arriere_plan=True)
                    return True
            return False
        except Exception as e:
            print(f"⚠️ Erreur remplacement vidéo : {e}")
            return False

    def _remplacer_lien_sans_code(self, ancien_url, nouveau_url, dans_transit=False):
        cle_anc = cle_lien_contenu(ancien_url)
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                if not self.videos_transit[idx][0] and cle_lien_contenu(self.videos_transit[idx][1]) == cle_anc:
                    self.videos_transit[idx] = ("", nouveau_url)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
                    self._reconstruire_cache_liens()
                    return True
            return False
        res = self._lire_fichier_lignes_raw(self.fichier_sortie)
        if res is None:
            return False
        a_bom, nl, lignes = res
        for i in range(len(lignes) - 1, -1, -1):
            l = lignes[i].strip()
            if l and l.lower().startswith("http") and cle_lien_contenu(l) == cle_anc:
                lignes[i] = nouveau_url
                self._ecrire_fichier_lignes_atomique(self.fichier_sortie, a_bom, nl, lignes)
                self._rafraichir_liens_rafales(en_arriere_plan=True)
                return True
        return False

    def _supprimer_lien_sans_code(self, url, dans_transit=False):
        cle_c = cle_lien_contenu(url)
        if not cle_c:
            return False
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                if not self.videos_transit[idx][0] and cle_lien_contenu(self.videos_transit[idx][1]) == cle_c:
                    self.videos_transit.pop(idx)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
                    self._reconstruire_cache_liens()
                    return True
            return False
        res = self._lire_fichier_lignes_raw(self.fichier_sortie)
        if res is None:
            return False
        a_bom, nl, lignes = res
        for i in range(len(lignes) - 1, -1, -1):
            l = lignes[i].strip()
            if l and l.lower().startswith("http") and cle_lien_contenu(l) == cle_c:
                del lignes[i]
                if i > 0 and lignes[i - 1].strip() == "" and (i >= len(lignes) or lignes[i].strip() == ""):
                    del lignes[i - 1]
                self._ecrire_fichier_lignes_atomique(self.fichier_sortie, a_bom, nl, lignes)
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self._rafraichir_liens_rafales(en_arriere_plan=True)
                return True
        return False

    def _ecrire_ou_remplacer_code(self, url, nouveau_code, ancien_code="", dans_transit=False):
        cle_c = cle_lien_contenu(url)
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                if cle_lien_contenu(self.videos_transit[idx][1]) == cle_c:
                    self.videos_transit[idx] = (nouveau_code, self.videos_transit[idx][1])
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
                    self._reconstruire_cache_liens()
                    return True
            self.videos_transit.append((nouveau_code, url))
            ajouter_video_transit(nouveau_code, url, FICHIER_TRANSIT)
            self._reconstruire_cache_liens()
            return True
        res = self._lire_fichier_lignes_raw(self.fichier_sortie)
        if res is None:
            return False
        a_bom, nl, lignes = res
        for i in range(len(lignes) - 1, -1, -1):
            l = lignes[i].strip()
            if l and l.lower().startswith("http") and cle_lien_contenu(l) == cle_c:
                if ancien_code and i > 0 and lignes[i - 1].strip() == ancien_code.strip():
                    lignes[i - 1] = nouveau_code
                else:
                    lignes.insert(i, nouveau_code)
                self._ecrire_fichier_lignes_atomique(self.fichier_sortie, a_bom, nl, lignes)
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self._rafraichir_liens_rafales(en_arriere_plan=True)
                return True
        return False

    def _annuler_autosave(self):
        if self._autosave_timer is not None:
            try:
                self.root.after_cancel(self._autosave_timer)
            except Exception:
                pass
            self._autosave_timer = None
        self._autosave_cb = None

    def _flush_autosave_si_pret(self):
        if self._autosave_cb is not None:
            cb = self._autosave_cb
            self._annuler_autosave()
            cb()

    def _nettoyer_video_active_sans_code(self, sauver_corbeille=True):
        self._annuler_autosave()
        if self.video_remplacement_en_attente:
            if sauver_corbeille:
                self._sauver_snapshot_corbeille()
            print(f"🛡️ Remplacement annulé — ancienne vidéo conservée : {self.video_remplacer_ancien_code}")
            self.video_remplacement_en_attente = False
            self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
            self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
            self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
            self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
            return False
        supprime = False
        if self.video_active_url and not self.video_active_code:
            if sauver_corbeille:
                self._sauver_snapshot_corbeille()
            supprime = self._supprimer_lien_sans_code(self.video_active_url, dans_transit=self.video_active_dans_transit)
            if supprime:
                print(f"🧹 Lien sans code supprimé : {raccourcir(self.video_active_url, 55)}")
        self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
        self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
        self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
        return supprime

    def _traiter_quitte_onglet(self, url="", tab_id=""):
        if not self.aspiration_active:
            return {"ok": True, "fermer_onglet": False}
        fg_exe, _ = infos_fenetre_active()
        fg_hwnd = _user32.GetForegroundWindow()
        if not fg_hwnd or _user32.IsIconic(fg_hwnd) or fg_exe not in NAVIGATEURS_LOW:
            print(f"🛡️ [QUITTE IGNORÉ] Fenêtre active : {fg_exe or 'inconnue'} (pas un autre onglet)")
            return {"ok": True, "fermer_onglet": False}

        info_tab = self.tabs_profils.get(tab_id) if tab_id else None
        info_reel = self.tabs_reels.get(tab_id) if tab_id else None
        est_onglet_reel, fichier_cible, hwnd_attendu = False, self.fichier_sortie, None
        if info_tab:
            nom, lien, info_bd, hwnd_attendu = info_tab.get("nom", ""), info_tab.get("lien", ""), info_tab.get("info_bd"), info_tab.get("hwnd")
        elif info_reel:
            est_onglet_reel = True
            nom, lien, info_bd = info_reel.get("nom", ""), info_reel.get("lien", ""), info_reel.get("info_bd")
            fichier_cible, hwnd_attendu = info_reel.get("fichier_sortie") or self.fichier_sortie, info_reel.get("hwnd")
        elif url and cle_lien_profil(url):
            lien = nettoyer_lien_profil(url)
            info_bd = self._trouver_artiste_par_profil(lien)
            nom = info_bd[1] if info_bd else ""
        elif url and est_lien_video(url):
            trouve_raf = chercher_video_dans_rafales(cle_lien_contenu(url), self.fichier_sortie)
            if not trouve_raf:
                return {"ok": True, "fermer_onglet": False}
            est_onglet_reel = True
            fichier_cible, bloc_raf = trouve_raf["fichier"], trouve_raf["bloc"]
            nom, lien = bloc_raf["nom"], bloc_raf["lien"]
            info_bd = (self._trouver_artiste_par_profil(lien) if lien else None) or (self._trouver_artiste_par_nom(nom) if nom else None)
        else:
            return {"ok": True, "fermer_onglet": False}

        if hwnd_attendu and fg_hwnd != hwnd_attendu:
            print("🛡️ [QUITTE IGNORÉ] Autre fenêtre Chrome active")
            return {"ok": True, "fermer_onglet": False}

        with self._lock_cmd:
            if tab_id and self.onglet_visible_tab_id == tab_id:
                self.onglet_visible_tab_id = self.onglet_visible_url = ""

        self._flush_autosave_si_pret()
        if tab_id and self.video_active_tab_id == tab_id and self.video_active_url and (not self.video_active_code or self.video_remplacement_en_attente) and (time.monotonic() - self.video_active_ts) < 2.5:
            return {"ok": True, "fermer_onglet": False}
        if self.video_remplacement_en_attente and (not tab_id or tab_id in (self.video_active_tab_id, self.video_active_reel_tab_id)):
            self._nettoyer_video_active_sans_code(sauver_corbeille=True)

        res = self._analyser_et_nettoyer_bloc(nom=nom, lien=lien, info_bd=info_bd, autoriser_nettoyage=True, chemin=fichier_cible)
        if res["fermer_onglet"]:
            self.tabs_profils.pop(tab_id, None)
            self.tabs_reels.pop(tab_id, None)
            est_actif = (
                os.path.basename(fichier_cible).lower() == os.path.basename(self.fichier_sortie).lower()
                and self._blocs_correspondent({"nom": nom, "lien": lien}, nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
            )
            if est_actif and not self.video_remplacement_en_attente and not (self.video_active_url and not self.video_active_code):
                self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
                self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
                self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
            msg_f = f"🚪 {'Reel' if est_onglet_reel else 'Onglet'} fermé ({raccourcir(nom or lien, 20)} : {res['nb_avec_code']}v OK)"
            self._afficher_toast(msg_f, bg="#0f766e")
            if not (self.video_active_url and not self.video_active_code):
                self._afficher_vue_attente(msg_f, coul_extra="#86efac")
        elif res["message"]:
            self._afficher_toast(res["message"], bg="#b45309" if res["supprime_bloc"] else "#52525b")
            if not (self.video_active_url and not self.video_active_code):
                self._afficher_vue_attente(res["message"], coul_extra="#fde047")
        return {"ok": True, **res}

    def _traiter_changement_onglet(self, url="", tab_id=""):
        if tab_id:
            with self._lock_cmd:
                change = (tab_id != self.onglet_visible_tab_id) or (url != self.onglet_visible_url)
                self.onglet_visible_tab_id, self.onglet_visible_url, self.onglet_visible_ts = tab_id, url, time.monotonic()
            if change:
                self._dernier_reel_traite_key = ""
        if not self.aspiration_active:
            return {"ok": True, "supprime": False}
        self._flush_autosave_si_pret()
        self._lier_onglet_reel_si_nouveau(tab_id=tab_id, url=url)

        ret = self._tenter_restaurer_corbeille(tab_id=tab_id, url=url, source="onglet", autoriser_retry=True)
        if ret["deja_bd"]:
            return {"ok": True, "supprime": False, "restaure": False, "deja_bd": True, "message": ret["message"]}
        if ret["restaure"]:
            return {"ok": True, "supprime": False, "restaure": True, "deja_present": ret.get("deja_present", False), "message": ret["message"]}

        if not (self.video_active_url and (not self.video_active_code or self.video_remplacement_en_attente)):
            return {"ok": True, "supprime": False}
        if tab_id and (tab_id == self.video_active_tab_id or tab_id == self.video_active_reel_tab_id):
            return {"ok": True, "supprime": False}
        if url and cle_lien_contenu(url) in (cle_lien_contenu(self.video_active_url), cle_lien_contenu(self.video_active_url_reel)):
            return {"ok": True, "supprime": False}
        if url and est_lien_video(url) and (time.monotonic() - self.video_active_ts) < 2.5:
            return {"ok": True, "supprime": False}

        etait_remp = self.video_remplacement_en_attente
        supprime = self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        if etait_remp:
            msg = "🛡️ Ancienne vidéo conservée (pas de code saisi)"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#52525b")
            return {"ok": True, "supprime": False, "message": msg}
        if supprime:
            msg = "🧹 Lien sans code supprimé (nouvel onglet)"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#52525b")
            return {"ok": True, "supprime": True, "message": msg}
        return {"ok": True, "supprime": False}

    def _enregistrer_video_auto(self, url_recue, nom="", profil_url="", tab_id="", forcer=False, source="clic"):
        if not self.aspiration_active:
            return {"ok": True, "pause": True, "saved": False}

        cle_v = cle_lien_contenu(url_recue)
        if source != "ext" and self.video_active_url and cle_lien_contenu(self.video_active_url) == cle_v and self.video_active_source == "ext" and (time.monotonic() - self.video_active_ts) < 25.0:
            # Récupère immédiatement le vrai NOM / profil envoyé par Tampermonkey sans voler le focus !
            modifie_meta = False
            nom_tm = next((l.strip() for l in (nom or "").splitlines() if l.strip()), "")
            if nom_tm and not self.artiste_nom:
                self.artiste_nom = nom_tm
                self.nom_auto_bd = False
                self._ecrire_nom_si_besoin()
                modifie_meta = True
            if profil_url and not self.lien_profil:
                pp_tm = nettoyer_lien_profil(profil_url)
                if pp_tm:
                    self.lien_profil = pp_tm
                    self._ecrire_profil_si_besoin()
                    modifie_meta = True
            if modifie_meta:
                self._sauver_tab_profil(self.video_active_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd)
                if self.video_active_reel_tab_id:
                    self._sauver_tab_reel(self.video_active_reel_tab_id, self.artiste_nom or "", self.lien_profil or "", self.artiste_bd, self.video_active_url, self.fichier_sortie)
                self._maj_label_artiste_ui()
                print(f"👤 [NOM COMPLÉTÉ] {raccourcir(self.artiste_nom or self.lien_profil, 32)}")
            return {"ok": True, "saved": False, "deja_active": True, "nom_maj": modifie_meta}

        if BLOQUER_VIDEO_EXISTANTE == 1 and not forcer:
            est_annul_remp = self.video_remplacement_en_attente and cle_v == cle_lien_contenu(self.video_remplacer_ancien_url)
            est_active = self.video_active_url and cle_lien_contenu(self.video_active_url) == cle_v
            if not est_annul_remp and not est_active:
                src, raison = self._trouver_conflit_existant(cle_v)
                if src:
                    msg = f"🚫 Vidéo bloquée — déjà dans {raison}"
                    self._afficher_toast(msg, bg="#991b1b")
                    if not (self.video_active_url and not self.video_active_code):
                        self._afficher_vue_attente(msg, coul_extra="#fca5a5")
                    print(f"🚫 [BLOQUÉ] {msg} | {raccourcir(url_recue, 55)}")
                    return {"ok": True, "saved": False, "deja_present": True, "bloque": True, "message": msg}

        if profil_url:
            pp = nettoyer_lien_profil(profil_url)
            kp_clic = cle_lien_profil(pp)
            kp_actif = cle_lien_profil(self.lien_profil) if self.lien_profil else None
            if kp_clic and (not self.lien_profil or kp_clic != kp_actif):
                self._enregistrer_visite_auto(nom, pp, tab_id=tab_id, afficher_ui=False)
            elif tab_id and kp_clic:
                self._sauver_tab_profil(tab_id, nom or self.artiste_nom or "", pp, self.artiste_bd)
        return self._traiter_lien_video(url_recue, tab_id=tab_id, source=source, forcer=forcer)

    def _enregistrer_visite_auto(self, nom_recu, url_recue, tab_id="", afficher_ui=True):
        if tab_id:
            with self._lock_cmd:
                self.onglet_visible_tab_id, self.onglet_visible_url, self.onglet_visible_ts = tab_id, url_recue, time.monotonic()
        if not self.aspiration_active:
            return {"ok": True, "pause": True, "saved": False}

        if afficher_ui:
            ret = self._tenter_restaurer_corbeille(tab_id=tab_id, url=url_recue, source="visite", autoriser_retry=True)
            if ret["restaure"]:
                return {"ok": True, "saved": False, "restaure": True, "nom": self.artiste_nom or "", "message": ret["message"]}

        profil_propre = nettoyer_lien_profil(url_recue)
        kp_nouveau = cle_lien_profil(profil_propre)
        nom_propre = next((l.strip() for l in nom_recu.splitlines() if l.strip()), "")
        info_bd = self._trouver_artiste_par_profil(profil_propre) or (self._trouver_artiste_par_nom(nom_propre) if nom_propre else None)
        existe_bd = info_bd is not None
        deja_jamais = self._est_jamais(info_bd, profil_propre)
        nom_affiche = nom_propre or (info_bd[1] if info_bd else profil_propre)

        meme_profil = bool(self.lien_profil and kp_nouveau and kp_nouveau == cle_lien_profil(self.lien_profil))
        meme_nom = bool(nom_propre and self.artiste_nom and (normaliser_texte(nom_propre) == normaliser_texte(self.artiste_nom) or enlever_accents(nom_propre).lower().strip() == enlever_accents(self.artiste_nom).lower().strip()))
        if meme_profil or (meme_nom and not self.lien_profil):
            modifie = False
            if nom_propre and not self.artiste_nom:
                self.artiste_nom = nom_propre
                self._ecrire_nom_si_besoin()
                modifie = True
            if profil_propre and not self.lien_profil:
                self.lien_profil = profil_propre
                self._ecrire_profil_si_besoin()
                modifie = True
            if info_bd and not self.artiste_bd:
                self.artiste_bd = info_bd
            self._sauver_tab_profil(tab_id, self.artiste_nom or nom_propre, self.lien_profil or profil_propre, self.artiste_bd)
            if deja_jamais:
                msg, coul = f"🚫 DÉJÀ JAMAIS EN BD : {raccourcir(nom_affiche, 26)}", "#fca5a5"
            elif existe_bd:
                msg, coul = f"⚠️ EXISTE DÉJÀ EN BD : {info_bd[1]} [{info_bd[2]}, {info_bd[3]}v]", "#fde047"
            elif self.bloc_cible_idx is not None:
                msg, coul = f"ℹ️ Bloc actif : {raccourcir(nom_affiche, 26)}", "#ffffff"
            else:
                msg, coul = f"💾 Déjà sauvé : {raccourcir(nom_affiche, 26)}", "#86efac"
            if modifie:
                if self.video_active_url and not self.video_active_code:
                    # Met à jour le label du nom en direct sans interrompre la saisie du code !
                    self._maj_label_artiste_ui()
                elif afficher_ui:
                    self._afficher_vue_attente(msg, coul_extra=coul)
            return {"ok": True, "saved": modifie, "existe_bd": existe_bd, "deja_jamais": deja_jamais, "existe_fichier": self.bloc_cible_idx is not None, "nom": self.artiste_nom or nom_affiche, "page": info_bd[2] if info_bd else "", "nb_videos": info_bd[3] if info_bd else 0, "message": msg}

        self._flush_autosave_si_pret()
        ancien_nom, ancien_lien, ancien_bd = self.artiste_nom, self.lien_profil, self.artiste_bd
        supprime_sans_code = self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        if self.artiste_nom or self.lien_profil or self.bloc_ouvert_disque or self.videos:
            self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=True)
        if AUTO_NETTOYER_QUAND_QUITTE == 1 and (ancien_nom or ancien_lien or ancien_bd):
            self._analyser_et_nettoyer_bloc(nom=ancien_nom or "", lien=ancien_lien or "", info_bd=ancien_bd, autoriser_nettoyage=True)
        if self.mode_equilibre:
            self._basculer_vers_fichier_equilibre(log=True, toast=True)

        bloc_existant = self._trouver_bloc_dans_fichier(nom=nom_propre or None, lien=profil_propre, info_bd=info_bd)
        if bloc_existant:
            self._attacher_bloc_fichier(bloc_existant, info_bd=info_bd)
            if nom_propre and not self.nom_ecrit_disque:
                self.artiste_nom = nom_propre
                self._ecrire_nom_si_besoin()
            if profil_propre and not self.profil_ecrit_disque:
                self.lien_profil = profil_propre
                self._ecrire_profil_si_besoin()
            self._sauver_tab_profil(tab_id, self.artiste_nom or nom_propre, self.lien_profil or profil_propre, self.artiste_bd)
            nb_v = len(self.videos_existantes_bloc)
            if deja_jamais:
                msg, coul = f"🚫 DÉJÀ JAMAIS EN BD & FICHIER ({nb_v}v) !", "#fca5a5"
            elif existe_bd:
                msg, coul = f"⚠️ EXISTE EN BD ({info_bd[2]}, {info_bd[3]}v) & FICHIER ({nb_v}v) — bloc repris !", "#fca5a5"
            else:
                msg, coul = f"ℹ️ DÉJÀ DANS {self.fichier_sortie} ({nb_v}v) — bloc repris !", "#ffffff"
            if afficher_ui:
                self._afficher_vue_attente(msg, coul_extra=coul)
            return {"ok": True, "saved": False, "existe_bd": existe_bd, "deja_jamais": deja_jamais, "existe_fichier": True, "supprime_sans_code": supprime_sans_code, "nom": self.artiste_nom or nom_affiche, "page": info_bd[2] if info_bd else "", "nb_videos": info_bd[3] if info_bd else nb_v, "message": msg}

        self.artiste_nom, self.lien_profil, self.artiste_bd = nom_propre or (info_bd[1] if info_bd else ""), profil_propre, info_bd
        self.nom_auto_bd = not bool(nom_propre) and bool(info_bd)
        self.videos, self.videos_existantes_bloc = [], []
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self._ouvrir_entete_disque_si_pret()
        bloc_cree = self._trouver_bloc_dans_fichier(nom=self.artiste_nom or None, lien=self.lien_profil, info_bd=info_bd)
        if bloc_cree:
            self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bloc_cree["idx"], bloc_cree["nom"], bloc_cree["lien"]
        self._sauver_tab_profil(tab_id, self.artiste_nom or nom_propre, self.lien_profil or profil_propre, self.artiste_bd)
        if deja_jamais:
            msg, coul = f"🚫 DÉJÀ JAMAIS EN BD : {raccourcir(self.artiste_nom or profil_propre, 26)}", "#fca5a5"
        elif existe_bd:
            msg, coul = f"⚠️ EXISTE DÉJÀ EN BD ({info_bd[2]}, {info_bd[3]}v) — sauvé quand même !", "#fca5a5"
        else:
            msg, coul = f"💾 Auto-sauvé : {raccourcir(self.artiste_nom or profil_propre, 28)}", "#86efac"
        if afficher_ui:
            self._afficher_vue_attente(msg, coul_extra=coul)
        return {"ok": True, "saved": True, "existe_bd": existe_bd, "deja_jamais": deja_jamais, "existe_fichier": False, "supprime_sans_code": supprime_sans_code, "nom": self.artiste_nom or nom_affiche, "page": info_bd[2] if info_bd else "", "nb_videos": info_bd[3] if info_bd else 0, "message": msg}

    def _sauvegarder_fenetre_precedente(self):
        fg, mon = obtenir_fenetre_active(), obtenir_hwnd_fenetre(self.root)
        if fg and fg != mon:
            self._hwnd_retour = fg

    def _restaurer_fenetre_precedente(self):
        self._focus_token += 1
        if self._hwnd_retour:
            h = self._hwnd_retour
            self._hwnd_retour = None
            self.root.after(30, lambda: forcer_focus_windows(self.root, cible_hwnd=h))

    def _texte_entete_fichier(self):
        nb = compter_artistes_avec_videos(self.fichier_sortie)
        self.nb_artistes_fichier = nb
        if self.mode_equilibre:
            res = self._calculer_cible_equilibre()
            if res:
                fn_cible, pg_cible, _, palier, _ = res
                if fn_cible.lower() != self.fichier_sortie.lower() and nb >= palier:
                    return f"{nb}/{palier} artistes • {raccourcir(self.fichier_sortie, 12)} → {pg_cible}"
                return f"{nb}/{palier} artistes • {raccourcir(self.fichier_sortie, 16)}"
        return f"{nb} artistes • {raccourcir(self.fichier_sortie, 15)}"

    def _placer_en_bas_a_droite(self):
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        self.root.geometry(f"{LARGEUR_POPUP}x{h}+{max(10, sw - LARGEUR_POPUP - 25)}+{max(10, sh - h - 90)}")

    def _vider_fenetre(self):
        for w in self.root.winfo_children():
            w.destroy()

    def _ajouter_au_fichier(self, texte, avant_nouveau_bloc=False):
        self._ajouter_au_fichier_chemin(self.fichier_sortie, texte, avant_nouveau_bloc=avant_nouveau_bloc)

    def _inserer_dans_fichier_a_position(self, pos, insertion):
        if not os.path.isfile(self.fichier_sortie):
            return False
        try:
            with open(self.fichier_sortie, "rb") as fb:
                raw = fb.read()
            a_bom = raw.startswith(b"\xef\xbb\xbf")
            brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
            nl, tn = ("\r\n" if "\r\n" in brut else "\n"), brut.replace("\r\n", "\n")
            if pos < 0 or pos > len(tn):
                return False
            nv = tn[:pos] + insertion + tn[pos:]
            if len(nv) <= len(tn):
                return False
            data = (b"\xef\xbb\xbf" if a_bom else b"") + nv.replace("\n", nl).encode("utf-8")
            tmp = self.fichier_sortie + ".tmp"
            with open(tmp, "wb") as ft:
                ft.write(data)
                ft.flush()
            os.replace(tmp, self.fichier_sortie)
            return True
        except Exception as e:
            print(f"⚠️ Erreur insertion : {e}")
            return False

    def _blocs_correspondent(self, b, nom=None, lien=None, info_bd=None):
        if lien and b["lien"]:
            ka, kb = cle_lien_profil(lien), cle_lien_profil(b["lien"])
            if ka and kb and ka == kb:
                return True
        if nom and b["nom"]:
            n1, n2 = normaliser_texte(nom), normaliser_texte(b["nom"])
            if n1 == n2 or enlever_accents(n1) == enlever_accents(n2):
                return True
        if info_bd and b["nom"]:
            bd_b = self._trouver_artiste_par_nom(b["nom"])
            if bd_b and bd_b[0] == info_bd[0]:
                return True
        if info_bd and info_bd[4] and b["lien"]:
            kd, kb = cle_lien_profil(info_bd[4]), cle_lien_profil(b["lien"])
            if kd and kb and kd == kb:
                return True
        return False

    def _trouver_bloc_dans_fichier(self, nom=None, lien=None, info_bd=None, chemin=None):
        for b in reversed(lire_blocs_fichier(chemin or self.fichier_sortie)):
            if self._blocs_correspondent(b, nom=nom, lien=lien, info_bd=info_bd):
                return b
        return None

    def _localiser_bloc_cible(self):
        if self.bloc_cible_idx is None:
            return None
        blocs = lire_blocs_fichier(self.fichier_sortie)
        if 0 <= self.bloc_cible_idx < len(blocs) and self._blocs_correspondent(blocs[self.bloc_cible_idx], nom=self.bloc_cible_nom, lien=self.bloc_cible_lien, info_bd=self.artiste_bd):
            return blocs[self.bloc_cible_idx]
        for b in reversed(blocs):
            if self._blocs_correspondent(b, nom=self.bloc_cible_nom, lien=self.bloc_cible_lien, info_bd=self.artiste_bd):
                self.bloc_cible_idx = b["idx"]
                return b
        return None

    def _attacher_bloc_fichier(self, bloc, info_bd=None):
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bloc["idx"], bloc["nom"], bloc["lien"]
        self.artiste_nom = bloc["nom"] or (info_bd[1] if info_bd else "")
        self.lien_profil = bloc["lien"] or (nettoyer_lien_profil(info_bd[4]) if info_bd and info_bd[4] else "")
        self.artiste_bd = info_bd or (self._trouver_artiste_par_nom(self.artiste_nom) if self.artiste_nom else None) or (self._trouver_artiste_par_profil(self.lien_profil) if self.lien_profil else None)
        self.videos_existantes_bloc, self.videos = list(bloc["videos"]), []
        self.bloc_ouvert_disque, self.nom_ecrit_disque, self.profil_ecrit_disque, self.nom_auto_bd = True, bool(bloc["nom"]), bool(bloc["lien"]), False
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _ouvrir_entete_disque_si_pret(self):
        if self.bloc_ouvert_disque:
            return
        nom_e = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        if not nom_e and not self.lien_profil:
            return
        flags = (["pv"] if self.var_pv.get() == 1 else []) + (["pp"] if self.var_pp.get() == 1 else [])
        lignes = ["** " + " ".join(flags) if flags else "**"]
        if nom_e:
            lignes.append(nom_e)
            self.nom_ecrit_disque = True
        if self.lien_profil:
            lignes.append(self.lien_profil)
            self.profil_ecrit_disque = True
        self._ajouter_au_fichier("\n".join(lignes) + "\n", avant_nouveau_bloc=True)
        self.bloc_ouvert_disque = True

    def _ecrire_nom_si_besoin(self):
        if not self.artiste_nom or self.nom_ecrit_disque:
            return
        if self.bloc_cible_idx is not None:
            b = self._localiser_bloc_cible()
            if b and self._inserer_dans_fichier_a_position(b["pos_fin_entete"], f"\n{self.artiste_nom}"):
                self.nom_ecrit_disque, self.bloc_cible_nom = True, self.artiste_nom
                return
        if self.bloc_ouvert_disque:
            self._ajouter_au_fichier(f"{self.artiste_nom}\n")
            self.nom_ecrit_disque = True
        else:
            self._ouvrir_entete_disque_si_pret()

    def _ecrire_profil_si_besoin(self):
        if not self.lien_profil or self.profil_ecrit_disque:
            return
        if self.bloc_cible_idx is not None:
            b = self._localiser_bloc_cible()
            if b and self._inserer_dans_fichier_a_position(b["pos_fin_entete"], f"\n{self.lien_profil}"):
                self.profil_ecrit_disque, self.bloc_cible_lien = True, self.lien_profil
                return
        if self.bloc_ouvert_disque:
            self._ajouter_au_fichier(f"{self.lien_profil}\n")
            self.profil_ecrit_disque = True
        else:
            self._ouvrir_entete_disque_si_pret()

    def _ecrire_video_disque(self, code, url):
        bloc_txt, ajout_txt = (f"\n\n{code}\n{url}" if code else f"\n\n{url}"), (f"\n{code}\n{url}\n" if code else f"\n{url}\n")
        if self.bloc_cible_idx is not None:
            b = self._localiser_bloc_cible()
            if b:
                if not self.nom_ecrit_disque and self.artiste_nom:
                    self._ecrire_nom_si_besoin()
                    b = self._localiser_bloc_cible()
                if not self.profil_ecrit_disque and self.lien_profil:
                    self._ecrire_profil_si_besoin()
                    b = self._localiser_bloc_cible()
                if b and self._inserer_dans_fichier_a_position(b["pos_fin_contenu"], bloc_txt):
                    self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                    self._rafraichir_liens_rafales(en_arriere_plan=True)
                    return
            self.bloc_cible_idx, self.bloc_ouvert_disque, self.nom_ecrit_disque, self.profil_ecrit_disque = None, False, False, False
        if not self.bloc_ouvert_disque:
            self._ouvrir_entete_disque_si_pret()
        self._ajouter_au_fichier(ajout_txt)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        self._rafraichir_liens_rafales(en_arriere_plan=True)

    def _flusher_transit_dans_artiste(self):
        if not self.videos_transit or not (self.artiste_nom or self.lien_profil or self.artiste_bd):
            return 0
        if une_seule_video == 1:
            codees = [(c, u) for c, u in self.videos_transit if (c or "").strip()]
            if not codees:
                self.videos_transit = []
                vider_transit(FICHIER_TRANSIT)
                self._reconstruire_cache_liens()
                return 0
            code, url = codees[-1]
            if any((c or "").strip() for c, _ in (self.videos_existantes_bloc + self.videos)):
                self.videos_transit = []
                vider_transit(FICHIER_TRANSIT)
                self._reconstruire_cache_liens()
                self._afficher_toast("⚠️ Artiste a déjà 1 vidéo (transit non ajouté)", bg="#b45309")
                return 0
            self.videos.append((code, url))
            self._ecrire_video_disque(code, url)
            if self.bloc_cible_idx is None:
                bc = self._trouver_bloc_dans_fichier(nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
                if bc:
                    self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bc["idx"], bc["nom"], bc["lien"]
            self.videos_transit = []
            vider_transit(FICHIER_TRANSIT)
            self._reconstruire_cache_liens()
            return 1
        nb = 0
        for code, url in self.videos_transit:
            if not code or any(cle_lien_contenu(v[1]) == cle_lien_contenu(url) for v in (self.videos_existantes_bloc + self.videos)):
                continue
            self.videos.append((code, url))
            self._ecrire_video_disque(code, url)
            nb += 1
        if self.bloc_cible_idx is None:
            bc = self._trouver_bloc_dans_fichier(nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
            if bc:
                self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bc["idx"], bc["nom"], bc["lien"]
        self.videos_transit = []
        vider_transit(FICHIER_TRANSIT)
        self._reconstruire_cache_liens()
        return nb

    def _texte_statut_courant(self):
        if not self.aspiration_active:
            return "⏸️ Aspiration DÉSACTIVÉE"
        if not self.artiste_nom and not self.lien_profil:
            return f"⏳ {len(self.videos_transit)} vidéo(s) en transit" if self.videos_transit else "Clique une vidéo OU copie nom/lien -> vidéos"
        ne, nn = len(self.videos_existantes_bloc), len(self.videos)
        if ne + nn > 0:
            codes_txt = raccourcir(", ".join(c or "?" for c, _ in (self.videos_existantes_bloc + self.videos)), 42)
            return f"💾 {ne + nn} vidéo(s) ({codes_txt})"
        return f"🔗 {raccourcir(self.lien_profil, 50)}" if self.lien_profil else ("✅ Prêt — vidéos" if self.artiste_bd else "⚠️ Lien manquant")

    def recharger_references(self, silent=False):
        _CACHE_COMPTE_FICHIERS.clear()
        self._banques_par_fichier.clear()
        self.banque_codes = self._obtenir_banque_codes(self.langue_active)
        self.pages_par_table = charger_pages_par_table_phrases(DB_PATH)
        self.index_nom, self.index_ecriture, self.index_profil, self.liens_contenus, self.liste_artistes_bd, self.jamais_ids, self.jamais_profils = charger_donnees_bd(DB_PATH)
        self._cache_liens_bd = {cle: f"BD ({cp}, {cf} - {raccourcir(cn, 20)})" for cle, (_, cf, cn, cp) in self.liens_contenus.items() if cle}
        self._invalider_cache_obj()
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        if not silent:
            self.videos_transit = charger_transit(FICHIER_TRANSIT)
            if self.artiste_nom or self.lien_profil:
                self.artiste_bd = (self._trouver_artiste_par_nom(self.artiste_nom) if self.artiste_nom else None) or (self._trouver_artiste_par_profil(self.lien_profil) if self.lien_profil else None)
                b = self._localiser_bloc_cible() or self._trouver_bloc_dans_fichier(nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
                if b:
                    self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = b["idx"], b["nom"], b["lien"]
                    self.bloc_ouvert_disque, self.nom_ecrit_disque, self.profil_ecrit_disque = True, bool(b["nom"]), bool(b["lien"])
                    cd = {cle_lien_contenu(v[1]) for v in b["videos"]}
                    self.videos = [v for v in self.videos if cle_lien_contenu(v[1]) in cd]
                    ce = {cle_lien_contenu(v[1]) for v in self.videos} | ({cle_lien_contenu(self.video_active_url)} if self.video_active_url and not self.video_active_code else set())
                    self.videos_existantes_bloc = [v for v in b["videos"] if cle_lien_contenu(v[1]) not in ce]
            elif self.mode_equilibre:
                self._basculer_vers_fichier_equilibre(log=True, toast=True)
            self.dernier_clip = ""
        self._rafraichir_liens_rafales(en_arriere_plan=False)
        if not silent and not self.en_saisie:
            self._afficher_vue_attente(f"🔄 Rechargé ({len(self.liens_contenus)} BD + {len(self.liens_rafales)} rafales) !")

    def _basculer_aspiration(self):
        self.aspiration_active = not self.aspiration_active
        self.dernier_seq, self._essais_vide = _user32.GetClipboardSequenceNumber(), 0
        cn = lire_presse_papier(self.root)
        if cn is not None:
            self.dernier_clip, self.dernier_clip_ts = cn, time.monotonic()
        self._afficher_vue_attente("🟢 Aspiration ACTIVÉE !" if self.aspiration_active else "🔴 Aspiration DÉSACTIVÉE")

    def _trouver_artiste_par_nom(self, nom):
        k, ksa = normaliser_texte(nom), enlever_accents(nom).lower().strip()
        cands = self.index_nom.get(k) or self.index_nom.get(ksa) or self.index_nom.get(re.sub(r"\s+", "-", k)) or self.index_nom.get(re.sub(r"\s+", "-", ksa)) or self.index_ecriture.get(k) or self.index_ecriture.get(ksa)
        return cands[0] if cands else None

    def _chercher_artistes_live(self, texte, inclure_page=False):
        cle, csa = normaliser_texte(texte), enlever_accents(texte).lower().strip()
        if not cle:
            return [], []
        exacts, proches, ve, vp = [], [], set(), set()
        for info, cles in self.liste_artistes_bd:
            aid, pg = info[0], normaliser_texte(info[2])
            if any(c == cle or (csa and c == csa) for c in cles):
                if aid not in ve:
                    ve.add(aid)
                    exacts.append(info)
            elif any(cle in c or (csa and csa in c) for c in cles) or (inclure_page and cle in pg):
                if aid not in vp and aid not in ve:
                    vp.add(aid)
                    proches.append(info)
        proches.sort(key=lambda x: (not (x[1].lower().startswith(cle) or (csa and enlever_accents(x[1]).lower().startswith(csa))), x[1].lower()))
        return exacts, proches

    def _trouver_artiste_par_profil(self, url):
        kp = cle_lien_profil(url)
        cands = self.index_profil.get(kp) if kp else None
        return cands[0] if cands else None

    def _finaliser_bloc(self, autoriser_rotation=True, autoriser_reset_langue=True):
        if self.videos:
            nm = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
            for _, ln in self.videos:
                self.liens_session[cle_lien_contenu(ln)] = nm
            self.nb_blocs_ecrits += 1
            self._reconstruire_cache_liens()
        self.artiste_nom, self.artiste_bd, self.nom_auto_bd, self.lien_profil = None, None, False, ""
        self.videos, self.videos_existantes_bloc, self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = [], [], None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.video_remplacement_en_attente = False
        self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
        self.var_pv.set(0)
        self.var_pp.set(0)
        if autoriser_reset_langue and self.mode_tri_langues:
            self._revenir_langue_defaut_si_auto()
        elif autoriser_rotation and self.mode_equilibre:
            self._basculer_vers_fichier_equilibre(log=True, toast=True)

    def _selectionner_artiste_existant(self, info_bd=None, nom_libre="", lien_libre=""):
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        if self.videos or self.bloc_ouvert_disque:
            self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
        self.dernier_clip = ""
        nc = info_bd[1] if info_bd else nom_libre
        lc = (nettoyer_lien_profil(info_bd[4]) if info_bd and info_bd[4] else "") or lien_libre
        b = self._trouver_bloc_dans_fichier(nom=nc, lien=lc, info_bd=info_bd)
        if b:
            self._attacher_bloc_fichier(b, info_bd=info_bd)
            nt = self._flusher_transit_dans_artiste()
            self.var_recherche_artiste.set("")
            self._afficher_vue_attente(f"📤 {nt} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom, 22)}'" if nt else f"ℹ️ '{raccourcir(self.artiste_nom, 24)}' ({len(self.videos_existantes_bloc)}v) — bloc repris !", coul_extra="#ffffff" if not nt else None)
            return
        self.artiste_bd, self.artiste_nom, self.lien_profil, self.nom_auto_bd = info_bd, nc, lc, False
        self.videos, self.videos_existantes_bloc, self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = [], [], None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self.var_recherche_artiste.set("")
        nt = self._flusher_transit_dans_artiste() if self.videos_transit else 0
        self._afficher_vue_attente(f"📤 {nt} vidéo(s) attribuée(s) !" if nt else f"🎯 Prêt pour '{raccourcir(nc, 28)}' !")

    def _cliquer_temps(self):
        m = time.monotonic()
        d = formater_duree(m - self.dernier_temps_termine)
        self.dernier_temps_termine, self.dernier_clip, self.dernier_seq = m, "", _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente(f"⏱️ Temps fait : {d}")

    def _terminer_artiste_manuel(self):
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code(sauver_corbeille=False)
        na = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        avait = bool(na or self.lien_profil or self.videos or self.bloc_ouvert_disque)
        self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
        self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente(f"✅ '{raccourcir(na, 24)}' terminé !" if avait else "ℹ️ Aucun artiste en cours")

    def _reset_memoire(self):
        self._retirer_corbeille_pour(tab_id=self.video_active_reel_tab_id or self.video_active_tab_id, url=self.video_active_url_reel or self.video_active_url)
        self._retirer_corbeille_pour(tab_id=self.video_active_tab_id, url=self.video_active_url)
        self._nettoyer_video_active_sans_code(sauver_corbeille=False)
        if not self.artiste_nom and not self.lien_profil and self.videos_transit:
            self.videos_transit = []
            vider_transit(FICHIER_TRANSIT)
            self._reconstruire_cache_liens()
            self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
            self._afficher_vue_attente(f"🗑️ {FICHIER_TRANSIT} vidé")
            return
        self._reset_etat_actif_memoire()
        if self.mode_tri_langues:
            self._revenir_langue_defaut_si_auto()
        elif self.mode_equilibre:
            self._basculer_vers_fichier_equilibre(log=True, toast=False)
        self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente("🔄 Prêt pour un nouvel artiste (fichier intact)")

    def _definir_artiste_nom(self, nom_copie):
        nc = next((l.strip() for l in nom_copie.splitlines() if l.strip()), "")
        if not nc:
            return
        art = self._trouver_artiste_par_nom(nc)
        if self.bloc_cible_idx is not None:
            mn = self.artiste_nom and (normaliser_texte(self.artiste_nom) == normaliser_texte(nc) or enlever_accents(self.artiste_nom).lower().strip() == enlever_accents(nc).lower().strip())
            mb = art and self.artiste_bd and art[0] == self.artiste_bd[0]
            if mn or mb:
                self._afficher_vue_attente("👤 Même artiste déjà sélectionné")
                return
            if not self.nom_ecrit_disque and (not art or not self.artiste_bd or art[0] == self.artiste_bd[0]):
                self.artiste_nom = nc
                self.artiste_bd = self.artiste_bd or art
                self._ecrire_nom_si_besoin()
                self._afficher_vue_attente()
                return
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        if self.videos or (self.bloc_ouvert_disque and self.nom_ecrit_disque):
            self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
        elif self.lien_profil and self.nom_auto_bd and self.artiste_bd and ((art and art[0] != self.artiste_bd[0]) or not art):
            self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
        elif self.mode_equilibre and not self.bloc_ouvert_disque:
            self._basculer_vers_fichier_equilibre(log=True, toast=True)
        b = self._trouver_bloc_dans_fichier(nom=nc, info_bd=art)
        if b:
            self._attacher_bloc_fichier(b, info_bd=art)
            nt = self._flusher_transit_dans_artiste()
            self._afficher_vue_attente(f"📤 {nt} vidéo(s) transférée(s)" if nt else f"ℹ️ Bloc repris ({len(self.videos_existantes_bloc)}v)", coul_extra="#ffffff" if not nt else None)
            return
        self.artiste_nom, self.nom_auto_bd, self.artiste_bd = nc, False, art or (self._trouver_artiste_par_profil(self.lien_profil) if self.lien_profil else None)
        self._ecrire_nom_si_besoin()
        nt = self._flusher_transit_dans_artiste() if self.videos_transit else 0
        self._afficher_vue_attente(f"📤 {nt} vidéo(s) attribuée(s) !" if nt else None)

    def _ignorer_video_active(self):
        self._annuler_autosave()
        self._retirer_corbeille_pour(tab_id=self.video_active_reel_tab_id or self.video_active_tab_id, url=self.video_active_url_reel or self.video_active_url)
        self._retirer_corbeille_pour(tab_id=self.video_active_tab_id, url=self.video_active_url)
        if self.video_remplacement_en_attente:
            self._nettoyer_video_active_sans_code(sauver_corbeille=False)
            self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
            msg = "🛡️ Remplacement annulé — ancienne vidéo conservée"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#52525b")
            self._restaurer_fenetre_precedente()
            return
        sup = self._nettoyer_video_active_sans_code(sauver_corbeille=False) if not self.video_active_code else False
        if not sup:
            self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
            self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
            self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
        self.dernier_clip, self.dernier_seq = "", _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente("⏭️ Vidéo ignorée (lien supprimé)" if sup else None)
        if sup:
            self._afficher_toast("🧹 Lien sans code supprimé", bg="#52525b")
        self._restaurer_fenetre_precedente()

    def _afficher_vue_attente(self, msg_extra=None, coul_extra=None, focus_code=False):
        self._annuler_autosave()
        self._focus_token += 1
        self._vider_fenetre()
        self.root.title("Aspirateur Blue Music" if self.aspiration_active else "⏸️ DÉSACTIVÉ — Aspirateur Blue Music")
        for seq in ("<Return>", "<Control-Return>", "<Escape>"):
            self.root.unbind(seq)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

        ft = tk.Frame(self.root, bg="#18181b")
        ft.pack(fill="x", padx=6, pady=(8, 3))
        lbl_entete = tk.Label(ft, text=self._texte_entete_fichier(), bg="#18181b", fg="#93c5fd", font=("Segoe UI", 8, "bold"), anchor="w")
        lbl_entete.pack(side="left", fill="x", expand=True)
        txt_obj, fg_obj, bg_obj = self._infos_compteur_objectif()
        lbl_compteur_obj = tk.Label(ft, text=txt_obj, bg=bg_obj, fg=fg_obj, font=("Segoe UI", 8, "bold"), padx=5, pady=2)
        lbl_compteur_obj.pack(side="right")
        self._lbl_tm_badge = tk.Label(ft, text="🔴 TM", bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 7, "bold"), padx=4, pady=2)
        self._lbl_tm_badge.pack(side="right", padx=(0, 3))
        tk.Button(ft, text="🔄 BD", command=lambda: self.recharger_references(False), bg="#2563eb", fg="white", relief="flat", padx=4, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 3))
        tk.Button(ft, text="📂 Changer", command=lambda: self._ouvrir_selecteur_fichier(self._afficher_vue_attente), bg="#3f3f46", fg="white", relief="flat", padx=5, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 3))
        tk.Button(ft, text="➕ Existant", command=lambda: self._ouvrir_selecteur_artiste_existant(self._afficher_vue_attente), bg="#0f766e", fg="white", relief="flat", padx=5, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 3))

        feq = tk.Frame(self.root, bg="#202024", padx=6, pady=3)
        feq.pack(fill="x", padx=12, pady=(0, 3))
        tk.Button(feq, text="⚖️ Éq ON" if self.mode_equilibre else "⚖️ Éq OFF", command=self._basculer_mode_equilibre, bg="#0f766e" if self.mode_equilibre else "#52525b", fg="white", relief="flat", padx=6, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(feq, text=f"🗂️ {raccourcir(self.table_phrases_equilibre, 14)}", command=lambda: self._ouvrir_selecteur_table_phrases(self._afficher_vue_attente), bg="#3f3f46", fg="#fde047", relief="flat", padx=6, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        tk.Label(feq, text="Palier:", bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.var_palier_eq.set(str(self.palier_equilibre))
        e_pal = tk.Entry(feq, textvariable=self.var_palier_eq, width=3, bg="#27272a", fg="#86efac", insertbackground="white", relief="flat", font=("Segoe UI", 8, "bold"), justify="center")
        e_pal.pack(side="left", padx=(3, 3), ipady=1)
        e_pal.bind("<Return>", lambda e: self._appliquer_palier_eq())
        e_pal.bind("<KP_Enter>", lambda e: self._appliquer_palier_eq())
        tk.Button(feq, text="OK", command=self._appliquer_palier_eq, bg="#2563eb", fg="white", relief="flat", padx=5, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(feq, text=raccourcir((" > ".join(ORDRE_GROUPES_EQUILIBRE) + " > *") if ORDRE_GROUPES_EQUILIBRE else "*", 16), bg="#202024", fg="#71717a", font=("Segoe UI", 7, "bold")).pack(side="right")

        self._lbl_alerte_tm = tk.Label(
            self.root,
            text="⚠️ Tampermonkey 8766 inactif — Active-le & recharge la page (F5) !",
            bg="#9a3412",
            fg="#ffedd5",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=8,
            pady=4,
            wraplength=LARGEUR_POPUP - 32,
            justify="left",
        )

        fa = tk.Frame(self.root, bg="#18181b")
        fa.pack(fill="x", padx=12, pady=2)
        self._frame_artiste = fa
        ta, ca = self._texte_couleur_artiste()
        self._lbl_artiste = tk.Label(fa, text=ta, bg="#27272a", fg=ca, font=("Segoe UI", 10, "bold"), anchor="w", padx=8, pady=6, wraplength=LARGEUR_POPUP - 125, justify="left")
        self._lbl_artiste.pack(side="left", fill="x", expand=True)
        tk.Button(fa, text="🗑️ Reset", command=self._reset_memoire, bg="#52525b", fg="white", relief="flat", padx=7, pady=6, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(6, 0))

        self._maj_statut_tm_ui(forcer=True)

        if not self.aspiration_active:
            tk.Label(self.root, text="⏸️ MODE DÉSACTIVÉ — Copies, clics et visites ignorés", bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4).pack(fill="x", padx=12, pady=2)

        txt_st, fg_st = msg_extra or self._texte_statut_courant(), coul_extra or "#d4d4d8"
        bg_st = "#0c4a6e" if fg_st == "#ffffff" else "#18181b"
        lbl_statut = tk.Label(self.root, text=raccourcir(txt_st, 95), bg=bg_st, fg=fg_st, font=("Segoe UI", 9, "bold" if coul_extra else "normal"), anchor="w", padx=8 if bg_st != "#18181b" else 0, pady=4 if bg_st != "#18181b" else 0, wraplength=LARGEUR_POPUP - 30, justify="left")
        lbl_statut.pack(fill="x", padx=12, pady=(2, 4))

        fic_codes_act = self._fichier_codes_actif(self.langue_active)
        fic_codes_existe = os.path.isfile(fic_codes_act)
        nom_fic_codes = os.path.basename(fic_codes_act)

        entry_code = maj_bordure_focus = None
        if self.video_active_url:
            est_remp = self.video_remplacement_en_attente
            bg_fv = "#172554" if est_remp else "#1e293b"
            fv = tk.Frame(self.root, bg=bg_fv, padx=8, pady=6)
            fv.pack(fill="x", padx=12, pady=(2, 6))
            if est_remp:
                tv, cv = f"🔄 Remplacer '{raccourcir(self.video_remplacer_ancien_code, 14)}' ? Tape le code pour écraser :", "#fde047"
            elif self.video_active_code:
                tv, cv = f"✅ Vidéo {self.video_active_num} — Code sauvé : '{self.video_active_code}'", "#86efac"
            else:
                tv, cv = f"💾 {'Transit' if self.video_active_dans_transit else f'Vidéo {self.video_active_num}'} — tape le code ({nom_fic_codes}) :", "#fde047"
            lbl_tv = tk.Label(fv, text=tv, bg=bg_fv, fg=cv, font=("Segoe UI", 9, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 44, justify="left")
            lbl_tv.pack(fill="x")
            lbl_anc = tk.Label(fv, text=f"Ancienne : {self.video_remplacer_ancien_code} — {raccourcir(self.video_remplacer_ancien_url, 42)}", bg=bg_fv, fg="#93c5fd", font=("Segoe UI", 8), anchor="w") if est_remp else None
            if lbl_anc is not None:
                lbl_anc.pack(fill="x", pady=(1, 0))
            if self.video_active_conflit:
                tk.Label(fv, text=self.video_active_conflit, bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 8, "bold"), anchor="w", padx=6, pady=3, wraplength=LARGEUR_POPUP - 44, justify="left").pack(fill="x", pady=(3, 0))
            lbl_url_act = tk.Label(fv, text=("Nouvelle : " if est_remp else "") + raccourcir(self.video_active_url, 52 if est_remp else 62), bg=bg_fv, fg="#cbd5e1", font=("Segoe UI", 8), anchor="w")
            lbl_url_act.pack(fill="x", pady=(2, 3))

            for mode, cbn in self.var_code_actif.trace_info():
                if "write" in mode:
                    self.var_code_actif.trace_remove("write", cbn)
            self.var_code_actif.set(self.video_active_code)
            entry_code = tk.Entry(fv, textvariable=self.var_code_actif, font=("Segoe UI", 12, "bold"), bg="#0f172a", fg="white", insertbackground="white", relief="flat", highlightthickness=2, highlightbackground="#475569", highlightcolor="#475569")
            entry_code.pack(fill="x", pady=(2, 3), ipady=4)

            def maj_bordure_focus(actif=None):
                if not entry_code.winfo_exists():
                    return
                if actif is None:
                    mon_h = obtenir_hwnd_fenetre(self.root)
                    actif = bool(mon_h and obtenir_fenetre_active() == mon_h and self.root.focus_get() == entry_code)
                c = "#22c55e" if actif else "#475569"
                entry_code.config(highlightbackground=c, highlightcolor=c)

            entry_code.bind("<FocusIn>", lambda e: maj_bordure_focus())
            entry_code.bind("<FocusOut>", lambda e: self.root.after(15, maj_bordure_focus))
            if not fic_codes_existe and VERIFIER_CODE_DANSE2 == 1:
                txt_def_verif, fg_def_verif = f"⚠️ Fichier '{nom_fic_codes}' introuvable (Ctrl+Entrée pour forcer)", "#fca5a5"
            elif est_remp:
                txt_def_verif, fg_def_verif = "Sans code valide (ou Échap) → ancienne vidéo conservée", "#fde047"
            else:
                txt_def_verif, fg_def_verif = f"Vérifié dans {nom_fic_codes} (sauvegarde auto si bon)", "#cbd5e1"
            lbl_verif = tk.Label(fv, text=txt_def_verif, bg=bg_fv, fg=fg_def_verif, font=("Segoe UI", 8), anchor="w")
            lbl_verif.pack(fill="x")
            url_cap = self.video_active_url

            def notifier_palier_si_atteint():
                if lbl_compteur_obj.winfo_exists():
                    txt_c, fg_c, bg_c = self._infos_compteur_objectif(forcer=True)
                    lbl_compteur_obj.config(text=txt_c, fg=fg_c, bg=bg_c)
                if self.mode_tri_langues:
                    maj_boutons_langues(forcer=True)
                if not self.mode_equilibre or not lbl_entete.winfo_exists():
                    return ""
                lbl_entete.config(text=self._texte_entete_fichier())
                res_eq = self._calculer_cible_equilibre()
                if res_eq and res_eq[0].lower() != self.fichier_sortie.lower() and self.nb_artistes_fichier >= res_eq[3]:
                    return f"🎯 {self.fichier_sortie} : {self.nb_artistes_fichier}/{res_eq[3]} atteint → prochain : {res_eq[0]}"
                return ""

            def maj_code_en_memoire(cv_k, brut, uv):
                for lst in (self.videos_existantes_bloc, self.videos):
                    for i, (_, u) in enumerate(lst):
                        if cle_lien_contenu(u) == cv_k:
                            lst[i] = (brut, u)
                            return
                self.videos.append((brut, uv))

            def appliquer_code(forcer=False, depuis_auto=False, restaurer=False):
                if not self.video_active_url or self.video_active_url != url_cap:
                    return False
                brut = self.var_code_actif.get().strip()
                if not brut:
                    return False
                cle = normaliser_code(brut)
                if VERIFIER_CODE_DANSE2 == 1 and not forcer and cle not in self.banque_codes:
                    if not depuis_auto and lbl_verif.winfo_exists():
                        lbl_verif.config(text=f"❌ '{raccourcir(brut, 20)}' absent de {nom_fic_codes} (Ctrl+Entrée)", fg="#f87171")
                    return False
                uv, anc, tr = self.video_active_url, self.video_active_code, self.video_active_dans_transit

                if self.video_remplacement_en_attente:
                    anc_url, anc_code = self.video_remplacer_ancien_url, self.video_remplacer_ancien_code
                    if not self._remplacer_video_codee_sur_disque(anc_url, anc_code, uv, brut, dans_transit=tr):
                        self._afficher_toast("⚠️ Erreur remplacement vidéo", bg="#b91c1c")
                        return False
                    if not tr:
                        cle_anc = cle_lien_contenu(anc_url)
                        self.videos_existantes_bloc = [v for v in self.videos_existantes_bloc if cle_lien_contenu(v[1]) != cle_anc]
                        self.videos = [v for v in self.videos if cle_lien_contenu(v[1]) != cle_anc]
                        self.videos.append((brut, uv))
                        self.liens_session.pop(cle_anc, None)
                    self.video_remplacement_en_attente = False
                    self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
                    self.video_active_code = brut
                    self._retirer_corbeille_pour(tab_id=self.video_active_reel_tab_id or self.video_active_tab_id, url=self.video_active_url_reel or uv)
                    self._retirer_corbeille_pour(tab_id=self.video_active_tab_id, url=uv)
                    msg_t = f"🔄 Remplacée : '{anc_code}' → '{brut}' !"
                    print("  ", msg_t)
                    if fv.winfo_exists():
                        fv.config(bg="#1e293b")
                    if lbl_tv.winfo_exists():
                        lbl_tv.config(text=f"✅ Vidéo 1 — Code sauvé : '{brut}'", fg="#86efac", bg="#1e293b")
                    if lbl_anc is not None and lbl_anc.winfo_exists():
                        lbl_anc.destroy()
                    if lbl_url_act.winfo_exists():
                        lbl_url_act.config(text=raccourcir(uv, 62), bg="#1e293b")
                    if lbl_verif.winfo_exists():
                        lbl_verif.config(text=f"✅ '{cle}' sauvegardé ({nom_fic_codes})", fg="#86efac", bg="#1e293b")
                    if fvb.winfo_exists():
                        fvb.config(bg="#1e293b")
                    if lbl_statut.winfo_exists():
                        lbl_statut.config(text=raccourcir(msg_t, 95), fg="#86efac", bg="#18181b")
                    self._afficher_toast(msg_t, bg="#1d4ed8")
                    notifier_palier_si_atteint()
                    if restaurer:
                        self._restaurer_fenetre_precedente()
                    return True

                if anc == brut:
                    if not depuis_auto:
                        self._afficher_toast(f"💾 Code '{brut}' sauvegardé !", bg="#15803d")
                        if restaurer:
                            self._restaurer_fenetre_precedente()
                    return True
                if not self._ecrire_ou_remplacer_code(uv, brut, ancien_code=anc, dans_transit=tr):
                    self._afficher_toast("⚠️ Erreur écriture code", bg="#b91c1c")
                    return False
                self.video_active_code = brut
                self._retirer_corbeille_pour(tab_id=self.video_active_reel_tab_id or self.video_active_tab_id, url=self.video_active_url_reel or uv)
                self._retirer_corbeille_pour(tab_id=self.video_active_tab_id, url=uv)
                if not tr:
                    maj_code_en_memoire(cle_lien_contenu(uv), brut, uv)
                msg_t, bg_t = (f"🔄 Code remplacé : '{anc}' → '{brut}' !", "#1d4ed8") if anc else (f"💾 Code '{brut}' sauvegardé ({self.fichier_sortie}) !", "#15803d")
                print("  ", msg_t)
                msg_pal = notifier_palier_si_atteint() if not tr else ""
                if msg_pal:
                    msg_t, bg_t = msg_pal, "#0f766e"
                    print("  ", msg_pal)
                if une_seule_video != 1 and not tr and NB_VIDEOS_PAR_DEFAUT > 0 and (len(self.videos_existantes_bloc) + len(self.videos)) >= NB_VIDEOS_PAR_DEFAUT:
                    self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
                    self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                    self.video_active_reel_tab_id = self.video_active_url_reel = self.video_active_source = ""
                    self.video_active_ts = 0.0
                    self._afficher_vue_attente(f"🎉 Artiste #{self.nb_blocs_ecrits} clôturé !")
                    self._afficher_toast(msg_t, bg=bg_t)
                    if restaurer:
                        self._restaurer_fenetre_precedente()
                    return True
                if lbl_tv.winfo_exists():
                    lbl_tv.config(text=f"✅ Vidéo {self.video_active_num} — Code sauvé : '{brut}'", fg="#86efac")
                if lbl_statut.winfo_exists():
                    lbl_statut.config(text=raccourcir(msg_t, 95), fg="#86efac", bg="#18181b")
                self._afficher_toast(msg_t, bg=bg_t)
                if restaurer:
                    self._restaurer_fenetre_precedente()
                return True

            def _exec():
                self._autosave_timer = self._autosave_cb = None
                appliquer_code(False, True, False)

            def verifier(*_):
                if not lbl_verif.winfo_exists():
                    return
                self._annuler_autosave()
                tb = self.var_code_actif.get().strip()
                t = normaliser_code(tb)
                if not t:
                    if not fic_codes_existe and VERIFIER_CODE_DANSE2 == 1:
                        lbl_verif.config(text=f"⚠️ Fichier '{nom_fic_codes}' introuvable (Ctrl+Entrée pour forcer)", fg="#fca5a5")
                    else:
                        lbl_verif.config(text="Sans code valide (ou Échap) → ancienne vidéo conservée" if self.video_remplacement_en_attente else f"Vérifié dans {nom_fic_codes} (sauvegarde auto si bon)", fg="#fde047" if self.video_remplacement_en_attente else "#cbd5e1")
                elif t in self.banque_codes:
                    if not self.video_remplacement_en_attente and tb == self.video_active_code:
                        lbl_verif.config(text=f"✅ '{t}' sauvegardé ({len(self.banque_codes[t])} phrase(s) — {nom_fic_codes})", fg="#86efac")
                    else:
                        lbl_verif.config(text=f"✅ '{t}' trouvé dans {nom_fic_codes} — {'remplacement' if self.video_remplacement_en_attente else 'sauvegarde'}...", fg="#86efac")
                        self._autosave_cb, self._autosave_timer = _exec, self.root.after(350, _exec)
                elif VERIFIER_CODE_DANSE2 == 1:
                    if not fic_codes_existe:
                        lbl_verif.config(text=f"⚠️ '{nom_fic_codes}' introuvable (Ctrl+Entrée pour forcer)", fg="#fca5a5")
                    else:
                        lbl_verif.config(text=f"❌ '{raccourcir(t, 22)}' absent de {nom_fic_codes}", fg="#fca5a5")
                else:
                    lbl_verif.config(text=f"ℹ️ Code libre '{raccourcir(t, 25)}' — {'remplacement' if self.video_remplacement_en_attente else 'sauvegarde'}...", fg="#93c5fd")
                    self._autosave_cb, self._autosave_timer = _exec, self.root.after(450, _exec)

            self.var_code_actif.trace_add("write", verifier)
            if self.video_active_code and not est_remp:
                ci = normaliser_code(self.video_active_code)
                if ci in self.banque_codes:
                    lbl_verif.config(text=f"✅ '{ci}' sauvegardé ({len(self.banque_codes[ci])} phrase(s) — {nom_fic_codes})", fg="#86efac")

            def valider(forcer=False):
                self._annuler_autosave()
                appliquer_code(forcer, False, True)

            fvb = tk.Frame(fv, bg=bg_fv)
            fvb.pack(fill="x", pady=(4, 0))
            tk.Button(fvb, text="🔄 Remplacer (Entrée)" if est_remp else "✅ OK (Entrée)", command=lambda: valider(False), bg="#1d4ed8" if est_remp else "#16a34a", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
            tk.Button(fvb, text="👁️ Voir", command=lambda: webbrowser.open(self.video_active_url), bg="#2563eb", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8)).pack(side="left")
            tk.Button(fvb, text="🛡️ Garder ancienne (Échap)" if est_remp else "⏭️ Ignorer (Échap)", command=self._ignorer_video_active, bg="#475569", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8)).pack(side="right")
            for sk, fk in (("<Return>", False), ("<KP_Enter>", False), ("<Control-Return>", True), ("<Control-KP_Enter>", True)):
                entry_code.bind(sk, lambda e, f=fk: valider(f))
            entry_code.bind("<Escape>", lambda e: self._ignorer_video_active())

        # =================== BARRE LANGUES (juste au-dessus de "Chercher artiste BD") ===================
        boutons_langues = {}

        def maj_boutons_langues(forcer=False):
            if not boutons_langues:
                return
            counts_l = self._counts_langues(forcer=forcer)
            for lg, btn_l in boutons_langues.items():
                if not btn_l.winfo_exists():
                    continue
                actif_l = (lg == self.langue_active)
                if actif_l:
                    bg_l = "#16a34a" if lg == self.langue_defaut else ("#7c3aed" if lg.endswith("_b") else "#0284c7")
                    fg_l = "white"
                else:
                    bg_l = "#27272a"
                    fg_l = "#d4d4d8"
                btn_l.config(text=f"{lg} ({counts_l.get(lg, 0)})", bg=bg_l, fg=fg_l)

        if self.mode_tri_langues:
            f_lang = tk.Frame(self.root, bg="#202024", padx=8, pady=5)
            f_lang.pack(fill="x", padx=12, pady=(2, 2))
            par_ligne = 6
            for debut_i in range(0, len(self.langues_tri), par_ligne):
                row_l = tk.Frame(f_lang, bg="#202024")
                row_l.pack(fill="x", pady=(0, 3))
                for lg in self.langues_tri[debut_i:debut_i + par_ligne]:
                    b_l = tk.Button(
                        row_l,
                        text=lg,
                        command=lambda l=lg: self._selectionner_langue(l),
                        bg="#27272a",
                        fg="#d4d4d8",
                        relief="flat",
                        padx=4,
                        pady=2,
                        font=("Segoe UI", 8, "bold"),
                    )
                    b_l.pack(side="left", fill="x", expand=True, padx=1)
                    boutons_langues[lg] = b_l
            maj_boutons_langues(forcer=False)

            row_m = tk.Frame(f_lang, bg="#202024")
            row_m.pack(fill="x", pady=(1, 0))
            tk.Button(
                row_m,
                text="🔒 Maintenir langue : ON" if self.maintenir_langue else "🔓 Maintenir langue : OFF",
                command=self._basculer_maintenir_langue,
                bg="#0f766e" if self.maintenir_langue else "#3f3f46",
                fg="white",
                relief="flat",
                padx=8,
                pady=2,
                font=("Segoe UI", 8, "bold"),
            ).pack(side="left")
            tk.Label(
                row_m,
                text=f"📖 {nom_fic_codes}" if fic_codes_existe else f"⚠️ {nom_fic_codes} absent",
                bg="#202024",
                fg="#86efac" if fic_codes_existe else "#fca5a5",
                font=("Segoe UI", 8, "bold"),
                anchor="e",
            ).pack(side="right")
        # ===============================================================================================

        fr = tk.Frame(self.root, bg="#202024", padx=8, pady=6)
        fr.pack(fill="x", padx=12, pady=(4, 6))
        tk.Label(fr, text="🔎 Chercher artiste BD ou nouveau nom :", bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        fi = tk.Frame(fr, bg="#202024")
        fi.pack(fill="x")
        er = tk.Entry(fi, textvariable=self.var_recherche_artiste, font=("Segoe UI", 10, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        er.pack(side="left", fill="x", expand=True, ipady=3)
        res_live, lb_vis = [], {"e": False}
        lb_live = tk.Listbox(fr, bg="#18181b", fg="#f4f4f5", selectbackground="#0f766e", font=("Segoe UI", 9), relief="flat", height=4, activestyle="none")

        def ch_lb(_=None):
            s = lb_live.curselection()
            if s and 0 <= s[0] < len(res_live):
                self._selectionner_artiste_existant(info_bd=res_live[s[0]])

        def val_nom(_=None):
            nt = self.var_recherche_artiste.get().strip()
            if not nt:
                return
            ex, _ = self._chercher_artistes_live(nt)
            if ex:
                self._selectionner_artiste_existant(info_bd=ex[0])
            else:
                self.var_recherche_artiste.set("")
                self._definir_artiste_nom(nt)

        tk.Button(fi, text="✖", command=lambda: (self.var_recherche_artiste.set(""), er.focus_set()), bg="#52525b", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
        tk.Button(fi, text="↵", command=val_nom, bg="#16a34a", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
        lr = tk.Label(fr, text="Tape pour chercher en BD", bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8), anchor="w", wraplength=LARGEUR_POPUP - 44, justify="left")
        lr.pack(fill="x", pady=(4, 0))

        def maj_r(*_):
            if not lr.winfo_exists():
                return
            b = self.var_recherche_artiste.get().strip()
            res_live.clear()
            lb_live.delete(0, tk.END)
            if not b:
                lr.config(text="Tape pour chercher en BD", fg="#a1a1aa")
                if lb_vis["e"]:
                    lb_live.pack_forget()
                    lb_vis["e"] = False
                    self._placer_en_bas_a_droite()
                return
            ex, pr = self._chercher_artistes_live(b)
            for info in (ex + pr)[:8]:
                res_live.append(info)
                tag = "🚫" if self._est_jamais(info) else ("✅" if info in ex else "🎯")
                lb_live.insert(tk.END, f"{tag} {raccourcir(info[1], 28)} [{info[2]}, {info[3]}v]")
            if ex:
                est_j = self._est_jamais(ex[0])
                lr.config(text=f"{'🚫 JAMAIS' if est_j else '✅'} {raccourcir(ex[0][1], 24)} [{ex[0][2]}, {ex[0][3]}v]", fg="#fca5a5" if est_j else "#86efac")
            else:
                lr.config(text=f"🔍 {len(pr)} proche(s)" if pr else f"🆕 Nouveau : {raccourcir(b, 26)}", fg="#93c5fd" if pr else "#fca5a5")
            if res_live:
                lb_live.config(height=min(5, len(res_live)))
                if not lb_vis["e"]:
                    lb_live.pack(fill="x", pady=(4, 0))
                    lb_vis["e"] = True
            elif lb_vis["e"]:
                lb_live.pack_forget()
                lb_vis["e"] = False
            self._placer_en_bas_a_droite()

        for m, cbn in self.var_recherche_artiste.trace_info():
            if "write" in m:
                self.var_recherche_artiste.trace_remove("write", cbn)
        self.var_recherche_artiste.trace_add("write", maj_r)
        lb_live.bind("<ButtonRelease-1>", ch_lb)
        lb_live.bind("<Double-Button-1>", ch_lb)
        lb_live.bind("<Return>", ch_lb)
        er.bind("<Return>", val_nom)
        maj_r()

        ff = tk.Frame(self.root, bg="#18181b")
        ff.pack(fill="x", padx=12, pady=2)
        tk.Checkbutton(ff, text="pv (plus de vidéos)", variable=self.var_pv, bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b", font=("Segoe UI", 9)).pack(side="left", padx=(0, 12))
        tk.Checkbutton(ff, text="pp (plus de photos)", variable=self.var_pp, bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b", font=("Segoe UI", 9)).pack(side="left")

        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=10, pady=(4, 10))
        tk.Button(fb, text="⏱️ Temps", command=self._cliquer_temps, bg="#16a34a", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(fb, text="✅ Terminé artiste", command=self._terminer_artiste_manuel, bg="#2563eb", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(fb, text=TEXTE_BOUTON_JAMAIS, command=self._cliquer_jamais, bg="#991b1b", fg="white", relief="flat", padx=12, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(fb, text="🟢 Activé" if self.aspiration_active else "🔴 Désactivé", command=self._basculer_aspiration, bg="#16a34a" if self.aspiration_active else "#dc2626", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="right")

        self._placer_en_bas_a_droite()
        if focus_code and entry_code is not None:
            tok = self._focus_token

            def _tenter_focus(est_retry=False):
                if tok != self._focus_token or not entry_code.winfo_exists():
                    return
                if est_retry:
                    fg_act, mon_h = obtenir_fenetre_active(), obtenir_hwnd_fenetre(self.root)
                    if fg_act == mon_h:
                        if maj_bordure_focus:
                            maj_bordure_focus()
                        return
                    if self._hwnd_retour and fg_act != self._hwnd_retour:
                        if maj_bordure_focus:
                            maj_bordure_focus(False)
                        return
                    if self.video_active_code and not self.video_remplacement_en_attente:
                        return
                ok = forcer_focus_windows(self.root)
                if ok:
                    try:
                        entry_code.focus_force()
                        entry_code.icursor(tk.END)
                        entry_code.select_range(0, tk.END)
                    except Exception:
                        pass
                if maj_bordure_focus:
                    maj_bordure_focus(ok)

            _tenter_focus(False)
            self.root.after(90, lambda: _tenter_focus(True))
            self.root.after(200, lambda: _tenter_focus(True))

    def _ouvrir_selecteur_artiste_existant(self, on_retour):
        et = self.en_saisie
        if not et:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._focus_token += 1
        self._vider_fenetre()
        arts, mode, items = extraire_artistes_fichier(self.fichier_sortie), {"v": "fichier"}, []
        tk.Label(self.root, text="🎯 Choisir un artiste existant :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        ft = tk.Frame(self.root, bg="#18181b")
        ft.pack(fill="x", padx=12, pady=(0, 6))
        bf = tk.Button(ft, text=f"📄 Ce fichier ({len(arts)})", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        bf.pack(side="left", padx=(0, 6))
        bb = tk.Button(ft, text=f"📚 Base BD ({len(self.liste_artistes_bd)})", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        bb.pack(side="left")
        vf = tk.StringVar(value="")
        ef = tk.Entry(self.root, textvariable=vf, font=("Segoe UI", 10, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        ef.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#0f766e", font=("Segoe UI", 9), relief="flat", height=9, activestyle="none")
        lb.pack(fill="x", padx=12, pady=(0, 8))

        def maj(*_):
            if not lb.winfo_exists():
                return
            q = vf.get().strip()
            qn, qs = normaliser_texte(q), enlever_accents(q).lower().strip()
            items.clear()
            lb.delete(0, tk.END)
            if mode["v"] == "bd":
                bb.config(bg="#0f766e", fg="white")
                bf.config(bg="#3f3f46", fg="#d4d4d8")
                lst = (self._chercher_artistes_live(q, True)[0] + self._chercher_artistes_live(q, True)[1])[:80] if q else sorted((i for i, _ in self.liste_artistes_bd), key=lambda x: x[1].lower())[:80]
                for i in lst:
                    items.append(("bd", i))
                    lb.insert(tk.END, f"{'🚫 ' if self._est_jamais(i) else ''}{raccourcir(i[1], 29)} [{i[2]}, {i[3]}v]")
            else:
                bb.config(bg="#3f3f46", fg="#d4d4d8")
                bf.config(bg="#0f766e", fg="white")
                for nm, ln, nv in reversed(arts):
                    cb = f"{nm} {ln}".lower()
                    if not qn or qn in cb or (qs and qs in enlever_accents(cb)):
                        ib = (self._trouver_artiste_par_nom(nm) if nm else None) or (self._trouver_artiste_par_profil(ln) if ln else None)
                        items.append(("f", (nm, ln, nv, ib)))
                        lb.insert(tk.END, f"{raccourcir(nm or ln, 24)} ({nv}v ici)")
            if items:
                lb.selection_set(0)

        def q_sel():
            self.en_saisie = et
            on_retour()
            if not et:
                self._restaurer_fenetre_precedente()

        def val(_=None):
            if not items:
                return
            s = lb.curselection()
            src, d = items[s[0] if s else 0]
            self.en_saisie = et
            try:
                self._selectionner_artiste_existant(info_bd=d) if src == "bd" else self._selectionner_artiste_existant(info_bd=d[3], nom_libre=d[0], lien_libre=d[1])
            finally:
                if not et:
                    self._restaurer_fenetre_precedente()

        bb.config(command=lambda: (mode.update(v="bd"), maj(), ef.focus_set()))
        bf.config(command=lambda: (mode.update(v="fichier"), maj(), ef.focus_set()))
        vf.trace_add("write", maj)
        lb.bind("<Double-Button-1>", val)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir", command=val, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=q_sel, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", val)
        self.root.bind("<Escape>", lambda e: q_sel())
        self.root.protocol("WM_DELETE_WINDOW", q_sel)
        maj()
        self._placer_en_bas_a_droite()
        if forcer_focus_windows(self.root):
            ef.focus_force()

    def _ouvrir_selecteur_fichier(self, on_retour):
        et = self.en_saisie
        if not et:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._focus_token += 1
        self._vider_fenetre()
        tk.Label(self.root, text="📂 Fichier de sortie (passe en mode manuel) :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        vn = tk.StringVar(value=self.fichier_sortie)
        ef = tk.Entry(self.root, textvariable=vn, font=("Segoe UI", 11, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        ef.pack(fill="x", padx=12, pady=(0, 8), ipady=4)
        fns = sorted(f for f in os.listdir(".") if os.path.isfile(f) and f.lower().startswith("r ") and f.lower().endswith(".txt"))
        if "liste.txt" not in fns:
            fns.append("liste.txt")
        if self.fichier_sortie not in fns:
            fns.insert(0, self.fichier_sortie)
        lb = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 10), relief="flat", height=8)
        lb.pack(fill="x", padx=12, pady=(0, 8))
        for f in fns:
            lb.insert(tk.END, f)

        def q_sel():
            self.en_saisie = et
            on_retour()
            if not et:
                self._restaurer_fenetre_precedente()

        def val(_=None):
            nv = vn.get().strip()
            if not nv:
                return
            if not os.path.splitext(nv)[1]:
                nv += ".txt"
            self.mode_equilibre = False
            if nv != self.fichier_sortie:
                self._flush_autosave_si_pret()
                self._nettoyer_video_active_sans_code(sauver_corbeille=False)
                self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=False)
                self.fichier_sortie, self.nb_artistes_fichier, self.dernier_clip = nv, compter_artistes_avec_videos(nv), ""
                self._synchroniser_langue_avec_fichier_sortie()
                self._rafraichir_liens_rafales(en_arriere_plan=True)
            self._afficher_toast(f"📂 Mode manuel : {nv}", bg="#52525b")
            q_sel()

        lb.bind("<<ListboxSelect>>", lambda e: vn.set(lb.get(lb.curselection()[0])) if lb.curselection() else None)
        lb.bind("<Double-Button-1>", val)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ OK", command=val, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=q_sel, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", val)
        self.root.bind("<Escape>", lambda e: q_sel())
        self.root.protocol("WM_DELETE_WINDOW", q_sel)
        self._placer_en_bas_a_droite()
        if forcer_focus_windows(self.root):
            ef.focus_force()
            ef.select_range(0, tk.END)

    def _traiter_lien_video(self, texte, tab_id="", source="clip", forcer=False):
        cle_v = cle_lien_contenu(texte)
        self._flush_autosave_si_pret()

        if self.video_remplacement_en_attente and cle_v == cle_lien_contenu(self.video_remplacer_ancien_url):
            anc_u, anc_c = self.video_remplacer_ancien_url, self.video_remplacer_ancien_code
            self.video_remplacement_en_attente = False
            self.video_remplacer_ancien_url = self.video_remplacer_ancien_code = ""
            self.video_active_url, self.video_active_code, self.video_active_conflit = anc_u, anc_c, None
            self.video_active_tab_id, self.video_active_source, self.video_active_ts = tab_id, source, time.monotonic()
            self.video_active_reel_tab_id = self.video_active_url_reel = ""
            msg = f"🛡️ Ancienne vidéo conservée ('{anc_c}')"
            self._sauvegarder_fenetre_precedente()
            self._afficher_vue_attente(msg, coul_extra="#86efac", focus_code=True)
            self._afficher_toast(msg, bg="#52525b")
            return {"ok": True, "saved": False, "deja_active": True, "message": msg}

        if self.video_active_url and cle_lien_contenu(self.video_active_url) == cle_v:
            self._sauvegarder_fenetre_precedente()
            msg = (f"🔄 Remplacer '{self.video_remplacer_ancien_code}' ? Tape le code" if self.video_remplacement_en_attente else (f"ℹ️ Vidéo déjà active (code : '{self.video_active_code}')" if self.video_active_code else "ℹ️ Vidéo déjà prête — tape le code"))
            self._afficher_vue_attente(msg, coul_extra="#fde047", focus_code=True)
            self._afficher_toast(msg, bg="#1d4ed8")
            return {"ok": True, "saved": False, "deja_active": True, "message": msg}

        if any(cle_lien_contenu(v[1]) == cle_v for v in (self.videos_existantes_bloc + self.videos + self.videos_transit)):
            msg = "⚠️ Lien vidéo déjà présent"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#b45309")
            return {"ok": True, "saved": False, "deja_present": True, "bloque": True, "message": msg}

        src_conf, raison_conf = self._trouver_conflit_existant(cle_v)
        if src_conf and BLOQUER_VIDEO_EXISTANTE == 1 and not forcer:
            msg = f"🚫 Vidéo bloquée — déjà dans {raison_conf}"
            self._afficher_vue_attente(msg, coul_extra="#fca5a5")
            self._afficher_toast(msg, bg="#991b1b")
            print(f"🚫 [BLOQUÉ] {msg} | {raccourcir(texte, 55)}")
            return {"ok": True, "saved": False, "deja_present": True, "bloque": True, "message": msg}

        conflit = f"🚨 DÉJÀ DANS {raison_conf} !" if src_conf else None
        self._sauvegarder_fenetre_precedente()

        if self.video_remplacement_en_attente:
            self.video_active_url, self.video_active_code, self.video_active_conflit = texte, "", conflit
            self.video_active_tab_id, self.video_active_source, self.video_active_ts = tab_id, source, time.monotonic()
            self.video_active_reel_tab_id = self.video_active_url_reel = ""
            msg_r = f"🔄 Remplacer '{raccourcir(self.video_remplacer_ancien_code, 14)}' ? Tape un code !"
            self._afficher_vue_attente(msg_r, coul_extra="#93c5fd", focus_code=True)
            self._afficher_toast(msg_r, bg="#1d4ed8")
            return {"ok": True, "saved": False, "remplacement_en_attente": True, "message": msg_r}

        cible_remp = self._video_codee_a_remplacer()
        if cible_remp is not None:
            anc_code, anc_url, dans_tr = cible_remp
            if self.video_active_url and not self.video_active_code:
                self._nettoyer_video_active_sans_code(sauver_corbeille=True)
            self.video_remplacement_en_attente = True
            self.video_remplacer_ancien_code, self.video_remplacer_ancien_url = anc_code, anc_url
            self.video_active_url, self.video_active_code, self.video_active_conflit = texte, "", conflit
            self.video_active_num, self.video_active_tab_id, self.video_active_source, self.video_active_ts = 1, tab_id, source, time.monotonic()
            self.video_active_reel_tab_id = self.video_active_url_reel = ""
            self.video_active_dans_transit = dans_tr
            msg_r = f"🔄 Remplacer '{raccourcir(anc_code, 14)}' ? Tape un code (sinon gardée)"
            self._afficher_vue_attente(msg_r, coul_extra="#93c5fd", focus_code=True)
            self._afficher_toast(f"🔄 Remplacer '{anc_code}' ? Tape un code !", bg="#1d4ed8")
            return {"ok": True, "saved": False, "remplacement_en_attente": True, "message": msg_r}

        if self.video_active_url and not self.video_active_code:
            if self._remplacer_lien_sans_code(self.video_active_url, texte, dans_transit=self.video_active_dans_transit):
                self.video_active_url, self.video_active_code, self.video_active_conflit, self.video_active_tab_id, self.video_active_source, self.video_active_ts = texte, "", conflit, tab_id, source, time.monotonic()
                self.video_active_reel_tab_id = self.video_active_url_reel = ""
                self._afficher_vue_attente("🔄 Ancien lien sans code remplacé !", coul_extra="#fde047", focus_code=True)
                self._afficher_toast("🔄 Nouveau lien sauvé (ancien écrasé) !", bg="#1d4ed8")
                return {"ok": True, "saved": True, "remplace": True}
            self._nettoyer_video_active_sans_code(sauver_corbeille=True)

        if self.artiste_nom or self.artiste_bd or self.lien_profil:
            if self.videos_transit:
                self._flusher_transit_dans_artiste()
            num = len(self.videos_existantes_bloc) + len(self.videos) + 1
            self._ecrire_video_disque("", texte)
            self.video_active_dans_transit, msg_ok = False, f"{'⚡' if source == 'ext' else '💾'} Lien vidéo #{num} sauvegardé !"
        else:
            num = len(self.videos_transit) + 1
            self.videos_transit.append(("", texte))
            ajouter_video_transit("", texte, FICHIER_TRANSIT)
            self._reconstruire_cache_liens()
            self.video_active_dans_transit, msg_ok = True, f"⏳ Lien sauvé dans {FICHIER_TRANSIT} !"
        self.video_active_url, self.video_active_code, self.video_active_conflit, self.video_active_num, self.video_active_tab_id, self.video_active_source, self.video_active_ts = texte, "", conflit, num, tab_id, source, time.monotonic()
        self.video_active_reel_tab_id = self.video_active_url_reel = ""
        self._afficher_vue_attente(msg_ok, coul_extra="#86efac", focus_code=True)
        self._afficher_toast(msg_ok, bg="#15803d")
        return {"ok": True, "saved": True, "remplace": False, "num": num}

    def _traiter_presse_papier(self, texte):
        if est_lien_video(texte):
            self._traiter_lien_video(texte, source="clip")
            return
        if texte.lower().startswith("http"):
            pp = nettoyer_lien_profil(texte)
            kp = cle_lien_profil(pp)
            ap = self._trouver_artiste_par_profil(pp)
            if self.lien_profil and kp and kp == cle_lien_profil(self.lien_profil):
                return
            if self.bloc_cible_idx is not None and not self.profil_ecrit_disque and (not ap or not self.artiste_bd or ap[0] == self.artiste_bd[0]):
                self.lien_profil, self.artiste_bd = pp, self.artiste_bd or ap
                self._ecrire_profil_si_besoin()
                self._afficher_vue_attente()
                return
            self._flush_autosave_si_pret()
            self._nettoyer_video_active_sans_code(sauver_corbeille=True)
            if self.videos or (self.bloc_ouvert_disque and self.profil_ecrit_disque):
                self._finaliser_bloc(autoriser_rotation=True, autoriser_reset_langue=True)
            elif self.mode_equilibre and not self.bloc_ouvert_disque:
                self._basculer_vers_fichier_equilibre(log=True, toast=True)
            b = self._trouver_bloc_dans_fichier(lien=pp, info_bd=ap)
            if b:
                self._attacher_bloc_fichier(b, info_bd=ap)
                nt = self._flusher_transit_dans_artiste()
                self._afficher_vue_attente(f"📤 {nt} vidéo(s) transférée(s)" if nt else f"ℹ️ Bloc repris ({len(self.videos_existantes_bloc)}v)", coul_extra="#ffffff" if not nt else None)
                return
            self.lien_profil = pp
            if ap and not self.artiste_bd:
                self.artiste_bd = ap
                if not self.artiste_nom:
                    self.artiste_nom, self.nom_auto_bd = ap[1], True
            self._ecrire_profil_si_besoin()
            if self.videos_transit:
                nt = self._flusher_transit_dans_artiste()
                if nt:
                    self._afficher_vue_attente(f"📤 {nt} vidéo(s) attribuée(s) !")
                    return
            self._afficher_vue_attente()
            return
        self._definir_artiste_nom(texte)

    def _boucle_events(self):
        """Boucle dédiée ultra-rapide (40ms) pour les clics vidéo / visites + contrôle live Tampermonkey."""
        try:
            if not self.en_saisie:
                self._traiter_queue_events()
                sec = int(time.monotonic())
                if sec != self._dernier_check_tm_sec:
                    self._dernier_check_tm_sec = sec
                    self._maj_statut_tm_ui(forcer=False)
        except Exception as e:
            print(f"⚠️ Erreur boucle events : {e}")
        finally:
            self.root.after(INTERVALLE_EVENTS_MS, self._boucle_events)

    def _boucle_clipboard(self):
        try:
            if not self.en_saisie:
                seq = _user32.GetClipboardSequenceNumber()
                if not self.aspiration_active:
                    self.dernier_seq, self._essais_vide = seq, 0
                elif seq != self.dernier_seq:
                    texte = lire_presse_papier(self.root)
                    if texte is not None:
                        if texte == "" and self._essais_vide < 3:
                            self._essais_vide += 1
                        else:
                            self.dernier_seq, self._essais_vide = seq, 0
                            now = time.monotonic()
                            if texte and (texte != self.dernier_clip or (now - self.dernier_clip_ts) >= 0.8):
                                ok_src, raison_src = source_copie_autorisee(texte)
                                if ok_src:
                                    self.dernier_clip, self.dernier_clip_ts = texte, now
                                    self._traiter_presse_papier(texte)
                                else:
                                    self.dernier_clip_ts = now
                                    print(f"🛡️ [COPIE IGNORÉE - {raison_src}] {raccourcir(texte, 45)}")
        except Exception as e:
            print(f"⚠️ Erreur boucle clipboard : {e}")
        finally:
            self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    def _quitter(self):
        self._flush_autosave_si_pret()
        if self._toast_timer is not None:
            try:
                self.root.after_cancel(self._toast_timer)
            except Exception:
                pass
        if self._toast_win is not None:
            try:
                self._toast_win.destroy()
            except Exception:
                pass
        if self.http_server is not None:
            try:
                self.http_server.server_close()
            except Exception:
                pass
        self._nettoyer_video_active_sans_code(sauver_corbeille=True)
        self._finaliser_bloc(autoriser_rotation=False, autoriser_reset_langue=False)
        self.root.destroy()

    def lancer(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self._quitter()


if __name__ == "__main__":
    AspirateurApp().lancer()

