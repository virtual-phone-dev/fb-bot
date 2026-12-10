import random
import sqlite3
from datetime import datetime

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_cible = "bmfr"         # page à compléter
pages_sources = ["bm"]      # d'où prendre les artistes (ex: ["bm", "bmcg"] ou None = toutes les autres pages)
limite = 30                 # objectif de nouveaux (serieux=1, ancien=0) sur page_cible

source_serieux = 0          # statut à prendre dans pages_sources (0 = pas sérieux | 1 = sérieux)
source_ancien = 0           # 0, 1, ou None (peu importe ancien)

cible_serieux = 1           # statut appliqué après transfert sur page_cible (nouveau = 1, 0)
cible_ancien = 0

min_jours = 8               # limite stricte : minimum de jours depuis la dernière pub (ex: 7, 14, 30)
exiger_contenu = False      # True = uniquement ceux qui ont au moins 1 vidéo/photo | False = tous
simulation = 0              # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment la BD
# ======================================================

if source_serieux not in (0, 1) or cible_serieux not in (0, 1):
    raise SystemExit("❌ 'source_serieux' et 'cible_serieux' doivent valoir 0 ou 1.")
if source_ancien not in (0, 1, None) or cible_ancien not in (0, 1):
    raise SystemExit("❌ 'source_ancien' (0, 1, None) ou 'cible_ancien' (0, 1) invalide.")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")
if not isinstance(min_jours, int) or min_jours < 0:
    raise SystemExit("❌ 'min_jours' doit être un entier positif ou nul (ex: 7, 14, 30).")


def parser_date_mois(valeur):
    if not valeur:
        return None
    v = str(valeur).strip()
    if not v:
        return None
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return "INVALIDE"


def tables_liees(cur):
    """Autres tables avec page_code ET artiste_id : elles suivent l'artiste."""
    resultat = []
    for (t,) in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        if t == "artistes":
            continue
        cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
        if "page_code" in cols and "artiste_id" in cols:
            resultat.append(t)
    return resultat


def afficher_diagnostic(cur, pages_a_inspecter, page_cible, source_serieux, source_ancien):
    print("\n🔎 Contenu actuel des pages sources :")
    for p in pages_a_inspecter:
        stats = cur.execute("""
            SELECT serieux, ancien, COUNT(*) FROM artistes
            WHERE page_code = ?
            GROUP BY serieux, ancien
            ORDER BY serieux DESC, ancien DESC
        """, (p,)).fetchall()
        resume = ", ".join(f"(serieux={s}, ancien={a}) : {n}" for s, a, n in stats) or "aucun artiste"
        print(f"   📄 {p} -> {resume}")

    cond_anc = "AND ancien = ?" if source_ancien is not None else ""
    params_diag = (page_cible, source_serieux, source_ancien) if source_ancien is not None else (page_cible, source_serieux)
    dispos = cur.execute(f"""
        SELECT page_code, COUNT(*) FROM artistes
        WHERE page_code != ? AND serieux = ? {cond_anc}
        GROUP BY page_code
    """, params_diag).fetchall()
    if dispos:
        print(f"\n📌 Où sont les (serieux={source_serieux}, ancien={source_ancien}) actuellement :")
        for p, n in dispos:
            print(f"   - {p} : {n}")


aujourdhui = datetime.now().date()
conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

existantes = {r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()}
if page_cible not in existantes:
    conn.close()
    raise SystemExit(f"❌ La page cible '{page_cible}' n'existe pas dans la table pages.")

cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "jamais" not in cols_artistes and not simulation:
    cur.execute("ALTER TABLE artistes ADD COLUMN jamais INTEGER NOT NULL DEFAULT 0")
    cols_artistes.append("jamais")
    print("🧱 Colonne 'jamais' ajoutée à la table artistes (défaut = 0).\n")

sel_jamais = "COALESCE(a.jamais, 0)" if "jamais" in cols_artistes else "0"
sel_prob = "COALESCE(a.problematique, 0)" if "problematique" in cols_artistes else "0"

nb_fideles_cible = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
    (page_cible,),
).fetchone()[0]

nb_actuels = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = ? AND ancien = ?",
    (page_cible, cible_serieux, cible_ancien),
).fetchone()[0]

places_a_completer = max(0, limite - nb_actuels)

print(f"{'🧪 SIMULATION - ' if simulation else ''}Page cible : {page_cible}")
print(f"📥 Source : serieux={source_serieux}, ancien={source_ancien}  ➡️  Cible : serieux={cible_serieux}, ancien={cible_ancien}")
print(f"⏱️ Délai strict minimum depuis dernière pub : {min_jours} jour(s) (aujourd'hui : {aujourdhui.strftime('%d-%m-%Y')})")
print(f"👥 Fidèles sur '{page_cible}' : {nb_fideles_cible}/50")
print(f"📊 Nouveaux déjà sur '{page_cible}' : {nb_actuels}/{limite} -> {places_a_completer} place(s) à compléter\n")

if cible_serieux == 1 and cible_ancien == 0 and nb_fideles_cible >= 50:
    print(f"⚠️ Attention : '{page_cible}' a déjà {nb_fideles_cible} fidèles (>= 50), robot-publier.py ne publiera pas les nouveaux dessus.\n")

if places_a_completer == 0:
    conn.close()
    raise SystemExit(f"✅ '{page_cible}' a déjà {nb_actuels}/{limite} artistes (serieux={cible_serieux}, ancien={cible_ancien}), rien à transférer.")

if pages_sources:
    sources = [p for p in pages_sources if p != page_cible and p in existantes]
    for p in pages_sources:
        if p not in existantes:
            print(f"⚠️ Page source '{p}' absente de la table pages : ignorée.")
    if not sources:
        conn.close()
        raise SystemExit("❌ Aucune page source valide.")
    marques = ",".join("?" for _ in sources)
    filtre_source = f"a.page_code IN ({marques})"
    params = list(sources)
else:
    sources = [p for p in sorted(existantes) if p != page_cible]
    filtre_source = "a.page_code != ?"
    params = [page_cible]

filtre_ancien_src = ""
if source_ancien is not None:
    filtre_ancien_src = "AND a.ancien = ?"
    params_statut = [source_serieux, source_ancien]
else:
    params_statut = [source_serieux]

having_clause = "HAVING COUNT(c.id) > 0" if exiger_contenu else ""

tous_candidats = cur.execute(f"""
    SELECT a.id, a.nom, a.page_code, a.mois, COUNT(c.id) AS nb_contenus,
           {sel_jamais} AS est_jamais, {sel_prob} AS est_prob
    FROM artistes a
    LEFT JOIN contenus c ON c.artiste_id = a.id
    WHERE {filtre_source}
      AND a.serieux = ?
      {filtre_ancien_src}
    GROUP BY a.id
    {having_clause}
""", (*params, *params_statut)).fetchall()

if not tous_candidats:
    print(f"ℹ️ Aucun candidat trouvé avec serieux={source_serieux}, ancien={source_ancien} dans {pages_sources or 'les autres pages'}.")
    afficher_diagnostic(cur, sources, page_cible, source_serieux, source_ancien)
    conn.close()
    raise SystemExit()

eligibles = []
exclus_jamais = 0
exclus_recents = 0
exclus_date_invalide = 0

for art_id, nom, src_page, mois, nb_cont, est_jamais, est_prob in tous_candidats:
    if est_jamais == 1 or est_prob == 1:
        exclus_jamais += 1
        continue

    d = parser_date_mois(mois)
    if d == "INVALIDE":
        exclus_date_invalide += 1
        continue
    if d is None:
        info_pub = "jamais publié"
    else:
        ecart = (aujourdhui - d).days
        if ecart < min_jours:
            exclus_recents += 1
            continue
        info_pub = f"il y a {ecart}j ({mois.strip()})"

    eligibles.append((art_id, nom, src_page, nb_cont, info_pub))

print(
    f"🔎 Candidats analysés : {len(tous_candidats)} | "
    f"Éligibles (>= {min_jours}j) : {len(eligibles)} | "
    f"Bloqués (jamais=1) : {exclus_jamais} | "
    f"Refusés (< {min_jours}j) : {exclus_recents}"
    + (f" | Date invalide : {exclus_date_invalide}" if exclus_date_invalide else "")
    + "\n"
)

if not eligibles:
    print(f"ℹ️ Aucun candidat éligible (>= {min_jours} jours et jamais=0) parmi les {len(tous_candidats)} trouvés.")
    conn.close()
    raise SystemExit()

random.SystemRandom().shuffle(eligibles)
selection = eligibles[:places_a_completer]

autres_tables = tables_liees(cur)
transferes = 0

for art_id, nom, src_page, nb_cont, info_pub in selection:
    if not simulation:
        cur.execute(
            "UPDATE artistes SET page_code = ?, serieux = ?, ancien = ? WHERE id = ?",
            (page_cible, cible_serieux, cible_ancien, art_id),
        )
        for t in autres_tables:
            cur.execute(f'UPDATE "{t}" SET page_code = ? WHERE artiste_id = ?', (page_cible, art_id))
    transferes += 1
    print(f"🎲 {transferes}. {nom} ({art_id}, {nb_cont} contenu(s), {info_pub}) : {src_page} -> {page_cible}")

if not simulation:
    conn.commit()

nb_apres = nb_actuels + transferes
print(f"\n🎉 {transferes} artiste(s) {'qui seraient transférés' if simulation else 'transférés'} vers '{page_cible}' (avec serieux={cible_serieux}, ancien={cible_ancien}).")
print(f"📊 Total sur '{page_cible}' : {nb_apres}/{limite}")

if nb_apres < limite:
    print(f"⚠️ Il manque encore {limite - nb_apres} artiste(s) (pas assez d'éligibles avec >= {min_jours} jours et jamais=0).")

conn.close()