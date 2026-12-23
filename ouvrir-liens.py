import math
import os
import re
import shutil
import subprocess
import sys

# ======================= CONFIG =======================
MODE = 2                                 # 1 = afficher-par-date (comportement actuel) | 2 = liens-reels.txt
FICHIER = "afficher-par-date-bmmg.txt"   # utilisé si MODE = 1 (ou en argument CLI)
FICHIER_LIENS_REELS = "liens-reels.txt"  # utilisé si MODE = 2
DOSSIER_SORTIES = "sorties_chef"         # dossier secondaire vérifié automatiquement si absent à la racine
TAILLE_LOT = 5                           # nombre de liens ouverts par lot à chaque appui sur Entrée
CHROME_PATH = ""                         # vide = détection auto de ton vrai Chrome
PROFIL_CHROME = ""                       # optionnel : "Default", "Profile 1", etc. (si plusieurs profils Chrome)
# ======================================================

if len(sys.argv) > 1:
    FICHIER = sys.argv[1]
elif MODE == 2:
    FICHIER = FICHIER_LIENS_REELS

if TAILLE_LOT < 1:
    raise SystemExit("❌ 'TAILLE_LOT' doit être >= 1.")

MOTIF_URL = re.compile(r"https?://[^\s<>\"']+")
MOTIF_ARTISTE = re.compile(r"^\[\d+\s*contenu\(s\)\]\s*(.+?)\s*\(", re.IGNORECASE)
MOTIF_LOT = re.compile(r"^=+\s*LOT\b.*=+$", re.IGNORECASE)


def trouver_chrome():
    if CHROME_PATH and os.path.isfile(CHROME_PATH):
        return CHROME_PATH

    pour_which = shutil.which("chrome") or shutil.which("chrome.exe")
    if pour_which:
        return pour_which

    candidats = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in candidats:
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
    # Aide si le nom suit la forme inversee : bmcm-afficher-par-date.txt
    m = re.match(r"^afficher-par-date-([a-z0-9_-]+)\.txt$", os.path.basename(nom), re.IGNORECASE)
    if m:
        alt_nom = f"{m.group(1)}-afficher-par-date.txt"
        for alt in (alt_nom, os.path.join(DOSSIER_SORTIES, alt_nom)):
            if os.path.isfile(alt):
                return alt
    return None


def extraire_liens(chemin):
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        lignes = f.read().splitlines()

    liens = []
    vus = set()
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
            url_propre = url.rstrip(".,;)")
            cle = url_propre.lower()
            if cle not in vus:
                vus.add(cle)
                liens.append((dernier_nom, url_propre))

    return liens


def extraire_liens_reels(chemin):
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        lignes = f.read().splitlines()

    liens = []
    vus = set()
    nom_en_attente = ""

    for raw in lignes:
        l = raw.strip()
        if not l or MOTIF_LOT.match(l):
            nom_en_attente = ""
            continue

        urls = MOTIF_URL.findall(l)
        if urls:
            for url in urls:
                url_propre = url.rstrip(".,;)")
                cle = url_propre.lower()
                if cle not in vus:
                    vus.add(cle)
                    liens.append((nom_en_attente, url_propre))
            nom_en_attente = ""
        else:
            nom_en_attente = l

    return liens


def ouvrir_lot_chrome(chrome_exe, urls):
    cmd = [chrome_exe]
    if PROFIL_CHROME.strip():
        cmd.append(f"--profile-directory={PROFIL_CHROME.strip()}")
    cmd.extend(urls)
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


chemin_fichier = trouver_fichier(FICHIER)
if not chemin_fichier:
    raise SystemExit(f"❌ Fichier introuvable : {FICHIER} (ni dans '{DOSSIER_SORTIES}').")

chrome_exe = trouver_chrome()
if not chrome_exe:
    raise SystemExit(
        "❌ Google Chrome introuvable automatiquement.\n"
        "   Renseigne le chemin complet de chrome.exe dans CHROME_PATH en haut du script."
    )

liens = extraire_liens_reels(chemin_fichier) if MODE == 2 else extraire_liens(chemin_fichier)
if not liens:
    raise SystemExit(f"⚠️ Aucun lien trouvé dans : {chemin_fichier}")

total = len(liens)
nb_lots = math.ceil(total / TAILLE_LOT)

print(f"🌐 Chrome : {chrome_exe}")
print(f"📄 Fichier : {chemin_fichier} (MODE={MODE})")
print(f"🔗 {total} lien(s) unique(s) trouvé(s) -> {nb_lots} lot(s) de {TAILLE_LOT}\n")

try:
    for idx_lot in range(nb_lots):
        debut = idx_lot * TAILLE_LOT
        fin = min(debut + TAILLE_LOT, total)
        lot = liens[debut:fin]

        print(f"=== Lot {idx_lot + 1}/{nb_lots} (liens {debut + 1} à {fin} sur {total}) ===")
        for num, (nom, url) in enumerate(lot, start=debut + 1):
            if nom:
                print(f"  {num:>2}. {nom} -> {url}")
            else:
                print(f"  {num:>2}. {url}")

        ouvrir_lot_chrome(chrome_exe, [url for _, url in lot])

        if fin < total:
            restants = min(TAILLE_LOT, total - fin)
            input(f"\n👉 Appuie sur ENTRÉE pour ouvrir les {restants} suivants (Ctrl+C pour arrêter)...")
            print()
        else:
            print(f"\n✅ Terminé ! Les {total} lien(s) ont été ouverts dans Chrome.")
except KeyboardInterrupt:
    print("\n⏹️ Arrêté.")