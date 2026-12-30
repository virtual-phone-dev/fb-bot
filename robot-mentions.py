

import random
import re
import sqlite3
import time
import unicodedata
import urllib.request
from playwright.sync_api import sync_playwright

# ======================= CONFIG =======================
DB_PATH = "bm.db"
PAGE_CODE = "hfr"                        # page dans bm.db (ex: hfr = Hirondelle France)
URL_PAGE = ""                            # optionnel : laisse vide pour lire page_id dans bm.db

NOM_ARTISTE = "BIG GUY 237"              # texte tapé après '@'
TEXTE_AVANT = "Des j'aimes svp pour "
TEXTE_APRES = " !"

CDP_URL = "http://127.0.0.1:9222"
AUTO_CLIQUER_TAG = 1                     # 1 = clique le meilleur résultat du menu @ | 0 = te laisse cliquer
PUBLIER_VRAIMENT = 0                     # 0 = s'arrête avant Publier (test visuel) | 1 = clique Publier
# ======================================================


def normaliser(texte):
    if not texte:
        return ""
    s = "".join(c for c in unicodedata.normalize("NFKD", str(texte)) if not unicodedata.combining(c))
    return " ".join(s.lower().strip().split())


def cdp_est_actif(cdp_url=CDP_URL):
    try:
        with urllib.request.urlopen(f"{cdp_url}/json/version", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def recuperer_url_page():
    if URL_PAGE.strip():
        return URL_PAGE.strip(), PAGE_CODE
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT nom_page, page_id FROM pages WHERE LOWER(page_code) = LOWER(?)",
        (PAGE_CODE,),
    ).fetchone()
    conn.close()
    if not row:
        raise SystemExit(f"❌ Page '{PAGE_CODE}' introuvable dans {DB_PATH}")
    nom_page, page_id = row
    return f"https://www.facebook.com/{page_id}", nom_page


def taper_humain(page, texte, delay_min=35, delay_max=85):
    for ch in texte:
        page.keyboard.type(ch, delay=random.randint(delay_min, delay_max))


def trouver_bouton_creer_post(page):
    motifs = [
        r"exprimez-vous",
        r"à quoi pensez-vous",
        r"quoi de neuf",
        r"créer une publication",
        r"écrire une publication",
        r"écrivez quelque chose",
        r"write something",
        r"what's on your mind",
        r"create a post",
    ]
    for pat in motifs:
        loc = page.get_by_role("button", name=re.compile(pat, re.IGNORECASE))
        if loc.count() > 0:
            for i in range(loc.count()):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    continue
    return None


def trouver_options_mention(page):
    for sel in ('[role="listbox"] [role="option"]', 'ul[role="listbox"] li', 'div[role="option"]'):
        loc = page.locator(sel)
        try:
            if loc.count() > 0 and loc.first.is_visible():
                return loc
        except Exception:
            continue
    return None


def choisir_meilleure_option(options_loc, nom_cible):
    cible_n = normaliser(nom_cible)
    n = min(options_loc.count(), 10)
    infos = []
    for i in range(n):
        el = options_loc.nth(i)
        try:
            txt = (el.inner_text() or "").strip()
        except Exception:
            txt = ""
        premiere_ligne = txt.splitlines()[0].strip() if txt else ""
        infos.append((i, premiere_ligne, txt.replace("\n", " | ")))

    print("\n📋 Suggestions @ affichées par Facebook :")
    for i, _, resume in infos:
        print(f"   {i + 1}. {resume}")

    # 1) Correspondance exacte sur la 1re ligne
    for i, pl, _ in infos:
        if normaliser(pl) == cible_n:
            return i, pl
    # 2) Commence par le nom cible
    for i, pl, _ in infos:
        if normaliser(pl).startswith(cible_n):
            return i, pl
    # 3) Contient le nom cible
    for i, pl, _ in infos:
        if cible_n in normaliser(pl):
            return i, pl
    # 4) Repli : premier résultat
    return infos[0][0], infos[0][1]


def main():
    if not cdp_est_actif():
        print("❌ Port 9222 inaccessible ! Chrome n'est pas lancé en mode debug.")
        print("👉 Ferme tout Chrome, puis lance dans Cmder :")
        print('   "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe" --remote-debugging-port=9222 --profile-directory="Profile 5"')
        return

    url_page, nom_page = recuperer_url_page()
    print(f"🌐 Connexion à ton vrai Chrome ({CDP_URL})...")
    print(f"📄 Page cible : {nom_page} -> {url_page}")

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()

        print("⏳ Ouverture de la page Facebook...")
        page.goto(url_page, wait_until="domcontentloaded", timeout=60000)
        time.sleep(4)

        btn = trouver_bouton_creer_post(page)
        if not btn:
            print("⚠️ Bouton 'Créer une publication / Exprimez-vous' introuvable.")
            print("   -> Vérifie que tu es bien basculé sur la page", nom_page, "dans Chrome.")
            input("Appuie sur Entrée pour terminer...")
            return

        print("🖱️ Clic sur 'Créer une publication'...")
        btn.click()

        dialog = page.locator('div[role="dialog"]').last
        textbox = dialog.locator('div[role="textbox"][contenteditable="true"]').first
        textbox.wait_for(state="visible", timeout=15000)
        textbox.click()
        time.sleep(0.5)

        print(f"⌨️ Saisie du texte avant tag : {TEXTE_AVANT!r}")
        taper_humain(page, TEXTE_AVANT)
        time.sleep(0.3)

        print(f"🏷️ Saisie du tag : @{NOM_ARTISTE}")
        taper_humain(page, f"@{NOM_ARTISTE}", delay_min=55, delay_max=110)

        print("⏳ Attente du menu d'autocomplétion Facebook...")
        options_loc = None
        for _ in range(25):
            options_loc = trouver_options_mention(page)
            if options_loc is not None:
                break
            time.sleep(0.3)

        if options_loc is None:
            print("⚠️ Aucune suggestion '@' détectée automatiquement.")
            print("   -> Sélectionne l'artiste à la main dans Chrome si la liste est ouverte.")
        elif AUTO_CLIQUER_TAG == 1:
            idx, label = choisir_meilleure_option(options_loc, NOM_ARTISTE)
            print(f"✅ Clic sur #{idx + 1} : {label}")
            options_loc.nth(idx).click()
            time.sleep(0.6)
            if TEXTE_APRES:
                taper_humain(page, TEXTE_APRES)
        else:
            choisir_meilleure_option(options_loc, NOM_ARTISTE)
            print("✋ Mode manuel : clique le bon compte dans Chrome.")

        if PUBLIER_VRAIMENT == 1:
            time.sleep(1.0)
            btn_pub = dialog.get_by_role("button", name=re.compile(r"^(publier|post)$", re.IGNORECASE)).last
            btn_pub.click()
            print("🚀 Publication envoyée !")
            time.sleep(3)
        else:
            print("\n🎉 REGARDE TON CHROME : le tag doit être BLEU !")
            print("   (PUBLIER_VRAIMENT=0 -> tu peux vérifier puis cliquer Publier ou fermer la fenêtre.)")
            input("Appuie sur Entrée pour terminer le script...")


if __name__ == "__main__":
    main()