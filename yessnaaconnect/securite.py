"""
Protection contre les essais de mots de passe en rafale sur les pages de connexion.

Après LIMITE_PAR_COMPTE échecs pour un même identifiant depuis une même adresse IP,
ou LIMITE_PAR_IP échecs au total depuis une même IP, la connexion est refusée
pendant FENETRE_SECONDES. La limite par IP est volontairement haute : au Sénégal,
beaucoup d'abonnés mobiles partagent la même adresse IP chez leur opérateur.
"""
from django.core.cache import cache
from django.http import HttpResponse

from administration.telephone import normaliser_telephone

PAGES_CONNEXION = (
    '/espace-admin/connexion/',
    '/livreur/connexion/',
    '/producteur/connexion/',
    '/admin/login/',
)
LIMITE_PAR_COMPTE = 5
LIMITE_PAR_IP = 30
FENETRE_SECONDES = 15 * 60


def ip_client(request):
    """Adresse IP réelle du visiteur. nginx la place dans X-Real-IP en écrasant
    toute valeur envoyée par le navigateur ; gunicorn n'écoute que sur une socket
    locale, donc seul nginx peut atteindre l'application."""
    return request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR') or 'inconnue'


def _identifiant(request):
    brut = (request.POST.get('telephone') or request.POST.get('username') or '').strip()
    return normaliser_telephone(brut) or brut.lower()


def _cles(request):
    ip = ip_client(request)
    return f"connexion-ip:{ip}", f"connexion-compte:{ip}:{_identifiant(request)}"


def _incrementer(cle):
    if cache.add(cle, 1, FENETRE_SECONDES):
        return
    try:
        cache.incr(cle)
    except ValueError:
        cache.set(cle, 1, FENETRE_SECONDES)


PAGE_BLOCAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trop de tentatives</title></head>
<body style="font-family:system-ui,sans-serif;max-width:480px;margin:15vh auto;padding:0 20px;text-align:center;color:#1A3A0A">
<h1 style="font-size:22px">Trop de tentatives de connexion</h1>
<p style="color:#4B5563;line-height:1.5">Par sécurité, la connexion est bloquée pendant 15 minutes.
Réessayez plus tard, ou utilisez « Mot de passe oublié ».</p>
<p><a href="javascript:history.back()" style="color:#2D5A16;font-weight:600">Retour</a></p>
</body></html>"""


class LimiteTentativesConnexion:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != 'POST' or request.path not in PAGES_CONNEXION:
            return self.get_response(request)

        cle_ip, cle_compte = _cles(request)
        if cache.get(cle_compte, 0) >= LIMITE_PAR_COMPTE or cache.get(cle_ip, 0) >= LIMITE_PAR_IP:
            return HttpResponse(PAGE_BLOCAGE, status=429)

        reponse = self.get_response(request)

        connecte = getattr(request, 'user', None) is not None and request.user.is_authenticated
        if connecte and reponse.status_code in (301, 302, 303):
            cache.delete(cle_compte)
        else:
            _incrementer(cle_ip)
            _incrementer(cle_compte)
        return reponse
