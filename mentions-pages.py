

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
PAGE_CODE = "bmfr"
PORT_SERVER = 8769
LARGEUR_POPUP = 520
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

# 0 = utilise uniquement la colonne nom_mention (recommandé)
# 1 = si nom_mention est vide, utilise la colonne surnom en secours
UTILISER_SURNOM_COMME_MENTION = 0

# Laisse vide "" pour détection auto sur le post
ARTISTE_CIBLE = ""
TEXTE_RECHERCHE_POST = ""

DELAI_ALERTE_EXT_SEC = 5.0
DELAI_TIMEOUT_BIND_SEC = 10.0
DELAI_TIMEOUT_ACTION_SEC = 45.0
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


def assurer_colonne_nom_mention(db_path=DB_PATH):
    if not os.path.isfile(db_path):
        return
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        cols = {c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()}
        if "nom" in cols and "nom_mention" not in cols:
            cur.execute("ALTER TABLE artistes ADD COLUMN nom_mention TEXT DEFAULT ''")
            conn.commit()
            print("🗄️ Colonne 'nom_mention' ajoutée automatiquement à la table 'artistes'.")
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur ajout colonne nom_mention : {e}")


def charger_page_et_artistes(page_code=PAGE_CODE, db_path=DB_PATH):
    assurer_colonne_nom_mention(db_path)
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
            rows = cur.execute(
                f"SELECT {c_id}, nom, {c_e1}, {c_e2}, {c_e3}, {c_surnom}, {c_nm} "
                "FROM artistes WHERE LOWER(page_code) = LOWER(?)",
                (page_code.strip(),),
            ).fetchall()
            for aid, nom, e1, e2, e3, surnom, nm in rows:
                n = str(nom or "").strip()
                if not n:
                    continue
                nm_val = str(nm or "").strip()
                if not nm_val and UTILISER_SURNOM_COMME_MENTION == 1:
                    nm_val = str(surnom or "").strip()
                artistes.append({
                    "id": aid,
                    "nom": n,
                    "ecriture": str(e1 or "").strip(),
                    "ecriture2": str(e2 or "").strip(),
                    "ecriture3": str(e3 or "").strip(),
                    "nom_mention": nm_val,
                })
            artistes.sort(key=lambda a: len(a["nom"]), reverse=True)
        conn.close()
    except Exception as e:
        print(f"⚠️ Erreur lecture '{db_path}' : {e}")
    return page_info, artistes


def sauver_nom_mention_bd(page_code, artiste_id, nom_artiste, nom_mention, db_path=DB_PATH):
    assurer_colonne_nom_mention(db_path)
    if not os.path.isfile(db_path):
        return False, "Base bm.db introuvable."
    nm = str(nom_mention or "").strip()
    try:
        conn = sqlite3.connect(db_path, timeout=2.0)
        cur = conn.cursor()
        if artiste_id is not None:
            cur.execute("UPDATE artistes SET nom_mention = ? WHERE id = ?", (nm, artiste_id))
            nb = cur.rowcount
        else:
            n = str(nom_artiste or "").strip()
            if not n:
                conn.close()
                return False, "Aucun artiste identifié (renseigne 'Artiste cible' ou lance un scan)."
            cur.execute(
                "UPDATE artistes SET nom_mention = ? "
                "WHERE LOWER(page_code) = LOWER(?) AND (LOWER(nom) = LOWER(?) OR LOWER(ecriture) = LOWER(?) OR LOWER(ecriture2) = LOWER(?) OR LOWER(ecriture3) = LOWER(?))",
                (nm, page_code, n, n, n, n),
            )
            nb = cur.rowcount
        conn.commit()
        conn.close()
        if nb > 0:
            return True, f"nom_mention='{nm}' sauvé en BD ({nb} ligne)."
        return False, f"Artiste '{nom_artiste}' introuvable dans {page_code} (bm.db)."
    except Exception as e:
        return False, f"Erreur SQL : {e}"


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
        self.root.title(f"Mentions @{PAGE_CODE} — Test sécurisé")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.profil_actif = self.profils[0][0] if self.profils else "Default"
        self.page_info, self.artistes = charger_page_et_artistes(PAGE_CODE)
        self.cookies_db = charger_cookies_json()

        self.artiste_var = tk.StringVar(value=ARTISTE_CIBLE)
        self.filtre_post_var = tk.StringVar(value=TEXTE_RECHERCHE_POST)
        self.nom_mention_var = tk.StringVar(value="")

        self.dernier_artiste_id = None
        self.dernier_artiste_nom = ""

        self.msg_statut = "Prêt. Aucune modification ne sera enregistrée sans ton clic."
        self.coul_statut = "#d4d4d8"

        self._lock = threading.Lock()
        self.exts_actives = {}
        self.cmd_par_ext = {}
        self.action_en_attente = None
        self.etape_en_cours = None
        self.pret_validation = False
        self.ext_etait_actif = None

        self.queue_events = queue.Queue()
        self.http_server = None
        self.lbl_badge_ext = None
        self.lbl_info_page = None
        self.lbl_statut = None
        self.btn_valider = None
        self.btn_annuler = None
        self.btn_lancer = None

        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(200, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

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

    def _cookie_page(self, profil_dir):
        if not self.page_info:
            return None
        ck = (self.cookies_db.get(profil_dir, {}) or {}).get(self.page_info["code"])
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
                nb_nm = sum(1 for a in self.artistes if a.get("nom_mention"))
                print(f"🎤 Artistes chargés : {len(self.artistes)} ({nb_nm} avec nom_mention)")
            else:
                print(f"❌ Page '{PAGE_CODE}' introuvable dans {DB_PATH} !")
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
        if not self.lbl_info_page or not self.lbl_info_page.winfo_exists():
            return
        if not self.page_info:
            self.lbl_info_page.config(text=f"❌ Page '{PAGE_CODE}' absente de bm.db", fg="#fca5a5")
            return
        ck = self._cookie_page(self.profil_actif)
        if ck:
            self.lbl_info_page.config(
                text=f"✓ [{self.page_info['code']}] {self.page_info['nom']}  —  Cookie sauvé ({len(self.artistes)} artistes)",
                fg="#86efac",
            )
        else:
            self.lbl_info_page.config(
                text=f"⚠ [{self.page_info['code']}] {self.page_info['nom']}  —  Non sauvé (auto-bascule + save)",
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

    def _enregistrer_nom_mention_depuis_ui(self):
        if not self.page_info:
            return
        nom_cible = self.artiste_var.get().strip() or self.dernier_artiste_nom
        aid = None if self.artiste_var.get().strip() else self.dernier_artiste_id
        nm = self.nom_mention_var.get().strip()
        ok, msg = sauver_nom_mention_bd(self.page_info["code"], aid, nom_cible, nm)
        if ok:
            self.page_info, self.artistes = charger_page_et_artistes(PAGE_CODE)
            self._maj_statut(f"✓ {msg}", "#86efac")
            print(f"🗄️ [BD OK] {nom_cible or ('id=' + str(aid))} → {msg}")
        else:
            self._maj_statut(f"⚠ {msg}", "#fdba74")
            print(f"⚠️ [BD KO] {msg}")

    def _envoyer_prepare_mention(self, ext_id):
        # Recharge bm.db à chaque scan pour prendre en compte les derniers nom_mention modifiés
        self.page_info, self.artistes = charger_page_et_artistes(PAGE_CODE)
        token = secrets.token_hex(6)
        payload = {
            "token": token,
            "action": "prepare_mention",
            "page_code": self.page_info["code"],
            "nom_page": self.page_info["nom"],
            "artiste_cible": self.artiste_var.get().strip(),
            "texte_recherche_post": self.filtre_post_var.get().strip(),
            "artistes": self.artistes,
            "sent": False,
            "ts": time.time(),
        }
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "type": "prepare", "ts": time.time()}
            self.cmd_par_ext[ext_id] = payload
        self._maj_statut("🔍 Recherche du post + tentative mention @artiste...", "#fde047")
        print("🔍 [ÉTAPE 2] Recherche du prochain post avec @ brut sur bmfr...")

    def _scanner_post_suivant_direct(self):
        self.pret_validation = False
        self._activer_boutons_validation(False)
        if not self.page_info:
            self._maj_statut(f"❌ Page '{PAGE_CODE}' introuvable dans bm.db.", "#fca5a5")
            return
        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._maj_statut("⚠ Extension bm-tabs-ext non détectée.", "#fdba74")
            return
        print("\n" + "-" * 50)
        print("⏭ [POST SUIVANT] Scan direct sur l'onglet bmfr déjà ouvert...")
        self._envoyer_prepare_mention(ext_id)

    def _lancer_test(self):
        self.pret_validation = False
        self._activer_boutons_validation(False)

        if not self.page_info:
            self._maj_statut(f"❌ Page '{PAGE_CODE}' introuvable dans bm.db.", "#fca5a5")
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
            self.cmd_par_ext[ext_id] = {"token": token, "action": "save_edit", "sent": False, "ts": time.time()}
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
                    if ext_id:
                        self.etape_en_cours = None
                        print(f"✓ [ÉTAPE 1 OK] Basculé sur [{self.page_info['code']}] → attente 2s avant scan...")
                        self._maj_statut("⏳ Attente affichage du fil bmfr...", "#fde047")
                        self.root.after(2000, lambda eid=ext_id: self._envoyer_prepare_mention(eid))

                elif action == "prepare_mention":
                    self.etape_en_cours = None
                    if data.get("cible"):
                        self.dernier_artiste_id = data.get("artiste_id")
                        self.dernier_artiste_nom = str(data.get("cible", "")).strip()
                        self.nom_mention_var.set(str(data.get("nom_mention", "")).strip())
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
                        self._maj_statut("👀 Vérifie dans Chrome, puis Valider ou Annuler !", "#86efac")
                        print("👀 [PRÊT POUR VALIDATION] " + message)
                        print("👉 Ne clique PAS sur Enregistrer si ce n'est pas bleu/cliquable. Colle-moi juste la console.")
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
                        self._maj_statut("✓ Enregistré ! Vérifie le bleu, puis 'Post suivant'.", "#86efac")
                        print("✓ [ENREGISTRÉ] " + message)
                    else:
                        self._maj_statut(f"⚠ Erreur sauvegarde : {raccourcir(message, 38)}", "#fdba74")
                        print(f"⚠️ [ERREUR SAVE] {message}")

                elif action == "cancel_edit":
                    self.etape_en_cours = None
                    self._maj_statut("✗ Modification annulée (rien enregistré).", "#d4d4d8")
                    print("✗ [ANNULÉ] " + message)

        now = time.time()
        if self.action_en_attente and (now - self.action_en_attente["ts"]) > DELAI_TIMEOUT_BIND_SEC:
            pdir = self.action_en_attente["profil_dir"]
            self.action_en_attente = None
            self._maj_statut(f"🛑 Extension bm-tabs-ext v1.7 absente sur '{pdir}' !", "#fca5a5")
            print(f"🛑 [ARRÊT EXTENSION] Recharge bm-tabs-ext v1.7 dans chrome://extensions ({pdir}).")

        if self.etape_en_cours and (now - self.etape_en_cours["ts"]) > DELAI_TIMEOUT_ACTION_SEC:
            typ = self.etape_en_cours.get("type", "")
            self.etape_en_cours = None
            self._maj_statut(f"⚠ Timeout étape '{typ}' — rien n'a été enregistré.", "#fdba74")
            print(f"⚠️ [TIMEOUT] étape={typ} — arrêt propre sans insister.")

        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        est_pret = ext_id is not None
        if self.lbl_badge_ext and self.lbl_badge_ext.winfo_exists() and est_pret != self.ext_etait_actif:
            self.ext_etait_actif = est_pret
            if est_pret:
                self.lbl_badge_ext.config(text="🟢 EXT", fg="#86efac", bg="#14532d")
            else:
                self.lbl_badge_ext.config(text="⚪ EXT", fg="#d4d4d8", bg="#3f3f46")

        self.root.after(200, self._boucle_events)

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(300, sh - 120))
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
        self.root.title(f"Mentions @{PAGE_CODE} — Test sécurisé")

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
        self.lbl_badge_ext.pack(side="right")

        self.lbl_info_page = tk.Label(
            self.root, text="", bg="#18181b", fg="#93c5fd",
            font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self.lbl_info_page.pack(fill="x", padx=12, pady=(2, 6))
        self._maj_info_page()

        tk.Label(
            self.root, text="Artiste cible (optionnel — vide = auto) :",
            bg="#18181b", fg="#d4d4d8", font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12)
        tk.Entry(
            self.root, textvariable=self.artiste_var, bg="#27272a", fg="#f4f4f5",
            insertbackground="#f4f4f5", relief="flat", font=("Segoe UI", 9),
        ).pack(fill="x", padx=12, pady=(2, 5), ipady=3)

        tk.Label(
            self.root, text="Nom court à garder en bleu (nom_mention, ex: Sarah Choisy) :",
            bg="#18181b", fg="#d4d4d8", font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12)
        f_nm = tk.Frame(self.root, bg="#18181b")
        f_nm.pack(fill="x", padx=12, pady=(2, 5))
        tk.Entry(
            f_nm, textvariable=self.nom_mention_var, bg="#27272a", fg="#f4f4f5",
            insertbackground="#f4f4f5", relief="flat", font=("Segoe UI", 9),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4), ipady=3)
        tk.Button(
            f_nm, text="💾 BD", command=self._enregistrer_nom_mention_depuis_ui,
            bg="#4f46e5", fg="white", relief="flat", padx=9, pady=3, font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            self.root, text="Extrait du post à cibler (optionnel — vide = 1er post sans mention) :",
            bg="#18181b", fg="#d4d4d8", font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12)
        tk.Entry(
            self.root, textvariable=self.filtre_post_var, bg="#27272a", fg="#f4f4f5",
            insertbackground="#f4f4f5", relief="flat", font=("Segoe UI", 9),
        ).pack(fill="x", padx=12, pady=(2, 8), ipady=3)

        f_lancer = tk.Frame(self.root, bg="#18181b")
        f_lancer.pack(fill="x", padx=12, pady=(0, 6))

        self.btn_lancer = tk.Button(
            f_lancer, text=f"🔍 Ouvrir [{PAGE_CODE}] + Tester",
            command=self._lancer_test, bg="#2563eb", fg="white",
            relief="flat", padx=8, pady=7, font=("Segoe UI", 9, "bold"),
        )
        self.btn_lancer.pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            f_lancer, text="⏭ Post suivant",
            command=self._scanner_post_suivant_direct, bg="#3f3f46", fg="#f4f4f5",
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

        self._placer_fenetre()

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
