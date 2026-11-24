import os

# Mets ici le chemin exact de ton dossier blue_music existant
BASE_DIR = r"C:\autres logiciels\blue music"

dossiers = [
    r"nouveaux",
    r"artistes serieux\blizzard flex\stars",
    r"artistes serieux\kelilan\stars",
]

for sous_dossier in dossiers:
    chemin_complet = os.path.join(BASE_DIR, sous_dossier)
    os.makedirs(chemin_complet, exist_ok=True)
    print(f"✅ Créé / vérifié : {chemin_complet}")

print("\n🎉 Toute l'arborescence est prête dans", BASE_DIR)
