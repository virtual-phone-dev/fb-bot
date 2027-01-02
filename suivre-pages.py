
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, urlsplit

# ======================= CONFIG =======================
DOSSIER_SORTIES = "sorties_chef"
FICHIER_MEMOIRE = "suivre-pages-memoire.json"
PORT_SERVER = 8771
LARGEUR_POPUP = 520
POSITION_BAS_GAUCHE = 1
CHROME_PATH = ""

# --- Comportement abonnement (0 ou 1) ---
AUTO_FERMER_ONGLET = 1           # 1 = ferme l'onglet d'arrière-plan après suivi | 0 = le laisse ouvert
IGNORER_DEJA_TRAITES = 1         # 1 = ignore les liens déjà enregistrés dans suivre-pages-memoire.json
REESSAYER_ERREURS = 0            # 0 = ignore les erreurs/indispo | 1 = les retente (1 fois par session)

DELAI_ENTRE_PAGES_SEC = 4.0      # pause entre 2 profils (limite les risques de blocage FB)
MAX_SUIVIS_SESSION = 0           # 0 = illimité | ex: 30 = stoppe proprement après 30 nouveaux abonnements
DELAI_ATTENTE_CHARGEMENT_SEC = 2.5
DELAI_TIMEOUT_ACTION_SEC = 45.0
DELAI_ALERTE_EXT_SEC = 5.0
DELAI_TIMEOUT_BIND_SEC = 10.0
# ======================================================

MOTIF_URL = re.compile(r"https?://[^\s<>\"']+")
MOTIF_ARTISTE = re.compile(r"^\[\d+\s*contenu\(s\)\]\s*(.+?)\s*\(", re.IGNORECASE)
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_PROFIL_P_ID = re.compile(r"-(\d{8,})$")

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


def raccourcir(texte, max_len=44):
    s = str(texte or "").replace("\r", " ").replace("\n", " ").strip()
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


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


def lister_fichiers_afficher_par_date():
    trouves, vus = [], set()
    for d in (".", DOSSIER_SORTIES):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            low = fn.lower()
            if not low.endswith(".txt"):
                continue
            if "afficher-par-date" not in low:
                continue
            chemin = fn if d == "." else os.path.join(d, fn)
            if os.path.isfile(chemin):
                cle = os.path.normcase(os.path.abspath(chemin))
                if cle not in vus:
                    vus.add(cle)
                    trouves.append(chemin)
    return trouves


def extraire_liens_afficher_par_date(chemin):
    liens, vus = [], set()
    if not chemin or not os.path.isfile(chemin):
        return liens
    try:
        with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
            lignes = f.read().splitlines()
    except OSError:
        return liens

    dernier_nom = ""
    for raw in lignes:
        l = raw.strip()
        if not l:
            continue
        if m_art := MOTIF_ARTISTE.match(l):
            dernier_nom = m_art.group(1).strip()
            continue
        for url in MOTIF_URL.findall(l):
            up = url.rstrip(".,;)")
            cle = cle_profil_ou_url(up)
            if not cle or cle in vus:
                continue
            if not ("facebook.com" in up.lower() or "fb.com" in up.lower()):
                continue
            vus.add(cle)
            liens.append({"cle": cle, "nom": dernier_nom, "url": up})
    return liens


def charger_memoire(chemin=FICHIER_MEMOIRE):
    if not os.path.isfile(chemin):
        return {}
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def sauver_memoire(data, chemin=FICHIER_MEMOIRE):
    tmp = f"{chemin}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
        os.replace(tmp, chemin)
        return True
    except Exception as e:
        print(f"⚠️ Erreur sauvegarde mémoire '{chemin}' : {e}")
        return False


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


class SuivrePagesApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Suivre Pages — Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.profil_actif = self.profils[0][0] if self.profils else "Default"
        self.fermer_onglet_var = tk.IntVar(value=AUTO_FERMER_ONGLET)
        self.filtre_var = tk.StringVar(value="")

        self.memoire = charger_memoire()
        self.fichiers = []
        self.fichiers_filtres = []
        self.liens_par_fichier = {}
        self.fichier_actif = ""

        self._lock = threading.Lock()
        self.exts_actives = {}
        self.cmd_par_ext = {}
        self.action_en_attente = None
        self.etape_en_cours = None
        self.ext_etait_actif = None

        self.en_cours_auto = False
        self.mode_pas_a_pas = False
        self.prochain_ts = 0.0
        self.lien_en_cours = None
        self.deja_tentes_session = set()
        self.nb_nouveaux_suivis_session = 0

        self.msg_statut = "Choisis un fichier afficher-par-date.txt et appuie sur Entrée."
        self.coul_statut = "#d4d4d8"

        self.queue_events = queue.Queue()
        self.http_server = None
        self.lbl_badge_ext = None
        self.lbl_info = None
        self.lbl_statut = None
        self.listbox = None
        self.btn_auto = None

        self._charger_fichiers()
        self._demarrer_serveur()
        self._afficher_vue_principale()
        self.root.after(200, self._boucle_events)
        self.root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _bloc_profil(self, profil_dir=None):
        p = str(profil_dir or self.profil_actif).strip().lower()
        return self.memoire.setdefault(p, {})

    def _charger_fichiers(self):
        self.fichiers = lister_fichiers_afficher_par_date()
        self.liens_par_fichier = {fn: extraire_liens_afficher_par_date(fn) for fn in self.fichiers}
        if self.fichier_actif not in self.fichiers:
            self.fichier_actif = self.fichiers[0] if self.fichiers else ""
        print(f"📂 {len(self.fichiers)} fichier(s) afficher-par-date.txt trouvé(s).")

    def _doit_ignorer(self, item):
        cle = item["cle"]
        if cle in self.deja_tentes_session:
            return True
        if IGNORER_DEJA_TRAITES != 1:
            return False
        bloc = self._bloc_profil()
        info = bloc.get(cle)
        if not isinstance(info, dict):
            return False
        st = str(info.get("statut", "")).strip()
        if st in ("suivi", "deja_suivi"):
            return True
        if REESSAYER_ERREURS == 1:
            return False
        return True

    def _stats_fichier(self, chemin):
        liens = self.liens_par_fichier.get(chemin, [])
        bloc = self._bloc_profil()
        nb_ok = 0
        for it in liens:
            inf = bloc.get(it["cle"])
            if isinstance(inf, dict) and inf.get("statut") in ("suivi", "deja_suivi"):
                nb_ok += 1
        return nb_ok, len(liens)

    def _prochain_lien(self):
        liens = self.liens_par_fichier.get(self.fichier_actif, [])
        for it in liens:
            if not self._doit_ignorer(it):
                return it
        return None

    def _fichier_selectionne(self):
        if self.listbox is None or not self.listbox.winfo_exists():
            return self.fichier_actif
        sel = self.listbox.curselection()
        if sel and 0 <= sel[0] < len(self.fichiers_filtres):
            return self.fichiers_filtres[sel[0]]
        return self.fichier_actif

    def _rafraichir_liste_fichiers(self, garder_selection=True):
        if self.listbox is None or not self.listbox.winfo_exists():
            return
        avant = self.fichier_actif
        if garder_selection:
            fn = self._fichier_selectionne()
            if fn:
                avant = fn

        q = self.filtre_var.get().strip().lower()
        self.fichiers_filtres = [fn for fn in self.fichiers if not q or q in fn.lower()]

        self.listbox.delete(0, tk.END)
        idx_sel = 0
        for i, fn in enumerate(self.fichiers_filtres):
            nb_ok, nb_tot = self._stats_fichier(fn)
            nom_aff = fn
            if nb_tot > 0 and nb_ok >= nb_tot:
                texte = f"✓ {nom_aff}  ({nb_ok}/{nb_tot})"
                coul = "#86efac"
            elif nb_ok > 0:
                texte = f"• {nom_aff}  ({nb_ok}/{nb_tot})"
                coul = "#93c5fd"
            else:
                texte = f"○ {nom_aff}  ({nb_tot} liens)"
                coul = "#e4e4e7"
            self.listbox.insert(tk.END, texte)
            self.listbox.itemconfig(i, fg=coul)
            if fn == avant:
                idx_sel = i

        if self.fichiers_filtres:
            self.listbox.selection_set(idx_sel)
            self.listbox.see(idx_sel)
            self.fichier_actif = self.fichiers_filtres[idx_sel]
        self._maj_info()

    def _maj_info(self):
        if not self.lbl_info or not self.lbl_info.winfo_exists():
            return
        if not self.fichier_actif:
            self.lbl_info.config(text="Aucun fichier *afficher-par-date*.txt trouvé.", fg="#fca5a5")
            return
        nb_ok, nb_tot = self._stats_fichier(self.fichier_actif)
        self.lbl_info.config(
            text=f"📄 {os.path.basename(self.fichier_actif)} — {nb_ok}/{nb_tot} suivis",
            fg="#93c5fd",
        )

    def _maj_statut(self, texte, couleur="#d4d4d8"):
        self.msg_statut = texte
        self.coul_statut = couleur
        if self.lbl_statut and self.lbl_statut.winfo_exists():
            self.lbl_statut.config(text=texte, fg=couleur)

    def _maj_btn_auto(self):
        if self.btn_auto and self.btn_auto.winfo_exists():
            if self.en_cours_auto:
                self.btn_auto.config(text="⏸ Pause", bg="#d97706")
            else:
                self.btn_auto.config(text="▶ S'abonner", bg="#16a34a")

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

    def _demarrer_ou_pause(self, _=None):
        fn = self._fichier_selectionne()
        if fn and fn != self.fichier_actif:
            self.fichier_actif = fn
            self.deja_tentes_session.clear()
        if self.en_cours_auto:
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut("⏸ En pause.", "#fde047")
            return
        if not self.fichier_actif:
            self._maj_statut("❌ Aucun fichier sélectionné.", "#fca5a5")
            return
        self.nb_nouveaux_suivis_session = 0
        self.en_cours_auto = True
        self.mode_pas_a_pas = False
        self._maj_btn_auto()
        self.prochain_ts = 0.0
        self._lancer_suivant()

    def _un_seul(self):
        fn = self._fichier_selectionne()
        if fn and fn != self.fichier_actif:
            self.fichier_actif = fn
            self.deja_tentes_session.clear()
        if not self.fichier_actif:
            return
        self.en_cours_auto = False
        self.mode_pas_a_pas = True
        self._maj_btn_auto()
        self._lancer_suivant()

    def _lancer_suivant(self):
        if self.etape_en_cours is not None:
            return
        if MAX_SUIVIS_SESSION > 0 and self.nb_nouveaux_suivis_session >= MAX_SUIVIS_SESSION:
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut(f"🛑 Limite session atteinte ({MAX_SUIVIS_SESSION} suivis).", "#fde047")
            print(f"🛑 Limite session atteinte ({MAX_SUIVIS_SESSION} nouveaux abonnements).")
            return

        ext_id, _ = self._trouver_ext_pour_profil(self.profil_actif)
        if not ext_id:
            self._lancer_bind_auto()
            return

        item = self._prochain_lien()
        if not item:
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut("✅ Terminé ! Tous les liens du fichier sont traités.", "#86efac")
            print(f"\n✅ [FIN] {os.path.basename(self.fichier_actif)} terminé !")
            return

        self.deja_tentes_session.add(item["cle"])
        self.lien_en_cours = item
        token = secrets.token_hex(6)
        with self._lock:
            self.etape_en_cours = {"ext_id": ext_id, "token": token, "ts": time.time()}
            self.cmd_par_ext[ext_id] = {
                "token": token,
                "action": "suivre_page",
                "url": item["url"],
                "nom": item["nom"],
                "fermer_onglet": bool(self.fermer_onglet_var.get()),
                "attente_chargement_ms": int(DELAI_ATTENTE_CHARGEMENT_SEC * 1000),
                "sent": False,
                "ts": time.time(),
            }
        nom_aff = item["nom"] or item["url"]
        nb_ok, nb_tot = self._stats_fichier(self.fichier_actif)
        print(f"\n🔔 [{nb_ok + 1}/{nb_tot}] {nom_aff} → {item['url']}")
        self._maj_statut(f"⏳ Suivre : {raccourcir(nom_aff, 34)}...", "#fde047")

    def _traiter_resultat(self, data):
        item = self.lien_en_cours
        self.lien_en_cours = None
        if not item:
            return

        status = str(data.get("status", "")).strip()
        nom_fb = str(data.get("nom_fb", "")).strip()
        msg = str(data.get("message", "")).strip()
        nom_aff = nom_fb or item["nom"] or item["url"]

        if status == "blocked":
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            print(f"🛑 [BLOCUS FACEBOOK] {msg} — arrêt immédiat !")
            self._maj_statut(f"🛑 BLOCUS FACEBOOK : {raccourcir(msg, 34)}", "#fca5a5")
            return

        bloc = self._bloc_profil()
        bloc[item["cle"]] = {
            "nom": nom_aff,
            "url": item["url"],
            "statut": status or "erreur",
            "date": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            "detail": msg,
        }
        sauver_memoire(self.memoire)

        if status == "suivi":
            self.nb_nouveaux_suivis_session += 1
            print(f"   ✅ ABONNÉ : {nom_aff}")
            self._maj_statut(f"✓ Abonné : {raccourcir(nom_aff, 32)}", "#86efac")
        elif status == "deja_suivi":
            print(f"   • DÉJÀ ABONNÉ : {nom_aff}")
            self._maj_statut(f"• Déjà abonné : {raccourcir(nom_aff, 28)}", "#93c5fd")
        else:
            print(f"   ⚠️ [{status}] {nom_aff} — {msg}")
            self._maj_statut(f"⚠ {raccourcir(nom_aff, 24)} : {status}", "#fdba74")

        self._rafraichir_liste_fichiers(garder_selection=True)

        if self.mode_pas_a_pas:
            self.mode_pas_a_pas = False
            return
        if self.en_cours_auto:
            self.prochain_ts = time.time() + (0.6 if status == "deja_suivi" else DELAI_ENTRE_PAGES_SEC)

    def _reset_memoire_fichier(self):
        fn = self._fichier_selectionne()
        if not fn:
            return
        self.en_cours_auto = False
        self.mode_pas_a_pas = False
        self._maj_btn_auto()
        bloc = self._bloc_profil()
        nb = 0
        for it in self.liens_par_fichier.get(fn, []):
            self.deja_tentes_session.discard(it["cle"])
            if it["cle"] in bloc:
                del bloc[it["cle"]]
                nb += 1
        sauver_memoire(self.memoire)
        self._rafraichir_liste_fichiers(garder_selection=True)
        print(f"🗑 Mémoire effacée pour '{os.path.basename(fn)}' ({nb} entrées).")
        self._maj_statut(f"🗑 Mémoire réinitialisée ({os.path.basename(fn)}).", "#fde047")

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
                parsed = urlsplit(self.path)
                params = dict(parse_qsl(parsed.query))

                if parsed.path == "/bind":
                    self._repondre(200, {"ok": True, "binding": True})
                    return

                if parsed.path == "/cmd_suivre":
                    ext_id = str(params.get("ext_id", "")).strip()
                    profil_dir = str(params.get("profil_dir", "")).strip()
                    profil = str(params.get("profil", "")).strip()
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

                self._repondre(200, {"ok": True, "service": "suivre-pages"})

            def do_POST(self):
                parsed = urlsplit(self.path)
                data = self._lire_json()

                if parsed.path == "/log_ext":
                    msg = str(data.get("msg", "")).strip()
                    if msg and "Frame with ID 0 was removed" not in msg:
                        print(f"🧩 [SUIVRE] {msg}")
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
                        if app.etape_en_cours and app.etape_en_cours.get("token") == token:
                            accepte = True
                    if accepte:
                        app.queue_events.put(("done", data))
                    self._repondre(200, {"ok": True})
                    return

                self._repondre(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SERVER), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Serveur Suivre Pages actif sur http://127.0.0.1:{PORT_SERVER}")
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
                    self._traiter_resultat(data)

        now = time.time()

        if self.action_en_attente and (now - self.action_en_attente["ts"]) > DELAI_TIMEOUT_BIND_SEC:
            self.action_en_attente = None
            self.en_cours_auto = False
            self.mode_pas_a_pas = False
            self._maj_btn_auto()
            self._maj_statut("🛑 bm-tabs-ext v1.9 absent (recharge chrome://extensions) !", "#fca5a5")

        if self.etape_en_cours and (now - self.etape_en_cours["ts"]) > DELAI_TIMEOUT_ACTION_SEC:
            with self._lock:
                self.etape_en_cours = None
            self._traiter_resultat({"ok": False, "status": "timeout", "message": "Délai dépassé"})

        if (
            self.en_cours_auto
            and self.etape_en_cours is None
            and self.action_en_attente is None
            and now >= self.prochain_ts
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
                self.deja_tentes_session.clear()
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
        self.root.title("Suivre Pages — Blue Music")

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
            command=lambda: (
                self.deja_tentes_session.clear(),
                self._charger_fichiers(),
                self._rafraichir_liste_fichiers(garder_selection=True),
                self._maj_statut("🔄 Liste rechargée.", "#86efac"),
            ),
            bg="#2563eb", fg="white", relief="flat", padx=8, pady=3,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        self.lbl_info = tk.Label(
            self.root, text="", bg="#18181b", fg="#93c5fd",
            font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self.lbl_info.pack(fill="x", padx=12, pady=(2, 2))

        entry_filtre = tk.Entry(
            self.root, textvariable=self.filtre_var, bg="#27272a", fg="#f4f4f5",
            insertbackground="#f4f4f5", relief="flat", font=("Segoe UI", 9),
        )
        entry_filtre.pack(fill="x", padx=12, pady=(0, 4), ipady=3)
        entry_filtre.bind("<KeyRelease>", lambda e: self._rafraichir_liste_fichiers(garder_selection=False))

        f_list = tk.Frame(self.root, bg="#18181b")
        f_list.pack(fill="both", expand=True, padx=12, pady=(0, 4))

        sb = tk.Scrollbar(f_list, orient="vertical")
        self.listbox = tk.Listbox(
            f_list, bg="#202024", fg="#f4f4f5", selectbackground="#2563eb",
            font=("Segoe UI", 9), relief="flat",
            height=min(10, max(4, len(self.fichiers))),
            yscrollcommand=sb.set, activestyle="none",
        )
        sb.config(command=self.listbox.yview)
        sb.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)

        self._rafraichir_liste_fichiers(garder_selection=False)

        def sur_select(_=None):
            fn = self._fichier_selectionne()
            if fn and fn != self.fichier_actif:
                self.fichier_actif = fn
                self.deja_tentes_session.clear()
                self._maj_info()

        self.listbox.bind("<<ListboxSelect>>", sur_select)
        self.listbox.bind("<Double-Button-1>", self._demarrer_ou_pause)
        self.root.bind("<Return>", self._demarrer_ou_pause)
        self.root.bind("<KP_Enter>", self._demarrer_ou_pause)

        tk.Checkbutton(
            self.root, text="Fermer l'onglet après abonnement",
            variable=self.fermer_onglet_var,
            bg="#18181b", fg="#d4d4d8", selectcolor="#27272a",
            activebackground="#18181b", activeforeground="#f4f4f5",
            font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 4))

        f_btn = tk.Frame(self.root, bg="#18181b")
        f_btn.pack(fill="x", padx=12, pady=(0, 6))

        self.btn_auto = tk.Button(
            f_btn, text="▶ S'abonner", command=self._demarrer_ou_pause,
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
            f_btn, text="🗑 Reset mém", command=self._reset_memoire_fichier,
            bg="#7f1d1d", fg="white", relief="flat", padx=8, pady=6,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        self.lbl_statut = tk.Label(
            self.root, text=self.msg_statut, bg="#18181b", fg=self.coul_statut,
            font=("Segoe UI", 8, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left",
        )
        self.lbl_statut.pack(fill="x", padx=12, pady=(0, 8))

        self._placer_fenetre()
        if self.fichiers_filtres:
            self.listbox.focus_set()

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
    SuivrePagesApp().lancer()