import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ======================= CONFIG =======================
MODE = 2                                 # 1 = afficher-par-date | 2 = liens-reels.txt
FICHIER = "afficher-par-date-bmmg.txt"   # utilisé si MODE = 1 (ou en argument CLI)
FICHIER_LIENS_REELS = "liens-reels.txt"  # utilisé si MODE = 2
DOSSIER_SORTIES = "sorties_chef"         # dossier secondaire vérifié automatiquement si absent à la racine
FICHIER_MEMOIRE = "ouvrir-liens-memoire.json"
TAILLE_LOT = 5                           # nombre d'onglets cibles / liens par lot
ouvrir_onglet_reels = 0                  # 1 = ouvre l'onglet Reels | 0 = ouvre le lien tel quel
ouvrir_onglet_photos = 1                 # 1 = ouvre l'onglet Photos | 0 = ouvre le lien tel quel
ouvrir_automatique = 1                   # 1 = surveille et ouvre auto (Activé) | 0 = mode manuel classique
OUVRIR_LOT1_AU_LANCEMENT = 1             # 1 = ouvre le 1er lot au démarrage | 0 = aperçu seul
PORT_SUIVI_ONGLETS = 8767                # port local (8765=recevoir-liens, 8766=aspirateur, 8767=ouvrir-liens)
LARGEUR_POPUP = 435                      # largeur fixe de la popup
POSITION_BAS_GAUCHE = 1                  # 1 = bas-gauche (ne chevauche pas l'aspirateur à droite) | 0 = bas-droite
CHROME_PATH = ""                         # vide = détection auto de ton vrai Chrome
PROFIL_CHROME = ""                       # optionnel : "Default", "Profile 1", etc.
# ======================================================

GRACE_CHARGEMENT_SEC = 15.0              # temps laissé à Chrome pour charger un onglet fraîchement ouvert
GRACE_FERMETURE_SEC = 1.8                # ignore un simple rafraîchissement F5
TTL_HEARTBEAT_SEC = 180.0                # tolère le throttling Chrome sur les onglets en arrière-plan
INTERVALLE_SURVEILLANCE_MS = 800

if len(sys.argv) > 1:
    FICHIER = sys.argv[1]
elif MODE == 2:
    FICHIER = FICHIER_LIENS_REELS

if TAILLE_LOT < 1:
    TAILLE_LOT = 1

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


def cle_profil_ou_url(url):
    """Clé stable pour reconnaître un même profil quel que soit l'onglet (/reels/, /photos/, &sk=..., www/web)."""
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
        if segs and segs[0].lower() not in SEGMENTS_NON_PROFIL:
            if len(segs) == 1 or (len(segs) == 2 and segs[1].lower() in ONGLETS_PROFIL_REMPLACABLES):
                return "u:" + segs[0].lower()
    return u.rstrip("/").lower()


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


def trouver_fichier(nom):
    if os.path.isfile(nom):
        return nom
    dans_sorties = os.path.join(DOSSIER_SORTIES, nom)
    if os.path.isfile(dans_sorties):
        return dans_sorties
    m = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", os.path.basename(nom), re.IGNORECASE)
    if m:
        alt_nom = f"{m.group(1)}-afficher-par-date.txt"
        for alt in (alt_nom, os.path.join(DOSSIER_SORTIES, alt_nom)):
            if os.path.isfile(alt):
                return alt
    return None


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


def ouvrir_lot_chrome(chrome_exe, urls):
    if not chrome_exe or not urls:
        return False
    cmd = [chrome_exe]
    if PROFIL_CHROME.strip():
        cmd.append(f"--profile-directory={PROFIL_CHROME.strip()}")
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
        self.mode_fichier = MODE
        self.mode_onglet = MODE_ONGLET_INIT
        self.taille_lot = TAILLE_LOT
        self.ouvrir_auto = (ouvrir_automatique == 1)
        self.chemin_fichier = trouver_fichier(FICHIER) or FICHIER
        self.liens = []
        self.cles_liens = set()
        self.idx_lot = 0
        self.nb_lots = 0
        self.en_selecteur = False

        # Mémoire persistante (ouvrir-liens-memoire.json)
        self.memoire = charger_memoire()
        self.deja_ouverts = set()

        # Suivi temps réel des onglets Chrome via Tampermonkey (port 8767)
        self.queue_events = queue.Queue()
        self.http_server = None
        self.extension_connectee = False
        self.onglets_actifs = {}          # {tab_id: {"cle": str, "url": str, "ts": float}}
        self.en_attente_chargement = {}   # {cle: {"url": str, "ts": float}}
        self.fermetures_en_cours = {}     # {cle: float (ts fermeture)}
        self.pret_auto_ts = 0.0

        self.var_lot = tk.StringVar(value="1")
        self.var_taille = tk.StringVar(value=str(self.taille_lot))
        self.msg_statut = ""
        self.coul_statut = "#d4d4d8"

        self._demarrer_serveur_suivi()

        if not self.chrome_exe:
            self.msg_statut = "❌ Chrome introuvable (renseigne CHROME_PATH)"
            self.coul_statut = "#fca5a5"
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

    def _demarrer_serveur_suivi(self):
        app = self

        class SuiviHandler(BaseHTTPRequestHandler):
            def _repondre(self, code, payload):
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
                self._repondre(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/ping"):
                    self._repondre(200, {"ok": True, "auto": app.ouvrir_auto})
                    return
                self._repondre(404, {"ok": False})

            def do_POST(self):
                try:
                    longueur = int(self.headers.get("Content-Length", "0"))
                    brut = self.rfile.read(longueur).decode("utf-8", errors="replace") or "{}"
                    data = json.loads(brut)
                except Exception:
                    self._repondre(400, {"ok": False})
                    return
                tab_id = str(data.get("tab_id", "")).strip()
                url = str(data.get("url", "")).strip()
                if self.path.startswith("/heartbeat") and tab_id and url:
                    app.queue_events.put(("heartbeat", tab_id, url))
                    self._repondre(200, {"ok": True})
                    return
                if self.path.startswith("/ferme") and (tab_id or url):
                    app.queue_events.put(("ferme", tab_id, url))
                    self._repondre(200, {"ok": True})
                    return
                self._repondre(404, {"ok": False})

            def log_message(self, format, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer(("127.0.0.1", PORT_SUIVI_ONGLETS), SuiviHandler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
            print(f"🌐 Suivi onglets actif sur http://127.0.0.1:{PORT_SUIVI_ONGLETS} (/heartbeat, /ferme)")
        except OSError as e:
            self.http_server = None
            print(f"⚠️ Port {PORT_SUIVI_ONGLETS} occupé — suivi auto indisponible ({e}).")

    def _sauver_etat_memoire(self):
        if not self.chemin_fichier:
            return
        cle_f = cle_fichier_memoire(self.chemin_fichier)
        self.memoire[cle_f] = {
            "fichier": os.path.basename(self.chemin_fichier),
            "deja_ouverts": sorted(self.deja_ouverts),
            "dernier_lot": self.idx_lot,
        }
        sauver_memoire(self.memoire)

    def _charger_etat_memoire(self, chemin):
        cle_f = cle_fichier_memoire(chemin)
        entree = self.memoire.get(cle_f, {})
        self.deja_ouverts = set(entree.get("deja_ouverts", [])) if isinstance(entree, dict) else set()

    def _reset_memoire(self):
        self.deja_ouverts.clear()
        self.en_attente_chargement.clear()
        self.fermetures_en_cours.clear()
        self.idx_lot = 0
        self._sauver_etat_memoire()
        self.msg_statut = "🗑️ Mémoire réinitialisée — prêt à repartir de 1 !"
        self.coul_statut = "#93c5fd"
        self.pret_auto_ts = time.monotonic() + 1.0
        self._maj_affichage()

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

    def charger_fichier(self, chemin, reset_index=False, ouvrir_si_possible=False, au_demarrage=False):
        trouve = trouver_fichier(chemin)
        if not trouve:
            self.liens, self.cles_liens, self.nb_lots, self.idx_lot = [], set(), 0, 0
            self.msg_statut, self.coul_statut = f"❌ Introuvable : {raccourcir(chemin, 34)}", "#fca5a5"
            return

        ancien_debut = self.idx_lot * self.taille_lot
        self.chemin_fichier = trouve
        self.mode_fichier = detecter_mode_fichier(trouve, MODE)
        self._charger_etat_memoire(trouve)

        try:
            self.liens = extraire_liens(trouve, self.mode_fichier, self.mode_onglet)
        except OSError as e:
            self.liens, self.cles_liens, self.nb_lots, self.idx_lot = [], set(), 0, 0
            self.msg_statut, self.coul_statut = f"❌ Erreur lecture : {e}", "#fca5a5"
            return

        self.cles_liens = {cle_profil_ou_url(u) for _, u in self.liens}
        if not self.liens:
            self.nb_lots, self.idx_lot = 0, 0
            self.msg_statut, self.coul_statut = f"⚠️ Aucun lien dans {raccourcir(os.path.basename(trouve), 28)}", "#fde047"
            return

        self.nb_lots = math.ceil(len(self.liens) / self.taille_lot)
        if reset_index:
            self.idx_lot = 0
        else:
            self.idx_lot = min(max(0, ancien_debut // self.taille_lot), self.nb_lots - 1)

        if ouvrir_si_possible and self.chrome_exe:
            if self.ouvrir_auto and au_demarrage and self.deja_ouverts:
                # Reprise de session : laisse 2.5s aux onglets encore ouverts pour se signaler avant de compléter
                self.pret_auto_ts = time.monotonic() + 2.5
                self.msg_statut = "🔄 Reprise : détection des onglets encore ouverts..."
                self.coul_statut = "#93c5fd"
            else:
                self._ouvrir_lot_courant(log=True)
        else:
            self.msg_statut = f"📄 {len(self.liens)} lien(s) chargés — onglet : {self.mode_onglet.upper()}"
            self.coul_statut = "#93c5fd"

    def _lot_courant(self):
        if not self.liens:
            return 0, 0, []
        debut = self.idx_lot * self.taille_lot
        return debut, min(debut + self.taille_lot, len(self.liens)), self.liens[debut:min(debut + self.taille_lot, len(self.liens))]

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

    def _ouvrir_lot_courant(self, log=True):
        if not self.liens:
            self.msg_statut, self.coul_statut = "⚠️ Aucun lien à ouvrir", "#fde047"
            return
        if not self.chrome_exe:
            self.msg_statut, self.coul_statut = "❌ Chrome introuvable (renseigne CHROME_PATH)", "#fca5a5"
            return
        debut, fin, lot = self._lot_courant()
        urls = [u for _, u in lot]
        ouvrir_lot_chrome(self.chrome_exe, urls)
        self._enregistrer_ouverts(urls)
        self.msg_statut = f"✅ Lot {self.idx_lot + 1}/{self.nb_lots} ouvert ({debut + 1}→{fin} / {len(self.liens)})"
        self.coul_statut = "#86efac"
        if log:
            print(f"\n=== [OUVERT] Lot {self.idx_lot + 1}/{self.nb_lots} ({debut + 1} à {fin} / {len(self.liens)}) [{self.mode_onglet.upper()}] ===")
            for num, (nom, url) in enumerate(lot, start=debut + 1):
                print(f"  {num:>2}. {nom + ' -> ' if nom else ''}{url}")

    def _cles_actives(self):
        actifs = set()
        for info in self.onglets_actifs.values():
            if info["cle"] in self.cles_liens:
                actifs.add(info["cle"])
        for cle in self.en_attente_chargement:
            if cle in self.cles_liens:
                actifs.add(cle)
        for cle in self.fermetures_en_cours:
            if cle in self.cles_liens:
                actifs.add(cle)
        return actifs

    def _completer_onglets_auto(self):
        if not (self.ouvrir_auto and self.liens and self.chrome_exe):
            return
        maintenant = time.monotonic()
        if maintenant < self.pret_auto_ts:
            return
        # Sécurité : ne pas spam-ouvrir si le script Tampermonkey n'a jamais répondu
        if not self.extension_connectee:
            if "Tampermonkey" not in self.msg_statut:
                self.msg_statut = f"⚠️ Auto actif — en attente Tampermonkey (port {PORT_SUIVI_ONGLETS})"
                self.coul_statut = "#fde047"
                self._maj_affichage()
            return

        actifs = self._cles_actives()
        manquants = self.taille_lot - len(actifs)
        if manquants <= 0:
            return

        a_ouvrir = []
        dernier_num = None
        for idx, (nom, url) in enumerate(self.liens):
            cle = cle_profil_ou_url(url)
            if cle in self.deja_ouverts or cle in actifs:
                continue
            a_ouvrir.append((idx, nom, url, cle))
            dernier_num = idx
            if len(a_ouvrir) >= manquants:
                break

        if not a_ouvrir:
            if not actifs and "terminé" not in self.msg_statut.lower():
                self.msg_statut = f"🎉 Terminé ! Tous les {len(self.liens)} lien(s) ont été ouverts."
                self.coul_statut = "#86efac"
                self._maj_affichage()
            return

        urls = [u for _, _, u, _ in a_ouvrir]
        ouvrir_lot_chrome(self.chrome_exe, urls)
        self._enregistrer_ouverts(urls)
        if dernier_num is not None:
            self.idx_lot = min(dernier_num // self.taille_lot, self.nb_lots - 1)
        nb_actifs = len(self._cles_actives())
        self.msg_statut = f"⚡ Auto : +{len(a_ouvrir)} ouvert(s) • {nb_actifs}/{self.taille_lot} actifs"
        self.coul_statut = "#86efac"
        print(f"⚡ [AUTO] +{len(a_ouvrir)} nouvel(s) onglet(s) ouvert(s) ({nb_actifs}/{self.taille_lot} actifs) :")
        for idx, nom, url, _ in a_ouvrir:
            print(f"  {idx + 1:>2}. {nom + ' -> ' if nom else ''}{url}")
        self._maj_affichage()

    def _boucle_surveillance(self):
        try:
            maintenant = time.monotonic()
            changement = False

            while not self.queue_events.empty():
                try:
                    kind, tab_id, url = self.queue_events.get_nowait()
                except queue.Empty:
                    break
                self.extension_connectee = True
                if kind == "heartbeat":
                    cle_recue = cle_profil_ou_url(url)
                    if tab_id in self.onglets_actifs:
                        # Garde la clé d'origine du tab (naviguer vers un reel ne "ferme" pas l'artiste)
                        self.onglets_actifs[tab_id]["ts"] = maintenant
                        self.fermetures_en_cours.pop(self.onglets_actifs[tab_id]["cle"], None)
                    elif cle_recue:
                        self.onglets_actifs[tab_id] = {"cle": cle_recue, "url": url, "ts": maintenant}
                        self.en_attente_chargement.pop(cle_recue, None)
                        self.fermetures_en_cours.pop(cle_recue, None)
                        if self.ouvrir_auto and cle_recue in self.cles_liens:
                            self.deja_ouverts.add(cle_recue)
                            self._sauver_etat_memoire()
                        changement = True
                elif kind == "ferme":
                    info = self.onglets_actifs.pop(tab_id, None)
                    cle_fermee = info["cle"] if info else cle_profil_ou_url(url)
                    if cle_fermee and cle_fermee in self.cles_liens:
                        # Vérifie qu'aucun autre onglet ne garde le même artiste ouvert
                        encore = any(v["cle"] == cle_fermee for v in self.onglets_actifs.values())
                        if not encore:
                            self.en_attente_chargement.pop(cle_fermee, None)
                            self.fermetures_en_cours[cle_fermee] = maintenant
                        changement = True

            # Expiration des heartbeats (onglets crashés / fermés sans événement pagehide)
            for tid in [t for t, v in self.onglets_actifs.items() if (maintenant - v["ts"]) > TTL_HEARTBEAT_SEC]:
                self.onglets_actifs.pop(tid, None)
                changement = True

            # Expiration des chargements (uniquement si Tampermonkey est bien connecté)
            if self.extension_connectee:
                for cle in [c for c, v in self.en_attente_chargement.items() if (maintenant - v["ts"]) > GRACE_CHARGEMENT_SEC]:
                    self.en_attente_chargement.pop(cle, None)
                    changement = True

            # Validation des fermetures (après délai F5)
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
            self.pret_auto_ts = time.monotonic() + (1.0 if self.extension_connectee else 0.0)
            self.msg_statut = "🟢 Surveillance AUTO Activée"
            self.coul_statut = "#86efac"
        else:
            self.msg_statut = "🔴 Surveillance AUTO Désactivée (mode manuel)"
            self.coul_statut = "#fca5a5"
        self._afficher_vue_principale()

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

    def _appliquer_taille_lot(self):
        brut = self.var_taille.get().strip()
        if not brut.isdigit() or int(brut) < 1:
            self.var_taille.set(str(self.taille_lot))
            self.msg_statut, self.coul_statut = "⚠️ Taille invalide (minimum 1)", "#fde047"
            self._maj_affichage()
            return
        nouvelle = int(brut)
        if nouvelle == self.taille_lot:
            return
        ancien_debut = self.idx_lot * self.taille_lot
        self.taille_lot = nouvelle
        if self.liens:
            self.nb_lots = math.ceil(len(self.liens) / self.taille_lot)
            self.idx_lot = min(ancien_debut // self.taille_lot, self.nb_lots - 1)
            self.msg_statut, self.coul_statut = f"🔢 Taille cible = {nouvelle} onglet(s)", "#93c5fd"
        self._maj_affichage()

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
        debut, _, lot = self._lot_courant()
        idx = sel[0]
        if 0 <= idx < len(lot):
            nom, url = lot[idx]
            ouvrir_lot_chrome(self.chrome_exe, [url])
            self._enregistrer_ouverts([url])
            self.msg_statut, self.coul_statut = f"✅ Ouvert #{debut + idx + 1} : {raccourcir(nom or url, 28)}", "#86efac"
            self._maj_affichage(conserver_selection=idx)

    def _maj_affichage(self, conserver_selection=None):
        if self.en_selecteur or not hasattr(self, "listbox") or not self.listbox.winfo_exists():
            return
        debut, fin, lot = self._lot_courant()
        self.lbl_fichier.config(text=f"📄 {raccourcir(os.path.basename(self.chemin_fichier), 23)} • {len(self.liens)} lien(s)")
        if self.nb_lots > 0:
            self.lbl_lot.config(text=f"Lot {self.idx_lot + 1}/{self.nb_lots}  •  liens {debut + 1} à {fin} sur {len(self.liens)}")
            self.lbl_nb_lots.config(text=f"/{self.nb_lots}")
            self.var_lot.set(str(self.idx_lot + 1))
        else:
            self.lbl_lot.config(text="Aucun lot")
            self.lbl_nb_lots.config(text="/0")
            self.var_lot.set("0")

        nb_actifs = len(self._cles_actives())
        nb_traites = len(self.deja_ouverts & self.cles_liens)
        tag_ext = "🟢 Tampermonkey OK" if self.extension_connectee else "⏳ Attente Tampermonkey"
        self.lbl_suivi.config(
            text=f"Ouverts : {nb_actifs}/{self.taille_lot}  •  Déjà ouverts : {nb_traites}/{len(self.liens)}  •  {tag_ext}",
            fg="#86efac" if self.extension_connectee else "#fbbf24",
        )
        self.lbl_statut.config(text=raccourcir(self.msg_statut, 62), fg=self.coul_statut)

        self.listbox.delete(0, tk.END)
        for num, (nom, url) in enumerate(lot, start=debut + 1):
            label = f"{num:>2}. {raccourcir(nom, 26)}  —  {raccourcir(url, 32)}" if nom else f"{num:>2}. {raccourcir(url, 56)}"
            self.listbox.insert(tk.END, label)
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
        f_top.pack(fill="x", padx=12, pady=(8, 4))
        self.lbl_fichier = tk.Label(f_top, text="", bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w")
        self.lbl_fichier.pack(side="left", fill="x", expand=True)
        tk.Button(f_top, text="🔄", command=lambda: (self.charger_fichier(self.chemin_fichier, reset_index=False, ouvrir_si_possible=False), self._maj_affichage()), bg="#2563eb", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")
        tk.Button(f_top, text="📂 Changer", command=self._ouvrir_selecteur_fichier, bg="#3f3f46", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 4))

        # Mode onglet + bouton Auto Activé/Désactivé
        f_mode = tk.Frame(self.root, bg="#18181b")
        f_mode.pack(fill="x", padx=12, pady=(0, 5))
        for code_m, label_m, coul_actif in (("reels", "🎬 Reels", "#0f766e"), ("photos", "📸 Photos", "#7c3aed"), ("normal", "🔗 Normal", "#3f3f46")):
            actif = self.mode_onglet == code_m
            tk.Button(f_mode, text=label_m, command=lambda m=code_m: self._changer_mode_onglet(m), bg=coul_actif if actif else "#27272a", fg="white" if actif else "#a1a1aa", relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))

        tk.Button(
            f_mode,
            text="🟢 Activé" if self.ouvrir_auto else "🔴 Désactivé",
            command=self._basculer_auto,
            bg="#16a34a" if self.ouvrir_auto else "#dc2626",
            fg="white", relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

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
        self.btn_rouvrir.pack(side="left", fill="x", expand=True)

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
        tk.Button(f_jump, text="🗑️ Reset mém", command=self._reset_memoire, bg="#991b1b", fg="white", relief="flat", padx=6, pady=1, font=("Segoe UI", 8, "bold")).pack(side="left")

        tk.Button(f_jump, text="OK", command=self._appliquer_taille_lot, bg="#3f3f46", fg="white", relief="flat", padx=5, pady=1, font=("Segoe UI", 8, "bold")).pack(side="right")
        entry_taille = tk.Entry(f_jump, textvariable=self.var_taille, width=3, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 9, "bold"), justify="center")
        entry_taille.pack(side="right", padx=(4, 4), ipady=2)
        entry_taille.bind("<Return>", lambda e: self._appliquer_taille_lot())
        entry_taille.bind("<KP_Enter>", lambda e: self._appliquer_taille_lot())
        tk.Label(f_jump, text="Taille :", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8, "bold")).pack(side="right")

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

    def _ouvrir_selecteur_fichier(self):
        self.en_selecteur = True
        self._vider()
        self.root.title("Choisir un fichier de liens")
        for seq in ("<Right>", "<Left>", "<Return>", "<KP_Enter>", "<Home>", "<End>", "s", "p", "r"):
            self.root.unbind(seq)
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