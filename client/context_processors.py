def panier(request):
    """Nombre de produits différents dans le panier, pour le badge de l'en-tête
    sur toutes les pages (une vue peut toujours fournir sa propre valeur)."""
    session = getattr(request, 'session', None)
    return {'nb_panier': len(session.get('panier', {})) if session is not None else 0}
