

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

DB_PATH = "bm.db"
FICHIER_CODES_PHRASES = "danse2.txt"
FICHIER_SORTIE = "r tmcg.txt"
FICHIER_TRANSIT = "aspirateur.txt"

# ======================= CONFIG =======================
NB_VIDEOS_PAR_DEFAUT = 0
VERIFIER_CODE_DANSE2 = 1
VERIFIER_LIEN_BD = 1
INTERVALLE_MS = 250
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
# ======================================================

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")
INVISIBLES_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_user32.OpenClipboard.argtypes = [ctypes.c_void_p]
_user32.OpenClipboard.restype = ctypes.c_bool
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = ctypes.c_bool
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
_user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
_user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
_kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
_kernel32.OpenProcess.restype = ctypes.c_void_p
_kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
_kernel32.QueryFullProcessImageNameW.restype = ctypes.c_bool
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = ctypes.c_bool


def raccourcir(texte, max_len=40):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


def formater_duree(secondes):
    total_sec = max(0, int(round(secondes)))
    heures, reste = divmod(total_sec, 3600)
    minutes, secs = divmod(reste, 60)
    if heures > 0:
        return f"{heures}h {minutes:02d}m {secs:02d}s"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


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
        pid = ctypes.c_ulong(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = ""
        if pid.value:
            hproc = _kernel32.OpenProcess(0x1000, False, pid.value)
            if hproc:
                try:
                    sz = ctypes.c_ulong(1024)
                    pbuf = ctypes.create_unicode_buffer(sz.value)
                    if _kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(sz)):
                        exe = os.path.basename(pbuf.value).lower()
                finally:
                    _kernel32.CloseHandle(hproc)
        return exe, titre
    except Exception:
        return "", ""


def source_copie_autorisee(texte=""):
    if FILTRER_SOURCE_COPIE != 1:
        return True, ""
    exe, titre = infos_fenetre_active()
    titre_low = titre.lower()
    texte_low = (texte or "").lower()
    if exe in {a.lower() for a in APPS_BLOQUEES} or "notepad++" in titre_low:
        return False, f"appli bloquée ({exe or raccourcir(titre, 25)})"
    for mot in SITES_BLOQUES:
        if mot.strip() and mot.lower() in titre_low:
            return False, f"site bloqué ({mot})"
    if MODE_FACEBOOK_SEULEMENT == 1:
        est_nav = exe in {n.lower() for n in NAVIGATEURS}
        est_site_ok = any(mot.strip().lower() in titre_low for mot in SITES_AUTORISES if mot.strip())
        est_url_fb = ("facebook.com/" in texte_low) or ("fb.watch/" in texte_low)
        if not (est_nav and (est_site_ok or est_url_fb)):
            return False, f"hors Facebook ({exe or '?'} : {raccourcir(titre, 30)})"
    return True, ""


def nettoyer_texte_clipboard(txt):
    return INVISIBLES_RE.sub("", txt).strip() if txt else ""


def lire_presse_papier(root=None):
    CF_UNICODETEXT, CF_TEXT = 13, 1
    for _ in range(8):
        if _user32.OpenClipboard(None):
            try:
                if _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                    h_data = _user32.GetClipboardData(CF_UNICODETEXT)
                    if h_data:
                        ptr = _kernel32.GlobalLock(h_data)
                        if ptr:
                            try:
                                return nettoyer_texte_clipboard(ctypes.wstring_at(ptr))
                            finally:
                                _kernel32.GlobalUnlock(h_data)
                if _user32.IsClipboardFormatAvailable(CF_TEXT):
                    h_data = _user32.GetClipboardData(CF_TEXT)
                    if h_data:
                        ptr = _kernel32.GlobalLock(h_data)
                        if ptr:
                            try:
                                return nettoyer_texte_clipboard(ctypes.string_at(ptr).decode("mbcs", errors="replace"))
                            finally:
                                _kernel32.GlobalUnlock(h_data)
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
        return _user32.GetParent(win.winfo_id()) or win.winfo_id()
    except Exception:
        return None


def obtenir_fenetre_active():
    try:
        return _user32.GetForegroundWindow()
    except Exception:
        return None


def forcer_focus_windows(win, cible_hwnd=None):
    try:
        if cible_hwnd is None:
            win.lift()
            win.attributes("-topmost", False)
            win.attributes("-topmost", True)
            win.focus_force()
            hwnd = obtenir_hwnd_fenetre(win)
        else:
            hwnd = cible_hwnd
        if not hwnd:
            return
        fg_hwnd = _user32.GetForegroundWindow()
        if fg_hwnd and fg_hwnd != hwnd:
            cur_tid = _kernel32.GetCurrentThreadId()
            fg_tid = _user32.GetWindowThreadProcessId(fg_hwnd, None)
            if fg_tid and fg_tid != cur_tid:
                _user32.AttachThreadInput(fg_tid, cur_tid, True)
                try:
                    _user32.SetForegroundWindow(hwnd)
                finally:
                    _user32.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                _user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def enlever_accents(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", texte)
    sans_acc = "".join(c for c in nfkd if not unicodedata.combining(c))
    for k, v in {"ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"}.items():
        sans_acc = sans_acc.replace(k, v)
    return sans_acc


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def normaliser_code(code):
    return " ".join(normaliser_texte(re.sub(r"\([^)]*\)", " ", code)).split())


def cle_lien_contenu(url):
    if not url:
        return ""
    u = url.strip()
    m = re.search(r"/reel/(\d+)", u, re.IGNORECASE)
    if m:
        return f"reel:{m.group(1)}"
    m = re.search(r"/videos/(?:[^/]+/)?(\d+)", u, re.IGNORECASE)
    if m:
        return f"video:{m.group(1)}"
    m = re.search(r"[?&]v=([^&]+)", u, re.IGNORECASE)
    if m:
        return f"v:{m.group(1)}"
    return u.rstrip("/").lower()


def cle_lien_profil(url):
    if not url:
        return None
    m = MOTIF_PROFIL_ID.search(url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() != "profile.php":
        return "u:" + m.group(1).lower()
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
    if any(x in u for x in ("/watch", "/share/v", "/share/r", "fb.watch", "video.php", "/posts/", "permalink.php", "story.php")):
        return True
    return any(x in u for x in ("youtu.be/", "youtube.com/watch", "youtube.com/shorts/", "tiktok.com/", "instagram.com/reel/"))


def charger_transit(chemin=FICHIER_TRANSIT):
    if not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            lignes = [l.strip() for l in f.read().splitlines() if l.strip()]
    except OSError:
        return []
    videos, code_en_attente = [], ""
    for l in lignes:
        if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
            videos.append((code_en_attente, l))
            code_en_attente = ""
        elif not l.startswith("#"):
            code_en_attente = l
    return videos


def sauver_transit(videos, chemin=FICHIER_TRANSIT):
    try:
        if not videos:
            with open(chemin, "wb") as f:
                f.flush()
            return
        data = ("\r\n\r\n".join(f"{c}\r\n{u}" if c else u for c, u in videos) + "\r\n").encode("utf-8")
        with open(chemin, "wb") as f:
            f.write(data)
            f.flush()
    except Exception as e:
        print(f"⚠️ Erreur écriture '{chemin}' : {e}")


def ajouter_video_transit(code, url, chemin=FICHIER_TRANSIT):
    try:
        sep = b""
        if os.path.isfile(chemin):
            taille = os.path.getsize(chemin)
            if taille > 0:
                with open(chemin, "rb") as fr:
                    fr.seek(-min(4, taille), os.SEEK_END)
                    fin = fr.read().replace(b"\r\n", b"\n")
                sep = b"" if fin.endswith(b"\n\n") else (b"\r\n" if fin.endswith(b"\n") else b"\r\n\r\n")
        data = (f"{code}\r\n{url}\r\n" if code else f"{url}\r\n").encode("utf-8")
        with open(chemin, "ab") as fa:
            fa.write(sep + data)
            fa.flush()
    except Exception as e:
        print(f"⚠️ Erreur ajout dans '{chemin}' : {e}")


def vider_transit(chemin=FICHIER_TRANSIT):
    sauver_transit([], chemin)


def compter_artistes_avec_videos(chemin):
    if not os.path.isfile(chemin):
        return 0
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            texte = f.read()
    except OSError:
        return 0
    matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
    ignores = {m.lower() for m in MODELES_A_IGNORER}
    total = 0
    for i, m in enumerate(matches):
        fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        for raw in texte[m.end():fin].splitlines():
            l = raw.strip()
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                total += 1
                break
    return total


def lire_blocs_fichier(chemin):
    if not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "rb") as fb:
            raw = fb.read()
    except OSError:
        return []
    a_bom = raw.startswith(b"\xef\xbb\xbf")
    texte = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace").replace("\r\n", "\n")
    matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
    ignores = {m.lower() for m in MODELES_A_IGNORER}
    blocs = []
    for i, m in enumerate(matches):
        fin_bloc = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        lignes_info, cur = [], m.end()
        for ligne_nl in texte[m.end():fin_bloc].splitlines(keepends=True):
            ligne = ligne_nl.rstrip("\n")
            lignes_info.append((ligne.strip(), cur + len(ligne)))
            cur += len(ligne_nl)
        idx_premiere_video, videos_bloc, pos_fin_contenu = None, [], m.end()
        for idx, (l, fin_pos) in enumerate(lignes_info):
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            pos_fin_contenu = fin_pos
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                if idx_premiere_video is None:
                    idx_premiere_video = idx
                code_v = ""
                for j in range(idx - 1, -1, -1):
                    lj = lignes_info[j][0]
                    if lj:
                        if not lj.lower().startswith("http"):
                            code_v = lj
                        break
                videos_bloc.append((code_v, l))
        idx_code_avant_video = None
        if idx_premiere_video is not None:
            for j in range(idx_premiere_video - 1, -1, -1):
                if lignes_info[j][0]:
                    if not lignes_info[j][0].lower().startswith("http"):
                        idx_code_avant_video = j
                    break
        nom, lien, pos_fin_entete = "", "", m.end()
        limite = idx_premiere_video if idx_premiere_video is not None else len(lignes_info)
        for idx in range(limite):
            l, fin_pos = lignes_info[idx]
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if idx == idx_code_avant_video and (nom or (idx > 0 and lignes_info[idx - 1][0] == "")):
                continue
            if l.lower().startswith("http"):
                if not lien:
                    lien = nettoyer_lien_profil(l)
                    pos_fin_entete = fin_pos
            elif not nom:
                nom = l
                pos_fin_entete = fin_pos
        blocs.append({
            "idx": i, "nom": nom, "lien": lien, "videos": videos_bloc,
            "pos_fin_entete": pos_fin_entete, "pos_fin_contenu": pos_fin_contenu,
        })
    return blocs


def extraire_artistes_fichier(chemin):
    par_cle, ordre = {}, []
    for b in lire_blocs_fichier(chemin):
        nom, lien, nb_videos = b["nom"], b["lien"], len(b["videos"])
        if not nom and not lien:
            continue
        cle = normaliser_texte(nom) if nom else (cle_lien_profil(lien) or lien.lower())
        if cle not in par_cle:
            par_cle[cle] = [nom, lien, nb_videos]
            ordre.append(cle)
        else:
            if nom and not par_cle[cle][0]:
                par_cle[cle][0] = nom
            if lien and not par_cle[cle][1]:
                par_cle[cle][1] = lien
            par_cle[cle][2] += nb_videos
    return [(par_cle[c][0], par_cle[c][1], par_cle[c][2]) for c in ordre]


def charger_codes_danse2(chemin):
    banque = {}
    if not os.path.isfile(chemin):
        return banque
    codes_courants, phrases_courantes, phrase_en_cours = None, [], None
    ignores_mod = {m.lower() for m in MODELES_A_IGNORER}

    def clore_phrase():
        nonlocal phrase_en_cours
        if phrase_en_cours is not None:
            txt = "\n".join(x for x in phrase_en_cours if x).strip()
            if txt:
                phrases_courantes.append(txt)
        phrase_en_cours = None

    def clore_bloc():
        nonlocal codes_courants, phrases_courantes
        clore_phrase()
        if codes_courants is not None and phrases_courantes:
            for c in codes_courants:
                cle = normaliser_code(c)
                if cle not in banque:
                    banque[cle] = list(phrases_courantes)
        codes_courants, phrases_courantes = None, []

    with open(chemin, "r", encoding="utf-8-sig") as f:
        for ligne_raw in f:
            l = ligne_raw.strip()
            if not l or l.startswith("#") or l.lower() in ignores_mod:
                continue
            if l.startswith("-"):
                if codes_courants is None:
                    continue
                clore_phrase()
                phrase_en_cours = [l[1:].strip()]
            elif phrase_en_cours is not None and (l.startswith("🎶") or "@" in l):
                phrase_en_cours.append(l)
            else:
                clore_bloc()
                codes_courants = [x.strip() for x in l.split("=") if x.strip()] or None
    clore_bloc()
    return banque


def charger_donnees_bd(db_path):
    index_nom, index_ecriture, index_profil, liens_contenus, liste_artistes = {}, {}, {}, {}, []
    if not os.path.isfile(db_path):
        return index_nom, index_ecriture, index_profil, liens_contenus, liste_artistes
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    col_idx = {name: i for i, name in enumerate(cols)}
    counts_ct = dict(cur.execute("SELECT artiste_id, COUNT(*) FROM contenus GROUP BY artiste_id").fetchall())
    for r in cur.execute("SELECT * FROM artistes").fetchall():
        art_id = r[col_idx["id"]]
        art_nom = r[col_idx["nom"]]
        art_page = r[col_idx["page_code"]]
        art_lien = r[col_idx["lien_fb"]] if "lien_fb" in col_idx and r[col_idx["lien_fb"]] else ""
        info = (art_id, art_nom, art_page, counts_ct.get(art_id, 0), art_lien)
        cles_art = set()
        for c in ("id", "nom", "surnom"):
            if c in col_idx and r[col_idx[c]]:
                val = str(r[col_idx[c]])
                cle, cle_sa = normaliser_texte(val), enlever_accents(val).lower().strip()
                index_nom.setdefault(cle, []).append(info)
                cles_art.add(cle)
                if cle_sa != cle:
                    index_nom.setdefault(cle_sa, []).append(info)
                    cles_art.add(cle_sa)
        for c in ("ecriture", "ecriture2", "ecriture3"):
            if c in col_idx and r[col_idx[c]] and str(r[col_idx[c]]).strip() not in ("", "0"):
                val_e = str(r[col_idx[c]])
                cle_e, cle_e_sa = normaliser_texte(val_e), enlever_accents(val_e).lower().strip()
                index_ecriture.setdefault(cle_e, []).append(info)
                cles_art.add(cle_e)
                if cle_e_sa != cle_e:
                    index_ecriture.setdefault(cle_e_sa, []).append(info)
                    cles_art.add(cle_e_sa)
        kp = cle_lien_profil(art_lien)
        if kp:
            index_profil.setdefault(kp, []).append(info)
        liste_artistes.append((info, tuple(cles_art)))
    for cid, cart_id, cfichier, clien, cart_nom, cart_page in cur.execute("""
        SELECT c.id, c.artiste_id, c.fichier, COALESCE(c.lien_contenu, ''),
               COALESCE(a.nom, c.artiste_id), COALESCE(a.page_code, '')
        FROM contenus c LEFT JOIN artistes a ON a.id = c.artiste_id
        WHERE COALESCE(c.lien_contenu, '') != ''
    """).fetchall():
        liens_contenus[cle_lien_contenu(clien)] = (
            cart_id, os.path.basename(cfichier) if cfichier else "?", cart_nom, cart_page
        )
    conn.close()
    return index_nom, index_ecriture, index_profil, liens_contenus, liste_artistes


class AspirateurApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Aspirateur Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.fichier_sortie = FICHIER_SORTIE.strip() or "liste.txt"
        self.banque_codes = {}
        self.index_nom = {}
        self.index_ecriture = {}
        self.index_profil = {}
        self.liens_contenus = {}
        self.liste_artistes_bd = []
        self.liens_session = {}

        self.artiste_nom = None
        self.artiste_bd = None
        self.nom_auto_bd = False
        self.lien_profil = ""
        self.videos = []
        self.videos_existantes_bloc = []
        self.videos_transit = charger_transit(FICHIER_TRANSIT)
        self.bloc_cible_idx = None
        self.bloc_cible_nom = ""
        self.bloc_cible_lien = ""
        self.bloc_ouvert_disque = False
        self.nom_ecrit_disque = False
        self.profil_ecrit_disque = False
        self.en_saisie = False
        self.aspiration_active = True
        self.nb_blocs_ecrits = 0
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        self.dernier_temps_termine = time.monotonic()

        self.video_active_url = ""
        self.video_active_code = ""
        self.video_active_conflit = None
        self.video_active_dans_transit = False
        self.video_active_num = 1
        self.video_active_tab_id = ""
        self.video_active_ts = 0.0
        self._toast_win = None
        self._toast_timer = None
        self._autosave_timer = None
        self._autosave_cb = None

        self.var_pv = tk.IntVar(value=0)
        self.var_pp = tk.IntVar(value=0)
        self.var_recherche_artiste = tk.StringVar(value="")
        self.var_code_actif = tk.StringVar(value="")
        self.var_nom_video_actif = tk.StringVar(value="")

        self.queue_events = queue.Queue()
        self.http_server = None

        self.recharger_references(silent=True)
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self.dernier_clip = lire_presse_papier(self.root) or ""
        self.dernier_clip_ts = 0.0
        self._essais_vide = 0
        self._hwnd_retour = None

        if AUTO_VISITE_CHROME == 1:
            self._demarrer_serveur_visites()

        print("⚡ ASPIRATEUR PRESSE-PAPIER BLUE MUSIC ACTIF (CLIC VIDÉO + AUTOSAVE + TOAST + FILTRE FB) !")
        print(f"📄 Sortie : {self.fichier_sortie} ({self.nb_artistes_fichier} artiste(s) avec vidéos) | Codes : {FICHIER_CODES_PHRASES} ({len(self.banque_codes)} code(s))")
        if FILTRER_SOURCE_COPIE == 1:
            mode_txt = f"Sites autorisés : {SITES_AUTORISES}" if MODE_FACEBOOK_SEULEMENT == 1 else "Tout sauf bloqués"
            print(f"🛡️ Filtre source ACTIF | {mode_txt}")
        if self.videos_transit:
            print(f"⏳ {len(self.videos_transit)} vidéo(s) en attente dans {FICHIER_TRANSIT}")

        self._afficher_vue_attente()
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    def _afficher_toast(self, message, bg="#15803d", fg="#ffffff", duree_ms=2300):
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
            tw.overrideredirect(True)
            tw.attributes("-topmost", True)
            tw.configure(bg=bg)
            tk.Label(
                tw, text=message, bg=bg, fg=fg,
                font=("Segoe UI", 10, "bold"), padx=14, pady=8,
                wraplength=LARGEUR_POPUP - 20, justify="left"
            ).pack()
            tw.update_idletasks()
            rx, ry = self.root.winfo_x(), self.root.winfo_y()
            rw = self.root.winfo_width() or LARGEUR_POPUP
            tw.geometry(f"+{max(10, rx + rw - tw.winfo_reqwidth())}+{max(10, ry - tw.winfo_reqheight() - 8)}")
            self._toast_win = tw

            def fermer():
                try:
                    if self._toast_win is tw:
                        self._toast_win = None
                        self._toast_timer = None
                    tw.destroy()
                except Exception:
                    pass

            self._toast_timer = self.root.after(duree_ms, fermer)
        except Exception:
            pass

    def _demarrer_serveur_visites(self):
        app = self

        class VisiteHandler(BaseHTTPRequestHandler):
            def _envoyer_json(self, code, payload):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self):
                self._envoyer_json(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/ping"):
                    self._envoyer_json(200, {
                        "ok": True,
                        "actif": app.aspiration_active,
                        "fichier": app.fichier_sortie,
                        "video_sans_code": bool(app.video_active_url and not app.video_active_code),
                    })
                    return
                self._envoyer_json(404, {"ok": False})

            def _enfiler(self, kind, data):
                ev, res = threading.Event(), {}
                app.queue_events.put((kind, data, ev, res))
                if ev.wait(timeout=1.5):
                    self._envoyer_json(200, res)
                else:
                    self._envoyer_json(200, {"ok": True, "en_attente": True, "message": "En file d'attente"})

            def do_POST(self):
                try:
                    longueur = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(longueur).decode("utf-8", errors="replace") or "{}")
                except Exception:
                    self._envoyer_json(400, {"ok": False, "message": "JSON invalide"})
                    return
                if self.path.startswith("/visite"):
                    nom = nettoyer_texte_clipboard(str(data.get("nom", "")))
                    url = nettoyer_texte_clipboard(str(data.get("url", "")))
                    if not url or not url.lower().startswith("http"):
                        self._envoyer_json(400, {"ok": False, "message": "URL invalide"})
                        return
                    self._enfiler("visite", {"nom": nom, "url": url})
                    return
                if self.path.startswith("/video"):
                    url = nettoyer_texte_clipboard(str(data.get("url", "")))
                    if not url or not est_lien_video(url):
                        self._envoyer_json(400, {"ok": False, "message": "URL vidéo invalide"})
                        return
                    self._enfiler("video", {
                        "url": url,
                        "nom": nettoyer_texte_clipboard(str(data.get("nom", ""))),
                        "profil_url": nettoyer_texte_clipboard(str(data.get("profil_url", ""))),
                        "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", ""))),
                    })
                    return
                if self.path.startswith("/onglet"):
                    self._enfiler("onglet", {
                        "url": nettoyer_texte_clipboard(str(data.get("url", ""))),
                        "tab_id": nettoyer_texte_clipboard(str(data.get("tab_id", ""))),
                    })
                    return
                self._envoyer_json(404, {"ok": False})

            def log_message(self, format, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_AUTO_VISITE), VisiteHandler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur local actif sur http://127.0.0.1:{PORT_AUTO_VISITE} (/visite, /video, /onglet)")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_AUTO_VISITE} occupé — auto-visite désactivée ({e}).")

    def _traiter_queue_events(self):
        while not self.queue_events.empty():
            try:
                kind, data, ev, res = self.queue_events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "visite":
                    res.update(self._enregistrer_visite_auto(data["nom"], data["url"]))
                elif kind == "video":
                    res.update(self._enregistrer_video_auto(
                        data["url"], nom=data["nom"], profil_url=data["profil_url"], tab_id=data["tab_id"]
                    ))
                elif kind == "onglet":
                    res.update(self._traiter_changement_onglet(url=data["url"], tab_id=data["tab_id"]))
                else:
                    res.update({"ok": False, "message": f"Type inconnu: {kind}"})
            except Exception as e:
                print(f"⚠️ Erreur événement ({kind}) : {e}")
                res.update({"ok": False, "message": f"Erreur: {e}"})
            finally:
                ev.set()

    def _lire_fichier_lignes_raw(self, chemin):
        if not os.path.isfile(chemin):
            return None
        with open(chemin, "rb") as fb:
            raw = fb.read()
        a_bom = raw.startswith(b"\xef\xbb\xbf")
        brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
        nl = "\r\n" if "\r\n" in brut else "\n"
        return a_bom, nl, brut.replace("\r\n", "\n").split("\n")

    def _ecrire_fichier_lignes_atomique(self, chemin, a_bom, nl, lignes):
        data = nl.join(lignes).encode("utf-8")
        if a_bom:
            data = b"\xef\xbb\xbf" + data
        tmp_path = chemin + ".tmp"
        with open(tmp_path, "wb") as ft:
            ft.write(data)
            ft.flush()
            os.fsync(ft.fileno())
        os.replace(tmp_path, chemin)

    def _remplacer_lien_sans_code(self, ancien_url, nouveau_url, dans_transit=False):
        cle_anc = cle_lien_contenu(ancien_url)
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                c, u = self.videos_transit[idx]
                if not c and cle_lien_contenu(u) == cle_anc:
                    self.videos_transit[idx] = ("", nouveau_url)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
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
                return True
        return False

    def _supprimer_lien_sans_code(self, url, dans_transit=False):
        cle_c = cle_lien_contenu(url)
        if not cle_c:
            return False
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                c, u = self.videos_transit[idx]
                if not c and cle_lien_contenu(u) == cle_c:
                    self.videos_transit.pop(idx)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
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
                return True
        return False

    def _ecrire_ou_remplacer_code(self, url, nouveau_code, ancien_code="", dans_transit=False):
        cle_c = cle_lien_contenu(url)
        if dans_transit:
            for idx in range(len(self.videos_transit) - 1, -1, -1):
                c, u = self.videos_transit[idx]
                if cle_lien_contenu(u) == cle_c:
                    self.videos_transit[idx] = (nouveau_code, u)
                    sauver_transit(self.videos_transit, FICHIER_TRANSIT)
                    return True
            self.videos_transit.append((nouveau_code, url))
            ajouter_video_transit(nouveau_code, url, FICHIER_TRANSIT)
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

    def _nettoyer_video_active_sans_code(self):
        self._annuler_autosave()
        supprime = False
        if self.video_active_url and not self.video_active_code:
            supprime = self._supprimer_lien_sans_code(
                self.video_active_url, dans_transit=self.video_active_dans_transit
            )
            if supprime:
                print(f"🧹 Lien sans code supprimé : {raccourcir(self.video_active_url, 55)}")
        self.video_active_url = ""
        self.video_active_code = ""
        self.video_active_conflit = None
        self.video_active_dans_transit = False
        self.video_active_tab_id = ""
        self.video_active_ts = 0.0
        return supprime

    def _traiter_changement_onglet(self, url="", tab_id=""):
        if not self.aspiration_active:
            return {"ok": True, "pause": True, "supprime": False}
        self._flush_autosave_si_pret()
        if not (self.video_active_url and not self.video_active_code):
            return {"ok": True, "supprime": False}
        if tab_id and self.video_active_tab_id and tab_id == self.video_active_tab_id:
            return {"ok": True, "supprime": False}
        if url and cle_lien_contenu(url) == cle_lien_contenu(self.video_active_url):
            return {"ok": True, "supprime": False}
        if url and est_lien_video(url) and (time.monotonic() - self.video_active_ts) < 2.5:
            return {"ok": True, "supprime": False}
        supprime = self._nettoyer_video_active_sans_code()
        if supprime:
            msg = "🧹 Lien sans code supprimé (nouvel onglet)"
            self._afficher_vue_attente(msg, coul_extra="#fde047")
            self._afficher_toast(msg, bg="#52525b")
            return {"ok": True, "supprime": True, "message": msg}
        return {"ok": True, "supprime": False}

    def _enregistrer_video_auto(self, url_recue, nom="", profil_url="", tab_id=""):
        if not self.aspiration_active:
            return {"ok": True, "pause": True, "saved": False, "message": "Aspiration en pause"}
        if profil_url:
            profil_propre = nettoyer_lien_profil(profil_url)
            kp_clic = cle_lien_profil(profil_propre)
            kp_actif = cle_lien_profil(self.lien_profil) if self.lien_profil else None
            if kp_clic and (not self.lien_profil or kp_clic != kp_actif):
                self._enregistrer_visite_auto(nom, profil_propre)
        return self._traiter_lien_video(url_recue, tab_id=tab_id, source="clic")

    def _enregistrer_visite_auto(self, nom_recu, url_recue):
        if not self.aspiration_active:
            return {"ok": True, "pause": True, "saved": False, "message": "Aspiration en pause"}
        profil_propre = nettoyer_lien_profil(url_recue)
        kp_nouveau = cle_lien_profil(profil_propre)
        nom_propre = next((l.strip() for l in nom_recu.splitlines() if l.strip()), "")
        info_bd = self._trouver_artiste_par_profil(profil_propre) or (self._trouver_artiste_par_nom(nom_propre) if nom_propre else None)
        existe_bd = info_bd is not None
        nom_affiche = nom_propre or (info_bd[1] if info_bd else profil_propre)

        meme_profil_actif = bool(self.lien_profil and kp_nouveau and kp_nouveau == cle_lien_profil(self.lien_profil))
        meme_nom_actif = bool(nom_propre and self.artiste_nom and (
            normaliser_texte(nom_propre) == normaliser_texte(self.artiste_nom)
            or enlever_accents(nom_propre).lower().strip() == enlever_accents(self.artiste_nom).lower().strip()
        ))
        if meme_profil_actif or (meme_nom_actif and not self.lien_profil):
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
            if existe_bd:
                msg, coul = f"⚠️ EXISTE DÉJÀ EN BD : {info_bd[1]} [{info_bd[2]}, {info_bd[3]}v]", "#fde047"
            elif self.bloc_cible_idx is not None:
                msg, coul = f"ℹ️ Bloc actif : {raccourcir(nom_affiche, 26)}", "#ffffff"
            else:
                msg, coul = f"💾 Déjà sauvé : {raccourcir(nom_affiche, 26)}", "#86efac"
            if modifie:
                print(f"🔄 Visite auto complétée : {self.artiste_nom} | {self.lien_profil}")
                if not (self.video_active_url and not self.video_active_code):
                    self._afficher_vue_attente(msg, coul_extra=coul)
            return {
                "ok": True, "saved": modifie, "existe_bd": existe_bd,
                "existe_fichier": self.bloc_cible_idx is not None,
                "nom": self.artiste_nom or nom_affiche,
                "page": info_bd[2] if info_bd else "",
                "nb_videos": info_bd[3] if info_bd else 0,
                "message": msg,
            }

        self._flush_autosave_si_pret()
        supprime_sans_code = self._nettoyer_video_active_sans_code()
        if self.artiste_nom or self.lien_profil or self.bloc_ouvert_disque or self.videos:
            self._finaliser_bloc()

        bloc_existant = self._trouver_bloc_dans_fichier(nom=nom_propre or None, lien=profil_propre, info_bd=info_bd)
        if bloc_existant:
            self._attacher_bloc_fichier(bloc_existant, info_bd=info_bd)
            if nom_propre and not self.nom_ecrit_disque:
                self.artiste_nom = nom_propre
                self._ecrire_nom_si_besoin()
            if profil_propre and not self.profil_ecrit_disque:
                self.lien_profil = profil_propre
                self._ecrire_profil_si_besoin()
            nb_v_fic = len(self.videos_existantes_bloc)
            if existe_bd:
                msg, coul = f"⚠️ EXISTE EN BD ({info_bd[2]}, {info_bd[3]}v) & FICHIER ({nb_v_fic}v) — bloc repris !", "#fca5a5"
            else:
                msg, coul = f"ℹ️ DÉJÀ DANS {self.fichier_sortie} ({nb_v_fic}v) — bloc repris !", "#ffffff"
            if self.videos_transit:
                msg += f" | ⏳ {len(self.videos_transit)}v en transit"
            if supprime_sans_code:
                msg += " | 🧹 Lien sans code supprimé"
            print(f"🌐 [AUTO] {msg} | {self.artiste_nom or profil_propre}")
            self._afficher_vue_attente(msg, coul_extra=coul)
            if supprime_sans_code:
                self._afficher_toast("🧹 Lien sans code supprimé (nouvel onglet)", bg="#52525b")
            return {
                "ok": True, "saved": False, "existe_bd": existe_bd, "existe_fichier": True,
                "supprime_sans_code": supprime_sans_code, "nom": self.artiste_nom or nom_affiche,
                "page": info_bd[2] if info_bd else "", "nb_videos": info_bd[3] if info_bd else nb_v_fic,
                "message": msg,
            }

        self.artiste_nom = nom_propre or (info_bd[1] if info_bd else "")
        self.lien_profil = profil_propre
        self.artiste_bd = info_bd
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
        if existe_bd:
            msg, coul = f"⚠️ EXISTE DÉJÀ EN BD ({info_bd[2]}, {info_bd[3]}v) — sauvé quand même !", "#fca5a5"
        else:
            msg, coul = f"💾 Auto-sauvé : {raccourcir(self.artiste_nom or profil_propre, 28)}", "#86efac"
        if self.videos_transit:
            msg += f" | ⏳ {len(self.videos_transit)}v en transit"
        if supprime_sans_code:
            msg += " | 🧹 Lien sans code supprimé"
        print(f"🌐 [AUTO] {msg} | {self.lien_profil}")
        self._afficher_vue_attente(msg, coul_extra=coul)
        if supprime_sans_code:
            self._afficher_toast("🧹 Lien sans code supprimé (nouvel onglet)", bg="#52525b")
        return {
            "ok": True, "saved": True, "existe_bd": existe_bd, "existe_fichier": False,
            "supprime_sans_code": supprime_sans_code, "nom": self.artiste_nom or nom_affiche,
            "page": info_bd[2] if info_bd else "", "nb_videos": info_bd[3] if info_bd else 0,
            "message": msg,
        }

    def _sauvegarder_fenetre_precedente(self):
        fg, mon_hwnd = obtenir_fenetre_active(), obtenir_hwnd_fenetre(self.root)
        if fg and fg != mon_hwnd:
            self._hwnd_retour = fg

    def _restaurer_fenetre_precedente(self):
        if self._hwnd_retour:
            hwnd = self._hwnd_retour
            self._hwnd_retour = None
            self.root.after(30, lambda: forcer_focus_windows(self.root, cible_hwnd=hwnd))

    def _texte_entete_fichier(self):
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        return f"{self.nb_artistes_fichier} {'artiste' if self.nb_artistes_fichier <= 1 else 'artistes'} , {raccourcir(self.fichier_sortie, 15)}"

    def _placer_en_bas_a_droite(self):
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        self.root.geometry(f"{LARGEUR_POPUP}x{h}+{max(10, sw - LARGEUR_POPUP - 25)}+{max(10, sh - h - 90)}")

    def _vider_fenetre(self):
        for w in self.root.winfo_children():
            w.destroy()

    def _ajouter_au_fichier(self, texte, avant_nouveau_bloc=False):
        try:
            sep = b""
            if avant_nouveau_bloc and os.path.isfile(self.fichier_sortie):
                taille = os.path.getsize(self.fichier_sortie)
                if taille > 0:
                    with open(self.fichier_sortie, "rb") as fr:
                        fr.seek(-min(6, taille), os.SEEK_END)
                        fin = fr.read().replace(b"\r\n", b"\n")
                    sep = b"" if fin.endswith(b"\n\n\n") else (b"\r\n" if fin.endswith(b"\n\n") else (b"\r\n\r\n" if fin.endswith(b"\n") else b"\r\n\r\n\r\n"))
            with open(self.fichier_sortie, "ab") as fa:
                fa.write(sep + texte.replace("\n", "\r\n").encode("utf-8"))
                fa.flush()
        except Exception as e:
            print(f"⚠️ Erreur d'ajout dans '{self.fichier_sortie}' : {e}")

    def _inserer_dans_fichier_a_position(self, pos, insertion):
        if not os.path.isfile(self.fichier_sortie):
            return False
        try:
            with open(self.fichier_sortie, "rb") as fb:
                raw = fb.read()
            a_bom = raw.startswith(b"\xef\xbb\xbf")
            brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
            nl = "\r\n" if "\r\n" in brut else "\n"
            texte_norm = brut.replace("\r\n", "\n")
            if pos < 0 or pos > len(texte_norm):
                return False
            nouveau_norm = texte_norm[:pos] + insertion + texte_norm[pos:]
            if len(nouveau_norm) <= len(texte_norm):
                return False
            data = nouveau_norm.replace("\n", nl).encode("utf-8")
            if a_bom:
                data = b"\xef\xbb\xbf" + data
            tmp_path = self.fichier_sortie + ".tmp"
            with open(tmp_path, "wb") as ft:
                ft.write(data)
                ft.flush()
                os.fsync(ft.fileno())
            os.replace(tmp_path, self.fichier_sortie)
            return True
        except Exception as e:
            print(f"⚠️ Erreur d'insertion dans '{self.fichier_sortie}' : {e}")
            return False

    def _blocs_correspondent(self, b, nom=None, lien=None, info_bd=None):
        if lien and b["lien"]:
            kp_a, kp_b = cle_lien_profil(lien), cle_lien_profil(b["lien"])
            if kp_a and kp_b and kp_a == kp_b:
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
            kp_bd, kp_b = cle_lien_profil(info_bd[4]), cle_lien_profil(b["lien"])
            if kp_bd and kp_b and kp_bd == kp_b:
                return True
        return False

    def _trouver_bloc_dans_fichier(self, nom=None, lien=None, info_bd=None):
        for b in reversed(lire_blocs_fichier(self.fichier_sortie)):
            if self._blocs_correspondent(b, nom=nom, lien=lien, info_bd=info_bd):
                return b
        return None

    def _localiser_bloc_cible(self):
        if self.bloc_cible_idx is None:
            return None
        blocs = lire_blocs_fichier(self.fichier_sortie)
        if 0 <= self.bloc_cible_idx < len(blocs):
            b = blocs[self.bloc_cible_idx]
            if self._blocs_correspondent(b, nom=self.bloc_cible_nom, lien=self.bloc_cible_lien, info_bd=self.artiste_bd):
                return b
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
        self.bloc_ouvert_disque = True
        self.nom_ecrit_disque, self.profil_ecrit_disque = bool(bloc["nom"]), bool(bloc["lien"])
        self.nom_auto_bd = False
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _ouvrir_entete_disque_si_pret(self):
        if self.bloc_ouvert_disque:
            return
        nom_a_ecrire = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        if not nom_a_ecrire and not self.lien_profil:
            return
        flags = (["pv"] if self.var_pv.get() == 1 else []) + (["pp"] if self.var_pp.get() == 1 else [])
        lignes = ["** " + " ".join(flags) if flags else "**"]
        if nom_a_ecrire:
            lignes.append(nom_a_ecrire)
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
            bloc = self._localiser_bloc_cible()
            if bloc and self._inserer_dans_fichier_a_position(bloc["pos_fin_entete"], f"\n{self.artiste_nom}"):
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
            bloc = self._localiser_bloc_cible()
            if bloc and self._inserer_dans_fichier_a_position(bloc["pos_fin_entete"], f"\n{self.lien_profil}"):
                self.profil_ecrit_disque, self.bloc_cible_lien = True, self.lien_profil
                return
        if self.bloc_ouvert_disque:
            self._ajouter_au_fichier(f"{self.lien_profil}\n")
            self.profil_ecrit_disque = True
        else:
            self._ouvrir_entete_disque_si_pret()

    def _ecrire_video_disque(self, code, url):
        bloc_txt = f"\n\n{code}\n{url}" if code else f"\n\n{url}"
        ajout_txt = f"\n{code}\n{url}\n" if code else f"\n{url}\n"
        if self.bloc_cible_idx is not None:
            bloc = self._localiser_bloc_cible()
            if bloc:
                if not self.nom_ecrit_disque and self.artiste_nom:
                    self._ecrire_nom_si_besoin()
                    bloc = self._localiser_bloc_cible()
                if not self.profil_ecrit_disque and self.lien_profil:
                    self._ecrire_profil_si_besoin()
                    bloc = self._localiser_bloc_cible()
                if bloc and self._inserer_dans_fichier_a_position(bloc["pos_fin_contenu"], bloc_txt):
                    self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                    return
            self.bloc_cible_idx = None
            self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        if not self.bloc_ouvert_disque:
            self._ouvrir_entete_disque_si_pret()
        self._ajouter_au_fichier(ajout_txt)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)

    def _flusher_transit_dans_artiste(self):
        if not self.videos_transit or not (self.artiste_nom or self.lien_profil or self.artiste_bd):
            return 0
        nb_ajoutes = 0
        for code, url in self.videos_transit:
            if not code:
                continue
            cle_v = cle_lien_contenu(url)
            if any(cle_lien_contenu(v[1]) == cle_v for v in (self.videos_existantes_bloc + self.videos)):
                continue
            self.videos.append((code, url))
            self._ecrire_video_disque(code, url)
            nb_ajoutes += 1
        if self.bloc_cible_idx is None:
            bloc_cree = self._trouver_bloc_dans_fichier(nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
            if bloc_cree:
                self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bloc_cree["idx"], bloc_cree["nom"], bloc_cree["lien"]
        self.videos_transit = []
        vider_transit(FICHIER_TRANSIT)
        if nb_ajoutes > 0:
            print(f"📤 {nb_ajoutes} vidéo(s) transférée(s) depuis {FICHIER_TRANSIT} -> {self.fichier_sortie}")
        return nb_ajoutes

    def _texte_statut_courant(self):
        if not self.aspiration_active:
            return "⏸️ Aspiration DÉSACTIVÉE — copies, clics et visites ignorés"
        if not self.artiste_nom and not self.lien_profil:
            if self.videos_transit:
                codes_t = raccourcir(", ".join((c or "?") for c, _ in self.videos_transit), 35)
                return f"⏳ {len(self.videos_transit)} vidéo(s) en transit ({codes_t}) — copie nom/lien !"
            return "Clique une vidéo OU copie nom/lien -> vidéos"
        nb_exist, nb_nouv = len(self.videos_existantes_bloc), len(self.videos)
        total_v = nb_exist + nb_nouv
        if total_v > 0:
            cible = f"/{NB_VIDEOS_PAR_DEFAUT}" if NB_VIDEOS_PAR_DEFAUT > 0 else ""
            codes_txt = raccourcir(", ".join(c or "?" for c, _ in (self.videos_existantes_bloc + self.videos)), 42)
            if nb_exist > 0 and nb_nouv == 0:
                return f"💾 {nb_exist}{cible} déjà dans ce bloc ({codes_txt}) — clique/copie pour compléter"
            if nb_exist > 0:
                return f"💾 {total_v}{cible} vidéo(s) ({nb_exist} déjà + {nb_nouv} ajoutée(s) : {codes_txt})"
            return f"💾 {nb_nouv}{cible} vidéo(s) ajoutée(s) ({codes_txt})"
        if not self.artiste_nom:
            return f"⚠️ Nom manquant | 🔗 {raccourcir(self.lien_profil, 38)}"
        if self.lien_profil:
            return f"🔗 {raccourcir(self.lien_profil, 50)}"
        return "✅ Prêt — clique/copie les vidéos" if self.artiste_bd else "⚠️ Lien manquant"

    def recharger_references(self, silent=False):
        self.banque_codes = charger_codes_danse2(FICHIER_CODES_PHRASES)
        self.index_nom, self.index_ecriture, self.index_profil, self.liens_contenus, self.liste_artistes_bd = charger_donnees_bd(DB_PATH)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        if not silent:
            self.videos_transit = charger_transit(FICHIER_TRANSIT)
            if self.artiste_nom or self.lien_profil:
                self.artiste_bd = (self._trouver_artiste_par_nom(self.artiste_nom) if self.artiste_nom else None) or (self._trouver_artiste_par_profil(self.lien_profil) if self.lien_profil else None)
                bloc = self._localiser_bloc_cible() or self._trouver_bloc_dans_fichier(nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd)
                if bloc:
                    self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = bloc["idx"], bloc["nom"], bloc["lien"]
                    self.bloc_ouvert_disque = True
                    self.nom_ecrit_disque, self.profil_ecrit_disque = bool(bloc["nom"]), bool(bloc["lien"])
                    cles_disque = {cle_lien_contenu(v[1]) for v in bloc["videos"]}
                    self.videos = [v for v in self.videos if cle_lien_contenu(v[1]) in cles_disque]
                    cles_exclure = {cle_lien_contenu(v[1]) for v in self.videos}
                    if self.video_active_url and not self.video_active_code:
                        cles_exclure.add(cle_lien_contenu(self.video_active_url))
                    self.videos_existantes_bloc = [v for v in bloc["videos"] if cle_lien_contenu(v[1]) not in cles_exclure]
            self.dernier_clip = ""
            print(f"🔄 Rechargé : {len(self.banque_codes)} code(s), {len(self.liste_artistes_bd)} artiste(s), {self.nb_artistes_fichier} dans '{self.fichier_sortie}'.")
            if not self.en_saisie:
                self._afficher_vue_attente("🔄 BD, danse2.txt et fichier rechargés !")

    def _basculer_aspiration(self):
        self.aspiration_active = not self.aspiration_active
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._essais_vide = 0
        clip_now = lire_presse_papier(self.root)
        if clip_now is not None:
            self.dernier_clip, self.dernier_clip_ts = clip_now, time.monotonic()
        msg = "🟢 Aspiration ACTIVÉE — prêt !" if self.aspiration_active else "🔴 Aspiration DÉSACTIVÉE — Ctrl+C, clics et visites ignorés"
        print(msg)
        self._afficher_vue_attente(msg)

    def _trouver_artiste_par_nom(self, nom):
        cle = normaliser_texte(nom)
        cle_sa = enlever_accents(nom).lower().strip()
        slug, slug_sa = re.sub(r"\s+", "-", cle), re.sub(r"\s+", "-", cle_sa)
        cands = (
            self.index_nom.get(cle) or self.index_nom.get(cle_sa)
            or self.index_nom.get(slug) or self.index_nom.get(slug_sa)
            or self.index_ecriture.get(cle) or self.index_ecriture.get(cle_sa)
        )
        return cands[0] if cands else None

    def _chercher_artistes_live(self, texte, inclure_page=False):
        cle, cle_sa = normaliser_texte(texte), enlever_accents(texte).lower().strip()
        if not cle:
            return [], []
        exacts, proches, vus_exacts, vus_proches = [], [], set(), set()
        for info, cles_art in self.liste_artistes_bd:
            art_id, page_c = info[0], normaliser_texte(info[2])
            if any(c == cle or (cle_sa and c == cle_sa) for c in cles_art):
                if art_id not in vus_exacts:
                    vus_exacts.add(art_id)
                    exacts.append(info)
            elif any(cle in c or (cle_sa and cle_sa in c) for c in cles_art) or (inclure_page and cle in page_c):
                if art_id not in vus_proches and art_id not in vus_exacts:
                    vus_proches.add(art_id)
                    proches.append(info)
        proches.sort(key=lambda x: (not (x[1].lower().startswith(cle) or (cle_sa and enlever_accents(x[1]).lower().startswith(cle_sa))), x[1].lower()))
        return exacts, proches

    def _trouver_artiste_par_profil(self, url):
        kp = cle_lien_profil(url)
        cands = self.index_profil.get(kp) if kp else None
        return cands[0] if cands else None

    def _finaliser_bloc(self):
        if self.videos:
            nom_a_ecrire = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
            for _, lien in self.videos:
                self.liens_session[cle_lien_contenu(lien)] = nom_a_ecrire
            self.nb_blocs_ecrits += 1
            print(f"🎉 Artiste #{self.nb_blocs_ecrits} clôturé : '{nom_a_ecrire}' ({len(self.videos_existantes_bloc) + len(self.videos)}v)\n")
        self.artiste_nom, self.artiste_bd, self.nom_auto_bd, self.lien_profil = None, None, False, ""
        self.videos, self.videos_existantes_bloc = [], []
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _selectionner_artiste_existant(self, info_bd=None, nom_libre="", lien_libre=""):
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code()
        if self.videos or self.bloc_ouvert_disque:
            self._finaliser_bloc()
        self.dernier_clip = ""
        nom_cible = info_bd[1] if info_bd else nom_libre
        lien_cible = (nettoyer_lien_profil(info_bd[4]) if info_bd and info_bd[4] else "") or lien_libre
        bloc_existant = self._trouver_bloc_dans_fichier(nom=nom_cible, lien=lien_cible, info_bd=info_bd)
        if bloc_existant:
            self._attacher_bloc_fichier(bloc_existant, info_bd=info_bd)
            nb_t = self._flusher_transit_dans_artiste()
            total_v = len(self.videos_existantes_bloc) + len(self.videos)
            msg_ui = f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom, 22)}' ({total_v}v)" if nb_t > 0 else f"ℹ️ '{raccourcir(self.artiste_nom, 24)}' ({total_v}v dans ce bloc) — bloc repris !"
            self.var_recherche_artiste.set("")
            self._afficher_vue_attente(msg_ui, coul_extra="#ffffff" if nb_t == 0 else None)
            return
        self.artiste_bd = info_bd
        self.artiste_nom = info_bd[1] if info_bd else nom_libre
        self.lien_profil = lien_cible
        self.nom_auto_bd = False
        self.videos, self.videos_existantes_bloc = [], []
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self.var_recherche_artiste.set("")
        msg_ui = f"🎯 Prêt pour '{raccourcir(self.artiste_nom, 28)}' — clique/copie ses vidéos !"
        if self.videos_transit:
            nb_t = self._flusher_transit_dans_artiste()
            if nb_t > 0:
                msg_ui = f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(self.artiste_nom, 24)}' !"
        self._afficher_vue_attente(msg_ui)

    def _cliquer_temps(self):
        maintenant = time.monotonic()
        duree_txt = formater_duree(maintenant - self.dernier_temps_termine)
        self.dernier_temps_termine, self.dernier_clip = maintenant, ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        print(f"⏱️ Temps écoulé : {duree_txt}\n")
        self._afficher_vue_attente(f"⏱️ Temps fait : {duree_txt}")

    def _terminer_artiste_manuel(self):
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code()
        nom_avant = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        avait = bool(self.artiste_nom or self.artiste_bd or self.lien_profil or self.videos or self.bloc_ouvert_disque)
        self._finaliser_bloc()
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente(f"✅ '{raccourcir(nom_avant, 24) if nom_avant else 'artiste'}' terminé — prêt pour le suivant !" if avait else "ℹ️ Aucun artiste en cours")

    def _reset_memoire(self):
        self._nettoyer_video_active_sans_code()
        if not self.artiste_nom and not self.lien_profil and self.videos_transit:
            self.videos_transit = []
            vider_transit(FICHIER_TRANSIT)
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            self._afficher_vue_attente(f"🗑️ {FICHIER_TRANSIT} vidé (fichier principal intact)")
            return
        self.artiste_nom, self.artiste_bd, self.nom_auto_bd, self.lien_profil = None, None, False, ""
        self.videos, self.videos_existantes_bloc = [], []
        self.bloc_cible_idx, self.bloc_cible_nom, self.bloc_cible_lien = None, "", ""
        self.bloc_ouvert_disque = self.nom_ecrit_disque = self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente("🔄 Prêt pour un nouvel artiste (fichier intact)")

    def _annuler_derniere_video(self):
        if self.video_active_url and not self.video_active_code:
            self._nettoyer_video_active_sans_code()
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            self._afficher_vue_attente("🧹 Lien sans code retiré")
            self._afficher_toast("🧹 Lien sans code supprimé", bg="#52525b")
            return
        if self.videos:
            code, url_ret = self.videos.pop()
            if cle_lien_contenu(url_ret) == cle_lien_contenu(self.video_active_url):
                self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                self.video_active_ts = 0.0
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            self._afficher_vue_attente(f"↩️ Retirée en mémoire ({code}) — fichier intact")
        elif self.videos_transit:
            code, url_ret = self.videos_transit.pop()
            if cle_lien_contenu(url_ret) == cle_lien_contenu(self.video_active_url):
                self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                self.video_active_ts = 0.0
            sauver_transit(self.videos_transit, FICHIER_TRANSIT)
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            self._afficher_vue_attente(f"↩️ Retirée du transit ({code})")
        else:
            self._afficher_vue_attente()

    def _definir_artiste_nom(self, nom_copie):
        nom_copie = next((l.strip() for l in nom_copie.splitlines() if l.strip()), "")
        if not nom_copie:
            return
        art_par_nom = self._trouver_artiste_par_nom(nom_copie)
        if self.bloc_cible_idx is not None:
            meme_nom = self.artiste_nom and (
                normaliser_texte(self.artiste_nom) == normaliser_texte(nom_copie)
                or enlever_accents(self.artiste_nom).lower().strip() == enlever_accents(nom_copie).lower().strip()
            )
            meme_bd = art_par_nom and self.artiste_bd and (art_par_nom[0] == self.artiste_bd[0])
            if meme_nom or meme_bd:
                self._afficher_vue_attente("👤 Même artiste déjà sélectionné")
                return
            if not self.nom_ecrit_disque and (not art_par_nom or not self.artiste_bd or art_par_nom[0] == self.artiste_bd[0]):
                self.artiste_nom = nom_copie
                if not self.artiste_bd:
                    self.artiste_bd = art_par_nom
                self._ecrire_nom_si_besoin()
                self._afficher_vue_attente()
                return
        self._flush_autosave_si_pret()
        self._nettoyer_video_active_sans_code()
        if self.videos or (self.bloc_ouvert_disque and self.nom_ecrit_disque):
            self._finaliser_bloc()
        elif self.lien_profil and self.nom_auto_bd and self.artiste_bd:
            if (art_par_nom and art_par_nom[0] != self.artiste_bd[0]) or not art_par_nom:
                self._finaliser_bloc()
        bloc_existant = self._trouver_bloc_dans_fichier(nom=nom_copie, info_bd=art_par_nom)
        if bloc_existant:
            self._attacher_bloc_fichier(bloc_existant, info_bd=art_par_nom)
            nb_t = self._flusher_transit_dans_artiste()
            total_v = len(self.videos_existantes_bloc) + len(self.videos)
            msg = f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom, 22)}' ({total_v}v)" if nb_t > 0 else f"ℹ️ Bloc existant repris ({total_v}v) — clique/copie les vidéos"
            self._afficher_vue_attente(msg, coul_extra="#ffffff" if nb_t == 0 else None)
            return
        self.artiste_nom, self.nom_auto_bd = nom_copie, False
        self.artiste_bd = art_par_nom or (self._trouver_artiste_par_profil(self.lien_profil) if self.lien_profil else None)
        self._ecrire_nom_si_besoin()
        if self.videos_transit:
            nb_t = self._flusher_transit_dans_artiste()
            if nb_t > 0:
                self._afficher_vue_attente(f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(nom_copie, 22)}' !")
                return
        self._afficher_vue_attente()

    def _note_flag(self):
        if self.bloc_ouvert_disque:
            print("ℹ️ Mode ajout pur : coche pv/pp avant la 1ère vidéo / le nom.")

    def _ignorer_video_active(self):
        self._annuler_autosave()
        supprime = False
        if not self.video_active_code:
            supprime = self._nettoyer_video_active_sans_code()
            msg = "⏭️ Vidéo ignorée (lien supprimé)"
        else:
            self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
            self.video_active_conflit, self.video_active_dans_transit, self.video_active_ts = None, False, 0.0
            msg = None
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._afficher_vue_attente(msg)
        if supprime:
            self._afficher_toast("🧹 Lien sans code supprimé", bg="#52525b")
        self._restaurer_fenetre_precedente()

    def _afficher_vue_attente(self, msg_extra=None, coul_extra=None, focus_code=False):
        self._annuler_autosave()
        self._vider_fenetre()
        self.root.title("Aspirateur Blue Music" if self.aspiration_active else "⏸️ DÉSACTIVÉ — Aspirateur Blue Music")
        self.root.unbind("<Return>")
        self.root.unbind("<Control-Return>")
        self.root.unbind("<Escape>")
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

        frame_top = tk.Frame(self.root, bg="#18181b")
        frame_top.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(frame_top, text=self._texte_entete_fichier(), bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        tk.Button(frame_top, text="🔄 BD", command=lambda: self.recharger_references(silent=False), bg="#2563eb", fg="white", relief="flat", padx=6, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")
        tk.Button(frame_top, text="📂 Changer", command=lambda: self._ouvrir_selecteur_fichier(self._afficher_vue_attente), bg="#3f3f46", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 4))
        tk.Button(frame_top, text="➕ Existant", command=lambda: self._ouvrir_selecteur_artiste_existant(self._afficher_vue_attente), bg="#0f766e", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 4))

        frame_art_row = tk.Frame(self.root, bg="#18181b")
        frame_art_row.pack(fill="x", padx=12, pady=2)
        if (self.artiste_nom or self.lien_profil) and not self.artiste_bd and self.lien_profil:
            nom_aff_s = raccourcir(self.artiste_nom, 18) if self.artiste_nom else "⚠️ Nom manquant"
            tag_fic = f" | Fic:{len(self.videos_existantes_bloc) + len(self.videos)}v" if self.bloc_cible_idx is not None else ""
            fc = tk.Frame(frame_art_row, bg="#27272a", padx=8, pady=6)
            fc.pack(side="left", fill="x", expand=True)
            tk.Label(fc, text=f"👤 {nom_aff_s} ", bg="#27272a", fg="#ffffff", font=("Segoe UI", 9, "bold")).pack(side="left")
            tk.Label(fc, text="[NOUVEAU | ", bg="#27272a", fg="#fde047", font=("Segoe UI", 9, "bold")).pack(side="left")
            tk.Label(fc, text="✅ ", bg="#27272a", fg="white", font=("Segoe UI", 9)).pack(side="left")
            tk.Label(fc, text="Profil OK", bg="#27272a", fg="#00ff7f", font=("Segoe UI", 9, "bold")).pack(side="left")
            tk.Label(fc, text=f"{tag_fic}]", bg="#27272a", fg="#fde047", font=("Segoe UI", 9, "bold")).pack(side="left")
        else:
            if not self.artiste_nom and not self.lien_profil:
                txt_art = f"⏳ Transit ({FICHIER_TRANSIT}) : {len(self.videos_transit)} vidéo(s) en attente" if self.videos_transit else f"👤 En attente... (artistes finis : {self.nb_blocs_ecrits})"
                coul_art = "#fde047" if self.videos_transit else "#f4f4f5"
            else:
                nom_aff = raccourcir(self.artiste_nom, 22) if self.artiste_nom else "⚠️ Nom manquant"
                info_bd, coul_art = (f"BD: {self.artiste_bd[2]}, {self.artiste_bd[3]}v", "#86efac") if self.artiste_bd else ("NOUVEAU | Lien manquant", "#fca5a5")
                tag_fic = f" | Fic:{len(self.videos_existantes_bloc) + len(self.videos)}v" if self.bloc_cible_idx is not None else ""
                txt_art = f"👤 {nom_aff} [{info_bd}{tag_fic}]"
            tk.Label(frame_art_row, text=txt_art, bg="#27272a", fg=coul_art, font=("Segoe UI", 10, "bold"), anchor="w", padx=8, pady=6, wraplength=LARGEUR_POPUP - 125, justify="left").pack(side="left", fill="x", expand=True)
        tk.Button(frame_art_row, text="🗑️ Reset", command=self._reset_memoire, bg="#991b1b", fg="white", relief="flat", padx=7, pady=6, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(6, 0))

        if not self.aspiration_active:
            tk.Label(self.root, text="⏸️ MODE DÉSACTIVÉ — Le presse-papier et les clics ne sont pas aspirés", bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4).pack(fill="x", padx=12, pady=(2, 2))

        txt_st = msg_extra or self._texte_statut_courant()
        fg_st = coul_extra or "#d4d4d8"
        bg_st = "#0c4a6e" if fg_st == "#ffffff" else "#18181b"
        lbl_statut = tk.Label(self.root, text=raccourcir(txt_st, 95), bg=bg_st, fg=fg_st, font=("Segoe UI", 9, "bold" if coul_extra else "normal"), anchor="w", padx=8 if bg_st != "#18181b" else 0, pady=4 if bg_st != "#18181b" else 0, wraplength=LARGEUR_POPUP - 30, justify="left")
        lbl_statut.pack(fill="x", padx=12, pady=(2, 4))

        entry_code_widget = None
        if self.video_active_url:
            frame_vid = tk.Frame(self.root, bg="#1e293b", padx=8, pady=6)
            frame_vid.pack(fill="x", padx=12, pady=(2, 6))
            if self.video_active_code:
                titre_v, coul_v = f"✅ Vidéo {self.video_active_num} — Code sauvé : '{self.video_active_code}' (modifie pour remplacer)", "#86efac"
            elif self.video_active_dans_transit:
                titre_v, coul_v = f"💾 Lien sauvé dans {FICHIER_TRANSIT} — tape le code :", "#fde047"
            else:
                titre_v, coul_v = f"💾 Vidéo {self.video_active_num} (lien sauvé) — tape le code :", "#fde047"
            lbl_titre_v = tk.Label(frame_vid, text=titre_v, bg="#1e293b", fg=coul_v, font=("Segoe UI", 9, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 44, justify="left")
            lbl_titre_v.pack(fill="x")
            if self.video_active_conflit:
                tk.Label(frame_vid, text=self.video_active_conflit, bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 8, "bold"), anchor="w", padx=6, pady=3, wraplength=LARGEUR_POPUP - 44, justify="left").pack(fill="x", pady=(3, 0))
            tk.Label(frame_vid, text=raccourcir(self.video_active_url, 62), bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(2, 3))

            manque_nom_v = self.video_active_dans_transit and not (self.artiste_nom or self.artiste_bd or self.lien_profil)
            entry_nom_v = None
            if manque_nom_v:
                tk.Label(frame_vid, text="👤 Nom artiste (optionnel) :", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 8), anchor="w").pack(fill="x")
                entry_nom_v = tk.Entry(frame_vid, textvariable=self.var_nom_video_actif, font=("Segoe UI", 9, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
                entry_nom_v.pack(fill="x", pady=(0, 4), ipady=2)

            for mode, cb_name in self.var_code_actif.trace_info():
                if "write" in mode:
                    self.var_code_actif.trace_remove("write", cb_name)
            self.var_code_actif.set(self.video_active_code)

            entry_code_widget = tk.Entry(frame_vid, textvariable=self.var_code_actif, font=("Segoe UI", 12, "bold"), bg="#0f172a", fg="white", insertbackground="white", relief="flat")
            entry_code_widget.pack(fill="x", pady=(2, 3), ipady=4)

            lbl_verif = tk.Label(frame_vid, text="Tape ton code (ex: f6, mlj) — sauvegarde auto si bon (ÉCHAP = supprimer si sans code)", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 8), anchor="w", wraplength=LARGEUR_POPUP - 44, justify="left")
            lbl_verif.pack(fill="x")

            url_capturee = self.video_active_url

            def appliquer_code(forcer=False, depuis_auto=False, restaurer_focus=False):
                if not self.video_active_url or self.video_active_url != url_capturee:
                    return False
                brut = self.var_code_actif.get().strip()
                if not brut:
                    return False
                cle = normaliser_code(brut)
                if VERIFIER_CODE_DANSE2 == 1 and not forcer and cle not in self.banque_codes:
                    if not depuis_auto and lbl_verif.winfo_exists():
                        lbl_verif.config(text=f"❌ '{raccourcir(brut, 20)}' introuvable dans {FICHIER_CODES_PHRASES} ! Corrige ou Ctrl+Entrée", fg="#f87171")
                    return False
                url_v, ancien_code, etait_transit = self.video_active_url, self.video_active_code, self.video_active_dans_transit

                if not depuis_auto and manque_nom_v:
                    nom_t = self.var_nom_video_actif.get().strip()
                    if nom_t:
                        info_bd = self._trouver_artiste_par_nom(nom_t)
                        nom_cible = info_bd[1] if info_bd else nom_t
                        self._ecrire_ou_remplacer_code(url_v, brut, ancien_code=ancien_code, dans_transit=True)
                        self.video_active_code = brut
                        self.var_nom_video_actif.set("")
                        bloc_ex = self._trouver_bloc_dans_fichier(nom=nom_cible, info_bd=info_bd)
                        if bloc_ex:
                            self._attacher_bloc_fichier(bloc_ex, info_bd=info_bd)
                        elif info_bd:
                            self.artiste_bd, self.artiste_nom, self.nom_auto_bd = info_bd, info_bd[1], False
                            if not self.lien_profil and info_bd[4]:
                                self.lien_profil = nettoyer_lien_profil(info_bd[4])
                        else:
                            self.artiste_nom, self.artiste_bd, self.nom_auto_bd = nom_t, None, False
                        self._flusher_transit_dans_artiste()
                        self.video_active_dans_transit = False
                        msg_t = f"💾 Code '{brut}' sauvegardé pour {raccourcir(self.artiste_nom, 20)} !"
                        self._afficher_vue_attente(msg_t, coul_extra="#86efac")
                        self._afficher_toast(msg_t, bg="#15803d")
                        if restaurer_focus:
                            self._restaurer_fenetre_precedente()
                        return True

                if ancien_code == brut:
                    if not depuis_auto:
                        self._afficher_toast(f"💾 Code '{brut}' sauvegardé !", bg="#15803d")
                        if restaurer_focus:
                            self._restaurer_fenetre_precedente()
                    return True

                ok = self._ecrire_ou_remplacer_code(url_v, brut, ancien_code=ancien_code, dans_transit=etait_transit)
                if not ok:
                    self._afficher_toast("⚠️ Impossible d'écrire le code dans le fichier", bg="#b91c1c")
                    return False

                self.video_active_code = brut
                if not etait_transit:
                    cle_v = cle_lien_contenu(url_v)
                    for idx_v, (cv, uv) in enumerate(self.videos):
                        if cle_lien_contenu(uv) == cle_v:
                            self.videos[idx_v] = (brut, uv)
                            break
                    else:
                        self.videos.append((brut, url_v))

                if ancien_code:
                    msg_toast, bg_toast = f"🔄 Code remplacé : '{ancien_code}' → '{brut}' !", "#1d4ed8"
                    print(f"   🔄 Code remplacé : '{ancien_code}' -> '{brut}' ({url_v})")
                else:
                    msg_toast, bg_toast = f"💾 Code '{brut}' sauvegardé !", "#15803d"
                    print(f"   💾 Code sauvé : {brut} -> {url_v}")

                total_v = len(self.videos_existantes_bloc) + len(self.videos)
                if not etait_transit and NB_VIDEOS_PAR_DEFAUT > 0 and total_v >= NB_VIDEOS_PAR_DEFAUT:
                    self._finaliser_bloc()
                    self.video_active_url = self.video_active_code = self.video_active_tab_id = ""
                    self.video_active_ts = 0.0
                    self._afficher_vue_attente(f"🎉 Artiste #{self.nb_blocs_ecrits} clôturé !")
                    self._afficher_toast(msg_toast, bg=bg_toast)
                    if restaurer_focus:
                        self._restaurer_fenetre_precedente()
                    return True

                if lbl_titre_v.winfo_exists():
                    lbl_titre_v.config(text=f"✅ Vidéo {self.video_active_num} — Code sauvé : '{brut}' (modifie pour remplacer)", fg="#86efac")
                if lbl_statut.winfo_exists():
                    lbl_statut.config(text=raccourcir(msg_toast, 95), fg="#86efac", bg="#18181b")
                self._afficher_toast(msg_toast, bg=bg_toast)
                if restaurer_focus:
                    self._restaurer_fenetre_precedente()
                return True

            def _exec_autosave():
                self._autosave_timer = None
                self._autosave_cb = None
                appliquer_code(forcer=False, depuis_auto=True, restaurer_focus=False)

            def verifier_frappe(*_):
                if not lbl_verif.winfo_exists():
                    return
                self._annuler_autosave()
                txt_brut = self.var_code_actif.get().strip()
                txt = normaliser_code(txt_brut)
                if not txt:
                    lbl_verif.config(text="Tape ton code (ex: f6, mlj) — sauvegarde auto si bon", fg="#cbd5e1")
                elif txt in self.banque_codes:
                    nb_ph = len(self.banque_codes[txt])
                    if txt_brut == self.video_active_code:
                        lbl_verif.config(text=f"✅ Code '{txt}' sauvegardé ({nb_ph} phrase(s))", fg="#86efac")
                    else:
                        lbl_verif.config(text=f"✅ Code '{txt}' trouvé ({nb_ph} phrase(s)) — sauvegarde...", fg="#86efac")
                        self._autosave_cb = _exec_autosave
                        self._autosave_timer = self.root.after(350, _exec_autosave)
                elif VERIFIER_CODE_DANSE2 == 1:
                    lbl_verif.config(text=f"❌ '{raccourcir(txt, 25)}' absent de {FICHIER_CODES_PHRASES} (Ctrl+Entrée pour forcer)", fg="#fca5a5")
                else:
                    lbl_verif.config(text=f"ℹ️ Code libre : '{raccourcir(txt, 25)}' — sauvegarde...", fg="#93c5fd")
                    self._autosave_cb = _exec_autosave
                    self._autosave_timer = self.root.after(450, _exec_autosave)

            self.var_code_actif.trace_add("write", verifier_frappe)
            if self.video_active_code:
                cle_init = normaliser_code(self.video_active_code)
                if cle_init in self.banque_codes:
                    lbl_verif.config(text=f"✅ Code '{cle_init}' sauvegardé ({len(self.banque_codes[cle_init])} phrase(s))", fg="#86efac")

            def valider_code_actif(forcer=False):
                self._annuler_autosave()
                appliquer_code(forcer=forcer, depuis_auto=False, restaurer_focus=True)

            frame_vb = tk.Frame(frame_vid, bg="#1e293b")
            frame_vb.pack(fill="x", pady=(4, 0))
            tk.Button(frame_vb, text="✅ OK (Entrée)", command=lambda: valider_code_actif(False), bg="#16a34a", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
            tk.Button(frame_vb, text="👁️ Voir", command=lambda: webbrowser.open(self.video_active_url), bg="#2563eb", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8)).pack(side="left")
            tk.Button(frame_vb, text="⏭️ Ignorer (Échap)", command=self._ignorer_video_active, bg="#475569", fg="white", relief="flat", padx=8, pady=3, font=("Segoe UI", 8)).pack(side="right")

            for seq_k, force_k in (("<Return>", False), ("<KP_Enter>", False), ("<Control-Return>", True), ("<Control-KP_Enter>", True)):
                entry_code_widget.bind(seq_k, lambda e, f=force_k: valider_code_actif(f))
            entry_code_widget.bind("<Escape>", lambda e: self._ignorer_video_active())
            if entry_nom_v is not None:
                entry_nom_v.bind("<Return>", lambda e: valider_code_actif(False))
                entry_nom_v.bind("<KP_Enter>", lambda e: valider_code_actif(False))
                entry_nom_v.bind("<Escape>", lambda e: self._ignorer_video_active())

        frame_rech_box = tk.Frame(self.root, bg="#202024", padx=8, pady=6)
        frame_rech_box.pack(fill="x", padx=12, pady=(4, 6))
        tk.Label(frame_rech_box, text="🔎 Chercher artiste existant (BD) ou écrire nouveau nom :", bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        frame_input = tk.Frame(frame_rech_box, bg="#202024")
        frame_input.pack(fill="x")
        entry_rech = tk.Entry(frame_input, textvariable=self.var_recherche_artiste, font=("Segoe UI", 10, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        entry_rech.pack(side="left", fill="x", expand=True, ipady=3)
        resultats_live = []
        lb_live = tk.Listbox(frame_rech_box, bg="#18181b", fg="#f4f4f5", selectbackground="#0f766e", font=("Segoe UI", 9), relief="flat", height=4, activestyle="none")
        lb_visible = {"etat": False}

        def choisir_depuis_liste(_=None):
            sel = lb_live.curselection()
            if sel and 0 <= sel[0] < len(resultats_live):
                self._selectionner_artiste_existant(info_bd=resultats_live[sel[0]])

        def valider_nom_saisi(_=None):
            nom_t = self.var_recherche_artiste.get().strip()
            if not nom_t:
                return
            exacts, _ = self._chercher_artistes_live(nom_t)
            if exacts:
                self._selectionner_artiste_existant(info_bd=exacts[0])
                return
            self.var_recherche_artiste.set("")
            self._definir_artiste_nom(nom_t)

        tk.Button(frame_input, text="✖", command=lambda: (self.var_recherche_artiste.set(""), entry_rech.focus_set()), bg="#52525b", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
        tk.Button(frame_input, text="↵", command=valider_nom_saisi, bg="#16a34a", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
        lbl_rech_res = tk.Label(frame_rech_box, text="Tape pour chercher en BD (clic sur résultat = sélectionner, Entrée = valider)", bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8), anchor="w", wraplength=LARGEUR_POPUP - 44, justify="left")
        lbl_rech_res.pack(fill="x", pady=(4, 0))

        def maj_verif_artiste(*_):
            if not lbl_rech_res.winfo_exists():
                return
            brut = self.var_recherche_artiste.get().strip()
            resultats_live.clear()
            lb_live.delete(0, tk.END)
            if not brut:
                lbl_rech_res.config(text="Tape pour chercher en BD (clic sur résultat = sélectionner, Entrée = valider)", fg="#a1a1aa")
                if lb_visible["etat"]:
                    lb_live.pack_forget()
                    lb_visible["etat"] = False
                    self._placer_en_bas_a_droite()
                return
            exacts, proches = self._chercher_artistes_live(brut)
            for info in (exacts + proches)[:8]:
                resultats_live.append(info)
                lb_live.insert(tk.END, f"{'✅' if info in exacts else '🎯'} {raccourcir(info[1], 28)} [{info[2]}, {info[3]}v]")
            if exacts:
                lbl_rech_res.config(text=f"✅ EXISTE EN BD : {raccourcir(exacts[0][1], 24)} [{exacts[0][2]}, {exacts[0][3]}v] (Entrée/clic)", fg="#86efac")
            elif proches:
                lbl_rech_res.config(text=f"🔍 {len(proches)} proche(s) — clique ci-dessous :", fg="#93c5fd")
            else:
                lbl_rech_res.config(text=f"🆕 Absent de la BD : '{raccourcir(brut, 30)}' (Entrée = créer nouveau)", fg="#fca5a5")
            if resultats_live:
                lb_live.config(height=min(5, len(resultats_live)))
                if not lb_visible["etat"]:
                    lb_live.pack(fill="x", pady=(4, 0))
                    lb_visible["etat"] = True
            elif lb_visible["etat"]:
                lb_live.pack_forget()
                lb_visible["etat"] = False
            self._placer_en_bas_a_droite()

        lb_live.bind("<ButtonRelease-1>", choisir_depuis_liste)
        lb_live.bind("<Double-Button-1>", choisir_depuis_liste)
        lb_live.bind("<Return>", choisir_depuis_liste)
        entry_rech.bind("<Down>", lambda e: (lb_live.focus_set(), lb_live.selection_clear(0, tk.END), lb_live.selection_set(0), "break")[-1] if lb_visible["etat"] and resultats_live else None)
        for mode, cb_name in self.var_recherche_artiste.trace_info():
            if "write" in mode:
                self.var_recherche_artiste.trace_remove("write", cb_name)
        self.var_recherche_artiste.trace_add("write", maj_verif_artiste)
        maj_verif_artiste()
        entry_rech.bind("<Return>", valider_nom_saisi)

        frame_flags = tk.Frame(self.root, bg="#18181b")
        frame_flags.pack(fill="x", padx=12, pady=2)
        tk.Checkbutton(frame_flags, text="pv (plus de vidéos)", variable=self.var_pv, command=self._note_flag, bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b", font=("Segoe UI", 9)).pack(side="left", padx=(0, 12))
        tk.Checkbutton(frame_flags, text="pp (plus de photos)", variable=self.var_pp, command=self._note_flag, bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b", font=("Segoe UI", 9)).pack(side="left")

        frame_btns = tk.Frame(self.root, bg="#18181b")
        frame_btns.pack(fill="x", padx=10, pady=(4, 10))
        tk.Button(frame_btns, text="⏱️ Temps", command=self._cliquer_temps, bg="#16a34a", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(frame_btns, text="✅ Terminé artiste", command=self._terminer_artiste_manuel, bg="#2563eb", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        tk.Button(frame_btns, text="↩️ Annuler vidéo", command=self._annuler_derniere_video, bg="#3f3f46", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        tk.Button(frame_btns, text="🟢 Activé" if self.aspiration_active else "🔴 Désactivé", command=self._basculer_aspiration, bg="#16a34a" if self.aspiration_active else "#dc2626", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")).pack(side="right")

        self._placer_en_bas_a_droite()
        if focus_code and entry_code_widget is not None:
            forcer_focus_windows(self.root)
            entry_code_widget.focus_set()
            entry_code_widget.select_range(0, tk.END)

    def _ouvrir_selecteur_artiste_existant(self, on_retour):
        etait_en_saisie = self.en_saisie
        if not etait_en_saisie:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._vider_fenetre()
        self.root.title("Choisir un artiste existant")
        artistes_fichier = extraire_artistes_fichier(self.fichier_sortie)
        mode_source, items_affiches = {"val": "fichier"}, []
        tk.Label(self.root, text="🎯 Ajouter des vidéos à un artiste existant :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        frame_tabs = tk.Frame(self.root, bg="#18181b")
        frame_tabs.pack(fill="x", padx=12, pady=(0, 6))
        btn_tab_fic = tk.Button(frame_tabs, text=f"📄 Ce fichier ({len(artistes_fichier)})", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        btn_tab_fic.pack(side="left", padx=(0, 6))
        btn_tab_bd = tk.Button(frame_tabs, text=f"📚 Base BD ({len(self.liste_artistes_bd)})", relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        btn_tab_bd.pack(side="left")
        var_filtre = tk.StringVar(value="")
        entry_filtre = tk.Entry(self.root, textvariable=var_filtre, font=("Segoe UI", 10, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        entry_filtre.pack(fill="x", padx=12, pady=(0, 6), ipady=4)
        listbox = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#0f766e", font=("Segoe UI", 9), relief="flat", height=9, activestyle="none")
        listbox.pack(fill="x", padx=12, pady=(0, 8))

        def maj_liste(*_):
            if not listbox.winfo_exists():
                return
            q = var_filtre.get().strip()
            q_norm, q_sa = normaliser_texte(q), enlever_accents(q).lower().strip()
            items_affiches.clear()
            listbox.delete(0, tk.END)
            if mode_source["val"] == "bd":
                btn_tab_bd.config(bg="#0f766e", fg="white")
                btn_tab_fic.config(bg="#3f3f46", fg="#d4d4d8")
                liste = (self._chercher_artistes_live(q, inclure_page=True)[0] + self._chercher_artistes_live(q, inclure_page=True)[1])[:80] if q else sorted((info for info, _ in self.liste_artistes_bd), key=lambda x: x[1].lower())[:80]
                for info in liste:
                    items_affiches.append(("bd", info))
                    listbox.insert(tk.END, f"{raccourcir(info[1], 29)} [{info[2]}, {info[3]}v]")
            else:
                btn_tab_bd.config(bg="#3f3f46", fg="#d4d4d8")
                btn_tab_fic.config(bg="#0f766e", fg="white")
                for nom, lien, nb_v in reversed(artistes_fichier):
                    cible = f"{nom} {lien}".lower()
                    if not q_norm or q_norm in cible or (q_sa and q_sa in enlever_accents(cible)):
                        info_bd = (self._trouver_artiste_par_nom(nom) if nom else None) or (self._trouver_artiste_par_profil(lien) if lien else None)
                        items_affiches.append(("fichier", (nom, lien, nb_v, info_bd)))
                        listbox.insert(tk.END, f"{raccourcir(nom or raccourcir(lien, 24), 24)} ({nb_v}v ici{f' | BD:{info_bd[2]}' if info_bd else ''})")
            if items_affiches:
                listbox.selection_set(0)

        btn_tab_bd.config(command=lambda: (mode_source.update(val="bd"), maj_liste(), entry_filtre.focus_set()))
        btn_tab_fic.config(command=lambda: (mode_source.update(val="fichier"), maj_liste(), entry_filtre.focus_set()))

        def quitter_selecteur():
            self.en_saisie = etait_en_saisie
            on_retour()
            if not etait_en_saisie:
                self._restaurer_fenetre_precedente()

        def valider_choix(_=None):
            if not items_affiches:
                return
            sel = listbox.curselection()
            idx = sel[0] if sel else 0
            if not (0 <= idx < len(items_affiches)):
                return
            src, data = items_affiches[idx]
            self.en_saisie = etait_en_saisie
            try:
                if src == "bd":
                    self._selectionner_artiste_existant(info_bd=data)
                else:
                    self._selectionner_artiste_existant(info_bd=data[3], nom_libre=data[0], lien_libre=data[1])
            finally:
                if not etait_en_saisie:
                    self._restaurer_fenetre_precedente()

        def bouger_sel(delta):
            if not items_affiches:
                return "break"
            sel = listbox.curselection()
            nxt = max(0, min(len(items_affiches) - 1, (sel[0] if sel else 0) + delta))
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(nxt)
            listbox.see(nxt)
            return "break"

        var_filtre.trace_add("write", maj_liste)
        listbox.bind("<Double-Button-1>", valider_choix)
        entry_filtre.bind("<Down>", lambda e: bouger_sel(1))
        entry_filtre.bind("<Up>", lambda e: bouger_sel(-1))
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ Choisir (Entrée)", command=valider_choix, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour (Échap)", command=quitter_selecteur, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider_choix)
        self.root.bind("<Control-Return>", valider_choix)
        self.root.bind("<Escape>", lambda e: quitter_selecteur())
        self.root.protocol("WM_DELETE_WINDOW", quitter_selecteur)
        maj_liste()
        self._placer_en_bas_a_droite()
        forcer_focus_windows(self.root)
        entry_filtre.focus_set()

    def _ouvrir_selecteur_fichier(self, on_retour):
        etait_en_saisie = self.en_saisie
        if not etait_en_saisie:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._vider_fenetre()
        self.root.title("Changer le fichier de sortie")
        tk.Label(self.root, text="📂 Choisis un fichier ou tape un nouveau nom :", bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        var_nom = tk.StringVar(value=self.fichier_sortie)
        entry_f = tk.Entry(self.root, textvariable=var_nom, font=("Segoe UI", 11, "bold"), bg="#27272a", fg="white", insertbackground="white", relief="flat")
        entry_f.pack(fill="x", padx=12, pady=(0, 8), ipady=4)
        fichiers = sorted(fn for fn in os.listdir(".") if os.path.isfile(fn) and fn.lower().startswith("r ") and fn.lower().endswith(".txt"))
        if "liste.txt" not in fichiers:
            fichiers.append("liste.txt")
        if self.fichier_sortie not in fichiers:
            fichiers.insert(0, self.fichier_sortie)
        listbox = tk.Listbox(self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb", font=("Segoe UI", 10), relief="flat", height=8)
        listbox.pack(fill="x", padx=12, pady=(0, 8))
        for fn in fichiers:
            listbox.insert(tk.END, fn)

        def sur_clic(_=None):
            sel = listbox.curselection()
            if sel:
                var_nom.set(listbox.get(sel[0]))

        def quitter_selecteur():
            self.en_saisie = etait_en_saisie
            on_retour()
            if not etait_en_saisie:
                self._restaurer_fenetre_precedente()

        def valider_f():
            nouveau = var_nom.get().strip()
            if not nouveau:
                return
            if not os.path.splitext(nouveau)[1]:
                nouveau += ".txt"
            if nouveau != self.fichier_sortie:
                self._flush_autosave_si_pret()
                self._nettoyer_video_active_sans_code()
                self._finaliser_bloc()
                self.fichier_sortie = nouveau
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self.dernier_clip = ""
                print(f"📂 Fichier changé -> {self.fichier_sortie} ({self.nb_artistes_fichier} artiste(s))")
            quitter_selecteur()

        listbox.bind("<<ListboxSelect>>", sur_clic)
        listbox.bind("<Double-Button-1>", lambda e: (sur_clic(), valider_f()))
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="✅ OK (Entrée)", command=valider_f, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour (Échap)", command=quitter_selecteur, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", lambda e: valider_f())
        self.root.bind("<Control-Return>", lambda e: valider_f())
        self.root.bind("<Escape>", lambda e: quitter_selecteur())
        self.root.protocol("WM_DELETE_WINDOW", quitter_selecteur)
        self._placer_en_bas_a_droite()
        forcer_focus_windows(self.root)
        entry_f.focus_set()
        entry_f.select_range(0, tk.END)

    def _traiter_lien_video(self, texte, tab_id="", source="clip"):
        cle_v = cle_lien_contenu(texte)
        self._flush_autosave_si_pret()

        if self.video_active_url and cle_lien_contenu(self.video_active_url) == cle_v:
            self._sauvegarder_fenetre_precedente()
            msg = f"ℹ️ Vidéo déjà active (code : '{self.video_active_code}') — modifie pour remplacer" if self.video_active_code else "ℹ️ Vidéo déjà prête — tape le code"
            self._afficher_vue_attente(msg, coul_extra="#fde047", focus_code=True)
            self._afficher_toast(msg, bg="#1d4ed8")
            return {"ok": True, "saved": False, "deja_active": True, "message": msg}

        if any(cle_lien_contenu(v[1]) == cle_v for v in (self.videos_existantes_bloc + self.videos + self.videos_transit)):
            print(f"⚠️ Lien vidéo déjà présent / en transit : {texte}")
            self._afficher_vue_attente("⚠️ Lien vidéo déjà présent / en transit")
            self._afficher_toast("⚠️ Lien vidéo déjà présent", bg="#b45309")
            return {"ok": True, "saved": False, "deja_present": True, "message": "Lien vidéo déjà présent"}

        info_conflit = None
        if VERIFIER_LIEN_BD == 1 and cle_v in self.liens_contenus:
            cart_id_bd, cfichier_bd, cart_nom_bd, cart_page_bd = self.liens_contenus[cle_v]
            if self.artiste_bd and self.artiste_bd[0] == cart_id_bd:
                info_conflit = f"⚠️ Ce lien existe déjà en BD pour CET artiste ({cfichier_bd})."
            else:
                info_conflit = f"🚨 LIEN EXISTE DÉJÀ EN BD sur {cfichier_bd} (artiste : {cart_nom_bd}, page : {cart_page_bd}) !"
        elif cle_v in self.liens_session:
            info_conflit = f"🚨 Ce lien a déjà été capturé plus haut pour '{self.liens_session[cle_v]}' !"

        self._sauvegarder_fenetre_precedente()
        tag_src = "[CLIC]" if source == "clic" else "[CLIP]"

        if self.video_active_url and not self.video_active_code:
            ancien_url, etait_transit = self.video_active_url, self.video_active_dans_transit
            if self._remplacer_lien_sans_code(ancien_url, texte, dans_transit=etait_transit):
                self.video_active_url, self.video_active_code = texte, ""
                self.video_active_conflit, self.video_active_tab_id, self.video_active_ts = info_conflit, tab_id, time.monotonic()
                print(f"   🔄 {tag_src} Lien sans code remplacé : {raccourcir(ancien_url, 32)} -> {texte}")
                msg_r = "🔄 Ancien lien sans code remplacé — tape le code !"
                self._afficher_vue_attente(msg_r, coul_extra="#fde047", focus_code=True)
                self._afficher_toast("🔄 Nouveau lien sauvé (ancien écrasé) !", bg="#1d4ed8")
                return {"ok": True, "saved": True, "remplace": True, "conflit": bool(info_conflit), "message": msg_r}
            self._nettoyer_video_active_sans_code()

        if self.artiste_nom or self.artiste_bd or self.lien_profil:
            if self.videos_transit:
                self._flusher_transit_dans_artiste()
            num = len(self.videos_existantes_bloc) + len(self.videos) + 1
            self._ecrire_video_disque("", texte)
            self.video_active_dans_transit = False
            print(f"   💾 {tag_src} Lien vidéo #{num} sauvé (en attente de code) : {texte}")
            msg_ok = f"💾 Lien vidéo #{num} sauvegardé !"
        else:
            num = len(self.videos_transit) + 1
            self.videos_transit.append(("", texte))
            ajouter_video_transit("", texte, FICHIER_TRANSIT)
            self.video_active_dans_transit = True
            print(f"   ⏳ {tag_src} Lien transit #{num} sauvé dans {FICHIER_TRANSIT} : {texte}")
            msg_ok = f"⏳ Lien sauvé dans {FICHIER_TRANSIT} !"

        self.video_active_url, self.video_active_code = texte, ""
        self.video_active_conflit, self.video_active_num = info_conflit, num
        self.video_active_tab_id, self.video_active_ts = tab_id, time.monotonic()
        self._afficher_vue_attente(msg_ok, coul_extra="#86efac", focus_code=True)
        self._afficher_toast(msg_ok, bg="#15803d")
        return {"ok": True, "saved": True, "remplace": False, "conflit": bool(info_conflit), "num": num, "message": msg_ok}

    def _traiter_presse_papier(self, texte):
        if est_lien_video(texte):
            self._traiter_lien_video(texte, tab_id="", source="clip")
            return
        if texte.lower().startswith("http"):
            profil_propre = nettoyer_lien_profil(texte)
            kp_nouveau = cle_lien_profil(profil_propre)
            art_par_profil = self._trouver_artiste_par_profil(profil_propre)
            if self.lien_profil and kp_nouveau and kp_nouveau == cle_lien_profil(self.lien_profil):
                self._afficher_vue_attente("🔗 Profil déjà sélectionné")
                return
            if self.bloc_cible_idx is not None and not self.profil_ecrit_disque:
                if not art_par_profil or not self.artiste_bd or art_par_profil[0] == self.artiste_bd[0]:
                    self.lien_profil = profil_propre
                    if not self.artiste_bd:
                        self.artiste_bd = art_par_profil
                    self._ecrire_profil_si_besoin()
                    self._afficher_vue_attente()
                    return
            self._flush_autosave_si_pret()
            self._nettoyer_video_active_sans_code()
            if self.videos or (self.bloc_ouvert_disque and self.profil_ecrit_disque):
                self._finaliser_bloc()
            elif self.artiste_bd:
                kp_bd = cle_lien_profil(self.artiste_bd[4])
                if kp_bd and kp_nouveau and kp_bd != kp_nouveau:
                    self._finaliser_bloc()
            bloc_existant = self._trouver_bloc_dans_fichier(lien=profil_propre, info_bd=art_par_profil)
            if bloc_existant:
                self._attacher_bloc_fichier(bloc_existant, info_bd=art_par_profil)
                nb_t = self._flusher_transit_dans_artiste()
                total_v = len(self.videos_existantes_bloc) + len(self.videos)
                msg = f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom or profil_propre, 22)}' ({total_v}v)" if nb_t > 0 else f"ℹ️ Bloc existant repris ({total_v}v) — clique/copie les vidéos"
                self._afficher_vue_attente(msg, coul_extra="#ffffff" if nb_t == 0 else None)
                return
            self.lien_profil = profil_propre
            if art_par_profil and not self.artiste_bd:
                self.artiste_bd = art_par_profil
                if not self.artiste_nom:
                    self.artiste_nom, self.nom_auto_bd = art_par_profil[1], True
            self._ecrire_profil_si_besoin()
            if self.videos_transit:
                nb_t = self._flusher_transit_dans_artiste()
                if nb_t > 0:
                    self._afficher_vue_attente(f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(self.artiste_nom or profil_propre, 22)}' !")
                    return
            self._afficher_vue_attente()
            return
        self._definir_artiste_nom(texte)

    def _boucle_clipboard(self):
        try:
            if not self.en_saisie:
                self._traiter_queue_events()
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
                            maintenant = time.monotonic()
                            if texte and (texte != self.dernier_clip or (maintenant - self.dernier_clip_ts) >= 0.8):
                                self.dernier_clip, self.dernier_clip_ts = texte, maintenant
                                ok_src, _ = source_copie_autorisee(texte)
                                if ok_src:
                                    self._traiter_presse_papier(texte)
        except Exception as e:
            print(f"⚠️ Erreur boucle presse-papier : {e}")
        finally:
            self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    def _quitter(self):
        self._flush_autosave_si_pret()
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
        if self.http_server is not None:
            try:
                self.http_server.server_close()
            except Exception:
                pass
        self._nettoyer_video_active_sans_code()
        self._finaliser_bloc()
        self.root.destroy()

    def lancer(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self._quitter()


if __name__ == "__main__":
    AspirateurApp().lancer()

