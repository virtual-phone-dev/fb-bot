
import os
import shutil
import subprocess
import sys

try:
    import yt_dlp
except ImportError:
    print("❌ 'yt-dlp' n'est pas encore installé.")
    print('👉 Tape : python -m pip install -U "yt-dlp[default]" deno')
    sys.exit(1)

# ======================= CONFIG =======================
URL_YOUTUBE = "https://www.youtube.com/watch?v=VtefFHPa4Mg"        # Vidéo ou YouTube Shorts
NOM_FICHIER = ""                                                   # Vide = titre YouTube auto (ou nom personnalisé sans .mp4)
DOSSIER_DESTINATION = r"C:\autres logiciels\blue music\nouveaux"
QUALITE_MAX = 720                                                  # 720 (recommandé pour FB) ou 1080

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

URL_YOUTUBE = URL_YOUTUBE.strip()
NOM_FICHIER = NOM_FICHIER.strip()
DOSSIER_SCRIPT = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
os.makedirs(DOSSIER_DESTINATION, exist_ok=True)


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
        res = subprocess.run(
            [chemin_node, "-v"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        ver = res.stdout.strip().lstrip("v")
        majeure = int(ver.split(".")[0])
        return ver, majeure >= 20
    except Exception:
        return None, False


def trouver_deno():
    # 1) Paquet PyPI 'deno' (pip install deno)
    try:
        import deno
        deno_bin = deno.find_deno_bin()
        if deno_bin and os.path.isfile(deno_bin):
            return deno_bin
    except Exception:
        pass

    # 2) PATH système
    chemin = shutil.which("deno")
    if chemin:
        return chemin

    # 3) Emplacements courants sous Windows (venv / winget / installeur officiel)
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
    print('   👉 Installe Deno avec : python -m pip install -U "yt-dlp[default]" deno')

if aria2c_exe:
    print(f"⚡ Accélérateur aria2c actif : {aria2c_exe}")
elif ACTIVER_ARIA2C:
    print("ℹ️ 'aria2c' non installé (optionnel pour accélérer) : winget install aria2.aria2")

if FORCER_IPV4:
    print("🌐 Mode IPv4 forcé (0.0.0.0)")

try:
    import yt_dlp_ejs  # noqa: F401
except ImportError:
    print('ℹ️ Module yt-dlp-ejs absent (recommandé : python -m pip install -U "yt-dlp[default]")')

modele_nom = f"{NOM_FICHIER}.%(ext)s" if NOM_FICHIER else "%(title)s.%(ext)s"
print(f"📝 Nom du fichier : {NOM_FICHIER if NOM_FICHIER else 'automatique (titre YouTube)'}")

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
    ydl_opts["external_downloader_args"] = {
        "aria2c": ["-x", "8", "-s", "8", "-k", "1M", "--disable-ipv6=true"]
    }
if ffmpeg_exe:
    ydl_opts["ffmpeg_location"] = os.path.dirname(ffmpeg_exe)
    ydl_opts["merge_output_format"] = "mp4"


def telecharger(options):
    with yt_dlp.YoutubeDL(options) as ydl:
        infos = ydl.extract_info(URL_YOUTUBE, download=True)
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


print("⏳ Téléchargement YouTube en cours...")
print(f"🔗 URL : {URL_YOUTUBE}\n")

infos = None
chemin_final = None
opts_actuelles = dict(ydl_opts)
cookies_actifs = False

if COOKIES_TOUJOURS_ACTIFS:
    opts_auth = ajouter_cookies(opts_actuelles)
    if opts_auth:
        opts_actuelles = opts_auth
        cookies_actifs = True

try:
    try:
        infos, chemin_final = telecharger(opts_actuelles)
    except Exception as e:
        msg = str(e).lower()
        indice_auth_ou_format = any(
            mot in msg
            for mot in (
                "confirm your age",
                "sign in",
                "cookies",
                "inappropriate",
                "age-restricted",
                "not a bot",
                "requested format is not available",
            )
        )

        # 1) Si on n'avait pas encore essayé avec les cookies, on retente avec
        if not cookies_actifs and indice_auth_ou_format:
            opts_auth = ajouter_cookies(opts_actuelles)
            if not opts_auth:
                raise
            opts_actuelles = opts_auth
            cookies_actifs = True
            try:
                infos, chemin_final = telecharger(opts_actuelles)
            except Exception as e2:
                if "requested format is not available" not in str(e2).lower():
                    raise
                print("\n🔄 Nouvelle tentative avec sélection de format assouplie...")
                opts_secours = dict(opts_actuelles)
                opts_secours["format"] = "bv*+ba/b" if ffmpeg_exe else "b/best"
                infos, chemin_final = telecharger(opts_secours)

        # 2) Si les cookies étaient déjà actifs et que seul le format bloque
        elif "requested format is not available" in msg:
            print("\n🔄 Nouvelle tentative avec sélection de format assouplie...")
            opts_secours = dict(opts_actuelles)
            opts_secours["format"] = "bv*+ba/b" if ffmpeg_exe else "b/best"
            infos, chemin_final = telecharger(opts_secours)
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
        print(f"\n✅ SUCCÈS ! ({titre} — {mins}m{secs:02d}s)")
        print(f"📁 {chemin_final} ({taille_mo:.2f} Mo)")
    elif NOM_FICHIER:
        trouves = [f for f in os.listdir(DOSSIER_DESTINATION) if f.startswith(NOM_FICHIER)]
        if trouves:
            print(f"\n✅ SUCCÈS ! Fichier enregistré : {os.path.join(DOSSIER_DESTINATION, trouves[0])}")
        else:
            print("\n⚠️ Téléchargement terminé, vérifie dans le dossier 'nouveaux'.")
    else:
        print(f"\n✅ SUCCÈS ! ({titre} — {mins}m{secs:02d}s)")
        print(f"📁 Vérifie dans : {DOSSIER_DESTINATION}")

except Exception as e:
    msg = str(e).lower()
    print(f"\n❌ Erreur : {e}")

    if "permission" in msg or "locked" in msg or "could not copy" in msg:
        print("\n💡 Firefox verrouille peut-être sa base de cookies.")
        print("   👉 Ferme complètement Firefox puis relance le script.")
    elif "could not find" in msg and "firefox" in msg:
        print("\n💡 Profil Firefox introuvable.")
        print("   👉 Vérifie que Firefox a bien un profil valide.")
    elif "dpapi" in msg or "cookie database" in msg:
        print("\n💡 Chrome/Edge bloque l'accès aux cookies sous Windows.")
        print("   👉 Garde SOURCE_COOKIES = 'firefox'.")
    elif "no longer valid" in msg or "sign in" in msg or "confirm your age" in msg:
        print("\n💡 Session expirée ou limite d'âge non validée sur le compte YouTube.")
        print("   👉 Vérifie dans Firefox que tu peux bien lire cette vidéo +18.")

    if "requested format is not available" in msg:
        print("\n📋 Formats vus par yt-dlp pour cette vidéo :")
        try:
            with yt_dlp.YoutubeDL({**opts_actuelles, "listformats": True}) as ydl:
                ydl.extract_info(URL_YOUTUBE, download=False)
        except Exception:
            pass
        print('\n💡 Assure-toi d\'avoir lancé : python -m pip install -U "yt-dlp[default]" deno')