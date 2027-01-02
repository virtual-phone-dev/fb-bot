import json
import os
import queue
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

# ======================= CONFIG =======================
DB_PATH = "bm.db"
FICHIER_COOKIES = "pages-cookies.json"
PAGE_CODE = "bmcd"               # page sélectionnée par défaut au démarrage
PORT_SERVER = 8769
LARGEUR_POPUP = 520
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

# Icônes de la liste (comme dans gerer-pages.py)
ICONE_SAUVE = "✓"
ICONE_NON_SAUVE = "⚠"

# 0 = ouvre toujours un nouvel onglet (recommandé) | 1 = écrase l'onglet ouvert
ECRASER_ONGLET_FB = 0

# 0 = utilise uniquement la colonne nom_mention (recommandé)
# 1 = si nom_mention est vide, utilise la colonne surnom en secours
UTILISER_SURNOM_COMME_MENTION = 0

# 1 = après avoir validé et enregistré la mention, like le post s'il n'est pas déjà liké
LIKER_APRES_ENREGISTREMENT = 1

# Tolérance pour reconnaître un homonyme grâce au nombre d'abonnés (ex: 345 vs 794)
MARGE_FOLLOWERS_PCT = 15
MARGE_FOLLOWERS_MIN = 30

# --- Réglages de scroll / recherche de posts ---
SCROLL_MAX_SANS_PROGRES = 25      # nb max d'essais consécutifs sans nouveau post ni avance (0 = illimité)
SCROLL_LIMITE_GLOBALE = 250       # plafond global de scans de sécurité (0 = illimité)
SCROLL_PAS_PX = 1000              # pixels descendus à chaque scroll
SCROLL_DELAI_MS = 1000            # attente après chaque scroll normal (en ms)
SCROLL_DELAI_REBOND_MS = 1800     # attente après rebond quand FB bloque (en ms)

AUTO_RELOAD_BD = 1               # 1 = recharge bm.db automatiquement quand tu le modifies
DELAI_CHECK_BD_SEC = 1.0         # intervalle de vérification mtime/size de bm.db

DELAI_ALERTE_EXT_SEC = 5.0
DELAI_TIMEOUT_BIND_SEC = 10.0
DELAI_TIMEOUT_ACTION_SEC = 180.0 # rafraîchi automatiquement tant que l'extension envoie des logs de scroll
AUTO_SAUVER_COOKIE = 1
# ======================================================

META_COOKIE_DEFAUT = {
    "domain": ".facebook.com",
    "path": "/",
    "secure": True,
    "httpOnly": False,
    "sameSite": "no_restriction",
    "hostOnly": False,
}


def raccourcir(texte, max_len=42):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


def signature_fichier_bd(db_path=DB_PATH):
    """Signature légère (mtime, size) sur bm.db et bm.db-wal (si WAL actif)."""
    parts = []
    for p in (db_path, f"{db_path}-wal"):
        try:
            st = os.stat(p)
            parts.append((p, st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append((p, 0, 0))
    return tuple(parts)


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


def assurer_colonnes_bd(db_path=DB_PATH):
    if not os.path.isfile(db_path):
        return
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        cols = {c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()}
        modif = False
        if "nom" in cols and "nom_mention" not in cols:
            cur.execute("ALTER TABLE artistes ADD COLUMN nom_mention TEXT DEFAULT ''")
            modif = True
            print("🗄️ Colonne 'nom_mention' ajoutée automatiquement à 'artistes'.")
        if "nom" in cols and "nb_followers" not in cols:
            cur.execute("ALTER TABLE artistes ADD COLUMN nb_followers INTEGER DEFAULT 0")
            modif = True
            print("🗄️ Colonne 'nb_followers' ajoutée automatiquement à 'artistes'.")
        if modif:
            conn.commit()
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur ajout colonnes BD : {e}")


def charger_toutes_pages_bd(db_path=DB_PATH):
    """Retourne toutes les pages de bm.db : [{'code', 'nom', 'id'}, ...]."""
    pages = []
    if not os.path.isfile(db_path):
        return pages
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        rows = conn.execute(
            "SELECT page_code, nom_page, page_id FROM pages ORDER BY LOWER(page_code) ASC"
        ).fetchall()
        conn.close()
        for code, nom, pid in rows:
            c = str(code or "").strip()
            if c:
                pages.append({
                    "code": c,
                    "nom": str(nom or "").strip(),
                    "id": str(pid or "").strip(),
                })
    except Exception as e:
        print(f"⚠️ Erreur lecture liste pages '{db_path}' : {e}")
    return pages


def charger_page_et_artistes(page_code=PAGE_CODE, db_path=DB_PATH):
    assurer_colonnes_bd(db_path)
    page_info = None
    artistes = []
    if not os.path.isfile(db_path):
        print(f"⚠️ Base '{db_path}' introuvable.")
        return page_info, artistes
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        row = cur.execute(
            "SELECT page_code, nom_page, page_id FROM pages WHERE LOWER(page_code) = LOWER(?)",
            (page_code.strip(),),
        ).fetchone()
        if row:
            page_info = {
                "code": str(row[0]).strip(),
                "nom": str(row[1]).strip(),
                "id": str(row[2]).strip(),
            }
        cols = {c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()}
        if "nom" in cols and "page_code" in cols:
            c_id = "id" if "id" in cols else "NULL"
            c_e1 = "ecriture" if "ecriture" in cols else "''"
            c_e2 = "ecriture2" if "ecriture2" in cols else "''"
            c_e3 = "ecriture3" if "ecriture3" in cols else "''"
            c_surnom = "surnom" if "surnom" in cols else "''"
            c_nm = "nom_mention" if "nom_mention" in cols else "''"
            c_lien = "lien_fb" if "lien_fb" in cols else "''"
            c_foll = "nb_followers" if "nb_followers" in cols else "0"
            rows = cur.execute(
                f"SELECT {c_id}, nom, {c_e1}, {c_e2}, {c_e3}, {c_surnom}, {c_nm}, {c_lien}, {c_foll} "
                "FROM artistes WHERE LOWER(page_code) = LOWER(?)",
                (page_code.strip(),),
            ).fetchall()
            for aid, nom, e1, e2, e3, surnom, nm, lien, foll in rows:
                n = str(nom or "").strip()
                if not n:
                    continue
                nm_val = str(nm or "").strip()
                if not nm_val and UTILISER_SURNOM_COMME_MENTION == 1:
                    nm_val = str(surnom or "").strip()
                try:
                    nb_f = int(foll or 0)
                except Exception:
                    nb_f = 0
                artistes.append({
                    "id": aid,
                    "nom": n,
                    "ecriture": str(e1 or "").strip(),
                    "ecriture2": str(e2 or "").strip(),
                    "ecriture3": str(e3 or "").strip(),
                    "nom_mention": nm_val,
                    "lien_fb": str(lien or "").strip(),
                    "nb_followers": nb_f,
                })
            artistes.sort(key=lambda a: len(a["nom"]), reverse=True)
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    return page_info, artistes


def sauver_followers_bd(page_code, artiste_id, nom, nb_followers, db_path=DB_PATH):
    assurer_colonnes_bd(db_path)
    if not os.path.isfile(db_path):
        return False
    try:
        nb = int(nb_followers or 0)
        if nb <= 0:
            return False
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        if artiste_id is not None:
            cur.execute("UPDATE artistes SET nb_followers = ? WHERE id = ?", (nb, artiste_id))
        else:
            n = str(nom or "").strip()
            if n:
                cur.execute(
                    "UPDATE artistes SET nb_followers = ? "
                    "WHERE LOWER(page_code) = LOWER(?) AND (LOWER(nom) = LOWER(?) OR LOWER(ecriture) = LOWER(?) OR LOWER(ecriture2) = LOWER(?) OR LOWER(ecriture3) = LOWER(?))",
                    (nb, page_code, n, n, n, n),
                )
        conn.commit()
        ok = cur.rowcount > 0
        conn.close()
        return ok
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde nb_followers : {e}")
        return False


def charger_cookies_json(chemin=FICHIER_COOKIES):
    if not os.path.isfile(chemin):
        return {}
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def sauver_cookies_json(data, chemin=FICHIER_COOKIES):
    tmp = f"{chemin}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
        os.replace(tmp, chemin)
        return True
    except Exception as e:
        print(f"❌ Erreur écriture '{chemin}' : {e}")
        return False


class MentionsPagesApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.profil_actif = self.profils[0][0] if self.profils else "Default"

        self.pages_liste = charger_toutes_pages_bd(DB_PATH)
        self.pages_filtrees = list(self.pages_liste)
        self.page_code_actif = PAGE_CODE.strip()
        self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)
        if not self.page_info and self.pages_liste:
            self.page_code_actif = self.pages_liste[0]["code"]
            self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)

        self.root.title(f"Mentions @{self.page_code_actif} — Test sécurisé")
        self._db_sig = signature_fichier_bd(DB_PATH)
        self._dernier_check_bd = time.time()
        self.cookies_db = charger_cookies_json()

        self.filtre_page_var = tk.StringVar(value="")
        self.ecraser_var = tk.IntVar(value=ECRASER_ONGLET_FB)
        self.liker_var = tk.IntVar(value=LIKER_APRES_ENREGISTREMENT)

        self.msg_statut = "Sélectionne une Page puis clique Ouvrir (ou double-clic / Entrée)."
        self.coul_statut = "#d4d4d8"

        self._lock = threading.Lock()
        self.exts_actives = {}
        self.cmd_par_ext = {}
        self.action_en_attente = None
        self.etape_en_cours = None
        self.pret_validation = False
        self.ext_etait_actif = None
        self.i_user_affiche = None

        self.queue_events = queue.Queue()
        self.http_server = None
        self.lbl_badge_ext = None
        self.lbl_info_page = None
        self.lbl_statut = None
        self.listbox = None
        self.btn_valider = None
        self.btn_annuler = None
        self.btn_lancer = None

        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(200, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _nb_nom_mention(self):
        return sum(1 for a in self.artistes if a.get("nom_mention"))

    def _nb_cookies_sauves(self, profil_dir):
        bloc = self.cookies_db.get(profil_dir, {}) or {}
        return sum(1 for ck in bloc.values() if isinstance(ck, dict) and str(ck.get("i_user", "")).strip())

    def _selectionner_page_par_code(self, code):
        c = str(code or "").strip()
        if not c or c.lower() == self.page_code_actif.lower():
            return
        self.page_code_actif = c
        self.pret_validation = False
        self._activer_boutons_validation(False)
        self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)
        self._db_sig = signature_fichier_bd(DB_PATH)
        self._maj_info_page()

    def _page_selectionnee(self):
        if self.listbox is None or not self.listbox.winfo_exists():
            return None
        sel = self.listbox.curselection()
        if sel and 0 <= sel[0] < len(self.pages_filtrees):
            return self.pages_filtrees[sel[0]]
        return None

    def _rafraichir_liste_pages(self, garder_selection=True):
        if self.listbox is None or not self.listbox.winfo_exists():
            return
        code_avant = self.page_code_actif
        if garder_selection:
            pg = self._page_selectionnee()
            if pg:
                code_avant = pg["code"]

        q = self.filtre_page_var.get().strip().lower()
        if q:
            self.pages_filtrees = [
                p for p in self.pages_liste
                if q in p["code"].lower() or q in p["nom"].lower() or q in p["id"].lower()
            ]
        else:
            self.pages_filtrees = list(self.pages_liste)

        _, ext_info = self._trouver_ext_pour_profil(self.profil_actif)
        i_user_live = str((ext_info or {}).get("i_user", "")).strip()

        self.listbox.delete(0, tk.END)
        idx_sel = 0
        for i, p in enumerate(self.pages_filtrees):
            ck = self._cookie_page(self.profil_actif, p["code"])
            est_active = False
            est_sauvee = False
            if ck:
                est_sauvee = True
                icone = ICONE_SAUVE
                if i_user_live and str(ck.get("i_user", "")).strip() == i_user_live:
                    suffixe = "  (ACTIF)"
                    est_active = True
                else:
                    suffixe = ""
            else:
                icone = ICONE_NON_SAUVE
                suffixe = "  (non sauvé)"
            self.listbox.insert(tk.END, f"{icone} [{p['code']}]  {p['nom']}{suffixe}")
            if est_active:
                self.listbox.itemconfig(i, fg="#86efac")
            elif not est_sauvee:
                self.listbox.itemconfig(i, fg="#fdba74")
            if code_avant and p["code"].lower() == code_avant.lower():
                idx_sel = i

        if self.pages_filtrees:
            self.listbox.selection_set(idx_sel)
            self.listbox.see(idx_sel)
            self._selectionner_page_par_code(self.pages_filtrees[idx_sel]["code"])

    def _recharger_bd_et_cookies(self, auto=False):
        self.pages_liste = charger_toutes_pages_bd(DB_PATH)
        self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)
        self._db_sig = signature_fichier_bd(DB_PATH)
        self.cookies_db = charger_cookies_json()
        self._rafraichir_liste_pages(garder_selection=True)
        self._maj_info_page()
        nb_nm = self._nb_nom_mention()
        if auto:
            print(f"🔄 [AUTO-RELOAD BD] {len(self.artistes)} artistes ({nb_nm} avec nom_mention)")
            self._maj_statut(f"🔄 BD rechargée auto : {nb_nm} nom_mention actif(s).", "#93c5fd")
        else:
            print(f"🔄 [RELOAD MANUEL] {len(self.artistes)} artistes ({nb_nm} avec nom_mention)")
            self._maj_statut(f"🔄 Rechargé : {len(self.artistes)} artistes ({nb_nm} nom_mention).", "#86efac")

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

    def _cookie_page(self, profil_dir, code=None):
        c = str(code or (self.page_info["code"] if self.page_info else "")).strip()
        if not c:
            return None
        ck = (self.cookies_db.get(profil_dir, {}) or {}).get(c)
        if isinstance(ck, dict) and str(ck.get("i_user", "")).strip():
            return ck
        return None

    def _sauver_cookie_page(self, profil_dir, c_user, i_user, meta):
        if not self.page_info or AUTO_SAUVER_COOKIE != 1:
            return False
        i_user = str(i_user or "").strip()
        c_user = str(c_user or "").strip()
        if not i_user or (c_user and i_user == c_user):
            return False
        code = self.page_info["code"]
        bloc = self.cookies_db.setdefault(profil_dir, {})
        for autre, info in bloc.items():
            if autre != code and isinstance(info, dict) and str(info.get("i_user", "")).strip() == i_user:
                print(f"⚠️ Cookie i_user={i_user} déjà attribué à [{autre}], sauvegarde ignorée.")
                return False
        meta_ok = meta if isinstance(meta, dict) and meta else META_COOKIE_DEFAUT
        bloc[code] = {
            "page_id": self.page_info["id"],
            "nom_page": self.page_info["nom"],
            "c_user": c_user,
            "i_user": i_user,
            "domain": str(meta_ok.get("domain", ".facebook.com")),
            "path": str(meta_ok.get("path", "/")),
            "secure": bool(meta_ok.get("secure", True)),
            "httpOnly": bool(meta_ok.get("httpOnly", False)),
            "sameSite": str(meta_ok.get("sameSite", "no_restriction")),
            "hostOnly": bool(meta_ok.get("hostOnly", False)),
            "saved_at": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
        }
        ok = sauver_cookies_json(self.cookies_db)
        if ok:
            print(f"💾 [COOKIE SAUVÉ AUTO] {profil_dir} / [{code}] {self.page_info['nom']} (i_user={i_user})")
        return ok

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

                if parsed.path == "/cmd_mentions":
                    ext_id = (params.get("ext_id", [""])[0] or "").strip()
                    profil_dir = (params.get("profil_dir", [""])[0] or "").strip()
                    profil = (params.get("profil", [""])[0] or "").strip()
                    c_user = (params.get("c_user", [""])[0] or "").strip()
                    i_user = (params.get("i_user", [""])[0] or "").strip()

                    cmd_out = None
                    if ext_id:
                        with app._lock:
                            ex = app.exts_actives.get(ext_id, {})
                            app.exts_actives[ext_id] = {
                                "profil_dir": profil_dir or ex.get("profil_dir", ""),
                                "profil": profil or ex.get("profil", ""),
                                "c_user": c_user,
                                "i_user": i_user,
                                "last_seen": time.time(),
                            }
                            cmd = app.cmd_par_ext.get(ext_id)
                            if cmd and not cmd.get("sent"):
                                cmd["sent"] = True
                                cmd_out = dict(cmd)
                    self._repondre(200, {"ok": True, "cmd": cmd_out})
                    return

                self._repondre(200, {"ok": True, "service": "mentions-pages"})

            def do_POST(self):
                parsed = urlparse(self.path)
                data = self._lire_json()

                if parsed.path == "/log_ext":
                    pdir = str(data.get("profil_dir", "")).strip()
                    msg = str(data.get("msg", "")).strip()
                    if msg:
                        print(f"🧩 [MENTIONS{(':' + pdir) if pdir else ''}] {msg}")
                    with app._lock:
                        if app.etape_en_cours and app.etape_en_cours.get("type") == "prepare":
                            app.etape_en_cours["ts"] = time.time()
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/save_followers":
                    pc = str(data.get("page_code", app.page_code_actif)).strip() or app.page_code_actif
                    aid = data.get("artiste_id")
                    nom = str(data.get("nom", "")).strip()
                    nb = int(data.get("nb_followers", 0) or 0)
                    if sauver_followers_bd(pc, aid, nom, nb):
                        print(f"🗄️ [FOLLOWERS SAUVÉ] {nom or ('id=' + str(aid))} → {nb} abonnés dans bm.db")
                        app.queue_events.put(("reload_bd",))
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/bascule_clicked":
                    token = str(data.get("token", "")).strip()
                    with app._lock:
                        if app.etape_en_cours and app.etape_en_cours.get("token") == token:
                            app.etape_en_cours["clicked"] = True
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/bind_ext":
                    ext_id = str(data.get("ext_id", "")).strip()
                    profil_dir = str(data.get("profil_dir", "")).strip()
                    profil = str(data.get("profil", "")).strip()
                    c_user = str(data.get("c_user", "")).strip()
                    i_user = str(data.get("i_user", "")).strip()
                    if ext_id and profil_dir:
                        with app._lock:
                            app.exts_actives[ext_id] = {
                                "profil_dir": profil_dir,
                                "profil": profil,
                                "c_user": c_user,
                                "i_user": i_user,
                                "last_seen": time.time(),
                            }
                        app.queue_events.put(("bound", profil_dir))
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/done":
                    token = str(data.get("token", "")).strip()
                    with app._lock:
                        for eid, cmd in list(app.cmd_par_ext.items()):
                            if cmd.get("token") == token:
                                del app.cmd_par_ext[eid]
                                break
                    app.queue_events.put(("done", data))
                    self._repondre(200, {"ok": True})
                    return

                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SERVER), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur Mentions actif sur http://127.0.0.1:{PORT_SERVER}")
            if self.page_info:
                print(f"📄 Page cible : [{self.page_info['code']}] {self.page_info['nom']} (ID: {self.page_info['id']})")
                print(f"🎤 Artistes chargés : {len(self.artistes)} ({self._nb_nom_mention()} avec nom_mention)")
                print(
                    f"📜 Scroll : max_sans_progres={SCROLL_MAX_SANS_PROGRES} | "
                    f"limite_globale={SCROLL_LIMITE_GLOBALE} | pas={SCROLL_PAS_PX}px | "
                    f"delai={SCROLL_DELAI_MS}ms | rebond={SCROLL_DELAI_REBOND_MS}ms"
                )
            else:
                print(f"❌ Page '{self.page_code_actif}' introuvable dans {DB_PATH} !")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SERVER} occupé ({e}).")

    def _activer_boutons_validation(self, actif):
        etat = "normal" if actif else "disabled"
        if self.btn_valider and self.btn_valider.winfo_exists():
            self.btn_valider.config(state=etat)
        if self.btn_annuler and self.btn_annuler.winfo_exists():
            self.btn_annuler.config(state=etat)

    def _maj_statut(self, texte, couleur="#d4d4d8"):
        self.msg_statut = texte
        self.coul_statut = couleur
        if self.lbl_statut is not None and self.lbl_statut.winfo_exists():
            self.lbl_statut.config(text=texte, fg=couleur)

    def _maj_info_page(self):
        if self.btn_lancer and self.btn_lancer.winfo_exists():
            self.btn_lancer.config(text=f"🔍 Ouvrir [{self.page_code_actif}]")
        self.root.title(f"Mentions @{self.page_code_actif} — Test sécurisé")

        if not self.lbl_info_page or not self.lbl_info_page.winfo_exists():
            return
        if not self.page_info:
            self.lbl_info_page.config(text=f"❌ Page '{self.page_code_actif}' absente de bm.db", fg="#fca5a5")
            return
        ck = self._cookie_page(self.profil_actif)
        nb_art = len(self.artistes)
        nb_nm = self._nb_nom_mention()
        if ck:
            self.lbl_info_page.config(
                text=f"{ICONE_SAUVE} [{self.page_info['code']}] {self.page_info['nom']} — {nb_art} art. | {nb_nm} nom_mention",
                fg="#86efac",
            )
        else:
            self.lbl_info_page.config(
                text=f"{ICONE_NON_SAUVE} [{self.page_info['code']}] {self.page_info['nom']} — {nb_art} art. | {nb_nm} nom_mention (non sauvé)",
                fg="#fdba74",
            )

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
            self._maj_statut(f"⏳ Connexion à bm-tabs-ext ({self.profil_actif})...", "#fde047")
        else:
            self.action_en_attente = None
            self._maj_statut("❌ Chrome introuvable.", "#fca5a5")

    def _envoyer_prepare_mention(self, ext_id, reapply_only=False):
        self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)
        self._db_sig = signature_fichier_bd(DB_PATH)
        self._maj_info_page()

        token = secrets.token_hex(6)
        payload = {
            "token": token,
            "action": "prepare_mention",
            "reapply_only": bool(reapply_only),
            "page_code": self.page_info["code"],
            "nom_page": self.page_info["nom"],
            "artiste_cible": "",
            "texte_recherche_post": "",
            "marge_followers_pct": MARGE_FOLLOWERS_PCT,
            "marge_followers_min": MARGE_FOLLOWERS_MIN,
            "scroll_max_sans_progres": SCROLL_MAX_SANS_PROGRES,
            "scroll_limite_globale": SCROLL_LIMITE_GLOBALE,
            "scroll_pas_px": SCROLL_PAS_PX,
            "scroll_delai_ms": SCROLL_DELAI_MS,
            "scroll_delai_rebond_ms": SCROLL_DELAI_REBOND_MS,
            "artistes": self.artistes,
            "sent": False,
            "ts": time.time(),
        }
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "type": "prepare", "ts": time.time()}
            self.cmd_par_ext[ext_id] = payload
        if reapply_only:
            self._maj_statut("🔁 Réapplication de nom_mention dans la modale ouverte...", "#fde047")
            print("🔁 [REFAIRE MENTION] Réapplication de nom_mention sur la modale ouverte...")
        else:
            self._maj_statut(f"🔍 Recherche du post + tentative mention ({self.page_code_actif})...", "#fde047")
            print(f"🔍 [ÉTAPE 2] Recherche du prochain post avec @ brut sur {self.page_code_actif}...")

    def _refaire_mention_modale(self):
        self.pret_validation = False
        self._activer_boutons_validation(False)
        if not self.page_info:
            return
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._maj_statut("⚠ Extension bm-tabs-ext non détectée.", "#fdba74")
            return
        print("\n" + "-" * 50)
        self._envoyer_prepare_mention(ext_id, reapply_only=True)

    def _scanner_post_suivant_direct(self):
        self.pret_validation = False
        self._activer_boutons_validation(False)
        if not self.page_info:
            self._maj_statut(f"❌ Page '{self.page_code_actif}' introuvable dans bm.db.", "#fca5a5")
            return
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._maj_statut("⚠ Extension bm-tabs-ext non détectée.", "#fdba74")
            return
        print("\n" + "-" * 50)
        print(f"⏭ [POST SUIVANT] Scan direct sur l'onglet {self.page_code_actif} déjà ouvert...")
        self._envoyer_prepare_mention(ext_id, reapply_only=False)

    def _lancer_test(self, _=None):
        pg = self._page_selectionnee()
        if pg:
            self._selectionner_page_par_code(pg["code"])

        self.pret_validation = False
        self._activer_boutons_validation(False)

        if not self.page_info:
            self._maj_statut(f"❌ Page '{self.page_code_actif}' introuvable dans bm.db.", "#fca5a5")
            return

        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._lancer_bind_auto()
            return

        self.cookies_db = charger_cookies_json()
        ck = self._cookie_page(self.profil_actif)
        token = secrets.token_hex(6)
        i_user_saved = str((ck or {}).get("i_user", "")).strip()
        target_url = (
            f"https://www.facebook.com/profile.php?id={i_user_saved}"
            if i_user_saved
            else f"https://www.facebook.com/{self.page_info['id']}"
        )

        print("\n" + "=" * 60)
        print(f"🚀 [DÉBUT TEST MENTIONS] Profil={self.profil_actif} | Page=[{self.page_info['code']}] {self.page_info['nom']}")
        if ck:
            print("⚡ Cookie déjà sauvé → ouverture instantanée.")
        else:
            print("🤖 Cookie absent sur ce profil → bascule auto + sauvegarde auto.")
        print("=" * 60)

        with self._lock:
            self.etape_en_cours = {
                "ext_id": ext_id,
                "token": token,
                "type": "switch",
                "clicked": False,
                "ts": time.time(),
            }
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "switch_and_prepare",
                "nom_page": self.page_info["nom"],
                "page_id": self.page_info["id"],
                "cookie": ck,
                "target_url": target_url,
                "ecraser_onglet": bool(self.ecraser_var.get()),
                "sent": False,
                "ts": time.time(),
            }
        self._maj_statut(f"⏳ Ouverture de [{self.page_info['code']}]...", "#fde047")

    def _valider_enregistrement(self):
        if not self.pret_validation:
            return
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._maj_statut("⚠ Extension bm-tabs-ext non détectée.", "#fdba74")
            return
        token = secrets.token_hex(6)
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "type": "save", "ts": time.time()}
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "save_edit",
                "liker_apres": bool(self.liker_var.get()),
                "sent": False,
                "ts": time.time(),
            }
        self._activer_boutons_validation(False)
        self._maj_statut("⏳ Enregistrement de la publication...", "#fde047")

    def _annuler_modif(self):
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        self.pret_validation = False
        self._activer_boutons_validation(False)
        if not ext_id:
            return
        token = secrets.token_hex(6)
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "type": "cancel", "ts": time.time()}
            self.cmd_par_ext[ext_id] = {"token": token, "action": "cancel_edit", "sent": False, "ts": time.time()}
        self._maj_statut("✗ Annulation demandée...", "#d4d4d8")

    def _boucle_events(self):
        besoin_refresh_liste = False
        while True:
            try:
                ev = self.queue_events.get_nowait()
            except queue.Empty:
                break

            kind = ev[0]
            if kind == "reload_bd":
                self.page_info, self.artistes = charger_page_et_artistes(self.page_code_actif)
                self._db_sig = signature_fichier_bd(DB_PATH)
                self._maj_info_page()

            elif kind == "bound":
                _, pdir = ev
                if self.action_en_attente and self.action_en_attente["profil_dir"].lower() == pdir.lower():
                    self.action_en_attente = None
                    self._lancer_test()

            elif kind == "done":
                data = ev[1]
                action = str(data.get("action", "")).strip()
                ok = bool(data.get("ok", False))
                status = str(data.get("status", "")).strip()
                message = str(data.get("message", "")).strip()
                c_user = str(data.get("c_user", "")).strip()
                i_user = str(data.get("i_user", "")).strip()
                meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
                suggestions = data.get("suggestions") or []

                if action in ("switch_ready", "auto_bascule"):
                    ext_id = self.etape_en_cours["ext_id"] if self.etape_en_cours else None
                    if not ok:
                        self.etape_en_cours = None
                        self._maj_statut(f"🛑 Arrêt : {raccourcir(message, 46)}", "#fca5a5")
                        print(f"🛑 [ARRÊT BASCULE] status={status} | {message}")
                        continue
                    if action == "auto_bascule" and i_user:
                        self._sauver_cookie_page(self.profil_actif, c_user, i_user, meta)
                        self._maj_info_page()
                        besoin_refresh_liste = True
                    if ext_id:
                        self.etape_en_cours = None
                        code_act = self.page_info["code"] if self.page_info else self.page_code_actif
                        print(f"✓ [ÉTAPE 1 OK] Basculé sur [{code_act}] → attente 2s avant scan...")
                        self._maj_statut(f"⏳ Attente affichage du fil {code_act}...", "#fde047")
                        self.root.after(2000, lambda eid=ext_id: self._envoyer_prepare_mention(eid, False))

                elif action == "prepare_mention":
                    self.etape_en_cours = None
                    if suggestions:
                        print("📋 Suggestions @ reçues :")
                        for s in suggestions:
                            print(f"   - {s}")
                    if status == "blocked":
                        self.pret_validation = False
                        self._activer_boutons_validation(False)
                        self._maj_statut(f"🛑 BLOCUS FACEBOOK : {raccourcir(message, 40)}", "#fca5a5")
                        print(f"🛑 [BLOCUS STOP] {message}")
                    elif ok and status == "ready_to_validate":
                        self.pret_validation = True
                        self._activer_boutons_validation(True)
                        self._maj_statut("👀 Vérifie dans Chrome, puis Valider ou Refaire mention !", "#86efac")
                        print("👀 [PRÊT POUR VALIDATION] " + message)
                        print("👉 Vérifie dans Chrome puis clique '✓ Valider & Enregistrer' (ou '🔁 Refaire mention' après modif BD).")
                    else:
                        self.pret_validation = False
                        self._activer_boutons_validation(False)
                        self._maj_statut(f"⚠ Stop ({status}) : {raccourcir(message, 42)}", "#fdba74")
                        print(f"⚠️ [STOP AVANT SAUVEGARDE] status={status} | {message}")

                elif action == "save_edit":
                    self.etape_en_cours = None
                    self.pret_validation = False
                    self._activer_boutons_validation(False)
                    if ok:
                        self._maj_statut(f"✓ {message} — clique 'Post suivant'.", "#86efac")
                        print("✓ [ENREGISTRÉ] " + message)
                    else:
                        self._maj_statut(f"⚠ Erreur sauvegarde : {raccourcir(message, 38)}", "#fdba74")
                        print(f"⚠️ [ERREUR SAVE] {message}")

                elif action == "cancel_edit":
                    self.etape_en_cours = None
                    self._maj_statut("✗ Modification annulée (rien enregistré).", "#d4d4d8")
                    print("✗ [ANNULÉ] " + message)

        now = time.time()

        if AUTO_RELOAD_BD == 1 and (now - self._dernier_check_bd) >= DELAI_CHECK_BD_SEC:
            self._dernier_check_bd = now
            sig = signature_fichier_bd(DB_PATH)
            if sig != self._db_sig:
                self._recharger_bd_et_cookies(auto=True)

        if self.action_en_attente and (now - self.action_en_attente["ts"]) > DELAI_TIMEOUT_BIND_SEC:
            pdir = self.action_en_attente["profil_dir"]
            self.action_en_attente = None
            self._maj_statut(f"🛑 Extension bm-tabs-ext absente sur '{pdir}' !", "#fca5a5")
            print(f"🛑 [ARRÊT EXTENSION] Recharge bm-tabs-ext dans chrome://extensions ({pdir}).")

        if self.etape_en_cours and (now - self.etape_en_cours["ts"]) > DELAI_TIMEOUT_ACTION_SEC:
            typ = self.etape_en_cours.get("type", "")
            self.etape_en_cours = None
            self._maj_statut(f"⚠ Timeout étape '{typ}' — rien n'a été enregistré.", "#fdba74")
            print(f"⚠️ [TIMEOUT] étape={typ} — arrêt propre sans insister.")

        ext_id, ext_info = self._trouver_ext_pour_profil(self.profil_actif)
        est_pret = ext_id is not None
        if self.lbl_badge_ext and self.lbl_badge_ext.winfo_exists() and est_pret != self.ext_etait_actif:
            self.ext_etait_actif = est_pret
            if est_pret:
                self.lbl_badge_ext.config(text="🟢 EXT", fg="#86efac", bg="#14532d")
            else:
                self.lbl_badge_ext.config(text="⚪ EXT", fg="#d4d4d8", bg="#3f3f46")

        i_user_live = str((ext_info or {}).get("i_user", "")).strip()
        if i_user_live != self.i_user_affiche:
            self.i_user_affiche = i_user_live
            besoin_refresh_liste = True

        if besoin_refresh_liste:
            self._rafraichir_liste_pages(garder_selection=True)

        self.root.after(200, self._boucle_events)

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(280, sh - 120))
        self.root.geometry(
            f"{w}x{h}+{20 if POSITION_BAS_GAUCHE == 1 else max(10, sw - w - 25)}+{max(10, sh - h - 90)}"
        )

    def _vider(self):
        for w in self.root.winfo_children():
            w.destroy()

    def _ouvrir_profil_selecteur(self):
        self.root.unbind("<Return>")
        self.root.unbind("<KP_Enter>")
        self.root.unbind("<Escape>")
        self._vider()
        self.root.title("Choisir le profil Chrome")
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
            est_actif = dossier.lower() == self.profil_actif.lower()
            if est_actif:
                idx_actif = i
            nb_ck = self._nb_cookies_sauves(dossier)
            lb.insert(
                tk.END,
                f"{dossier} — {nom}  ({nb_ck} cookies){'  <-- ACTIF' if est_actif else ''}",
            )
        if self.profils:
            lb.selection_set(idx_actif)
            lb.see(idx_actif)
            lb.focus_set()

        def valider(_=None):
            sel = lb.curselection()
            if sel:
                self.profil_actif = self.profils[sel[0]][0]
                self.ext_etait_actif = None
                self.i_user_affiche = None
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="Choisir", command=valider, bg="#16a34a", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(fb, text="Retour", command=self._afficher_vue_principale, bg="#3f3f46", fg="white", relief="flat", padx=10, pady=4, font=("Segoe UI", 9)).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<KP_Enter>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()

    def _nom_profil_affiche(self):
        for d, nom in self.profils:
            if d.lower() == self.profil_actif.lower():
                return f"{nom} ({d})" if nom.lower() != d.lower() else d
        return self.profil_actif

    def _afficher_vue_principale(self):
        self.root.unbind("<Return>")
        self.root.unbind("<KP_Enter>")
        self.root.unbind("<Escape>")
        self._vider()
        self.root.title(f"Mentions @{self.page_code_actif} — Test sécurisé")

        # Barre supérieure : profil + badge EXT + rafraîchir
        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 4))

        tk.Button(
            f_top, text=f"👤 {raccourcir(self._nom_profil_affiche(), 26)}",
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
            f_top, text="🔄",
            command=lambda: self._recharger_bd_et_cookies(auto=False),
            bg="#2563eb", fg="white", relief="flat", padx=8, pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        # Infos page active
        self.lbl_info_page = tk.Label(
            self.root, text="", bg="#18181b", fg="#93c5fd",
            font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self.lbl_info_page.pack(fill="x", padx=12, pady=(2, 2))

        # Champ de filtre (comme gerer-pages.py)
        entry_filtre = tk.Entry(
            self.root, textvariable=self.filtre_page_var, bg="#27272a", fg="#f4f4f5",
            insertbackground="#f4f4f5", relief="flat", font=("Segoe UI", 9),
        )
        entry_filtre.pack(fill="x", padx=12, pady=(0, 4), ipady=3)
        entry_filtre.bind("<KeyRelease>", lambda e: self._rafraichir_liste_pages(garder_selection=False))

        # Liste scrollable des pages (comme gerer-pages.py)
        f_list = tk.Frame(self.root, bg="#18181b")
        f_list.pack(fill="both", expand=True, padx=12, pady=(0, 4))

        scrollbar = tk.Scrollbar(f_list, orient="vertical")
        self.listbox = tk.Listbox(
            f_list, bg="#202024", fg="#f4f4f5", selectbackground="#2563eb",
            font=("Segoe UI", 9), relief="flat",
            height=min(10, len(self.pages_liste) or 4),
            yscrollcommand=scrollbar.set, activestyle="none",
        )
        scrollbar.config(command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)

        self._rafraichir_liste_pages(garder_selection=False)

        def sur_select(_=None):
            pg = self._page_selectionnee()
            if pg:
                self._selectionner_page_par_code(pg["code"])

        self.listbox.bind("<<ListboxSelect>>", sur_select)
        self.listbox.bind("<Double-Button-1>", self._lancer_test)
        self.root.bind("<Return>", self._lancer_test)
        self.root.bind("<KP_Enter>", self._lancer_test)

        # Cases à cocher : Écraser l'onglet ouvert + Auto-like
        tk.Checkbutton(
            self.root,
            text="Écraser l'onglet ouvert (décoché = nouvel onglet)",
            variable=self.ecraser_var,
            bg="#18181b", fg="#d4d4d8", selectcolor="#27272a",
            activebackground="#18181b", activeforeground="#f4f4f5",
            font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 2))

        tk.Checkbutton(
            self.root,
            text="👍 Liker automatiquement le post après Enregistrer (si pas déjà liké)",
            variable=self.liker_var,
            bg="#18181b", fg="#d4d4d8", selectcolor="#27272a",
            activebackground="#18181b", activeforeground="#f4f4f5",
            font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 6))

        f_lancer = tk.Frame(self.root, bg="#18181b")
        f_lancer.pack(fill="x", padx=12, pady=(0, 5))

        self.btn_lancer = tk.Button(
            f_lancer, text=f"🔍 Ouvrir [{self.page_code_actif}]",
            command=self._lancer_test, bg="#2563eb", fg="white",
            relief="flat", padx=8, pady=7, font=("Segoe UI", 9, "bold"),
        )
        self.btn_lancer.pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            f_lancer, text="⏭ Post suivant",
            command=self._scanner_post_suivant_direct, bg="#3f3f46", fg="#f4f4f5",
            relief="flat", padx=8, pady=7, font=("Segoe UI", 9, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            f_lancer, text="🔁 Refaire mention",
            command=self._refaire_mention_modale, bg="#4f46e5", fg="white",
            relief="flat", padx=8, pady=7, font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        f_val = tk.Frame(self.root, bg="#18181b")
        f_val.pack(fill="x", padx=12, pady=(0, 6))

        self.btn_valider = tk.Button(
            f_val, text="✓ Valider & Enregistrer", command=self._valider_enregistrement,
            bg="#16a34a", fg="white", disabledforeground="#a1a1aa",
            relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold"),
            state="normal" if self.pret_validation else "disabled",
        )
        self.btn_valider.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.btn_annuler = tk.Button(
            f_val, text="✗ Annuler", command=self._annuler_modif,
            bg="#7f1d1d", fg="white", disabledforeground="#a1a1aa",
            relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold"),
            state="normal" if self.pret_validation else "disabled",
        )
        self.btn_annuler.pack(side="right", fill="x", expand=True)

        self.lbl_statut = tk.Label(
            self.root, text=self.msg_statut, bg="#18181b", fg=self.coul_statut,
            font=("Segoe UI", 8, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left",
        )
        self.lbl_statut.pack(fill="x", padx=12, pady=(0, 8))

        self._maj_info_page()
        self._placer_fenetre()
        if self.pages_filtrees:
            self.listbox.focus_set()

    def _quitter(self):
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
    MentionsPagesApp().lancer()