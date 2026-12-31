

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
PORT_SERVER = 8768
LARGEUR_POPUP = 480
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

# Icônes de la liste (modifiables librement, ex: "✗", "○", "!")
ICONE_SAUVE = "✓"
ICONE_NON_SAUVE = "⚠"

# 0 = recharge l'onglet Facebook actif (garde l'URL courante, ex: un reel)
# 1 = ouvre / redirige vers la page principale profile.php?id={i_user} (recommandé, zéro redirection)
# 2 = ouvre / redirige vers l'accueil https://www.facebook.com/
MODE_OUVERTURE_COOKIE = 1

# 0 = ouvre toujours un nouvel onglet (recommandé) | 1 = écrase l'onglet ouvert
ECRASER_ONGLET_FB = 0

DELAI_ALERTE_EXT_SEC = 5.0
DELAI_TIMEOUT_BIND_SEC = 10.0
DELAI_TIMEOUT_CMD_SEC = 15.0
DELAI_TIMEOUT_AUTO_SEC = 35.0
DELAI_TIMEOUT_AUTO_SAVE_SEC = 35.0
DELAI_APRES_CLIC_LIVE_SAVE_SEC = 2.0  # laisse priorité à auto_done pour 1 seule sauvegarde propre
AUTO_SAUVER_APRES_BASCULE = 1         # 1 = sauvegarde i_user automatiquement la 1re fois
# ======================================================

META_COOKIE_DEFAUT = {
    "domain": ".facebook.com",
    "path": "/",
    "secure": True,
    "httpOnly": False,
    "sameSite": "no_restriction",
    "hostOnly": False,
}


def raccourcir(texte, max_len=36):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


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


def charger_pages_bd(db_path=DB_PATH):
    pages = []
    if not os.path.isfile(db_path):
        return pages
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        cols = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
        if "page_code" in cols and "nom_page" in cols and "page_id" in cols:
            rows = cur.execute(
                "SELECT page_code, nom_page, page_id FROM pages ORDER BY page_code ASC"
            ).fetchall()
            for code, nom, pid in rows:
                if code and nom and pid:
                    pages.append({
                        "code": str(code).strip(),
                        "nom": str(nom).strip(),
                        "id": str(pid).strip(),
                    })
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    return pages


def charger_cookies_json(chemin=FICHIER_COOKIES):
    if not os.path.isfile(chemin):
        return {}
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"⚠️ Erreur lecture '{chemin}' : {e}")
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


class GererPagesApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Gérer Pages — Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.profil_actif = self.profils[0][0] if self.profils else "Default"
        self.pages = charger_pages_bd()
        self.pages_filtrees = list(self.pages)
        self.cookies_db = charger_cookies_json()
        self.filtre_var = tk.StringVar(value="")
        self.ecraser_var = tk.IntVar(value=ECRASER_ONGLET_FB)

        self.msg_statut = "Sélectionne une Page et appuie sur Entrée (ou double-clic) pour basculer."
        self.coul_statut = "#d4d4d8"

        self._lock = threading.Lock()
        self.exts_actives = {}                   # ext_id -> {profil_dir, profil, c_user, i_user, last_seen}
        self.cmd_par_ext = {}                    # ext_id -> commande cookie en attente
        self.toast_par_ext = {}                  # ext_id -> toast à afficher dans Chrome
        self.cmd_auto_click = None               # commande clic "Bascule" en cours
        self.action_en_attente = None            # {profil_dir, kind, page, ts}
        self.sauvegarde_auto_en_attente = None   # verrouillé (pret=False) jusqu'au clic effectif sur Basculer

        self.ext_etait_actif = None
        self.alerte_precedente = ""
        self.i_user_affiche = None
        self.selection_code_courant = ""

        self.queue_events = queue.Queue()
        self.http_server = None
        self.lbl_badge_ext = None
        self.lbl_alerte = None
        self.f_titre = None
        self.lbl_statut = None
        self.listbox = None

        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(150, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _envoyer_toast_navigateur(self, texte, ext_id=None, bg="#14532d", fg="#86efac"):
        if not ext_id:
            ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            return
        with self._lock:
            self.toast_par_ext[ext_id] = {"text": str(texte), "bg": bg, "fg": fg}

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

    def _cookie_pour_page(self, profil_dir, page_code):
        ck = (self.cookies_db.get(profil_dir, {}) or {}).get(page_code)
        if isinstance(ck, dict) and str(ck.get("i_user", "")).strip():
            return ck
        return None

    def _nb_cookies_sauves(self, profil_dir):
        bloc = self.cookies_db.get(profil_dir, {}) or {}
        return sum(1 for ck in bloc.values() if isinstance(ck, dict) and str(ck.get("i_user", "")).strip())

    def _i_user_deja_attribue(self, profil_dir, page_code, i_user):
        bloc_profil = self.cookies_db.get(profil_dir, {}) or {}
        for autre_code, info in bloc_profil.items():
            if autre_code != page_code and isinstance(info, dict) and str(info.get("i_user", "")).strip() == i_user:
                return autre_code
        return ""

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
                path = parsed.path
                params = parse_qs(parsed.query)

                if path == "/bind":
                    self._repondre(200, {"ok": True, "binding": True})
                    return

                if path == "/cmd_pages":
                    ext_id = (params.get("ext_id", [""])[0] or "").strip()
                    profil_dir = (params.get("profil_dir", [""])[0] or "").strip()
                    profil = (params.get("profil", [""])[0] or "").strip()
                    c_user = (params.get("c_user", [""])[0] or "").strip()
                    i_user = (params.get("i_user", [""])[0] or "").strip()

                    cmd_a_envoyer = None
                    toast_a_envoyer = None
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
                                cmd_a_envoyer = dict(cmd)
                            toast_a_envoyer = app.toast_par_ext.pop(ext_id, None)
                    self._repondre(200, {"ok": True, "cmd": cmd_a_envoyer, "toast": toast_a_envoyer})
                    return

                if path == "/cmd":
                    token = (params.get("token", [""])[0] or "").strip()
                    with app._lock:
                        cmd = app.cmd_auto_click
                        if cmd and (time.time() - cmd["ts"]) > DELAI_TIMEOUT_AUTO_SEC:
                            app.cmd_auto_click = None
                            cmd = None
                        if cmd and (not cmd["done"]) and (not token or cmd["token"] == token):
                            self._repondre(200, {"ok": True, "cmd": dict(cmd)})
                            return
                    self._repondre(200, {"ok": True, "cmd": None})
                    return

                self._repondre(200, {"ok": True, "service": "gerer-pages"})

            def do_POST(self):
                parsed = urlparse(self.path)
                data = self._lire_json()

                if parsed.path == "/log_ext":
                    pdir = str(data.get("profil_dir", "")).strip()
                    msg = str(data.get("msg", "")).strip()
                    if msg:
                        print(f"🧩 [EXT{(':' + pdir) if pdir else ''}] {msg}")
                    self._repondre(200, {"ok": True})
                    return

                if parsed.path == "/bascule_clicked":
                    token = str(data.get("token", "")).strip()
                    with app._lock:
                        pend = app.sauvegarde_auto_en_attente
                        if pend and token and pend.get("auto_token") == token:
                            pend["pret"] = True
                            pend["clic_ts"] = time.time()
                            pend["ts"] = time.time()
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
                    action = str(data.get("action", "")).strip()
                    ok = bool(data.get("ok", False))
                    status = str(data.get("status", "")).strip()
                    message = str(data.get("message", "")).strip()
                    c_user = str(data.get("c_user", "")).strip()
                    i_user = str(data.get("i_user", "")).strip()
                    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}

                    if action == "auto_click":
                        with app._lock:
                            cmd = app.cmd_auto_click
                            if cmd and (not token or cmd["token"] == token):
                                cmd["done"] = True
                                info = dict(cmd)
                                app.cmd_auto_click = None
                                app.queue_events.put(("auto_done", ok, status, info, message, c_user, i_user, meta))
                        self._repondre(200, {"ok": True})
                        return

                    found_info = None
                    with app._lock:
                        for eid, cmd in list(app.cmd_par_ext.items()):
                            if cmd.get("token") == token:
                                found_info = dict(cmd)
                                del app.cmd_par_ext[eid]
                                break
                    if found_info:
                        app.queue_events.put((
                            "cookie_done",
                            found_info,
                            ok,
                            status,
                            message,
                            c_user,
                            i_user,
                            meta,
                        ))
                    self._repondre(200, {"ok": True})
                    return

                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SERVER), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur interne actif sur http://127.0.0.1:{PORT_SERVER}")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SERVER} occupé ({e}).")

    def _enregistrer_cookie_page(self, profil_dir, page_code, page_id, nom_page, c_user, i_user, meta):
        i_user = str(i_user or "").strip()
        c_user = str(c_user or "").strip()
        if not i_user:
            return False, "Aucun cookie i_user actif (tu es sur ton profil perso !)."
        if c_user and i_user == c_user:
            return False, "i_user == c_user (profil perso actif, pas une Page)."

        autre_code = self._i_user_deja_attribue(profil_dir, page_code, i_user)
        if autre_code:
            return (
                False,
                f"Cet i_user est déjà sauvé pour [{autre_code}] ! Bascule bien sur [{page_code}] d'abord.",
            )

        meta_ok = meta if isinstance(meta, dict) and meta else META_COOKIE_DEFAUT
        bloc_profil = self.cookies_db.setdefault(profil_dir, {})
        bloc_profil[page_code] = {
            "page_id": str(page_id),
            "nom_page": str(nom_page),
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
        if sauver_cookies_json(self.cookies_db):
            return True, f"Cookie sauvé pour [{page_code}] !"
        return False, "Erreur d'écriture pages-cookies.json."

    def _maj_titre_compteur(self):
        if self.f_titre is not None and self.f_titre.winfo_exists():
            nb_sauves = self._nb_cookies_sauves(self.profil_actif)
            self.f_titre.config(
                text=f"📄 Pages ({len(self.pages)}) — Cookies sauvés sur ce profil : {nb_sauves}"
            )

    def _verifier_sauvegarde_auto_live(self, ext_id, ext_info):
        """Filet de secours unique : sauvegarde UNIQUEMENT après le clic sur Basculer si auto_done n'avait pas encore i_user."""
        if AUTO_SAUVER_APRES_BASCULE != 1:
            return False
        with self._lock:
            pend = self.sauvegarde_auto_en_attente
            if not pend or not pend.get("pret"):
                return False
            clic_ts = float(pend.get("clic_ts", 0.0) or 0.0)
            if clic_ts <= 0.0 or (time.time() - clic_ts) < DELAI_APRES_CLIC_LIVE_SAVE_SEC:
                return False
            pend_copy = dict(pend)

        if not ext_id or not ext_info:
            return False
        if pend_copy["profil_dir"].lower() != self.profil_actif.lower():
            return False

        i_user_live = str(ext_info.get("i_user", "")).strip()
        c_user_live = str(ext_info.get("c_user", "")).strip()
        if not i_user_live or (c_user_live and i_user_live == c_user_live):
            return False

        if self._i_user_deja_attribue(pend_copy["profil_dir"], pend_copy["page_code"], i_user_live):
            return False

        succes, _ = self._enregistrer_cookie_page(
            pend_copy["profil_dir"],
            pend_copy["page_code"],
            pend_copy["page_id"],
            pend_copy["nom_page"],
            c_user_live,
            i_user_live,
            META_COOKIE_DEFAUT,
        )
        if not succes:
            return False

        with self._lock:
            self.sauvegarde_auto_en_attente = None

        code = pend_copy["page_code"]
        nom = pend_copy["nom_page"]
        pdir = pend_copy["profil_dir"]

        self._maj_statut(f"{ICONE_SAUVE} Basculé sur [{code}] + cookie sauvé auto !", "#86efac")
        self._envoyer_toast_navigateur(f"{ICONE_SAUVE} Cookie sauvé auto : [{code}] {raccourcir(nom, 24)}", ext_id=ext_id)
        print(f"💾 [AUTO-SAVE OK] {pdir} / [{code}] {nom} (i_user={i_user_live})")
        return True

    def _boucle_events(self):
        besoin_refresh_liste = False
        while True:
            try:
                ev = self.queue_events.get_nowait()
            except queue.Empty:
                break

            kind = ev[0]
            if kind == "bound":
                _, profil_dir = ev
                besoin_refresh_liste = True
                if self.action_en_attente and self.action_en_attente["profil_dir"].lower() == profil_dir.lower():
                    pending = self.action_en_attente
                    self.action_en_attente = None
                    if pending["kind"] == "basculer":
                        self._basculer_intelligent(pending["page"], auto_bind=False)
                    elif pending["kind"] == "save_cookie":
                        self._sauver_cookie_page(pending["page"], auto_bind=False)
                    elif pending["kind"] == "clear_cookie":
                        self._retour_profil_perso(auto_bind=False)

            elif kind == "cookie_done":
                _, cmd, ok, status, message, c_user, i_user, meta = ev
                action = cmd.get("action")
                nom = cmd.get("nom_page", "")
                code = cmd.get("page_code", "")
                profil_dir = cmd.get("profil_dir", self.profil_actif)

                if action == "save_cookie":
                    succes, msg = self._enregistrer_cookie_page(
                        profil_dir, code, cmd.get("page_id", ""), nom, c_user, i_user, meta
                    )
                    if succes:
                        with self._lock:
                            self.sauvegarde_auto_en_attente = None
                        self._maj_statut(f"{ICONE_SAUVE} {msg}", "#86efac")
                        self._envoyer_toast_navigateur(f"{ICONE_SAUVE} Cookie sauvé : [{code}] {raccourcir(nom, 24)}")
                        print(f"💾 [COOKIE SAUVÉ] {profil_dir} / [{code}] {nom} (i_user={i_user})")
                    else:
                        self._maj_statut(f"{ICONE_NON_SAUVE} {msg}", "#fdba74")
                        self._envoyer_toast_navigateur(f"{ICONE_NON_SAUVE} {raccourcir(msg, 42)}", bg="#7c2d12", fg="#ffedd5")
                        print(f"⚠️ [SAVE REFUSÉ] {msg}")
                    besoin_refresh_liste = True

                elif action == "set_cookie":
                    if ok:
                        self._maj_statut(f"⚡ Basculé sur [{code}] {raccourcir(nom, 22)} !", "#86efac")
                        print(f"⚡ [COOKIE SWITCH OK] [{code}] {nom} — {message} | url={cmd.get('target_url', '')}")
                    else:
                        self._maj_statut(f"{ICONE_NON_SAUVE} Échec cookie '{raccourcir(nom, 18)}' : {raccourcir(message, 28)}", "#fdba74")
                    besoin_refresh_liste = True

                elif action == "clear_cookie":
                    if cmd.get("suite_auto"):
                        if ok:
                            self._maj_statut(f"🤖 Ouverture [{code}] et clic 'Bascule'...", "#fde047")
                            print(f"🤖 [PERSO -> AUTO BASCULE] Ouverture [{code}] {nom}")
                        else:
                            with self._lock:
                                self.sauvegarde_auto_en_attente = None
                                self.cmd_auto_click = None
                            self._maj_statut(f"{ICONE_NON_SAUVE} Échec passage perso : {raccourcir(message, 28)}", "#fdba74")
                    else:
                        with self._lock:
                            self.sauvegarde_auto_en_attente = None
                        if ok:
                            self._maj_statut("👤 Retour profil perso instantané !", "#93c5fd")
                            print(f"👤 [CLEAR COOKIE OK] {message}")
                        else:
                            self._maj_statut(f"{ICONE_NON_SAUVE} Échec retour perso : {raccourcir(message, 28)}", "#fdba74")
                    besoin_refresh_liste = True

            elif kind == "auto_done":
                _, ok, status, info, message, c_user, i_user, meta = ev
                nom = info.get("nom", "")
                code = info.get("code", "")
                profil_dir = info.get("profil_dir", self.profil_actif)
                if ok:
                    if AUTO_SAUVER_APRES_BASCULE == 1 and i_user and (not c_user or i_user != c_user):
                        existant = self._cookie_pour_page(profil_dir, code)
                        if existant and str(existant.get("i_user", "")).strip() == i_user:
                            with self._lock:
                                self.sauvegarde_auto_en_attente = None
                            if isinstance(meta, dict) and meta:
                                self._enregistrer_cookie_page(
                                    profil_dir, code, info.get("id", ""), nom, c_user, i_user, meta
                                )
                        else:
                            s, m = self._enregistrer_cookie_page(
                                profil_dir, code, info.get("id", ""), nom, c_user, i_user, meta
                            )
                            if s:
                                with self._lock:
                                    self.sauvegarde_auto_en_attente = None
                                self._maj_statut(f"{ICONE_SAUVE} Basculé sur [{code}] + cookie sauvé auto !", "#86efac")
                                self._envoyer_toast_navigateur(f"{ICONE_SAUVE} Cookie sauvé auto : [{code}] {raccourcir(nom, 24)}")
                                print(f"💾 [AUTO BASCULE + SAVE OK] {profil_dir} / [{code}] {nom} (i_user={i_user})")
                            else:
                                self._maj_statut(f"⏳ Basculé sur [{code}] ({raccourcir(m, 26)})", "#fde047")
                                print(f"⏳ [AUTO-SAVE EN ATTENTE] {m}")
                    else:
                        with self._lock:
                            if self.sauvegarde_auto_en_attente and self.sauvegarde_auto_en_attente.get("page_code") == code:
                                self.sauvegarde_auto_en_attente["pret"] = True
                                if not self.sauvegarde_auto_en_attente.get("clic_ts"):
                                    self.sauvegarde_auto_en_attente["clic_ts"] = time.time() - DELAI_APRES_CLIC_LIVE_SAVE_SEC
                                self.sauvegarde_auto_en_attente["ts"] = time.time()
                        self._maj_statut(f"⏳ Basculé sur [{code}] — attente du cookie i_user...", "#fde047")
                        print(f"⏳ [AUTO-SAVE LIVE] i_user pas encore visible sur [{code}], surveillance active...")
                else:
                    with self._lock:
                        self.sauvegarde_auto_en_attente = None
                    self._maj_statut(f"{ICONE_NON_SAUVE} Auto-bascule KO : {raccourcir(message, 28)}", "#fdba74")
                    print(f"⚠️ [AUTO BASCULE KO] [{code}] {nom} — {message}")
                besoin_refresh_liste = True

        # Surveillance timeouts
        now = time.time()
        ext_id, ext_info = self._trouver_ext_pour_profil(self.profil_actif)

        if self.action_en_attente and (now - self.action_en_attente["ts"]) > DELAI_TIMEOUT_BIND_SEC:
            pdir = self.action_en_attente["profil_dir"]
            self.action_en_attente = None
            self._maj_statut(
                f"{ICONE_NON_SAUVE} Extension bm-tabs-ext non détectée sur '{pdir}' (recharge chrome://extensions).",
                "#fdba74",
            )

        with self._lock:
            pend_timeout = (
                self.sauvegarde_auto_en_attente
                if self.sauvegarde_auto_en_attente and (now - self.sauvegarde_auto_en_attente["ts"]) > DELAI_TIMEOUT_AUTO_SAVE_SEC
                else None
            )
            if pend_timeout:
                self.sauvegarde_auto_en_attente = None

        if pend_timeout:
            code_exp = pend_timeout.get("page_code", "")
            iu = str((ext_info or {}).get("i_user", "")).strip()
            cu = str((ext_info or {}).get("c_user", "")).strip()
            deja = self._i_user_deja_attribue(self.profil_actif, code_exp, iu) if iu else ""
            if not self._cookie_pour_page(self.profil_actif, code_exp):
                print(
                    f"⚠️ [AUTO-SAVE TIMEOUT] [{code_exp}] "
                    f"(i_user_live={iu or 'VIDE'}, c_user_live={cu or 'VIDE'}, deja_attribue={deja or 'NON'})"
                )
                self._maj_statut(f"{ICONE_NON_SAUVE} Cookie [{code_exp}] non capturé — clique 💾 Sauver une fois sur la Page.", "#fdba74")

        with self._lock:
            for eid, cmd in list(self.cmd_par_ext.items()):
                if (now - cmd.get("ts", 0.0)) > DELAI_TIMEOUT_CMD_SEC:
                    del self.cmd_par_ext[eid]
                    self._maj_statut(f"{ICONE_NON_SAUVE} Timeout extension — vérifie que bm-tabs-ext est rechargée.", "#fdba74")

            if self.cmd_auto_click and (not self.cmd_auto_click["done"]) and (now - self.cmd_auto_click["ts"]) > DELAI_TIMEOUT_AUTO_SEC:
                self.cmd_auto_click = None
                self._maj_statut(f"{ICONE_NON_SAUVE} Timeout auto-bascule — vérifie l'onglet Chrome.", "#fdba74")

        # Badge EXT + filet auto-save live + alerte page non sauvée + Page active
        est_pret = ext_id is not None

        if ext_id and ext_info:
            if self._verifier_sauvegarde_auto_live(ext_id, ext_info):
                besoin_refresh_liste = True

        if self.lbl_badge_ext is not None and self.lbl_badge_ext.winfo_exists():
            if est_pret != self.ext_etait_actif:
                self.ext_etait_actif = est_pret
                if est_pret:
                    self.lbl_badge_ext.config(text="🟢 EXT", fg="#86efac", bg="#14532d")
                else:
                    self.lbl_badge_ext.config(text="⚪ EXT", fg="#d4d4d8", bg="#3f3f46")

        texte_alerte = ""
        sel = self._page_selectionnee()
        if sel and not self._cookie_pour_page(self.profil_actif, sel["code"]):
            texte_alerte = f"{ICONE_NON_SAUVE} [{sel['code']}] non sauvé sur ce profil — clique Basculer (sauvegarde auto) !"

        if self.lbl_alerte is not None and self.lbl_alerte.winfo_exists():
            if texte_alerte != self.alerte_precedente:
                self.alerte_precedente = texte_alerte
                if texte_alerte:
                    self.lbl_alerte.config(text=texte_alerte)
                    if not self.lbl_alerte.winfo_ismapped():
                        self.lbl_alerte.pack(fill="x", padx=12, pady=(0, 4), before=self.f_titre)
                        self._placer_fenetre()
                else:
                    if self.lbl_alerte.winfo_ismapped():
                        self.lbl_alerte.pack_forget()
                        self._placer_fenetre()

        i_user_live = str((ext_info or {}).get("i_user", "")).strip()
        if i_user_live != self.i_user_affiche:
            self.i_user_affiche = i_user_live
            besoin_refresh_liste = True

        if besoin_refresh_liste:
            self._maj_titre_compteur()
            self._rafraichir_liste_listbox(garder_selection=True)

        self.root.after(200, self._boucle_events)

    def _maj_statut(self, texte, couleur="#d4d4d8"):
        self.msg_statut = texte
        self.coul_statut = couleur
        if self.lbl_statut is not None and self.lbl_statut.winfo_exists():
            self.lbl_statut.config(text=texte, fg=couleur)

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

    def _ouvrir_url_profil(self, url, profil):
        if not self.chrome_exe:
            print("❌ Chrome introuvable (renseigne CHROME_PATH en haut du script).")
            return False
        if not url:
            return False
        cmd = [self.chrome_exe]
        if profil and profil.strip():
            cmd.append(f"--profile-directory={profil.strip()}")
        cmd.append(url)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(f"🚀 [OUVERTURE] {url} (Profil: {profil})")
            return True
        except Exception as e:
            print(f"❌ Erreur lancement Chrome : {e}")
            return False

    def _lancer_bind_auto(self, kind, page=None):
        url = f"http://127.0.0.1:{PORT_SERVER}/bind?profil={quote(self.profil_actif)}"
        self.action_en_attente = {
            "profil_dir": self.profil_actif,
            "kind": kind,
            "page": page,
            "ts": time.time(),
        }
        if self._ouvrir_url_profil(url, self.profil_actif):
            self._maj_statut(f"⏳ Connexion au profil '{self._nom_affiche_profil_dir(self.profil_actif)}'...", "#fde047")
        else:
            self.action_en_attente = None
            self._maj_statut("❌ Chrome introuvable.", "#fca5a5")

    def _url_cible_apres_cookie(self, page_id="", i_user=""):
        if MODE_OUVERTURE_COOKIE == 1:
            iu = str(i_user or "").strip()
            if iu:
                return f"https://www.facebook.com/profile.php?id={iu}"
            return f"https://www.facebook.com/{page_id}" if page_id else "https://www.facebook.com/"
        if MODE_OUVERTURE_COOKIE == 2:
            return "https://www.facebook.com/"
        return ""

    def _basculer_intelligent(self, page, auto_bind=True):
        ext_id, ext_info = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            if auto_bind:
                self._lancer_bind_auto("basculer", page)
            return

        ecraser = bool(self.ecraser_var.get())
        ck = self._cookie_pour_page(self.profil_actif, page["code"])

        # CAS 1 : cookie déjà sauvegardé -> bascule instantanée (< 0,3s) sur profile.php?id={i_user}
        if ck:
            with self._lock:
                self.sauvegarde_auto_en_attente = None
            token = secrets.token_hex(6)
            i_user_cible = str(ck.get("i_user", "")).strip()
            with self._lock:
                self.cmd_par_ext[ext_id] = {
                    "token": token,
                    "action": "set_cookie",
                    "profil_dir": self.profil_actif,
                    "page_code": page["code"],
                    "page_id": page["id"],
                    "nom_page": page["nom"],
                    "cookie": ck,
                    "target_url": self._url_cible_apres_cookie(page["id"], i_user_cible),
                    "ecraser_onglet": ecraser,
                    "sent": False,
                    "ts": time.time(),
                }
            self._maj_statut(f"⚡ Bascule vers [{page['code']}] {raccourcir(page['nom'], 22)}...", "#fde047")
            return

        # CAS 2 : cookie pas encore sauvegardé ->
        # passe sur Perso (clear_cookie), ouvre la Page, clique 'Bascule', sauvegarde UNIQUEMENT après le clic
        token_auto = secrets.token_hex(6)
        token_clear = secrets.token_hex(6)
        url_bascule = f"https://www.facebook.com/{page['id']}#bm_switch={token_auto}"

        i_user_live = str((ext_info or {}).get("i_user", "")).strip()
        c_user_live = str((ext_info or {}).get("c_user", "")).strip()
        est_sur_une_page = bool(i_user_live and (not c_user_live or i_user_live != c_user_live))

        with self._lock:
            self.sauvegarde_auto_en_attente = {
                "auto_token": token_auto,
                "profil_dir": self.profil_actif,
                "page_code": page["code"],
                "page_id": page["id"],
                "nom_page": page["nom"],
                "pret": False,     # débloqué UNIQUEMENT par POST /bascule_clicked
                "clic_ts": 0.0,
                "ts": time.time(),
            }
            self.cmd_auto_click = {
                "token": token_auto,
                "id": page["id"],
                "code": page["code"],
                "nom": page["nom"],
                "profil_dir": self.profil_actif,
                "ts": time.time(),
                "done": False,
            }
            self.cmd_par_ext[ext_id] = {
                "token": token_clear,
                "action": "clear_cookie",
                "profil_dir": self.profil_actif,
                "page_code": page["code"],
                "page_id": page["id"],
                "nom_page": page["nom"],
                "target_url": url_bascule,
                "auto_token": token_auto,
                "ecraser_onglet": ecraser,
                "suite_auto": True,
                "sent": False,
                "ts": time.time(),
            }

        if est_sur_une_page:
            self._maj_statut(
                f"🤖 Page active détectée : retour Perso → ouverture [{page['code']}] → clic 'Bascule'...",
                "#fde047",
            )
        else:
            self._maj_statut(
                f"🤖 Ouverture [{page['code']}] → clic 'Bascule' + sauvegarde auto...",
                "#fde047",
            )

    def _sauver_cookie_page(self, page, auto_bind=True):
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            if auto_bind:
                self._lancer_bind_auto("save_cookie", page)
            return

        token = secrets.token_hex(6)
        with self._lock:
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "save_cookie",
                "profil_dir": self.profil_actif,
                "page_code": page["code"],
                "page_id": page["id"],
                "nom_page": page["nom"],
                "sent": False,
                "ts": time.time(),
            }
        self._maj_statut(f"💾 Sauvegarde cookie [{page['code']}]...", "#fde047")

    def _retour_profil_perso(self, auto_bind=True):
        with self._lock:
            self.sauvegarde_auto_en_attente = None
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            if auto_bind:
                self._lancer_bind_auto("clear_cookie", None)
            return

        token = secrets.token_hex(6)
        with self._lock:
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "clear_cookie",
                "profil_dir": self.profil_actif,
                "page_code": "",
                "page_id": "",
                "nom_page": "Profil perso",
                "target_url": self._url_cible_apres_cookie("", ""),
                "ecraser_onglet": bool(self.ecraser_var.get()),
                "suite_auto": False,
                "sent": False,
                "ts": time.time(),
            }
        self._maj_statut("👤 Retour profil perso...", "#fde047")

    def _ouvrir_profil_selecteur(self):
        self.root.unbind("<Return>")
        self.root.unbind("<KP_Enter>")
        self.root.unbind("<Escape>")
        self._vider()
        self.root.title("Choisir le profil Chrome")
        tk.Label(
            self.root,
            text="👤 Choisis le profil Chrome :",
            bg="#18181b",
            fg="#f4f4f5",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 4))

        lb = tk.Listbox(
            self.root,
            bg="#27272a",
            fg="#f4f4f5",
            selectbackground="#2563eb",
            font=("Segoe UI", 9),
            relief="flat",
            height=min(10, max(4, len(self.profils))),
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
                self.alerte_precedente = "__reset__"
                with self._lock:
                    self.sauvegarde_auto_en_attente = None
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(
            fb,
            text="Choisir",
            command=valider,
            bg="#16a34a",
            fg="white",
            relief="flat",
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        tk.Button(
            fb,
            text="Retour",
            command=self._afficher_vue_principale,
            bg="#3f3f46",
            fg="white",
            relief="flat",
            padx=10,
            pady=4,
            font=("Segoe UI", 9),
        ).pack(side="right")
        self.root.bind("<Return>", valider)
        self.root.bind("<KP_Enter>", valider)
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()

    def _nom_profil_affiche(self):
        for d, nom in self.profils:
            if d.lower() == self.profil_actif.lower():
                return f"{nom} ({d})" if nom.lower() != d.lower() else d
        return self.profil_actif

    def _page_selectionnee(self):
        if self.listbox is None or not self.listbox.winfo_exists():
            return None
        sel = self.listbox.curselection()
        if sel and 0 <= sel[0] < len(self.pages_filtrees):
            return self.pages_filtrees[sel[0]]
        return None

    def _rafraichir_liste_listbox(self, garder_selection=False):
        if self.listbox is None or not self.listbox.winfo_exists():
            return
        code_avant = self.selection_code_courant
        if garder_selection:
            pg = self._page_selectionnee()
            if pg:
                code_avant = pg["code"]

        q = self.filtre_var.get().strip().lower()
        if q:
            self.pages_filtrees = [
                p for p in self.pages
                if q in p["code"].lower() or q in p["nom"].lower() or q in p["id"].lower()
            ]
        else:
            self.pages_filtrees = list(self.pages)

        _, ext_info = self._trouver_ext_pour_profil(self.profil_actif)
        i_user_live = str((ext_info or {}).get("i_user", "")).strip()

        self.listbox.delete(0, tk.END)
        idx_select = 0
        for i, p in enumerate(self.pages_filtrees):
            ck = self._cookie_pour_page(self.profil_actif, p["code"])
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
            if code_avant and p["code"] == code_avant:
                idx_select = i

        if self.pages_filtrees:
            self.listbox.selection_set(idx_select)
            self.listbox.see(idx_select)
            self.selection_code_courant = self.pages_filtrees[idx_select]["code"]

    def _afficher_vue_principale(self):
        self.root.unbind("<Return>")
        self.root.unbind("<KP_Enter>")
        self.root.unbind("<Escape>")
        self._vider()
        self.root.title("Gérer Pages — Blue Music")

        # Barre supérieure : profil + badge EXT + rafraîchir
        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 4))

        tk.Button(
            f_top,
            text=f"👤 {raccourcir(self._nom_profil_affiche(), 26)}",
            command=self._ouvrir_profil_selecteur,
            bg="#3f3f46",
            fg="#f4f4f5",
            relief="flat",
            padx=8,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.ext_etait_actif = None
        self.lbl_badge_ext = tk.Label(
            f_top,
            text="⚪ EXT",
            bg="#3f3f46",
            fg="#d4d4d8",
            padx=7,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        )
        self.lbl_badge_ext.pack(side="left", padx=(0, 4))

        tk.Button(
            f_top,
            text="🔄",
            command=lambda: (
                setattr(self, "pages", charger_pages_bd()),
                setattr(self, "cookies_db", charger_cookies_json()),
                self._maj_titre_compteur(),
                self._rafraichir_liste_listbox(garder_selection=True),
            ),
            bg="#2563eb",
            fg="white",
            relief="flat",
            padx=8,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        # Bandeau d'alerte dynamique (affiché uniquement si la Page sélectionnée n'est pas encore sauvée)
        self.alerte_precedente = ""
        self.lbl_alerte = tk.Label(
            self.root,
            text="",
            bg="#7c2d12",
            fg="#ffedd5",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=8,
            pady=4,
            wraplength=LARGEUR_POPUP - 40,
            justify="left",
        )

        # Titre + champ de filtre
        nb_sauves = self._nb_cookies_sauves(self.profil_actif)
        self.f_titre = tk.Label(
            self.root,
            text=f"📄 Pages ({len(self.pages)}) — Cookies sauvés sur ce profil : {nb_sauves}",
            bg="#18181b",
            fg="#93c5fd",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.f_titre.pack(fill="x", padx=12, pady=(2, 2))

        entry_filtre = tk.Entry(
            self.root,
            textvariable=self.filtre_var,
            bg="#27272a",
            fg="#f4f4f5",
            insertbackground="#f4f4f5",
            relief="flat",
            font=("Segoe UI", 9),
        )
        entry_filtre.pack(fill="x", padx=12, pady=(0, 4), ipady=3)
        entry_filtre.bind("<KeyRelease>", lambda e: self._rafraichir_liste_listbox(garder_selection=False))

        # Liste des pages
        f_list = tk.Frame(self.root, bg="#18181b")
        f_list.pack(fill="both", expand=True, padx=12, pady=(0, 4))

        scrollbar = tk.Scrollbar(f_list, orient="vertical")
        self.listbox = tk.Listbox(
            f_list,
            bg="#202024",
            fg="#f4f4f5",
            selectbackground="#2563eb",
            font=("Segoe UI", 9),
            relief="flat",
            height=min(12, len(self.pages) or 4),
            yscrollcommand=scrollbar.set,
            activestyle="none",
        )
        scrollbar.config(command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)

        self._rafraichir_liste_listbox(garder_selection=False)

        def sur_select(_=None):
            pg = self._page_selectionnee()
            if pg:
                self.selection_code_courant = pg["code"]

        def action_basculer(_=None):
            pg = self._page_selectionnee()
            if pg:
                self._basculer_intelligent(pg)

        def action_sauver():
            pg = self._page_selectionnee()
            if pg:
                self._sauver_cookie_page(pg)

        self.listbox.bind("<<ListboxSelect>>", sur_select)
        self.listbox.bind("<Double-Button-1>", action_basculer)
        self.root.bind("<Return>", action_basculer)
        self.root.bind("<KP_Enter>", action_basculer)

        # Case à cocher : Écraser l'onglet ouvert (décochée = nouvel onglet)
        tk.Checkbutton(
            self.root,
            text="Écraser l'onglet ouvert (décoché = nouvel onglet)",
            variable=self.ecraser_var,
            bg="#18181b",
            fg="#d4d4d8",
            selectcolor="#27272a",
            activebackground="#18181b",
            activeforeground="#f4f4f5",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 3))

        # UN seul bouton principal : Basculer
        f_btn = tk.Frame(self.root, bg="#18181b")
        f_btn.pack(fill="x", padx=12, pady=(0, 3))

        tk.Button(
            f_btn,
            text="⚡ Basculer",
            command=action_basculer,
            bg="#16a34a",
            fg="white",
            relief="flat",
            padx=10,
            pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(fill="x")

        # Boutons secondaires conservés : Perso + Sauver
        f_btn2 = tk.Frame(self.root, bg="#18181b")
        f_btn2.pack(fill="x", padx=12, pady=(0, 4))

        tk.Button(
            f_btn2,
            text="👤 Perso",
            command=self._retour_profil_perso,
            bg="#3f3f46",
            fg="#f4f4f5",
            relief="flat",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            f_btn2,
            text="💾 Sauver",
            command=action_sauver,
            bg="#2563eb",
            fg="white",
            relief="flat",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right", fill="x", expand=True)

        # Statut live
        self.lbl_statut = tk.Label(
            self.root,
            text=self.msg_statut,
            bg="#18181b",
            fg=self.coul_statut,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            wraplength=LARGEUR_POPUP - 24,
            justify="left",
        )
        self.lbl_statut.pack(fill="x", padx=12, pady=(0, 8))

        self._placer_fenetre()
        if self.pages_filtrees:
            self.listbox.focus_set()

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
    GererPagesApp().lancer()