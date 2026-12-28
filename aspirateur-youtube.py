import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

# ======================= CONFIG =======================
MODE = 1                                                           # 1 = aspirateur + popup Tkinter | 2 = télécharger la liste (console)
HOST = "127.0.0.1"
PORT = 8768                                                        # port libre (8765=recevoir-liens, 8766=aspirateur, 8767=ouvrir-liens)
FICHIER_SORTIE = "aspirateur-youtube.txt"
FICHIER_MEMOIRE = "aspirateur-youtube-memoire.json"

AUTO_TELECHARGER = 0                                               # 0 = manuel (bouton 'Télécharger' ou 'dl') | 1 = direct au clic / Ctrl+C
SURVEILLER_PRESSE_PAPIER = 1                                       # 1 = aspire aussi les liens YouTube copiés avec Ctrl+C | 0 = non
INTERVALLE_CLIP_MS = 250

LARGEUR_POPUP = 460
POSITION_BAS_GAUCHE = 0                                            # 0 = bas-droite | 1 = bas-gauche

# --- Config téléchargement yt-dlp ---
DOSSIER_DESTINATION = r"C:\autres logiciels\blue music\nouveaux"
NOM_FICHIER = ""                                                   # Vide = titre YouTube auto (ou nom personnalisé sans .mp4)
QUALITE_MAX = 720                                                  # 720 (recommandé pour FB) ou 1080
IGNORER_DEJA_TELECHARGES = True                                    # True = saute les IDs déjà téléchargés (dans memoire.json)

# --- Gestion des cookies ---
# "firefox" -> utilise directement les cookies de Firefox
# "fichier" -> utilise uniquement youtube_cookies.txt
# "auto"    -> utilise youtube_cookies.txt s'il existe, sinon Firefox
SOURCE_COOKIES = "firefox"
FICHIER_COOKIES = "youtube_cookies.txt"
NAVIGATEUR_COOKIES = "firefox"                                     # "firefox", "chrome", "edge", "brave" (ou None)
PROFIL_NAVIGATEUR = None                                           # None = profil par défaut
COOKIES_TOUJOURS_ACTIFS = True                                     # True = utilise Firefox dès le 1er essai

# --- Vitesse & Debug ---
FORCER_IPV4 = True                                                 # True = évite le bridage/lenteur IPv6
ACTIVER_ARIA2C = True                                              # True = téléchargement multi-connexions si aria2c est installé
DEBUG_YTDLP = False                                                # Passer à True pour voir les logs [debug]
# ======================================================

DOSSIER_SCRIPT = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
CHEMIN_SORTIE = FICHIER_SORTIE if os.path.isabs(FICHIER_SORTIE) else os.path.join(DOSSIER_SCRIPT, FICHIER_SORTIE)
CHEMIN_MEMOIRE = FICHIER_MEMOIRE if os.path.isabs(FICHIER_MEMOIRE) else os.path.join(DOSSIER_SCRIPT, FICHIER_MEMOIRE)
NOM_FICHIER = NOM_FICHIER.strip()

ID_YT_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
URL_RE = re.compile(r"https?://[^\s<>\"']+")
INVISIBLES_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_lock_etat = threading.Lock()
_lock_dl = threading.Lock()
_event_dl = threading.Event()
_stop_event = threading.Event()
_echecs_session = set()

# --- Presse-papier Win32 (64-bit safe) ---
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


def nettoyer_chaine(texte):
    if not texte:
        return ""
    return INVISIBLES_RE.sub("", str(texte)).strip()


def raccourcir(texte, max_len=55):
    s = " ".join(nettoyer_chaine(texte).split())
    return (s[:max_len - 3] + "...") if len(s) > max_len else s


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
                                return nettoyer_chaine(ctypes.wstring_at(p))
                            finally:
                                _kernel32.GlobalUnlock(h)
                if _user32.IsClipboardFormatAvailable(1):
                    h = _user32.GetClipboardData(1)
                    if h:
                        p = _kernel32.GlobalLock(h)
                        if p:
                            try:
                                return nettoyer_chaine(ctypes.string_at(p).decode("mbcs", errors="replace"))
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
            return nettoyer_chaine(root.clipboard_get())
        except Exception:
            pass
    return None


def infos_url_youtube(url):
    """Retourne (video_id, url_canonique) ou (None, None) si ce n'est pas un lien vidéo/Shorts YouTube."""
    u = nettoyer_chaine(url)
    if not u:
        return None, None
    try:
        parsed = urlparse(u)
    except ValueError:
        return None, None

    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]

    path = (parsed.path or "").rstrip("/")
    parts = [p for p in path.split("/") if p]

    if host == "youtu.be" and parts and ID_YT_RE.match(parts[0]):
        vid = parts[0]
        return vid, f"https://www.youtube.com/watch?v={vid}"

    if host in ("youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"):
        if path.lower() == "/watch":
            qs = parse_qs(parsed.query)
            v_list = qs.get("v") or []
            if v_list and ID_YT_RE.match(v_list[0]):
                vid = v_list[0]
                return vid, f"https://www.youtube.com/watch?v={vid}"
        if len(parts) >= 2 and parts[0].lower() == "shorts" and ID_YT_RE.match(parts[1]):
            vid = parts[1]
            return vid, f"https://www.youtube.com/shorts/{vid}"
        if len(parts) >= 2 and parts[0].lower() in ("live", "embed", "v") and ID_YT_RE.match(parts[1]):
            vid = parts[1]
            return vid, f"https://www.youtube.com/watch?v={vid}"

    return None, None


def extraire_urls_youtube_texte(texte):
    """Extrait les liens vidéo/Shorts YouTube présents dans un texte copié (Ctrl+C)."""
    t = nettoyer_chaine(texte)
    if not t:
        return []
    trouves, vus = [], set()
    for m in URL_RE.findall(t):
        u = m.rstrip(".,;)")
        vid, url_c = infos_url_youtube(u)
        if vid and vid not in vus:
            vus.add(vid)
            trouves.append((vid, url_c))
    return trouves


def ecrire_atomique(chemin, contenu_texte):
    dossier = os.path.dirname(os.path.abspath(chemin))
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    tmp = chemin + ".tmp"
    with open(tmp, "wb") as f:
        f.write(contenu_texte.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


def charger_memoire_brut():
    if not os.path.isfile(CHEMIN_MEMOIRE):
        return {"historique": [], "telecharges": []}
    try:
        with open(CHEMIN_MEMOIRE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"historique": [], "telecharges": []}
        hist = data.get("historique")
        tels = data.get("telecharges")
        return {
            "historique": hist if isinstance(hist, list) else [],
            "telecharges": [str(x) for x in tels] if isinstance(tels, list) else [],
        }
    except Exception:
        return {"historique": [], "telecharges": []}


def sauver_memoire(mem):
    ecrire_atomique(CHEMIN_MEMOIRE, json.dumps(mem, ensure_ascii=False, indent=2) + "\n")


def lire_urls_fichier():
    """Lit aspirateur-youtube.txt et retourne [(vid, url_canonique), ...] sans doublons."""
    liens, vus = [], set()
    if not os.path.isfile(CHEMIN_SORTIE):
        return liens
    try:
        with open(CHEMIN_SORTIE, "r", encoding="utf-8-sig", errors="replace") as f:
            for raw in f:
                vid, url_c = infos_url_youtube(raw)
                if vid and vid not in vus:
                    vus.add(vid)
                    liens.append((vid, url_c))
    except OSError:
        pass
    return liens


def sauver_urls_fichier(historique):
    lignes = [item["url"] for item in historique if item.get("url")]
    contenu = ("\n".join(lignes) + "\n") if lignes else ""
    ecrire_atomique(CHEMIN_SORTIE, contenu)


def synchroniser_etat():
    """Synchronise aspirateur-youtube-memoire.json avec aspirateur-youtube.txt (source de vérité)."""
    mem = charger_memoire_brut()
    liens_fic = lire_urls_fichier()
    map_fic = {vid: url for vid, url in liens_fic}

    nouvel_hist = []
    ids_hist = set()
    for item in mem["historique"]:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "").strip()
        if not vid:
            vid, _ = infos_url_youtube(item.get("url", ""))
        if vid and vid in map_fic and vid not in ids_hist:
            ids_hist.add(vid)
            nouvel_hist.append({
                "id": vid,
                "url": map_fic[vid],
                "titre": nettoyer_chaine(item.get("titre", "")),
                "date": str(item.get("date") or ""),
            })

    modifie = len(nouvel_hist) != len(mem["historique"])
    for vid, url in liens_fic:
        if vid not in ids_hist:
            ids_hist.add(vid)
            nouvel_hist.append({
                "id": vid,
                "url": url,
                "titre": "",
                "date": "",
            })
            modifie = True

    mem["historique"] = nouvel_hist
    if modifie and (os.path.isfile(CHEMIN_MEMOIRE) or nouvel_hist):
        sauver_memoire(mem)
    return mem


def compter_en_attente_dl(mem=None, exclure_echecs=False):
    if mem is None:
        mem = synchroniser_etat()
    deja_dl = set(mem.get("telecharges", []))
    total = 0
    for it in mem["historique"]:
        vid = it["id"]
        if IGNORER_DEJA_TELECHARGES and vid in deja_dl:
            continue
        if exclure_echecs and vid in _echecs_session:
            continue
        total += 1
    return total


def ajouter_lien_yt(url_brute, titre="", ouvert_force=False, depuis_copie=False):
    vid, url_c = infos_url_youtube(url_brute)
    if not vid:
        return {"ok": False, "erreur": "Lien YouTube invalide"}

    titre_propre = " ".join(nettoyer_chaine(titre).split())
    with _lock_etat:
        mem = synchroniser_etat()
        for item in mem["historique"]:
            if item["id"] == vid:
                if titre_propre and not item.get("titre"):
                    item["titre"] = titre_propre
                    sauver_memoire(mem)
                return {
                    "ok": True,
                    "ajoute": False,
                    "raison": "doublon",
                    "id": vid,
                    "url": item["url"],
                    "titre": item.get("titre") or titre_propre,
                    "total": len(mem["historique"]),
                    "dernier": mem["historique"][-1] if mem["historique"] else None,
                }

        entree = {
            "id": vid,
            "url": url_c,
            "titre": titre_propre,
            "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        mem["historique"].append(entree)
        sauver_urls_fichier(mem["historique"])
        sauver_memoire(mem)
        total = len(mem["historique"])

    tag = " (CTRL+C)" if depuis_copie else (" (OUVERTURE FORCÉE)" if ouvert_force else "")
    label = f"{raccourcir(titre_propre, 45)} -> {url_c}" if titre_propre else url_c
    print(f"✅ [#{total}]{tag} {label}")

    return {
        "ok": True,
        "ajoute": True,
        "raison": "ok",
        "id": vid,
        "url": url_c,
        "titre": titre_propre,
        "total": total,
        "dernier": entree,
    }


def supprimer_dernier_lien():
    with _lock_etat:
        mem = synchroniser_etat()
        if not mem["historique"]:
            return {
                "ok": True,
                "supprime": False,
                "total": 0,
                "dernier": None,
                "message": "Aucun lien à supprimer",
            }

        retire = mem["historique"].pop()
        sauver_urls_fichier(mem["historique"])
        sauver_memoire(mem)
        total = len(mem["historique"])
        dernier = mem["historique"][-1] if mem["historique"] else None

    label = f"{raccourcir(retire.get('titre') or '', 40)} -> {retire['url']}" if retire.get("titre") else retire["url"]
    print(f"🗑️ [SUPPRIMÉ] {label} (reste {total})")
    return {
        "ok": True,
        "supprime": True,
        "retire": retire,
        "total": total,
        "dernier": dernier,
    }


# ======================= PARTIE TÉLÉCHARGEMENT yt-dlp =======================

def trouver_ffmpeg():
    chemin = shutil.which("ffmpeg")
    if chemin:
        return chemin
    local_ffmpeg = os.path.join(DOSSIER_SCRIPT, "ffmpeg.exe")
    if os.path.isfile(local_ffmpeg):
        return local_ffmpeg
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            shutil.copy2(exe, local_ffmpeg)
            return local_ffmpeg
    except Exception:
        pass
    return None


def trouver_fichier_cookies():
    candidats = [
        FICHIER_COOKIES if os.path.isabs(FICHIER_COOKIES) else os.path.join(DOSSIER_SCRIPT, FICHIER_COOKIES),
        os.path.abspath(FICHIER_COOKIES),
    ]
    for chemin in candidats:
        if os.path.isfile(chemin):
            return chemin
    return None


def verifier_version_node(chemin_node):
    try:
        res = subprocess.run([chemin_node, "-v"], capture_output=True, text=True, timeout=5)
        ver = res.stdout.strip().lstrip("v")
        return ver, int(ver.split(".")[0]) >= 20
    except Exception:
        return None, False


def trouver_deno():
    try:
        import deno
        deno_bin = deno.find_deno_bin()
        if deno_bin and os.path.isfile(deno_bin):
            return deno_bin
    except Exception:
        pass
    chemin = shutil.which("deno")
    if chemin:
        return chemin
    candidats_deno = [
        os.path.join(os.path.dirname(sys.executable), "deno.exe"),
        os.path.join(os.path.dirname(sys.executable), "Scripts", "deno.exe"),
        os.path.expanduser(r"~\.deno\bin\deno.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "deno.exe"),
    ]
    for c in candidats_deno:
        if c and os.path.isfile(c):
            return c
    return None


def trouver_aria2c():
    chemin = shutil.which("aria2c")
    if chemin:
        return chemin
    candidats = [
        os.path.join(DOSSIER_SCRIPT, "aria2c.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "aria2c.exe"),
    ]
    for c in candidats:
        if c and os.path.isfile(c):
            dossier = os.path.dirname(c)
            os.environ["PATH"] = dossier + os.pathsep + os.environ.get("PATH", "")
            return c
    return None


def detecter_js_runtimes():
    runtimes = {}
    deno_exe = trouver_deno()
    if deno_exe:
        runtimes["deno"] = {"path": deno_exe}
    for nom in ("node", "bun", "quickjs"):
        chemin = shutil.which(nom)
        if not chemin:
            continue
        if nom == "node":
            ver, ok = verifier_version_node(chemin)
            if not ok:
                print(f"⚠️ Node détecté ({chemin}, v{ver or '?'}) mais yt-dlp exige Node >= 20 : ignoré.")
                continue
        runtimes[nom] = {"path": chemin}
    return runtimes


def telecharger_un_lien(url, options):
    with yt_dlp.YoutubeDL(options) as ydl:
        infos = ydl.extract_info(url, download=True)
        chemin_final = None
        if infos:
            req_dl = infos.get("requested_downloads") or []
            if req_dl and req_dl[0].get("filepath"):
                chemin_final = req_dl[0]["filepath"]
            elif infos.get("filepath"):
                chemin_final = infos["filepath"]
            elif infos.get("_filename"):
                chemin_final = infos["_filename"]
            else:
                chemin_final = ydl.prepare_filename(infos)
                if options.get("merge_output_format") == "mp4":
                    base, _ = os.path.splitext(chemin_final)
                    if os.path.isfile(base + ".mp4"):
                        chemin_final = base + ".mp4"
        return infos, chemin_final


def ajouter_cookies(options):
    opts = dict(options)
    chemin_cookies = trouver_fichier_cookies()
    if SOURCE_COOKIES in ("auto", "fichier") and chemin_cookies:
        print(f"🔐 Utilisation du fichier cookies : '{chemin_cookies}'")
        opts["cookiefile"] = chemin_cookies
        return opts
    if SOURCE_COOKIES == "fichier":
        print(f"⚠️ Fichier '{FICHIER_COOKIES}' introuvable dans : {DOSSIER_SCRIPT}")
        return None
    navigateur = "firefox" if SOURCE_COOKIES == "firefox" else NAVIGATEUR_COOKIES
    if navigateur:
        print(f"🔐 Utilisation des cookies du navigateur : '{navigateur}'")
        opts["cookiesfrombrowser"] = (navigateur, PROFIL_NAVIGATEUR, None, None)
        return opts
    return None


def telecharger_liste(depuis_auto=False, on_event=None):
    def notifier(type_evt, **data):
        if on_event:
            on_event(type_evt, data)

    if yt_dlp is None:
        msg = "❌ 'yt-dlp' n'est pas installé."
        print(msg)
        print('👉 Tape : python -m pip install -U "yt-dlp[default]" deno')
        notifier("dl_msg", msg=msg, coul="#fca5a5")
        if not depuis_auto:
            sys.exit(1)
        return

    if not _lock_dl.acquire(blocking=False):
        notifier("dl_msg", msg="ℹ️ Téléchargement déjà en cours...", coul="#fde047")
        return

    try:
        os.makedirs(DOSSIER_DESTINATION, exist_ok=True)
        with _lock_etat:
            mem = synchroniser_etat()
            deja_dl = set(mem.get("telecharges", []))
            a_telecharger = [
                dict(it) for it in mem["historique"]
                if not (IGNORER_DEJA_TELECHARGES and it["id"] in deja_dl)
                and not (depuis_auto and it["id"] in _echecs_session)
            ]

        if not a_telecharger:
            if not depuis_auto:
                print(f"ℹ️ Aucune nouvelle vidéo à télécharger dans '{os.path.basename(CHEMIN_SORTIE)}'.")
                notifier("dl_msg", msg="ℹ️ Aucune nouvelle vidéo à télécharger", coul="#fde047")
            return

        notifier("dl_debut", total=len(a_telecharger))
        ffmpeg_exe = trouver_ffmpeg()
        js_runtimes = detecter_js_runtimes()
        aria2c_exe = trouver_aria2c() if ACTIVER_ARIA2C else None

        if ffmpeg_exe:
            print(f"🎬 ffmpeg prêt : {ffmpeg_exe}")
            format_yt = (
                f"bestvideo[height<={QUALITE_MAX}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                f"bestvideo[height<={QUALITE_MAX}]+bestaudio/"
                f"best[height<={QUALITE_MAX}]/bv*+ba/b"
            )
        else:
            print("ℹ️ 'ffmpeg' non détecté : téléchargement en MP4 direct.")
            format_yt = f"best[height<={QUALITE_MAX}][ext=mp4]/best[ext=mp4]/best/b"

        if js_runtimes:
            details = ", ".join(f"{k} ({v['path']})" for k, v in js_runtimes.items())
            print(f"⚙️ Runtime(s) JS actif(s) : {details}")
        else:
            print("⚠️ Aucun runtime JS compatible détecté (Deno ou Node >= 20 requis).")
        if aria2c_exe:
            print(f"⚡ Accélérateur aria2c actif : {aria2c_exe}")
        if FORCER_IPV4:
            print("🌐 Mode IPv4 forcé (0.0.0.0)")

        modele_nom = f"{NOM_FICHIER}.%(ext)s" if NOM_FICHIER else "%(title)s.%(ext)s"
        ydl_opts = {
            "outtmpl": os.path.join(DOSSIER_DESTINATION, modele_nom),
            "windowsfilenames": True,
            "format": format_yt,
            "noplaylist": True,
            "overwrites": True,
            "quiet": False,
            "no_warnings": False,
            "remote_components": ["ejs:github"],
        }
        if FORCER_IPV4:
            ydl_opts["source_address"] = "0.0.0.0"
        if DEBUG_YTDLP:
            ydl_opts["verbose"] = True
        if js_runtimes:
            ydl_opts["js_runtimes"] = js_runtimes
        if aria2c_exe:
            ydl_opts["external_downloader"] = {"default": "aria2c"}
            ydl_opts["external_downloader_args"] = {"aria2c": ["-x", "8", "-s", "8", "-k", "1M", "--disable-ipv6=true"]}
        if ffmpeg_exe:
            ydl_opts["ffmpeg_location"] = os.path.dirname(ffmpeg_exe)
            ydl_opts["merge_output_format"] = "mp4"

        opts_base = dict(ydl_opts)
        cookies_actifs = False
        if COOKIES_TOUJOURS_ACTIFS:
            opts_auth = ajouter_cookies(opts_base)
            if opts_auth:
                opts_base = opts_auth
                cookies_actifs = True

        print(f"\n⏳ {len(a_telecharger)} vidéo(s) à télécharger vers : {DOSSIER_DESTINATION}\n")
        ok_count = 0
        for idx, it in enumerate(a_telecharger, start=1):
            if _stop_event.is_set():
                break
            url = it["url"]
            vid = it["id"]
            label_item = it.get("titre") or url
            notifier("dl_item", id=vid, titre=label_item, idx=idx, total=len(a_telecharger))
            print(f"\n=== [{idx}/{len(a_telecharger)}] {label_item} ===")
            print(f"🔗 {url}")
            opts_actuelles = dict(opts_base)
            try:
                try:
                    infos, chemin_final = telecharger_un_lien(url, opts_actuelles)
                except Exception as e:
                    msg = str(e).lower()
                    indice_auth_ou_format = any(
                        mot in msg for mot in (
                            "confirm your age", "sign in", "cookies", "inappropriate",
                            "age-restricted", "not a bot", "requested format is not available",
                        )
                    )
                    if not cookies_actifs and indice_auth_ou_format:
                        opts_auth = ajouter_cookies(opts_actuelles)
                        if not opts_auth:
                            raise
                        opts_actuelles = opts_auth
                        try:
                            infos, chemin_final = telecharger_un_lien(url, opts_actuelles)
                        except Exception as e2:
                            if "requested format is not available" not in str(e2).lower():
                                raise
                            opts_secours = dict(opts_actuelles)
                            opts_secours["format"] = "bv*+ba/b" if ffmpeg_exe else "b/best"
                            infos, chemin_final = telecharger_un_lien(url, opts_secours)
                    elif "requested format is not available" in msg:
                        opts_secours = dict(opts_actuelles)
                        opts_secours["format"] = "bv*+ba/b" if ffmpeg_exe else "b/best"
                        infos, chemin_final = telecharger_un_lien(url, opts_secours)
                    else:
                        raise

                titre = infos.get("title", "Inconnu") if infos else "Inconnu"
                duree = infos.get("duration") or 0
                mins, secs = divmod(int(duree), 60)
                if chemin_final and not os.path.isfile(chemin_final):
                    base, _ = os.path.splitext(chemin_final)
                    if os.path.isfile(base + ".mp4"):
                        chemin_final = base + ".mp4"
                if chemin_final and os.path.isfile(chemin_final):
                    taille_mo = os.path.getsize(chemin_final) / (1024 * 1024)
                    print(f"✅ SUCCÈS ! ({titre} — {mins}m{secs:02d}s) | {os.path.basename(chemin_final)} ({taille_mo:.2f} Mo)")
                else:
                    print(f"✅ SUCCÈS ! ({titre} — {mins}m{secs:02d}s)")

                with _lock_etat:
                    mem_act = synchroniser_etat()
                    deja_dl_act = set(mem_act.get("telecharges", []))
                    if vid not in deja_dl_act:
                        deja_dl_act.add(vid)
                        mem_act["telecharges"] = sorted(deja_dl_act)
                        sauver_memoire(mem_act)
                    if titre and titre != "Inconnu":
                        for ent in mem_act["historique"]:
                            if ent["id"] == vid and not ent.get("titre"):
                                ent["titre"] = titre
                                sauver_memoire(mem_act)
                                break
                _echecs_session.discard(vid)
                ok_count += 1
                notifier("dl_ok", id=vid, titre=titre)
            except Exception as e:
                _echecs_session.add(vid)
                print(f"❌ Erreur sur {url} : {e}")
                notifier("dl_err", id=vid, titre=label_item, err=str(e))

        print(f"\n🏁 Terminé : {ok_count}/{len(a_telecharger)} vidéo(s) téléchargée(s).")
        notifier("dl_fin", ok=ok_count, total=len(a_telecharger))
    finally:
        _lock_dl.release()


# ======================= INTERFACE TKINTER =======================

class AspirateurYouTubeApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Aspirateur YouTube — Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.aspiration_active = True
        self.auto_dl = (AUTO_TELECHARGER == 1)
        self.dl_en_cours = False
        self.vid_en_cours = ""
        self.items_affiches = []

        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self.dernier_clip = lire_presse_papier(self.root) or ""
        self.dernier_clip_ts = 0.0
        self._essais_vide = 0

        self.ui_queue = queue.Queue()
        self.http_server = None
        self.msg_statut = "⏳ En attente de clic ou Ctrl+C sur YouTube..."
        self.coul_statut = "#d4d4d8"

        self._construire_ui()
        self._demarrer_serveur()
        self._demarrer_worker_dl()
        self._rafraichir_liste()

        if self.auto_dl and yt_dlp is None:
            self.msg_statut = "⚠️ 'yt-dlp' non installé (Auto-téléchargement indisponible)"
            self.coul_statut = "#fde047"
            self._maj_statut()
        elif self.auto_dl:
            _event_dl.set()

        print(f"📡 Aspirateur YouTube (Tkinter) ACTIF sur http://{HOST}:{PORT}")
        print(f"📄 Liens   : {os.path.abspath(CHEMIN_SORTIE)}")
        print(f"🧠 Mémoire : {os.path.abspath(CHEMIN_MEMOIRE)}")
        print(f"📋 Ctrl+C  : {'ON (liens YouTube uniquement)' if SURVEILLER_PRESSE_PAPIER == 1 else 'OFF'}")
        print(f"⬇️ Auto-téléchargement : {'ON (direct au clic / Ctrl+C)' if self.auto_dl else 'OFF (manuel)'}")

        self.root.protocol("WM_DELETE_WINDOW", self._quitter)
        self.root.after(200, self._boucle_ui)
        if SURVEILLER_PRESSE_PAPIER == 1:
            self.root.after(INTERVALLE_CLIP_MS, self._boucle_clipboard)

    def _placer_fenetre(self):
        self.root.update_idletasks()
        w = LARGEUR_POPUP
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(260, sh - 120))
        x = 20 if POSITION_BAS_GAUCHE == 1 else max(10, sw - w - 25)
        self.root.geometry(f"{w}x{h}+{x}+{max(10, sh - h - 90)}")

    def _construire_ui(self):
        f_top = tk.Frame(self.root, bg="#18181b")
        f_top.pack(fill="x", padx=12, pady=(8, 4))
        self.lbl_fichier = tk.Label(f_top, text="", bg="#18181b", fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w")
        self.lbl_fichier.pack(side="left", fill="x", expand=True)
        tk.Button(f_top, text="🔄", command=self._rafraichir_liste, bg="#2563eb", fg="white", relief="flat", padx=7, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_stat = tk.Frame(self.root, bg="#27272a", padx=8, pady=6)
        f_stat.pack(fill="x", padx=12, pady=(0, 4))
        self.lbl_compteur = tk.Label(f_stat, text="", bg="#27272a", fg="#fde047", font=("Segoe UI", 10, "bold"), anchor="w")
        self.lbl_compteur.pack(fill="x")
        self.lbl_statut = tk.Label(f_stat, text=self.msg_statut, bg="#27272a", fg=self.coul_statut, font=("Segoe UI", 8, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 42, justify="left")
        self.lbl_statut.pack(fill="x", pady=(2, 0))

        f_list = tk.Frame(self.root, bg="#18181b")
        f_list.pack(fill="x", padx=12, pady=(0, 4))
        scroll = tk.Scrollbar(f_list, orient="vertical")
        self.listbox = tk.Listbox(
            f_list,
            bg="#202024",
            fg="#f4f4f5",
            selectbackground="#2563eb",
            font=("Segoe UI", 9),
            relief="flat",
            height=9,
            activestyle="none",
            yscrollcommand=scroll.set,
        )
        scroll.config(command=self.listbox.yview)
        self.listbox.pack(side="left", fill="x", expand=True)
        scroll.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", self._ouvrir_selection)

        f_act = tk.Frame(self.root, bg="#18181b")
        f_act.pack(fill="x", padx=12, pady=(0, 4))
        self.btn_dl = tk.Button(f_act, text="⬇️ Télécharger", command=self._lancer_dl_manuel, bg="#2563eb", fg="white", relief="flat", padx=8, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_dl.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_suppr = tk.Button(f_act, text="↩ Suppr dernier", command=self._cliquer_supprimer_dernier, bg="#991b1b", fg="white", relief="flat", padx=8, pady=5, font=("Segoe UI", 9, "bold"))
        self.btn_suppr.pack(side="left", padx=(0, 4))
        tk.Button(f_act, text="📁 Nouveaux", command=self._ouvrir_dossier_dl, bg="#3f3f46", fg="white", relief="flat", padx=8, pady=5, font=("Segoe UI", 8, "bold")).pack(side="right")

        f_bot = tk.Frame(self.root, bg="#18181b")
        f_bot.pack(fill="x", padx=12, pady=(0, 9))
        self.btn_auto_dl = tk.Button(f_bot, text="", command=self._basculer_auto_dl, relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_auto_dl.pack(side="left", padx=(0, 4))
        self.btn_asp = tk.Button(f_bot, text="", command=self._basculer_aspiration, relief="flat", padx=8, pady=3, font=("Segoe UI", 8, "bold"))
        self.btn_asp.pack(side="right")

        self._maj_boutons()
        self._placer_fenetre()

    def _on_dl_event(self, type_evt, data):
        self.ui_queue.put((type_evt, data))

    def _demarrer_worker_dl(self):
        def worker():
            while not _stop_event.is_set():
                _event_dl.wait(timeout=1.0)
                _event_dl.clear()
                if _stop_event.is_set():
                    break
                if self.auto_dl:
                    with _lock_etat:
                        nb = compter_en_attente_dl(exclure_echecs=True)
                    if nb > 0:
                        telecharger_liste(depuis_auto=True, on_event=self._on_dl_event)

        threading.Thread(target=worker, daemon=True).start()

    def _demarrer_serveur(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            def _repondre_json(self, code, payload):
                try:
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return

            def do_OPTIONS(self):
                self._repondre_json(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/statut") or self.path.startswith("/ping"):
                    with _lock_etat:
                        m = synchroniser_etat()
                        en_att = compter_en_attente_dl(m)
                    self._repondre_json(200, {
                        "ok": True,
                        "actif": app.aspiration_active,
                        "total": len(m["historique"]),
                        "en_attente_dl": en_att,
                        "auto_telecharger": 1 if app.auto_dl else 0,
                        "fichier": os.path.basename(CHEMIN_SORTIE),
                        "memoire": os.path.basename(CHEMIN_MEMOIRE),
                        "dernier": m["historique"][-1] if m["historique"] else None,
                    })
                    return
                self._repondre_json(404, {"ok": False})

            def do_POST(self):
                if self.path.startswith("/ajouter"):
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                        data = json.loads(self.rfile.read(length).decode("utf-8", errors="replace") or "{}")
                    except Exception:
                        self._repondre_json(400, {"ok": False, "erreur": "JSON invalide"})
                        return
                    if not app.aspiration_active:
                        with _lock_etat:
                            m = synchroniser_etat()
                        self._repondre_json(200, {"ok": True, "ajoute": False, "raison": "pause", "total": len(m["historique"])})
                        return
                    res = ajouter_lien_yt(
                        url_brute=data.get("url") or "",
                        titre=data.get("titre") or "",
                        ouvert_force=bool(data.get("ouvert_force", False)),
                    )
                    if res.get("ok"):
                        app.ui_queue.put(("ajout", {**res, "ouvert_force": bool(data.get("ouvert_force", False)), "depuis_copie": False}))
                        if res.get("ajoute") and app.auto_dl:
                            _event_dl.set()
                    self._repondre_json(200 if res.get("ok") else 400, res)
                    return

                if self.path.startswith("/supprimer_dernier"):
                    res = supprimer_dernier_lien()
                    app.ui_queue.put(("suppr", res))
                    self._repondre_json(200, res)
                    return

                self._repondre_json(404, {"ok": False})

            def log_message(self, *args):
                return

        try:
            self.http_server = ThreadingHTTPServer((HOST, PORT), Handler)
            threading.Thread(target=self.http_server.serve_forever, daemon=True).start()
        except OSError as e:
            self.http_server = None
            self.msg_statut = f"❌ Port {PORT} occupé ({e})"
            self.coul_statut = "#fca5a5"
            print(self.msg_statut)

    def _boucle_clipboard(self):
        try:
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
                        now = time.monotonic()
                        if texte and (texte != self.dernier_clip or (now - self.dernier_clip_ts) >= 0.8):
                            self.dernier_clip = texte
                            self.dernier_clip_ts = now
                            urls_yt = extraire_urls_youtube_texte(texte)
                            for _, url_c in urls_yt:
                                res = ajouter_lien_yt(url_brute=url_c, titre="", ouvert_force=False, depuis_copie=True)
                                if res.get("ok"):
                                    self.ui_queue.put(("ajout", {**res, "ouvert_force": False, "depuis_copie": True}))
                                    if res.get("ajoute") and self.auto_dl:
                                        _event_dl.set()
        except Exception as e:
            print(f"⚠️ Erreur presse-papier : {e}")
        finally:
            self.root.after(INTERVALLE_CLIP_MS, self._boucle_clipboard)

    def _maj_statut(self):
        self.lbl_statut.config(text=raccourcir(self.msg_statut, 90), fg=self.coul_statut)

    def _maj_boutons(self, nb_att=None):
        if nb_att is None:
            with _lock_etat:
                nb_att = compter_en_attente_dl()
        if self.dl_en_cours:
            self.btn_dl.config(text="⏳ Téléchargement...", bg="#0369a1", state="disabled")
        else:
            txt_dl = f"⬇️ Télécharger ({nb_att})" if nb_att > 0 else "⬇️ Télécharger"
            self.btn_dl.config(text=txt_dl, bg="#2563eb" if nb_att > 0 else "#3f3f46", state="normal" if nb_att > 0 else "disabled")
        self.btn_auto_dl.config(
            text="⚡ Auto-téléchargement : ON" if self.auto_dl else "⚡ Auto-téléchargement : OFF",
            bg="#0f766e" if self.auto_dl else "#52525b",
            fg="white",
        )
        self.btn_asp.config(
            text="🟢 Aspirateur : ON" if self.aspiration_active else "🔴 Aspirateur : OFF",
            bg="#16a34a" if self.aspiration_active else "#dc2626",
            fg="white",
        )

    def _rafraichir_liste(self):
        with _lock_etat:
            mem = synchroniser_etat()
            hist = list(mem["historique"])
            deja_dl = set(mem.get("telecharges", []))

        total = len(hist)
        nb_dl = sum(1 for it in hist if it["id"] in deja_dl)
        nb_att = sum(1 for it in hist if not (IGNORER_DEJA_TELECHARGES and it["id"] in deja_dl))

        self.lbl_fichier.config(text=f"📄 {os.path.basename(CHEMIN_SORTIE)} • port {PORT}")
        self.lbl_compteur.config(text=f"{total} lien(s)  •  {nb_dl} téléchargé(s)  •  {nb_att} en attente")

        self.items_affiches = list(reversed(hist))
        self.listbox.delete(0, tk.END)
        if not self.items_affiches:
            self.listbox.insert(tk.END, "  (Aucun lien aspiré pour l'instant)")
        else:
            for idx, it in enumerate(self.items_affiches):
                num = total - idx
                vid = it["id"]
                if vid == self.vid_en_cours and self.dl_en_cours:
                    ico = "⬇️"
                elif vid in deja_dl:
                    ico = "✅"
                elif vid in _echecs_session:
                    ico = "❌"
                else:
                    ico = "⏳"
                nom = raccourcir(it.get("titre") or it["url"], 44)
                self.listbox.insert(tk.END, f"{ico} {num:>2}. {nom}")

        self.btn_suppr.config(state="normal" if total > 0 else "disabled")
        self._maj_boutons(nb_att=nb_att)
        self._maj_statut()
        self._placer_fenetre()

    def _basculer_auto_dl(self):
        self.auto_dl = not self.auto_dl
        if self.auto_dl:
            if yt_dlp is None:
                self.auto_dl = False
                self.msg_statut, self.coul_statut = "❌ 'yt-dlp' absent — impossible d'activer Auto-téléchargement", "#fca5a5"
            else:
                self.msg_statut, self.coul_statut = "⚡ Auto-téléchargement ACTIVÉ (direct au clic / Ctrl+C)", "#86efac"
                _event_dl.set()
        else:
            self.msg_statut, self.coul_statut = "⏸️ Auto-téléchargement DÉSACTIVÉ (mode manuel)", "#fde047"
        self._maj_boutons()
        self._maj_statut()

    def _basculer_aspiration(self):
        self.aspiration_active = not self.aspiration_active
        self.dernier_seq = _user32.GetClipboardSequenceNumber()
        self._essais_vide = 0
        self.msg_statut = "🟢 Aspirateur ACTIVÉ" if self.aspiration_active else "🔴 Aspirateur en PAUSE (clics & Ctrl+C ignorés)"
        self.coul_statut = "#86efac" if self.aspiration_active else "#fca5a5"
        self._maj_boutons()
        self._maj_statut()

    def _lancer_dl_manuel(self):
        if self.dl_en_cours:
            self.msg_statut, self.coul_statut = "ℹ️ Téléchargement déjà en cours...", "#fde047"
            self._maj_statut()
            return
        if yt_dlp is None:
            self.msg_statut, self.coul_statut = "❌ 'yt-dlp' non installé", "#fca5a5"
            self._maj_statut()
            return
        _echecs_session.clear()
        threading.Thread(target=telecharger_liste, kwargs={"depuis_auto": False, "on_event": self._on_dl_event}, daemon=True).start()

    def _cliquer_supprimer_dernier(self):
        res = supprimer_dernier_lien()
        if res.get("supprime") and res.get("retire"):
            nom = raccourcir(res["retire"].get("titre") or res["retire"]["url"], 40)
            self.msg_statut, self.coul_statut = f"🗑️ Supprimé : {nom}", "#fca5a5"
        else:
            self.msg_statut, self.coul_statut = "ℹ️ Aucun lien à supprimer", "#fde047"
        self._rafraichir_liste()

    def _ouvrir_selection(self, _=None):
        sel = self.listbox.curselection()
        if not sel or not self.items_affiches:
            return
        idx = sel[0]
        if 0 <= idx < len(self.items_affiches):
            webbrowser.open(self.items_affiches[idx]["url"])

    def _ouvrir_dossier_dl(self):
        try:
            os.makedirs(DOSSIER_DESTINATION, exist_ok=True)
            os.startfile(DOSSIER_DESTINATION)
        except Exception as e:
            self.msg_statut, self.coul_statut = f"❌ Erreur dossier : {e}", "#fca5a5"
            self._maj_statut()

    def _boucle_ui(self):
        try:
            changement = False
            while not self.ui_queue.empty():
                try:
                    kind, data = self.ui_queue.get_nowait()
                except queue.Empty:
                    break
                changement = True
                if kind == "ajout":
                    nom = raccourcir(data.get("titre") or data.get("url", ""), 42)
                    if data.get("ajoute"):
                        if data.get("depuis_copie"):
                            pref = "📋 "
                        elif data.get("ouvert_force"):
                            pref = "✅ (Ouvert) "
                        else:
                            pref = "✅ "
                        self.msg_statut, self.coul_statut = f"{pref}#{data['total']} : {nom}", "#86efac"
                    else:
                        self.msg_statut, self.coul_statut = f"⚠️ Déjà aspiré : {nom}", "#fde047"
                elif kind == "suppr":
                    if data.get("supprime") and data.get("retire"):
                        nom = raccourcir(data["retire"].get("titre") or data["retire"]["url"], 40)
                        self.msg_statut, self.coul_statut = f"🗑️ Supprimé : {nom}", "#fca5a5"
                    else:
                        self.msg_statut, self.coul_statut = "ℹ️ Aucun lien à supprimer", "#fde047"
                elif kind == "dl_debut":
                    self.dl_en_cours = True
                    self.msg_statut, self.coul_statut = f"⬇️ Démarrage ({data['total']} vidéo(s))...", "#93c5fd"
                elif kind == "dl_item":
                    self.dl_en_cours = True
                    self.vid_en_cours = data.get("id", "")
                    self.msg_statut, self.coul_statut = f"⬇️ [{data['idx']}/{data['total']}] {raccourcir(data.get('titre', ''), 36)}", "#93c5fd"
                elif kind == "dl_ok":
                    self.msg_statut, self.coul_statut = f"✅ Téléchargée : {raccourcir(data.get('titre', ''), 40)}", "#86efac"
                elif kind == "dl_err":
                    self.msg_statut, self.coul_statut = f"❌ Échec : {raccourcir(data.get('titre', ''), 38)}", "#fca5a5"
                elif kind == "dl_fin":
                    self.dl_en_cours = False
                    self.vid_en_cours = ""
                    self.msg_statut, self.coul_statut = f"🏁 Terminé : {data['ok']}/{data['total']} téléchargée(s)", "#86efac" if data["ok"] == data["total"] else "#fde047"
                elif kind == "dl_msg":
                    self.msg_statut, self.coul_statut = data.get("msg", ""), data.get("coul", "#d4d4d8")

            if changement:
                self._rafraichir_liste()
        except Exception as e:
            print(f"⚠️ Erreur UI : {e}")
        finally:
            self.root.after(200, self._boucle_ui)

    def _quitter(self):
        _stop_event.set()
        _event_dl.set()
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
    arg = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    if arg in ("dl", "download", "telecharger") or (arg == "" and MODE == 2):
        telecharger_liste(depuis_auto=False)
    else:
        AspirateurYouTubeApp().lancer()