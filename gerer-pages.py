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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# ======================= CONFIG =======================
DB_PATH = "bm.db"
PORT_SERVER = 8768
LARGEUR_POPUP = 450
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""
DELAI_ALERTE_TM_SEC = 10.0
DELAI_TIMEOUT_BASCULE_SEC = 35.0
OUVRIR_AVEC_HASH = 1  # 1 = ajoute #bm_switch=<token> (côté client uniquement, jamais envoyé à FB)
# ======================================================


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
        self.filtre_var = tk.StringVar(value="")

        self.msg_statut = "Double-clique sur une page pour vraiment basculer dessus."
        self.coul_statut = "#d4d4d8"

        self._lock_cmd = threading.Lock()
        self.cmd_bascule = None
        self.dernier_signal_tm_ts = 0.0
        self.tm_etait_actif = None

        self.queue_events = queue.Queue()
        self.http_server = None
        self.lbl_badge_tm = None
        self.lbl_statut = None
        self.listbox = None

        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(200, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _marquer_tm_actif(self):
        self.dernier_signal_tm_ts = time.time()

    def _tm_est_actif(self):
        if self.dernier_signal_tm_ts <= 0:
            return False
        return (time.time() - self.dernier_signal_tm_ts) <= DELAI_ALERTE_TM_SEC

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

            def do_OPTIONS(self):
                self._repondre(200, {"ok": True})

            def do_GET(self):
                parsed = urlparse(self.path)
                path = parsed.path
                params = parse_qs(parsed.query)

                if path == "/ping":
                    app._marquer_tm_actif()
                    self._repondre(200, {"ok": True, "ts": time.time()})
                    return

                if path == "/cmd":
                    app._marquer_tm_actif()
                    token = (params.get("token", [""])[0] or "").strip()
                    with app._lock_cmd:
                        cmd = app.cmd_bascule
                        if cmd and (time.time() - cmd["ts"]) > DELAI_TIMEOUT_BASCULE_SEC:
                            app.cmd_bascule = None
                            cmd = None
                        if cmd and (not cmd["done"]):
                            if token and cmd["token"] == token:
                                self._repondre(200, {"ok": True, "cmd": dict(cmd)})
                                return
                            if not token:
                                self._repondre(200, {"ok": True, "cmd": dict(cmd)})
                                return
                    self._repondre(200, {"ok": True, "cmd": None})
                    return

                self._repondre(200, {"ok": True, "service": "gerer-pages"})

            def do_POST(self):
                parsed = urlparse(self.path)
                if parsed.path != "/done":
                    self._repondre(404, {"ok": False})
                    return

                app._marquer_tm_actif()
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
                    data = json.loads(body)
                except Exception:
                    data = {}

                token = str(data.get("token", "")).strip()
                ok = bool(data.get("ok", False))
                status = str(data.get("status", "")).strip()
                message = str(data.get("message", "")).strip()

                with app._lock_cmd:
                    cmd = app.cmd_bascule
                    if cmd and (not token or cmd["token"] == token):
                        cmd["done"] = True
                        nom = cmd["nom"]
                        app.cmd_bascule = None
                        app.queue_events.put(("done", ok, status, nom, message))

                self._repondre(200, {"ok": True})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SERVER), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur interne actif sur http://127.0.0.1:{PORT_SERVER}")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SERVER} occupé ({e}).")

    def _boucle_events(self):
        # Traitement des confirmations reçues de Tampermonkey
        while True:
            try:
                ev = self.queue_events.get_nowait()
            except queue.Empty:
                break

            if ev[0] == "done":
                _, ok, status, nom, message = ev
                if status == "already":
                    self._maj_statut(f"ℹ️ Déjà actif sur '{raccourcir(nom, 24)}'.", "#93c5fd")
                    print(f"ℹ️ [DEJA ACTIF] {nom} — {message}")
                elif ok:
                    self._maj_statut(f"✅ Basculé sur '{raccourcir(nom, 24)}' !", "#86efac")
                    print(f"✅ [BASCULE OK] {nom} — {message}")
                else:
                    detail = f" ({raccourcir(message, 28)})" if message else ""
                    self._maj_statut(f"⚠️ Échec bascule '{raccourcir(nom, 18)}'{detail}", "#fdba74")
                    print(f"⚠️ [BASCULE KO] {nom} — {message}")

        # Surveillance timeout d'une bascule en cours
        with self._lock_cmd:
            cmd = self.cmd_bascule
            if cmd and not cmd["done"] and (time.time() - cmd["ts"]) > DELAI_TIMEOUT_BASCULE_SEC:
                nom = cmd["nom"]
                self.cmd_bascule = None
                tm_ok = self._tm_est_actif()
                if not tm_ok:
                    self._maj_statut(
                        "⚠️ Timeout : Tampermonkey 8768 non détecté dans ce profil.",
                        "#fdba74",
                    )
                else:
                    self._maj_statut(
                        f"⚠️ Timeout bascule '{raccourcir(nom, 20)}' — vérifie l'onglet Chrome.",
                        "#fdba74",
                    )
                print(f"⚠️ [TIMEOUT] Bascule vers {nom} (TM actif={tm_ok})")

        # Mise à jour live du badge Tampermonkey
        actif = self._tm_est_actif()
        if self.lbl_badge_tm is not None and self.lbl_badge_tm.winfo_exists():
            if actif != self.tm_etait_actif:
                self.tm_etait_actif = actif
                if actif:
                    self.lbl_badge_tm.config(text="🟢 TM", fg="#86efac", bg="#14532d")
                else:
                    self.lbl_badge_tm.config(text="🔴 TM", fg="#fca5a5", bg="#450a0a")

        self.root.after(250, self._boucle_events)

    def _maj_statut(self, texte, couleur="#d4d4d8"):
        self.msg_statut = texte
        self.coul_statut = couleur
        if self.lbl_statut is not None and self.lbl_statut.winfo_exists():
            self.lbl_statut.config(text=texte, fg=couleur)

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(260, sh - 120))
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

    def _ouvrir_page(self, page, basculer=True):
        page_id = page["id"]
        nom_page = page["nom"]
        page_code = page["code"]
        url = f"https://www.facebook.com/{page_id}"

        if basculer:
            token = secrets.token_hex(6)
            with self._lock_cmd:
                self.cmd_bascule = {
                    "token": token,
                    "id": page_id,
                    "code": page_code,
                    "nom": nom_page,
                    "ts": time.time(),
                    "done": False,
                }
            if OUVRIR_AVEC_HASH == 1:
                url = f"{url}#bm_switch={token}"

        if self._ouvrir_url_profil(url, self.profil_actif):
            if basculer:
                if self._tm_est_actif():
                    self._maj_statut(f"⏳ Basculement vers '{raccourcir(nom_page, 24)}'...", "#fde047")
                else:
                    self._maj_statut(
                        f"⏳ Ouvert (attends TM 8768) : '{raccourcir(nom_page, 20)}'...",
                        "#fde047",
                    )
            else:
                self._maj_statut(f"🌐 Ouverture simple de '{raccourcir(nom_page, 24)}'.", "#86efac")
        else:
            if basculer:
                with self._lock_cmd:
                    self.cmd_bascule = None
            self._maj_statut("❌ Chrome introuvable ou erreur lancement.", "#fca5a5")

    def _ouvrir_profil_selecteur(self):
        self.root.unbind("<Return>")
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
            lb.insert(tk.END, f"{dossier}  —  {nom}{'  <-- ACTIF' if est_actif else ''}")
        if self.profils:
            lb.selection_set(idx_actif)
            lb.see(idx_actif)
            lb.focus_set()

        def valider(_=None):
            sel = lb.curselection()
            if sel:
                self.profil_actif = self.profils[sel[0]][0]
            self._afficher_vue_principale()

        lb.bind("<Double-Button-1>", valider)
        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(
            fb,
            text="✅ Choisir",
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
        self.root.bind("<Escape>", lambda e: self._afficher_vue_principale())
        self._placer_fenetre()

    def _nom_profil_affiche(self):
        for d, nom in self.profils:
            if d.lower() == self.profil_actif.lower():
                return f"{nom} ({d})" if nom.lower() != d.lower() else d
        return self.profil_actif

    def _rafraichir_liste_listbox(self):
        if self.listbox is None or not self.listbox.winfo_exists():
            return
        q = self.filtre_var.get().strip().lower()
        if q:
            self.pages_filtrees = [
                p for p in self.pages
                if q in p["code"].lower() or q in p["nom"].lower() or q in p["id"].lower()
            ]
        else:
            self.pages_filtrees = list(self.pages)

        self.listbox.delete(0, tk.END)
        for p in self.pages_filtrees:
            self.listbox.insert(tk.END, f"[{p['code']}]  {p['nom']}")
        if self.pages_filtrees:
            self.listbox.selection_set(0)

    def _afficher_vue_principale(self):
        self.root.unbind("<Return>")
        self.root.unbind("<Escape>")
        self._vider()
        self.root.title("Gérer Pages — Blue Music")

        # Barre supérieure : profil + badge TM + rafraîchir
        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 4))

        nom_p_aff = self._nom_profil_affiche()
        tk.Button(
            f_top,
            text=f"👤 {raccourcir(nom_p_aff, 24)}",
            command=self._ouvrir_profil_selecteur,
            bg="#3f3f46",
            fg="#f4f4f5",
            relief="flat",
            padx=8,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        actif = self._tm_est_actif()
        self.tm_etait_actif = actif
        self.lbl_badge_tm = tk.Label(
            f_top,
            text="🟢 TM" if actif else "🔴 TM",
            bg="#14532d" if actif else "#450a0a",
            fg="#86efac" if actif else "#fca5a5",
            padx=7,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        )
        self.lbl_badge_tm.pack(side="left", padx=(0, 4))

        tk.Button(
            f_top,
            text="🔄",
            command=lambda: (setattr(self, "pages", charger_pages_bd()), self._rafraichir_liste_listbox()),
            bg="#2563eb",
            fg="white",
            relief="flat",
            padx=8,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        # Titre + champ de filtre
        tk.Label(
            self.root,
            text=f"📄 Sélectionne une page ({len(self.pages)}) :",
            bg="#18181b",
            fg="#93c5fd",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(2, 2))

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
        entry_filtre.bind("<KeyRelease>", lambda e: self._rafraichir_liste_listbox())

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

        self._rafraichir_liste_listbox()

        def obtenir_page_selectionnee():
            sel = self.listbox.curselection()
            if sel and 0 <= sel[0] < len(self.pages_filtrees):
                return self.pages_filtrees[sel[0]]
            return None

        def action_basculer(_=None):
            pg = obtenir_page_selectionnee()
            if pg:
                self._ouvrir_page(pg, basculer=True)

        def action_ouvrir_seul():
            pg = obtenir_page_selectionnee()
            if pg:
                self._ouvrir_page(pg, basculer=False)

        self.listbox.bind("<Double-Button-1>", action_basculer)
        self.listbox.bind("<Return>", action_basculer)
        self.listbox.bind("<KP_Enter>", action_basculer)
        entry_filtre.bind("<Return>", action_basculer)

        # Boutons d'action
        f_btn = tk.Frame(self.root, bg="#18181b")
        f_btn.pack(fill="x", padx=12, pady=(0, 4))

        tk.Button(
            f_btn,
            text="🔀 Basculer vers la Page",
            command=action_basculer,
            bg="#16a34a",
            fg="white",
            relief="flat",
            padx=10,
            pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        tk.Button(
            f_btn,
            text="🌐 Ouvrir",
            command=action_ouvrir_seul,
            bg="#3f3f46",
            fg="white",
            relief="flat",
            padx=10,
            pady=6,
            font=("Segoe UI", 9),
        ).pack(side="right")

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