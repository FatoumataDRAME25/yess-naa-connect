import os
import time

from django.conf import settings

# Version du CSS, ajoutée en « ?v=... » à l'adresse de la feuille de style.
# Elle change à chaque déploiement (le CSS est recompilé puis le serveur
# redémarré), ce qui oblige les navigateurs à recharger le nouveau fichier
# au lieu de garder une ancienne version en cache.
_CSS_COMPILE = os.path.join(settings.BASE_DIR, 'theme', 'static', 'css', 'dist', 'styles.css')

try:
    STATIC_VERSION = int(os.path.getmtime(_CSS_COMPILE))
except OSError:
    STATIC_VERSION = int(time.time())


def static_version(request):
    return {'static_version': STATIC_VERSION}
