import os
import sys

try:
    import yt_dlp
except ImportError:
    print("❌ 'yt-dlp' n'est pas encore installé.")
    print("👉 Tape d'abord cette commande dans ton terminal : pip install -U yt-dlp")
    sys.exit(1)

# ======================= CONFIG =======================
URL_VIDEO = "https://www.facebook.com/reel/5821238674642524"
NOM_FICHIER = "test_artiste2"    # Nom du fichier final (sans .mp4)
DOSSIER_DESTINATION = r"C:\autres logiciels\blue music\nouveaux"
# ======================================================

os.makedirs(DOSSIER_DESTINATION, exist_ok=True)
chemin_complet = os.path.join(DOSSIER_DESTINATION, f"{NOM_FICHIER}.mp4")

ydl_opts = {
    "outtmpl": os.path.join(DOSSIER_DESTINATION, f"{NOM_FICHIER}.%(ext)s"),
    "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
    "merge_output_format": "mp4",
    "quiet": False,
    "no_warnings": True,
}

print(f"⏳ Téléchargement en cours depuis Facebook...")
print(f"🔗 URL : {URL_VIDEO}\n")

try:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([URL_VIDEO])

    # Vérification du fichier obtenu
    if os.path.isfile(chemin_complet):
        taille_mo = os.path.getsize(chemin_complet) / (1024 * 1024)
        print(f"\n✅ SUCCÈS ! Vidéo enregistrée dans :")
        print(f"📁 {chemin_complet} ({taille_mo:.2f} Mo)")
    else:
        # Si yt-dlp a gardé une autre extension ou suffixe
        trouve = [f for f in os.listdir(DOSSIER_DESTINATION) if f.startswith(NOM_FICHIER)]
        if trouve:
            print(f"\n✅ SUCCÈS ! Fichier trouvé : {trouve[0]}")
        else:
            print("\n⚠️ Téléchargement terminé, vérifie dans le dossier 'nouveaux'.")

except Exception as e:
    print(f"\n❌ Erreur lors du téléchargement : {e}")
    print("\n💡 Astuce : Si Facebook demande une connexion pour ce lien particulier, on peut passer les cookies du navigateur automatiquement.")