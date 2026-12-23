import ctypes
import os
import re
import sqlite3
import time
import tkinter as tk
import unicodedata
import webbrowser

DB_PATH = "bm.db"
FICHIER_CODES_PHRASES = "danse2.txt"
FICHIER_SORTIE = "r tmcg.txt"         # fichier par défaut au lancement (modifiable via "📂 Changer")
FICHIER_TRANSIT = "aspirateur.txt"  # fichier temporaire quand on copie les vidéos avant l'artiste

# ======================= CONFIG =======================
NB_VIDEOS_PAR_DEFAUT = 0              # 0 = illimité (passe auto quand tu copies l'artiste suivant) | ex: 3 = coupe auto à 3
VERIFIER_CODE_DANSE2 = 1              # 1 = vérifie que le code court existe dans danse2.txt | 0 = accepte tout
VERIFIER_LIEN_BD = 1                  # 1 = alerte si le lien vidéo existe déjà dans bm.db | 0 = non
INTERVALLE_MS = 250                   # fréquence de vérification du presse-papier (en millisecondes)
LARGEUR_POPUP = 440                   # largeur fixe de la popup (ne s'étire jamais)
# ======================================================

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")
INVISIBLES_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

# API Presse-papier Windows (compatible Python 64-bit)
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


def nettoyer_texte_clipboard(txt):
    if not txt:
        return ""
    return INVISIBLES_RE.sub("", txt).strip()


def lire_presse_papier(root=None):
    """Lit le texte du presse-papier Windows (Unicode puis ANSI, repli Tkinter). Retourne None si verrouillé."""
    CF_UNICODETEXT = 13
    CF_TEXT = 1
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
                                raw_b = ctypes.string_at(ptr)
                                return nettoyer_texte_clipboard(raw_b.decode("mbcs", errors="replace"))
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
    sans_parentheses = re.sub(r"\([^)]*\)", " ", code)
    return " ".join(normaliser_texte(sans_parentheses).split())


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
    """Nettoie un lien d'onglet (/reels, /videos/, &sk=reels_tab...) en vrai lien de profil."""
    u = url.strip()
    m_id = MOTIF_PROFIL_ID.search(u)
    if "profile.php" in u.lower() and m_id:
        return f"https://www.facebook.com/profile.php?id={m_id.group(1)}"
    return re.sub(r"/(?:reels|videos|photos|about|mentions|followers)/?(?:\?.*)?$", "", u, flags=re.IGNORECASE)


def est_lien_video(url):
    u = url.strip().lower()
    if not u.startswith("http"):
        return False
    if re.search(r"/reel/\d+", u) or re.search(r"/videos/(?:[^/]+/)?\d+", u):
        return True
    if any(x in u for x in ("/watch", "/share/v", "/share/r", "fb.watch", "video.php", "/posts/", "permalink.php", "story.php")):
        return True
    if any(x in u for x in ("youtu.be/", "youtube.com/watch", "youtube.com/shorts/", "tiktok.com/", "instagram.com/reel/")):
        return True
    return False


def charger_transit(chemin=FICHIER_TRANSIT):
    """Lit les paires (code, url) en attente dans aspirateur.txt."""
    if not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            lignes = [l.strip() for l in f.read().splitlines() if l.strip()]
    except OSError:
        return []

    videos = []
    code_en_attente = ""
    for l in lignes:
        if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
            videos.append((code_en_attente, l))
            code_en_attente = ""
        elif not l.startswith("#"):
            code_en_attente = l
    return videos


def sauver_transit(videos, chemin=FICHIER_TRANSIT):
    """Réécrit ou vide uniquement le fichier temporaire aspirateur.txt."""
    try:
        if not videos:
            with open(chemin, "wb") as f:
                f.flush()
            return
        blocs = [f"{c}\r\n{u}" if c else u for c, u in videos]
        data = ("\r\n\r\n".join(blocs) + "\r\n").encode("utf-8")
        with open(chemin, "wb") as f:
            f.write(data)
            f.flush()
    except Exception as e:
        print(f"⚠️ Erreur écriture '{chemin}' : {e}")


def ajouter_video_transit(code, url, chemin=FICHIER_TRANSIT):
    """Ajoute une vidéo (code + lien) dans aspirateur.txt."""
    try:
        sep = b""
        if os.path.isfile(chemin):
            taille = os.path.getsize(chemin)
            if taille > 0:
                with open(chemin, "rb") as fr:
                    fr.seek(-min(4, taille), os.SEEK_END)
                    fin = fr.read().replace(b"\r\n", b"\n")
                if fin.endswith(b"\n\n"):
                    sep = b""
                elif fin.endswith(b"\n"):
                    sep = b"\r\n"
                else:
                    sep = b"\r\n\r\n"
        data = f"{code}\r\n{url}\r\n".encode("utf-8")
        with open(chemin, "ab") as fa:
            fa.write(sep + data)
            fa.flush()
    except Exception as e:
        print(f"⚠️ Erreur ajout dans '{chemin}' : {e}")


def vider_transit(chemin=FICHIER_TRANSIT):
    sauver_transit([], chemin)


def compter_artistes_avec_videos(chemin):
    """Compte en direct uniquement les blocs '**' qui contiennent au moins 1 vidéo/média."""
    if not os.path.isfile(chemin):
        return 0
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            texte = f.read()
    except OSError:
        return 0

    matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
    if not matches:
        return 0

    ignores = {m.lower() for m in MODELES_A_IGNORER}
    total = 0
    for i, m in enumerate(matches):
        fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        bloc = texte[m.end():fin]
        for raw in bloc.splitlines():
            l = raw.strip()
            if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                total += 1
                break
    return total


def lire_blocs_fichier(chemin):
    """Analyse tous les blocs '**' du fichier (en texte normalisé LF) avec positions d'insertion exactes."""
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
    if not matches:
        return []

    ignores = {m.lower() for m in MODELES_A_IGNORER}
    blocs = []

    for i, m in enumerate(matches):
        fin_bloc = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        morceau = texte[m.end():fin_bloc]

        lignes_info = []  # (l_stripped, fin_ligne_sans_nl)
        cur = m.end()
        for ligne_nl in morceau.splitlines(keepends=True):
            ligne = ligne_nl.rstrip("\n")
            lignes_info.append((ligne.strip(), cur + len(ligne)))
            cur += len(ligne_nl)

        idx_premiere_video = None
        videos_bloc = []
        pos_fin_contenu = m.end()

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

        nom = ""
        lien = ""
        pos_fin_entete = m.end()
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
            "idx": i,
            "nom": nom,
            "lien": lien,
            "videos": videos_bloc,
            "pos_fin_entete": pos_fin_entete,
            "pos_fin_contenu": pos_fin_contenu,
        })

    return blocs


def extraire_artistes_fichier(chemin):
    """Lit les blocs '**' du fichier courant (lecture seule) pour retrouver les artistes déjà saisis."""
    blocs = lire_blocs_fichier(chemin)
    if not blocs:
        return []

    par_cle = {}
    ordre = []
    for b in blocs:
        nom = b["nom"]
        lien = b["lien"]
        nb_videos = len(b["videos"])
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
    codes_courants = None
    phrases_courantes = []
    phrase_en_cours = None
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
        codes_courants = None
        phrases_courantes = []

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
                codes_courants = [x.strip() for x in l.split("=") if x.strip()]
                if not codes_courants:
                    codes_courants = None

    clore_bloc()
    return banque


def charger_donnees_bd(db_path):
    index_nom = {}
    index_ecriture = {}
    index_profil = {}
    liens_contenus = {}
    liste_artistes = []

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
        nb_ct = counts_ct.get(art_id, 0)
        info = (art_id, art_nom, art_page, nb_ct, art_lien)

        cles_art = set()

        for c in ("id", "nom", "surnom"):
            if c in col_idx and r[col_idx[c]]:
                val = str(r[col_idx[c]])
                cle = normaliser_texte(val)
                cle_sa = enlever_accents(val).lower().strip()
                index_nom.setdefault(cle, []).append(info)
                cles_art.add(cle)
                if cle_sa != cle:
                    index_nom.setdefault(cle_sa, []).append(info)
                    cles_art.add(cle_sa)

        for c in ("ecriture", "ecriture2", "ecriture3"):
            if c in col_idx and r[col_idx[c]] and str(r[col_idx[c]]).strip() not in ("", "0"):
                val_e = str(r[col_idx[c]])
                cle_e = normaliser_texte(val_e)
                cle_e_sa = enlever_accents(val_e).lower().strip()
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
        FROM contenus c
        LEFT JOIN artistes a ON a.id = c.artiste_id
        WHERE COALESCE(c.lien_contenu, '') != ''
    """).fetchall():
        liens_contenus[cle_lien_contenu(clien)] = (
            cart_id,
            os.path.basename(cfichier) if cfichier else "?",
            cart_nom,
            cart_page,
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

        self.var_pv = tk.IntVar(value=0)
        self.var_pp = tk.IntVar(value=0)
        self.var_recherche_artiste = tk.StringVar(value="")

        self.recharger_references(silent=True)
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self.dernier_clip = lire_presse_papier(self.root) or ""
        self.dernier_clip_ts = 0.0
        self._essais_vide = 0
        self._hwnd_retour = None

        print("⚡ ASPIRATEUR PRESSE-PAPIER BLUE MUSIC ACTIF (COMPLÉTION DE BLOC + TRANSIT aspirateur.txt) !")
        print(f"📄 Sortie : {self.fichier_sortie} ({self.nb_artistes_fichier} artiste(s) avec vidéos) | Codes : {FICHIER_CODES_PHRASES} ({len(self.banque_codes)} code(s))")
        if self.videos_transit:
            print(f"⏳ {len(self.videos_transit)} vidéo(s) en attente dans {FICHIER_TRANSIT} -> copie le nom/lien de l'artiste pour attribuer !")
        print("👉 Ordre 100% libre : nom/lien -> vidéos OU vidéos -> nom/lien\n")

        self._afficher_vue_attente()
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    def _sauvegarder_fenetre_precedente(self):
        fg = obtenir_fenetre_active()
        mon_hwnd = obtenir_hwnd_fenetre(self.root)
        if fg and fg != mon_hwnd:
            self._hwnd_retour = fg

    def _restaurer_fenetre_precedente(self):
        if self._hwnd_retour:
            hwnd = self._hwnd_retour
            self._hwnd_retour = None
            self.root.after(30, lambda: forcer_focus_windows(self.root, cible_hwnd=hwnd))

    def _texte_entete_fichier(self):
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
        mot = "artiste" if self.nb_artistes_fichier <= 1 else "artistes"
        return f"{self.nb_artistes_fichier} {mot} , {raccourcir(self.fichier_sortie, 15)}"

    def _placer_en_bas_a_droite(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        x = max(10, sw - w - 25)
        y = max(10, sh - h - 90)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _vider_fenetre(self):
        for w in self.root.winfo_children():
            w.destroy()

    def _ajouter_au_fichier(self, texte, avant_nouveau_bloc=False):
        """MODE AJOUT PUR ('ab') : n'efface, ne tronque et ne réécrit JAMAIS aucune ligne existante."""
        try:
            sep = b""
            if avant_nouveau_bloc and os.path.isfile(self.fichier_sortie):
                taille = os.path.getsize(self.fichier_sortie)
                if taille > 0:
                    with open(self.fichier_sortie, "rb") as fr:
                        fr.seek(-min(6, taille), os.SEEK_END)
                        fin = fr.read().replace(b"\r\n", b"\n")
                    if fin.endswith(b"\n\n\n"):
                        sep = b""
                    elif fin.endswith(b"\n\n"):
                        sep = b"\r\n"
                    elif fin.endswith(b"\n"):
                        sep = b"\r\n\r\n"
                    else:
                        sep = b"\r\n\r\n\r\n"

            data_b = texte.replace("\n", "\r\n").encode("utf-8")
            with open(self.fichier_sortie, "ab") as fa:
                fa.write(sep + data_b)
                fa.flush()
        except Exception as e:
            print(f"⚠️ Erreur d'ajout dans '{self.fichier_sortie}' : {e}")

    def _inserer_dans_fichier_a_position(self, pos, insertion):
        """Insère du texte dans un bloc existant sans jamais supprimer ou raccourcir aucune ligne."""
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

            nouveau_brut = nouveau_norm.replace("\n", nl).encode("utf-8")
            if a_bom:
                nouveau_brut = b"\xef\xbb\xbf" + nouveau_brut

            tmp_path = self.fichier_sortie + ".tmp"
            with open(tmp_path, "wb") as ft:
                ft.write(nouveau_brut)
                ft.flush()
                os.fsync(ft.fileno())
            os.replace(tmp_path, self.fichier_sortie)
            return True
        except Exception as e:
            print(f"⚠️ Erreur d'insertion dans '{self.fichier_sortie}' : {e}")
            return False

    def _blocs_correspondent(self, b, nom=None, lien=None, info_bd=None):
        if lien and b["lien"]:
            kp_a = cle_lien_profil(lien)
            kp_b = cle_lien_profil(b["lien"])
            if kp_a and kp_b and kp_a == kp_b:
                return True
        if nom and b["nom"]:
            n1 = normaliser_texte(nom)
            n2 = normaliser_texte(b["nom"])
            if n1 == n2 or enlever_accents(n1) == enlever_accents(n2):
                return True
        if info_bd and b["nom"]:
            bd_b = self._trouver_artiste_par_nom(b["nom"])
            if bd_b and bd_b[0] == info_bd[0]:
                return True
        if info_bd and info_bd[4] and b["lien"]:
            kp_bd = cle_lien_profil(info_bd[4])
            kp_b = cle_lien_profil(b["lien"])
            if kp_bd and kp_b and kp_bd == kp_b:
                return True
        return False

    def _trouver_bloc_dans_fichier(self, nom=None, lien=None, info_bd=None):
        blocs = lire_blocs_fichier(self.fichier_sortie)
        for b in reversed(blocs):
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
        """Rattache l'état actif sur un bloc '**' déjà présent dans le fichier."""
        self.bloc_cible_idx = bloc["idx"]
        self.bloc_cible_nom = bloc["nom"]
        self.bloc_cible_lien = bloc["lien"]

        self.artiste_nom = bloc["nom"] or (info_bd[1] if info_bd else "")
        self.lien_profil = bloc["lien"] or (nettoyer_lien_profil(info_bd[4]) if info_bd and info_bd[4] else "")

        self.artiste_bd = info_bd
        if not self.artiste_bd and self.artiste_nom:
            self.artiste_bd = self._trouver_artiste_par_nom(self.artiste_nom)
        if not self.artiste_bd and self.lien_profil:
            self.artiste_bd = self._trouver_artiste_par_profil(self.lien_profil)

        self.videos_existantes_bloc = list(bloc["videos"])
        self.videos = []
        self.bloc_ouvert_disque = True
        self.nom_ecrit_disque = bool(bloc["nom"])
        self.profil_ecrit_disque = bool(bloc["lien"])
        self.nom_auto_bd = False
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _ouvrir_entete_disque_si_pret(self):
        """Écrit '**' + ce qui est déjà connu (nom et/ou lien) immédiatement en ajout pur."""
        if self.bloc_ouvert_disque:
            return
        nom_a_ecrire = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        if not nom_a_ecrire and not self.lien_profil:
            return

        flags = []
        if self.var_pv.get() == 1:
            flags.append("pv")
        if self.var_pp.get() == 1:
            flags.append("pp")
        entete = "** " + " ".join(flags) if flags else "**"

        lignes = [entete]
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
                self.nom_ecrit_disque = True
                self.bloc_cible_nom = self.artiste_nom
                return
        if self.bloc_ouvert_disque:
            self._ajouter_au_fichier(f"{self.artiste_nom}\n", avant_nouveau_bloc=False)
            self.nom_ecrit_disque = True
        else:
            self._ouvrir_entete_disque_si_pret()

    def _ecrire_profil_si_besoin(self):
        if not self.lien_profil or self.profil_ecrit_disque:
            return
        if self.bloc_cible_idx is not None:
            bloc = self._localiser_bloc_cible()
            if bloc and self._inserer_dans_fichier_a_position(bloc["pos_fin_entete"], f"\n{self.lien_profil}"):
                self.profil_ecrit_disque = True
                self.bloc_cible_lien = self.lien_profil
                return
        if self.bloc_ouvert_disque:
            self._ajouter_au_fichier(f"{self.lien_profil}\n", avant_nouveau_bloc=False)
            self.profil_ecrit_disque = True
        else:
            self._ouvrir_entete_disque_si_pret()

    def _ecrire_video_disque(self, code, url):
        if self.bloc_cible_idx is not None:
            bloc = self._localiser_bloc_cible()
            if bloc:
                if not self.nom_ecrit_disque and self.artiste_nom:
                    self._ecrire_nom_si_besoin()
                    bloc = self._localiser_bloc_cible()
                if not self.profil_ecrit_disque and self.lien_profil:
                    self._ecrire_profil_si_besoin()
                    bloc = self._localiser_bloc_cible()
                if bloc and self._inserer_dans_fichier_a_position(bloc["pos_fin_contenu"], f"\n\n{code}\n{url}"):
                    self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                    return

            # Repli si le bloc a été supprimé à la main hors du script
            self.bloc_cible_idx = None
            self.bloc_ouvert_disque = False
            self.nom_ecrit_disque = False
            self.profil_ecrit_disque = False

        if not self.bloc_ouvert_disque:
            self._ouvrir_entete_disque_si_pret()
        self._ajouter_au_fichier(f"\n{code}\n{url}\n", avant_nouveau_bloc=False)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)

    def _flusher_transit_dans_artiste(self):
        """Transfère toutes les vidéos de aspirateur.txt vers l'artiste actif et vide aspirateur.txt."""
        if not self.videos_transit:
            return 0
        if not (self.artiste_nom or self.lien_profil or self.artiste_bd):
            return 0

        nb_ajoutes = 0
        for code, url in self.videos_transit:
            cle_v = cle_lien_contenu(url)
            if any(cle_lien_contenu(v[1]) == cle_v for v in (self.videos_existantes_bloc + self.videos)):
                continue
            self.videos.append((code, url))
            self._ecrire_video_disque(code, url)
            nb_ajoutes += 1

        if self.bloc_cible_idx is None:
            bloc_cree = self._trouver_bloc_dans_fichier(
                nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd
            )
            if bloc_cree:
                self.bloc_cible_idx = bloc_cree["idx"]
                self.bloc_cible_nom = bloc_cree["nom"]
                self.bloc_cible_lien = bloc_cree["lien"]

        self.videos_transit = []
        vider_transit(FICHIER_TRANSIT)
        print(f"📤 {nb_ajoutes} vidéo(s) transférée(s) depuis {FICHIER_TRANSIT} -> {self.fichier_sortie} (transit vidé)")
        return nb_ajoutes

    def _texte_statut_courant(self):
        if not self.aspiration_active:
            return "⏸️ Aspiration DÉSACTIVÉE — tes copies (Ctrl+C) sont ignorées"
        if not self.artiste_nom and not self.lien_profil:
            if self.videos_transit:
                codes_t = raccourcir(", ".join((c or "?") for c, _ in self.videos_transit), 35)
                return f"⏳ {len(self.videos_transit)} vidéo(s) en transit ({codes_t}) — copie nom/lien de l'artiste !"
            return "Copie nom/lien -> vidéos OU vidéos d'abord -> nom/lien"

        nb_exist = len(self.videos_existantes_bloc)
        nb_nouv = len(self.videos)
        total_v = nb_exist + nb_nouv

        if total_v > 0:
            cible = f"/{NB_VIDEOS_PAR_DEFAUT}" if NB_VIDEOS_PAR_DEFAUT > 0 else ""
            tous_codes = [c or "?" for c, _ in (self.videos_existantes_bloc + self.videos)]
            codes_txt = raccourcir(", ".join(tous_codes), 42)
            if nb_exist > 0 and nb_nouv == 0:
                return f"💾 {nb_exist}{cible} déjà dans ce bloc ({codes_txt}) — copie pour compléter"
            if nb_exist > 0:
                return f"💾 {total_v}{cible} vidéo(s) ({nb_exist} déjà + {nb_nouv} ajoutée(s) : {codes_txt})"
            return f"💾 {nb_nouv}{cible} vidéo(s) ajoutée(s) ({codes_txt})"

        if not self.artiste_nom:
            return f"⚠️ Nom manquant | 🔗 {raccourcir(self.lien_profil, 38)}"
        if self.lien_profil:
            return f"🔗 {raccourcir(self.lien_profil, 50)}"
        if self.artiste_bd:
            return "✅ Prêt — copie les vidéos à ajouter"
        return "⚠️ Lien manquant"

    def recharger_references(self, silent=False):
        self.banque_codes = charger_codes_danse2(FICHIER_CODES_PHRASES)
        (
            self.index_nom,
            self.index_ecriture,
            self.index_profil,
            self.liens_contenus,
            self.liste_artistes_bd,
        ) = charger_donnees_bd(DB_PATH)
        self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)

        if not silent:
            self.videos_transit = charger_transit(FICHIER_TRANSIT)
            if self.artiste_nom or self.lien_profil:
                if self.artiste_nom:
                    self.artiste_bd = self._trouver_artiste_par_nom(self.artiste_nom)
                if not self.artiste_bd and self.lien_profil:
                    self.artiste_bd = self._trouver_artiste_par_profil(self.lien_profil)

                bloc = self._localiser_bloc_cible() or self._trouver_bloc_dans_fichier(
                    nom=self.artiste_nom, lien=self.lien_profil, info_bd=self.artiste_bd
                )
                if bloc:
                    self.bloc_cible_idx = bloc["idx"]
                    self.bloc_cible_nom = bloc["nom"]
                    self.bloc_cible_lien = bloc["lien"]
                    self.bloc_ouvert_disque = True
                    self.nom_ecrit_disque = bool(bloc["nom"])
                    self.profil_ecrit_disque = bool(bloc["lien"])
                    cles_disque = {cle_lien_contenu(v[1]) for v in bloc["videos"]}
                    self.videos = [v for v in self.videos if cle_lien_contenu(v[1]) in cles_disque]
                    cles_nouv = {cle_lien_contenu(v[1]) for v in self.videos}
                    self.videos_existantes_bloc = [
                        v for v in bloc["videos"] if cle_lien_contenu(v[1]) not in cles_nouv
                    ]

            self.dernier_clip = ""
            print(
                f"🔄 Rechargé : {len(self.banque_codes)} code(s) dans {FICHIER_CODES_PHRASES}, "
                f"{len(self.liste_artistes_bd)} artiste(s), {len(self.liens_contenus)} lien(s) en BD, "
                f"{self.nb_artistes_fichier} artiste(s) avec vidéos dans '{self.fichier_sortie}'."
            )
            if not self.en_saisie:
                self._afficher_vue_attente("🔄 BD, danse2.txt et fichier rechargés !")

    def _basculer_aspiration(self):
        self.aspiration_active = not self.aspiration_active
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._essais_vide = 0
        clip_now = lire_presse_papier(self.root)
        if clip_now is not None:
            self.dernier_clip = clip_now
            self.dernier_clip_ts = time.monotonic()
        if self.aspiration_active:
            print("🟢 Aspiration presse-papier ACTIVÉE.")
            self._afficher_vue_attente("🟢 Aspiration ACTIVÉE — prêt !")
        else:
            print("🔴 Aspiration presse-papier DÉSACTIVÉE (Ctrl+C ignorés).")
            self._afficher_vue_attente("🔴 Aspiration DÉSACTIVÉE — Ctrl+C ignorés")

    def _trouver_artiste_par_nom(self, nom):
        cle = normaliser_texte(nom)
        cle_sa = enlever_accents(nom).lower().strip()
        slug = re.sub(r"\s+", "-", cle)
        slug_sa = re.sub(r"\s+", "-", cle_sa)
        cands = (
            self.index_nom.get(cle)
            or self.index_nom.get(cle_sa)
            or self.index_nom.get(slug)
            or self.index_nom.get(slug_sa)
            or self.index_ecriture.get(cle)
            or self.index_ecriture.get(cle_sa)
        )
        return cands[0] if cands else None

    def _chercher_artistes_live(self, texte, inclure_page=False):
        cle = normaliser_texte(texte)
        cle_sa = enlever_accents(texte).lower().strip()
        if not cle:
            return [], []

        exacts = []
        proches = []
        vus_exacts = set()
        vus_proches = set()

        for info, cles_art in self.liste_artistes_bd:
            art_id = info[0]
            page_c = normaliser_texte(info[2])
            if any(c == cle or (cle_sa and c == cle_sa) for c in cles_art):
                if art_id not in vus_exacts:
                    vus_exacts.add(art_id)
                    exacts.append(info)
            elif any(cle in c or (cle_sa and cle_sa in c) for c in cles_art) or (inclure_page and cle in page_c):
                if art_id not in vus_proches and art_id not in vus_exacts:
                    vus_proches.add(art_id)
                    proches.append(info)

        proches.sort(
            key=lambda x: (
                not (x[1].lower().startswith(cle) or (cle_sa and enlever_accents(x[1]).lower().startswith(cle_sa))),
                x[1].lower(),
            )
        )
        return exacts, proches

    def _trouver_artiste_par_profil(self, url):
        kp = cle_lien_profil(url)
        if not kp:
            return None
        cands = self.index_profil.get(kp)
        return cands[0] if cands else None

    def _finaliser_bloc(self):
        """Clôture l'artiste actif EN MÉMOIRE uniquement (n'efface rien du fichier)."""
        if self.videos:
            nom_a_ecrire = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
            for _, lien in self.videos:
                self.liens_session[cle_lien_contenu(lien)] = nom_a_ecrire
            self.nb_blocs_ecrits += 1
            total_v = len(self.videos_existantes_bloc) + len(self.videos)
            print(f"🎉 Artiste #{self.nb_blocs_ecrits} clôturé : '{nom_a_ecrire}' ({total_v} vidéo(s) au total) -> {self.fichier_sortie}\n")

        self.artiste_nom = None
        self.artiste_bd = None
        self.nom_auto_bd = False
        self.lien_profil = ""
        self.videos = []
        self.videos_existantes_bloc = []
        self.bloc_cible_idx = None
        self.bloc_cible_nom = ""
        self.bloc_cible_lien = ""
        self.bloc_ouvert_disque = False
        self.nom_ecrit_disque = False
        self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)

    def _selectionner_artiste_existant(self, info_bd=None, nom_libre="", lien_libre=""):
        """Sélectionne un artiste existant : complète son bloc s'il est déjà dans le fichier, et transfère aspirateur.txt."""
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
            msg_log = f"🎯 Bloc existant repris dans '{self.fichier_sortie}' : {self.artiste_nom} ({total_v}v)"
            msg_ui = (
                f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom, 22)}' ({total_v}v)"
                if nb_t > 0
                else f"🎯 '{raccourcir(self.artiste_nom, 24)}' ({total_v}v dans ce bloc) — copie pour compléter !"
            )
            self.var_recherche_artiste.set("")
            print(msg_log)
            self._afficher_vue_attente(msg_ui)
            return

        self.artiste_bd = info_bd
        if info_bd:
            self.artiste_nom = info_bd[1]
            self.lien_profil = lien_cible
            msg_log = f"🎯 Artiste BD sélectionné : {info_bd[1]} [BD: {info_bd[2]}, {info_bd[3]}v]"
            msg_ui = f"🎯 Prêt pour '{raccourcir(info_bd[1], 28)}' — copie ses vidéos !"
        else:
            self.artiste_nom = nom_libre
            self.lien_profil = lien_libre
            msg_log = f"🎯 Artiste sélectionné : {nom_libre}"
            msg_ui = f"🎯 Prêt pour '{raccourcir(nom_libre, 28)}' — copie ses vidéos !"

        self.nom_auto_bd = False
        self.videos = []
        self.videos_existantes_bloc = []
        self.bloc_cible_idx = None
        self.bloc_cible_nom = ""
        self.bloc_cible_lien = ""
        self.bloc_ouvert_disque = False
        self.nom_ecrit_disque = False
        self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self.var_recherche_artiste.set("")

        if self.videos_transit:
            nb_t = self._flusher_transit_dans_artiste()
            if nb_t > 0:
                msg_ui = f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(self.artiste_nom, 24)}' !"

        print(msg_log)
        self._afficher_vue_attente(msg_ui)

    def _cliquer_temps(self):
        """Sert uniquement à mesurer le temps écoulé depuis le dernier clic (ne touche pas au fichier)."""
        maintenant = time.monotonic()
        duree_txt = formater_duree(maintenant - self.dernier_temps_termine)
        self.dernier_temps_termine = maintenant
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()

        print(f"⏱️ Temps écoulé depuis le dernier clic 'Temps' : {duree_txt}\n")
        self._afficher_vue_attente(f"⏱️ Temps fait : {duree_txt}")

    def _terminer_artiste_manuel(self):
        """Clôture l'artiste actif en mémoire quand l'opérateur clique sur 'Terminé artiste'."""
        nom_avant = self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "")
        avait_quelque_chose = bool(
            self.artiste_nom or self.artiste_bd or self.lien_profil or self.videos or self.bloc_ouvert_disque
        )
        self._finaliser_bloc()
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        if avait_quelque_chose:
            nom_aff = raccourcir(nom_avant, 24) if nom_avant else "artiste"
            print(f"✅ Artiste terminé manuellement : '{nom_avant}' — prêt pour le suivant.\n")
            self._afficher_vue_attente(f"✅ '{nom_aff}' terminé — prêt pour le suivant !")
        else:
            self._afficher_vue_attente("ℹ️ Aucun artiste en cours")

    def _reset_memoire(self):
        """Repart sur un nouvel artiste EN MÉMOIRE (n'efface JAMAIS rien dans le fichier de sortie)."""
        if not self.artiste_nom and not self.lien_profil and self.videos_transit:
            self.videos_transit = []
            vider_transit(FICHIER_TRANSIT)
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            print(f"🗑️ Transit {FICHIER_TRANSIT} vidé (fichier de sortie intact).")
            self._afficher_vue_attente(f"🗑️ {FICHIER_TRANSIT} vidé (fichier principal intact)")
            return

        self.artiste_nom = None
        self.artiste_bd = None
        self.nom_auto_bd = False
        self.lien_profil = ""
        self.videos = []
        self.videos_existantes_bloc = []
        self.bloc_cible_idx = None
        self.bloc_cible_nom = ""
        self.bloc_cible_lien = ""
        self.bloc_ouvert_disque = False
        self.nom_ecrit_disque = False
        self.profil_ecrit_disque = False
        self.var_pv.set(0)
        self.var_pp.set(0)
        self.dernier_clip = ""
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        print("🔄 Mémoire remise à zéro (le fichier n'est pas modifié).")
        self._afficher_vue_attente("🔄 Prêt pour un nouvel artiste (fichier intact)")

    def _annuler_derniere_video(self):
        if self.videos:
            code, _ = self.videos.pop()
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            print(f"↩️ Retirée en mémoire ({code}) — le fichier n'est jamais effacé auto.")
            self._afficher_vue_attente(f"↩️ Retirée en mémoire ({code}) — fichier intact")
        elif self.videos_transit:
            code, _ = self.videos_transit.pop()
            sauver_transit(self.videos_transit, FICHIER_TRANSIT)
            self.dernier_clip = ""
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            print(f"↩️ Retirée de {FICHIER_TRANSIT} ({code}).")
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
                print(f"👤 Nom ajouté au bloc existant : {nom_copie}")
                self._afficher_vue_attente()
                return

        if self.videos or (self.bloc_ouvert_disque and self.nom_ecrit_disque):
            self._finaliser_bloc()
        elif self.lien_profil and self.nom_auto_bd and self.artiste_bd:
            if art_par_nom and art_par_nom[0] != self.artiste_bd[0]:
                self._finaliser_bloc()
            elif not art_par_nom:
                self._finaliser_bloc()

        bloc_existant = self._trouver_bloc_dans_fichier(nom=nom_copie, info_bd=art_par_nom)
        if bloc_existant:
            self._attacher_bloc_fichier(bloc_existant, info_bd=art_par_nom)
            nb_t = self._flusher_transit_dans_artiste()
            total_v = len(self.videos_existantes_bloc) + len(self.videos)
            print(f"🎯 Artiste déjà dans le fichier ({total_v}v) -> complétion du bloc : {self.artiste_nom}")
            msg = (
                f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom, 22)}' ({total_v}v)"
                if nb_t > 0
                else f"🎯 Bloc existant repris ({total_v}v) — copie les vidéos"
            )
            self._afficher_vue_attente(msg)
            return

        self.artiste_nom = nom_copie
        self.nom_auto_bd = False
        self.artiste_bd = art_par_nom
        if not self.artiste_bd and self.lien_profil:
            self.artiste_bd = self._trouver_artiste_par_profil(self.lien_profil)

        self._ecrire_nom_si_besoin()

        if self.artiste_bd:
            print(f"👤 Artiste ajouté (EN BD : {self.artiste_bd[1]} | {self.artiste_bd[2]} | {self.artiste_bd[3]} vidéo(s))")
        else:
            msg_aide = "prêt pour les vidéos" if self.lien_profil else "lien manquant"
            print(f"👤 Nouvel artiste ajouté : {nom_copie} ({msg_aide})")

        if self.videos_transit:
            nb_t = self._flusher_transit_dans_artiste()
            if nb_t > 0:
                self._afficher_vue_attente(f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(nom_copie, 22)}' !")
                return

        self._afficher_vue_attente()

    def _note_flag(self):
        if self.bloc_ouvert_disque:
            print("ℹ️ Mode ajout pur : coche pv/pp avant la 1ère vidéo / le nom pour qu'il soit sur la ligne '** pv'.")

    def _afficher_vue_attente(self, msg_extra=None):
        self._vider_fenetre()
        if self.aspiration_active:
            self.root.title("Aspirateur Blue Music")
        else:
            self.root.title("⏸️ DÉSACTIVÉ — Aspirateur Blue Music")
        self.root.unbind("<Return>")
        self.root.unbind("<Control-Return>")
        self.root.unbind("<Escape>")
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

        frame_top = tk.Frame(self.root, bg="#18181b")
        frame_top.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(
            frame_top, text=self._texte_entete_fichier(),
            bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(side="left", fill="x", expand=True)

        tk.Button(
            frame_top, text="🔄 BD",
            command=lambda: self.recharger_references(silent=False),
            bg="#2563eb", fg="white", relief="flat", padx=6, pady=2, font=("Segoe UI", 8, "bold")
        ).pack(side="right")

        tk.Button(
            frame_top, text="📂 Changer",
            command=lambda: self._ouvrir_selecteur_fichier(self._afficher_vue_attente),
            bg="#3f3f46", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")
        ).pack(side="right", padx=(0, 4))

        tk.Button(
            frame_top, text="➕ Existant",
            command=lambda: self._ouvrir_selecteur_artiste_existant(self._afficher_vue_attente),
            bg="#0f766e", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")
        ).pack(side="right", padx=(0, 4))

        if not self.artiste_nom and not self.lien_profil:
            if self.videos_transit:
                txt_art = f"⏳ Transit ({FICHIER_TRANSIT}) : {len(self.videos_transit)} vidéo(s) en attente"
                coul_art = "#fde047"
            else:
                txt_art = f"👤 En attente... (artistes finis : {self.nb_blocs_ecrits})"
                coul_art = "#f4f4f5"
        else:
            nom_aff = raccourcir(self.artiste_nom, 22) if self.artiste_nom else "⚠️ Nom manquant"
            if self.artiste_bd:
                info_bd = f"BD: {self.artiste_bd[2]}, {self.artiste_bd[3]}v"
                coul_art = "#86efac"
            else:
                info_bd = "NOUVEAU | Profil OK" if self.lien_profil else "NOUVEAU | Lien manquant"
                coul_art = "#fde047" if self.lien_profil else "#fca5a5"
            tag_fic = f" | Fic:{len(self.videos_existantes_bloc) + len(self.videos)}v" if self.bloc_cible_idx is not None else ""
            txt_art = f"👤 {nom_aff} [{info_bd}{tag_fic}]"

        frame_art_row = tk.Frame(self.root, bg="#18181b")
        frame_art_row.pack(fill="x", padx=12, pady=2)

        tk.Label(
            frame_art_row, text=txt_art,
            bg="#27272a", fg=coul_art, font=("Segoe UI", 10, "bold"),
            anchor="w", padx=8, pady=6, wraplength=LARGEUR_POPUP - 125, justify="left"
        ).pack(side="left", fill="x", expand=True)

        tk.Button(
            frame_art_row, text="🗑️ Reset",
            command=self._reset_memoire,
            bg="#991b1b", fg="white", relief="flat", padx=7, pady=6, font=("Segoe UI", 8, "bold")
        ).pack(side="right", padx=(6, 0))

        if not self.aspiration_active:
            tk.Label(
                self.root, text="⏸️ MODE DÉSACTIVÉ — Le presse-papier n'est pas aspiré",
                bg="#7f1d1d", fg="#fecaca", font=("Segoe UI", 9, "bold"),
                anchor="w", padx=8, pady=4
            ).pack(fill="x", padx=12, pady=(2, 2))

        txt_st = msg_extra or self._texte_statut_courant()

        tk.Label(
            self.root, text=raccourcir(txt_st, 95),
            bg="#18181b", fg="#d4d4d8", font=("Segoe UI", 9),
            anchor="w", wraplength=LARGEUR_POPUP - 30, justify="left"
        ).pack(fill="x", padx=12, pady=(2, 4))

        # Espace dédié : saisie + sélection directe d'un artiste existant dans bm.db
        frame_rech_box = tk.Frame(self.root, bg="#202024", padx=8, pady=6)
        frame_rech_box.pack(fill="x", padx=12, pady=(4, 6))

        tk.Label(
            frame_rech_box, text="🔎 Chercher artiste existant (BD) ou écrire nouveau nom :",
            bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8, "bold"), anchor="w"
        ).pack(fill="x", pady=(0, 3))

        frame_input = tk.Frame(frame_rech_box, bg="#202024")
        frame_input.pack(fill="x")

        entry_rech = tk.Entry(
            frame_input, textvariable=self.var_recherche_artiste,
            font=("Segoe UI", 10, "bold"), bg="#27272a", fg="white",
            insertbackground="white", relief="flat"
        )
        entry_rech.pack(side="left", fill="x", expand=True, ipady=3)

        resultats_live = []
        lb_live = tk.Listbox(
            frame_rech_box, bg="#18181b", fg="#f4f4f5", selectbackground="#0f766e",
            font=("Segoe UI", 9), relief="flat", height=4, activestyle="none"
        )
        lb_visible = {"etat": False}

        def choisir_depuis_liste(_=None):
            sel = lb_live.curselection()
            if not sel:
                return
            idx = sel[0]
            if 0 <= idx < len(resultats_live):
                self._selectionner_artiste_existant(info_bd=resultats_live[idx])

        def effacer_recherche():
            self.var_recherche_artiste.set("")
            entry_rech.focus_set()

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

        tk.Button(
            frame_input, text="✖", command=effacer_recherche,
            bg="#52525b", fg="white", relief="flat", padx=7, pady=2,
            font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(4, 0))

        tk.Button(
            frame_input, text="↵", command=valider_nom_saisi,
            bg="#16a34a", fg="white", relief="flat", padx=7, pady=2,
            font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(4, 0))

        lbl_rech_res = tk.Label(
            frame_rech_box, text="Tape pour chercher en BD (clic sur résultat = sélectionner, Entrée = valider)",
            bg="#202024", fg="#a1a1aa", font=("Segoe UI", 8), anchor="w",
            wraplength=LARGEUR_POPUP - 44, justify="left"
        )
        lbl_rech_res.pack(fill="x", pady=(4, 0))

        def maj_verif_artiste(*_):
            if not lbl_rech_res.winfo_exists():
                return
            brut = self.var_recherche_artiste.get().strip()
            resultats_live.clear()
            lb_live.delete(0, tk.END)

            if not brut:
                lbl_rech_res.config(
                    text="Tape pour chercher en BD (clic sur résultat = sélectionner, Entrée = valider)",
                    fg="#a1a1aa"
                )
                if lb_visible["etat"]:
                    lb_live.pack_forget()
                    lb_visible["etat"] = False
                    self._placer_en_bas_a_droite()
                return

            exacts, proches = self._chercher_artistes_live(brut)
            combines = exacts + proches
            for info in combines[:8]:
                resultats_live.append(info)
                prefixe = "✅" if info in exacts else "🎯"
                lb_live.insert(tk.END, f"{prefixe} {raccourcir(info[1], 28)} [{info[2]}, {info[3]}v]")

            if exacts:
                info_ex = exacts[0]
                msg = f"✅ EXISTE EN BD : {raccourcir(info_ex[1], 24)} [{info_ex[2]}, {info_ex[3]}v] (Entrée ou clic pour sélectionner)"
                lbl_rech_res.config(text=msg, fg="#86efac")
            elif proches:
                lbl_rech_res.config(text=f"🔍 {len(proches)} proche(s) — clique ci-dessous pour ajouter des vidéos :", fg="#93c5fd")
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

        def focus_liste_live(_=None):
            if lb_visible["etat"] and resultats_live:
                lb_live.focus_set()
                lb_live.selection_clear(0, tk.END)
                lb_live.selection_set(0)
                return "break"

        entry_rech.bind("<Down>", focus_liste_live)

        for mode, cb_name in self.var_recherche_artiste.trace_info():
            if "write" in mode:
                self.var_recherche_artiste.trace_remove("write", cb_name)
        self.var_recherche_artiste.trace_add("write", maj_verif_artiste)
        maj_verif_artiste()

        entry_rech.bind("<Return>", valider_nom_saisi)

        frame_flags = tk.Frame(self.root, bg="#18181b")
        frame_flags.pack(fill="x", padx=12, pady=2)
        tk.Checkbutton(
            frame_flags, text="pv (plus de vidéos)", variable=self.var_pv,
            command=self._note_flag,
            bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b",
            font=("Segoe UI", 9)
        ).pack(side="left", padx=(0, 12))
        tk.Checkbutton(
            frame_flags, text="pp (plus de photos)", variable=self.var_pp,
            command=self._note_flag,
            bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b",
            font=("Segoe UI", 9)
        ).pack(side="left")

        frame_btns = tk.Frame(self.root, bg="#18181b")
        frame_btns.pack(fill="x", padx=10, pady=(4, 10))
        tk.Button(
            frame_btns, text="⏱️ Temps",
            command=self._cliquer_temps,
            bg="#16a34a", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            frame_btns, text="✅ Terminé artiste",
            command=self._terminer_artiste_manuel,
            bg="#2563eb", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            frame_btns, text="↩️ Annuler vidéo",
            command=self._annuler_derniere_video,
            bg="#3f3f46", fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9)
        ).pack(side="left", padx=(0, 4))

        if self.aspiration_active:
            txt_etat = "🟢 Activé"
            bg_etat = "#16a34a"
        else:
            txt_etat = "🔴 Désactivé"
            bg_etat = "#dc2626"

        tk.Button(
            frame_btns, text=txt_etat,
            command=self._basculer_aspiration,
            bg=bg_etat, fg="white", relief="flat", padx=6, pady=4, font=("Segoe UI", 9, "bold")
        ).pack(side="right")

        self._placer_en_bas_a_droite()

    def _ouvrir_selecteur_artiste_existant(self, on_retour):
        etait_en_saisie = self.en_saisie
        if not etait_en_saisie:
            self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        self._vider_fenetre()
        self.root.title("Choisir un artiste existant")

        artistes_fichier = extraire_artistes_fichier(self.fichier_sortie)
        mode_source = {"val": "fichier"}
        items_affiches = []

        tk.Label(
            self.root, text="🎯 Ajouter des vidéos à un artiste existant :",
            bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w"
        ).pack(fill="x", padx=12, pady=(10, 4))

        frame_tabs = tk.Frame(self.root, bg="#18181b")
        frame_tabs.pack(fill="x", padx=12, pady=(0, 6))

        btn_tab_fic = tk.Button(
            frame_tabs, text=f"📄 Ce fichier ({len(artistes_fichier)})",
            relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold")
        )
        btn_tab_fic.pack(side="left", padx=(0, 6))

        btn_tab_bd = tk.Button(
            frame_tabs, text=f"📚 Base BD ({len(self.liste_artistes_bd)})",
            relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold")
        )
        btn_tab_bd.pack(side="left")

        var_filtre = tk.StringVar(value="")
        entry_filtre = tk.Entry(
            self.root, textvariable=var_filtre, font=("Segoe UI", 10, "bold"),
            bg="#27272a", fg="white", insertbackground="white", relief="flat"
        )
        entry_filtre.pack(fill="x", padx=12, pady=(0, 6), ipady=4)

        listbox = tk.Listbox(
            self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#0f766e",
            font=("Segoe UI", 9), relief="flat", height=9, activestyle="none"
        )
        listbox.pack(fill="x", padx=12, pady=(0, 8))

        def maj_liste(*_):
            if not listbox.winfo_exists():
                return
            q = var_filtre.get().strip()
            q_norm = normaliser_texte(q)
            q_sa = enlever_accents(q).lower().strip()

            items_affiches.clear()
            listbox.delete(0, tk.END)

            if mode_source["val"] == "bd":
                btn_tab_bd.config(bg="#0f766e", fg="white")
                btn_tab_fic.config(bg="#3f3f46", fg="#d4d4d8")
                if q:
                    exacts, proches = self._chercher_artistes_live(q, inclure_page=True)
                    liste = (exacts + proches)[:80]
                else:
                    liste = sorted((info for info, _ in self.liste_artistes_bd), key=lambda x: x[1].lower())[:80]
                for info in liste:
                    items_affiches.append(("bd", info))
                    listbox.insert(tk.END, f"{raccourcir(info[1], 29)} [{info[2]}, {info[3]}v]")
            else:
                btn_tab_bd.config(bg="#3f3f46", fg="#d4d4d8")
                btn_tab_fic.config(bg="#0f766e", fg="white")
                for nom, lien, nb_v in reversed(artistes_fichier):
                    cible = f"{nom} {lien}".lower()
                    cible_sa = enlever_accents(cible)
                    if not q_norm or q_norm in cible or (q_sa and q_sa in cible_sa):
                        info_bd = self._trouver_artiste_par_nom(nom) if nom else None
                        if not info_bd and lien:
                            info_bd = self._trouver_artiste_par_profil(lien)
                        items_affiches.append(("fichier", (nom, lien, nb_v, info_bd)))
                        tag_bd = f" | BD:{info_bd[2]}" if info_bd else ""
                        nom_aff = nom or raccourcir(lien, 24)
                        listbox.insert(tk.END, f"{raccourcir(nom_aff, 24)} ({nb_v}v ici{tag_bd})")

            if items_affiches:
                listbox.selection_set(0)

        def passer_onglet(src):
            mode_source["val"] = src
            maj_liste()
            entry_filtre.focus_set()

        btn_tab_bd.config(command=lambda: passer_onglet("bd"))
        btn_tab_fic.config(command=lambda: passer_onglet("fichier"))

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
                    nom, lien, _, info_bd = data
                    self._selectionner_artiste_existant(info_bd=info_bd, nom_libre=nom, lien_libre=lien)
            finally:
                if not etait_en_saisie:
                    self._restaurer_fenetre_precedente()

        var_filtre.trace_add("write", maj_liste)
        listbox.bind("<Double-Button-1>", valider_choix)

        def bouger_sel(delta):
            if not items_affiches:
                return "break"
            sel = listbox.curselection()
            cur = sel[0] if sel else 0
            nxt = max(0, min(len(items_affiches) - 1, cur + delta))
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(nxt)
            listbox.see(nxt)
            return "break"

        entry_filtre.bind("<Down>", lambda e: bouger_sel(1))
        entry_filtre.bind("<Up>", lambda e: bouger_sel(-1))

        frame_b = tk.Frame(self.root, bg="#18181b")
        frame_b.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(
            frame_b, text="✅ Choisir (Entrée)", command=valider_choix,
            bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")
        ).pack(side="left")
        tk.Button(
            frame_b, text="Retour (Échap)", command=quitter_selecteur,
            bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)
        ).pack(side="right")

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

        tk.Label(
            self.root, text="📂 Choisis un fichier ou tape un nouveau nom :",
            bg="#18181b", fg="#f4f4f5", font=("Segoe UI", 10, "bold"), anchor="w"
        ).pack(fill="x", padx=12, pady=(10, 4))

        var_nom = tk.StringVar(value=self.fichier_sortie)
        entry_f = tk.Entry(
            self.root, textvariable=var_nom, font=("Segoe UI", 11, "bold"),
            bg="#27272a", fg="white", insertbackground="white", relief="flat"
        )
        entry_f.pack(fill="x", padx=12, pady=(0, 8), ipady=4)

        fichiers_rafales = sorted(
            fn for fn in os.listdir(".")
            if os.path.isfile(fn) and fn.lower().startswith("r ") and fn.lower().endswith(".txt")
        )
        if "liste.txt" not in fichiers_rafales:
            fichiers_rafales.append("liste.txt")
        if self.fichier_sortie not in fichiers_rafales:
            fichiers_rafales.insert(0, self.fichier_sortie)

        listbox = tk.Listbox(
            self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#2563eb",
            font=("Segoe UI", 10), relief="flat", height=8
        )
        listbox.pack(fill="x", padx=12, pady=(0, 8))
        for fn in fichiers_rafales:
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
                self._finaliser_bloc()
                self.fichier_sortie = nouveau
                self.nb_artistes_fichier = compter_artistes_avec_videos(self.fichier_sortie)
                self.dernier_clip = ""
                print(f"📂 Fichier de sortie changé -> {self.fichier_sortie} ({self.nb_artistes_fichier} artiste(s) avec vidéos)")
            quitter_selecteur()

        listbox.bind("<<ListboxSelect>>", sur_clic)
        listbox.bind("<Double-Button-1>", lambda e: (sur_clic(), valider_f()))

        frame_b = tk.Frame(self.root, bg="#18181b")
        frame_b.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(
            frame_b, text="✅ OK (Entrée)", command=valider_f,
            bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")
        ).pack(side="left")
        tk.Button(
            frame_b, text="Retour (Échap)", command=quitter_selecteur,
            bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)
        ).pack(side="right")

        self.root.bind("<Return>", lambda e: valider_f())
        self.root.bind("<Control-Return>", lambda e: valider_f())
        self.root.bind("<Escape>", lambda e: quitter_selecteur())
        self.root.protocol("WM_DELETE_WINDOW", quitter_selecteur)

        self._placer_en_bas_a_droite()
        forcer_focus_windows(self.root)
        entry_f.focus_set()
        entry_f.select_range(0, tk.END)

    def _demander_code_popup(self, num, url, info_conflit):
        self._sauvegarder_fenetre_precedente()
        self.en_saisie = True
        var_done = tk.BooleanVar(value=False)
        resultat = {"code": None}
        manque_nom = not (self.artiste_nom or self.artiste_bd or self.lien_profil)

        var_nom_saisi = tk.StringVar(value="")
        var_code = tk.StringVar(value="")
        bd_choisi_popup = {"info": None}

        def dessiner_saisie():
            self._vider_fenetre()
            if manque_nom:
                self.root.title(f"Vidéo transit {num} — {FICHIER_TRANSIT}")
            else:
                self.root.title(f"Vidéo {num} — {raccourcir(self.artiste_nom or 'Blue Music', 30)}")

            frame_top = tk.Frame(self.root, bg="#18181b")
            frame_top.pack(fill="x", padx=12, pady=(8, 2))
            tk.Label(
                frame_top, text=self._texte_entete_fichier(),
                bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(side="left", fill="x", expand=True)

            tk.Button(
                frame_top, text="📂 Changer",
                command=lambda: self._ouvrir_selecteur_fichier(dessiner_saisie),
                bg="#3f3f46", fg="white", relief="flat", padx=6, pady=1, font=("Segoe UI", 8, "bold")
            ).pack(side="right")

            if manque_nom:
                tk.Label(
                    self.root, text=f"⏳ Sans artiste -> {FICHIER_TRANSIT} (ou écris le nom ci-dessous) :",
                    bg="#78350f", fg="#fde68a", font=("Segoe UI", 8, "bold"), anchor="w", padx=8, pady=3
                ).pack(fill="x", padx=12, pady=(2, 4))
                entry_nom = tk.Entry(
                    self.root, textvariable=var_nom_saisi, font=("Segoe UI", 10, "bold"),
                    bg="#27272a", fg="white", insertbackground="white", relief="flat"
                )
                entry_nom.pack(fill="x", padx=12, pady=(0, 3), ipady=3)

                sugg_popup = []
                lb_nom_bd = tk.Listbox(
                    self.root, bg="#202024", fg="#86efac", selectbackground="#0f766e",
                    font=("Segoe UI", 8), relief="flat", height=3, activestyle="none"
                )
                lb_nom_visible = {"etat": False}

                def choisir_sugg_popup(_=None):
                    sel = lb_nom_bd.curselection()
                    if not sel:
                        return
                    idx = sel[0]
                    if 0 <= idx < len(sugg_popup):
                        info = sugg_popup[idx]
                        bd_choisi_popup["info"] = info
                        var_nom_saisi.set(info[1])
                        lb_nom_bd.pack_forget()
                        lb_nom_visible["etat"] = False
                        self._placer_en_bas_a_droite()
                        entry.focus_set()

                def maj_sugg_nom(*_):
                    if not entry_nom.winfo_exists():
                        return
                    brut = var_nom_saisi.get().strip()
                    if bd_choisi_popup["info"] and brut != bd_choisi_popup["info"][1]:
                        bd_choisi_popup["info"] = None
                    sugg_popup.clear()
                    lb_nom_bd.delete(0, tk.END)
                    if brut and not bd_choisi_popup["info"]:
                        exacts, proches = self._chercher_artistes_live(brut)
                        for info in (exacts + proches)[:5]:
                            sugg_popup.append(info)
                            prefixe = "✅" if info in exacts else "🎯"
                            lb_nom_bd.insert(tk.END, f"{prefixe} {raccourcir(info[1], 28)} [{info[2]}, {info[3]}v]")
                    if sugg_popup:
                        lb_nom_bd.config(height=min(3, len(sugg_popup)))
                        if not lb_nom_visible["etat"]:
                            lb_nom_bd.pack(fill="x", padx=12, pady=(0, 4), after=entry_nom)
                            lb_nom_visible["etat"] = True
                    elif lb_nom_visible["etat"]:
                        lb_nom_bd.pack_forget()
                        lb_nom_visible["etat"] = False
                    self._placer_en_bas_a_droite()

                lb_nom_bd.bind("<ButtonRelease-1>", choisir_sugg_popup)
                lb_nom_bd.bind("<Double-Button-1>", choisir_sugg_popup)
                for mode, cb_name in var_nom_saisi.trace_info():
                    if "write" in mode:
                        var_nom_saisi.trace_remove("write", cb_name)
                var_nom_saisi.trace_add("write", maj_sugg_nom)
            else:
                nom_aff = raccourcir(self.artiste_nom or (self.artiste_bd[1] if self.artiste_bd else "?"), 26)
                if self.artiste_bd:
                    info_bd = f"BD: {self.artiste_bd[2]}, {self.artiste_bd[3]}v"
                    couleur_art = "#86efac"
                else:
                    info_bd = "NOUVEAU | Profil OK" if self.lien_profil else "NOUVEAU | Lien manquant"
                    couleur_art = "#fde047" if self.lien_profil else "#fca5a5"

                tk.Label(
                    self.root, text=f"👤 {nom_aff} [{info_bd}] — Vidéo {num}",
                    bg="#27272a", fg=couleur_art, font=("Segoe UI", 9, "bold"),
                    anchor="w", padx=8, pady=4, wraplength=LARGEUR_POPUP - 40, justify="left"
                ).pack(fill="x", padx=12, pady=(2, 4))

            if info_conflit:
                tk.Label(
                    self.root, text=info_conflit, bg="#7f1d1d", fg="#fecaca",
                    font=("Segoe UI", 9, "bold"), wraplength=LARGEUR_POPUP - 40, justify="left", padx=8, pady=4
                ).pack(fill="x", padx=12, pady=(0, 4))

            tk.Label(
                self.root, text=raccourcir(url, 64),
                bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8), anchor="w"
            ).pack(fill="x", padx=12)

            entry = tk.Entry(
                self.root, textvariable=var_code, font=("Segoe UI", 12, "bold"),
                bg="#27272a", fg="white", insertbackground="white", relief="flat"
            )
            entry.pack(fill="x", padx=12, pady=(6, 4), ipady=4)

            lbl_verif = tk.Label(
                self.root, text="Tape ton code (ex: f6, mlj) + ENTRÉE (ÉCHAP = ignorer)",
                bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 9),
                anchor="w", wraplength=LARGEUR_POPUP - 30, justify="left"
            )
            lbl_verif.pack(fill="x", padx=12)

            def verifier_frappe(*_):
                if not lbl_verif.winfo_exists():
                    return
                txt = normaliser_code(var_code.get())
                if not txt:
                    lbl_verif.config(text="Tape ton code (ex: f6, mlj) + ENTRÉE (ÉCHAP = ignorer)", fg="#a1a1aa")
                elif txt in self.banque_codes:
                    nb_ph = len(self.banque_codes[txt])
                    lbl_verif.config(text=f"✅ Code '{txt}' trouvé ({nb_ph} phrase(s))", fg="#86efac")
                elif VERIFIER_CODE_DANSE2 == 1:
                    lbl_verif.config(text=f"❌ Code '{raccourcir(txt, 25)}' absent de {FICHIER_CODES_PHRASES} (Ctrl+Entrée pour forcer)", fg="#fca5a5")
                else:
                    lbl_verif.config(text=f"ℹ️ Code libre : '{raccourcir(txt, 25)}'", fg="#93c5fd")

            for mode, cb_name in var_code.trace_info():
                if "write" in mode:
                    var_code.trace_remove("write", cb_name)
            var_code.trace_add("write", verifier_frappe)

            frame_flags = tk.Frame(self.root, bg="#18181b")
            frame_flags.pack(fill="x", padx=12, pady=(2, 0))
            tk.Checkbutton(
                frame_flags, text="pv", variable=self.var_pv, command=self._note_flag,
                bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b",
                font=("Segoe UI", 8, "bold")
            ).pack(side="left", padx=(0, 8))
            tk.Checkbutton(
                frame_flags, text="pp", variable=self.var_pp, command=self._note_flag,
                bg="#18181b", fg="#fbbf24", selectcolor="#27272a", activebackground="#18181b",
                font=("Segoe UI", 8, "bold")
            ).pack(side="left")

            def valider(forcer=False):
                brut = var_code.get().strip()
                if not brut:
                    return
                cle = normaliser_code(brut)
                if VERIFIER_CODE_DANSE2 == 1 and not forcer and cle not in self.banque_codes:
                    lbl_verif.config(text=f"❌ '{raccourcir(brut, 20)}' introuvable dans {FICHIER_CODES_PHRASES} ! Corrige ou Ctrl+Entrée", fg="#f87171")
                    return

                if manque_nom:
                    nom_t = var_nom_saisi.get().strip()
                    if nom_t:
                        info_bd = bd_choisi_popup["info"] or self._trouver_artiste_par_nom(nom_t)
                        nom_cible = info_bd[1] if info_bd else nom_t
                        bloc_ex = self._trouver_bloc_dans_fichier(nom=nom_cible, info_bd=info_bd)
                        if bloc_ex:
                            self._attacher_bloc_fichier(bloc_ex, info_bd=info_bd)
                        elif info_bd:
                            self.artiste_bd = info_bd
                            self.artiste_nom = info_bd[1]
                            if not self.lien_profil and info_bd[4]:
                                self.lien_profil = nettoyer_lien_profil(info_bd[4])
                            self.nom_auto_bd = False
                        else:
                            self.artiste_nom = nom_t
                            self.artiste_bd = None
                            self.nom_auto_bd = False

                resultat["code"] = brut
                var_done.set(True)

            def annuler():
                var_done.set(True)

            frame_b = tk.Frame(self.root, bg="#18181b")
            frame_b.pack(fill="x", padx=12, pady=(4, 10))
            tk.Button(
                frame_b, text="✅ OK (Entrée)", command=lambda: valider(False),
                bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")
            ).pack(side="left", padx=(0, 6))
            tk.Button(
                frame_b, text="👁️ Voir", command=lambda: webbrowser.open(url),
                bg="#2563eb", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)
            ).pack(side="left")
            tk.Button(
                frame_b, text="⏭️ Ignorer (Échap)", command=annuler,
                bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)
            ).pack(side="right")

            self.root.bind("<Return>", lambda e: valider(False))
            self.root.bind("<Control-Return>", lambda e: valider(True))
            self.root.bind("<Escape>", lambda e: annuler())
            self.root.protocol("WM_DELETE_WINDOW", annuler)

            self._placer_en_bas_a_droite()
            forcer_focus_windows(self.root)
            entry.focus_set()

        try:
            dessiner_saisie()
            self.root.wait_variable(var_done)
        finally:
            self.dernier_seq = _user32.GetClipboardSequenceNumber()
            self._essais_vide = 0
            clip_ap = lire_presse_papier(self.root)
            if clip_ap is not None:
                self.dernier_clip = clip_ap if resultat["code"] is not None else ""
                self.dernier_clip_ts = time.monotonic()
            self.en_saisie = False
            self._restaurer_fenetre_precedente()

        return resultat["code"]

    def _traiter_presse_papier(self, texte):
        # 1. LIEN VIDÉO
        if est_lien_video(texte):
            cle_v = cle_lien_contenu(texte)
            if any(cle_lien_contenu(v[1]) == cle_v for v in (self.videos_existantes_bloc + self.videos + self.videos_transit)):
                print(f"⚠️ Lien vidéo déjà présent / en transit : {texte}")
                self._afficher_vue_attente("⚠️ Lien vidéo déjà présent / en transit")
                return

            info_conflit = None
            if VERIFIER_LIEN_BD == 1 and cle_v in self.liens_contenus:
                cart_id_bd, cfichier_bd, cart_nom_bd, cart_page_bd = self.liens_contenus[cle_v]
                meme_art = self.artiste_bd and (self.artiste_bd[0] == cart_id_bd)
                if meme_art:
                    info_conflit = f"⚠️ Ce lien existe déjà en BD pour CET artiste ({cfichier_bd})."
                else:
                    info_conflit = (
                        f"🚨 LIEN EXISTE DÉJÀ EN BD sur {cfichier_bd} "
                        f"(artiste : {cart_nom_bd}, page : {cart_page_bd}) !"
                    )
            elif cle_v in self.liens_session:
                info_conflit = f"🚨 Ce lien a déjà été capturé plus haut pour '{self.liens_session[cle_v]}' !"

            if self.artiste_nom or self.artiste_bd or self.lien_profil:
                num = len(self.videos_existantes_bloc) + len(self.videos) + 1
            else:
                num = len(self.videos_transit) + 1

            code = self._demander_code_popup(num, texte, info_conflit)
            if not code:
                print("⏭️ Vidéo ignorée.")
                self._afficher_vue_attente("⏭️ Vidéo ignorée.")
                return

            if not (self.artiste_nom or self.artiste_bd or self.lien_profil):
                self.videos_transit.append((code, texte))
                ajouter_video_transit(code, texte, FICHIER_TRANSIT)
                print(f"   ⏳ Vidéo transit #{len(self.videos_transit)} sauvée dans {FICHIER_TRANSIT} : {code} -> {texte}")
                self._afficher_vue_attente(f"⏳ Enregistrée dans {FICHIER_TRANSIT} — copie nom/lien de l'artiste !")
                return

            if self.videos_transit:
                self._flusher_transit_dans_artiste()

            self.videos.append((code, texte))
            self._ecrire_video_disque(code, texte)
            print(f"   💾 Vidéo {len(self.videos_existantes_bloc) + len(self.videos)} ajoutée : {code} -> {texte}")

            total_v = len(self.videos_existantes_bloc) + len(self.videos)
            if NB_VIDEOS_PAR_DEFAUT > 0 and total_v >= NB_VIDEOS_PAR_DEFAUT:
                self._finaliser_bloc()
                self._afficher_vue_attente(f"🎉 Artiste #{self.nb_blocs_ecrits} clôturé !")
                return
            self._afficher_vue_attente()
            return

        # 2. LIEN PROFIL (complète le bloc existant s'il est déjà dans le fichier, sinon écrit en temps réel)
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
                    print(f"🔗 Lien profil ajouté au bloc existant : {profil_propre}")
                    self._afficher_vue_attente()
                    return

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
                print(f"🎯 Profil déjà dans le fichier ({total_v}v) -> complétion du bloc : {self.artiste_nom or profil_propre}")
                msg = (
                    f"📤 {nb_t} vidéo(s) transférée(s) -> '{raccourcir(self.artiste_nom or profil_propre, 22)}' ({total_v}v)"
                    if nb_t > 0
                    else f"🎯 Bloc existant repris ({total_v}v) — copie les vidéos"
                )
                self._afficher_vue_attente(msg)
                return

            self.lien_profil = profil_propre
            if art_par_profil and not self.artiste_bd:
                self.artiste_bd = art_par_profil
                if not self.artiste_nom:
                    self.artiste_nom = art_par_profil[1]
                    self.nom_auto_bd = True

            self._ecrire_profil_si_besoin()
            print(f"🔗 Lien sauvé : {profil_propre}")

            if self.videos_transit:
                nb_t = self._flusher_transit_dans_artiste()
                if nb_t > 0:
                    cible_aff = self.artiste_nom or profil_propre
                    self._afficher_vue_attente(f"📤 {nb_t} vidéo(s) attribuée(s) à '{raccourcir(cible_aff, 22)}' !")
                    return

            self._afficher_vue_attente()
            return

        # 3. NOM D'ARTISTE (marche dans les 2 ordres : nom -> lien ET lien -> nom)
        self._definir_artiste_nom(texte)

    def _boucle_clipboard(self):
        try:
            if not self.en_saisie:
                seq = _user32.GetClipboardSequenceNumber()
                if not self.aspiration_active:
                    self.dernier_seq = seq
                    self._essais_vide = 0
                elif seq != self.dernier_seq:
                    texte = lire_presse_papier(self.root)
                    if texte is not None:
                        if texte == "" and self._essais_vide < 3:
                            self._essais_vide += 1
                        else:
                            self.dernier_seq = seq
                            self._essais_vide = 0
                            maintenant = time.monotonic()
                            if texte and (texte != self.dernier_clip or (maintenant - self.dernier_clip_ts) >= 0.8):
                                self.dernier_clip = texte
                                self.dernier_clip_ts = maintenant
                                self._traiter_presse_papier(texte)
        except Exception as e:
            print(f"⚠️ Erreur boucle presse-papier : {e}")
        finally:
            self.root.after(INTERVALLE_MS, self._boucle_clipboard)

    def _quitter(self):
        self._finaliser_bloc()
        self.root.destroy()

    def lancer(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self._quitter()


if __name__ == "__main__":
    AspirateurApp().lancer()