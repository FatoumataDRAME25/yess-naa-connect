"""
Liens WhatsApp « en 1 clic » (https://wa.me/...) avec un message pré-rempli.

Aucun message ne part tout seul : le lien ouvre WhatsApp (application ou
WhatsApp Web) sur la bonne conversation, le texte déjà écrit, et la personne
n'a plus qu'à appuyer sur « Envoyer ».
"""
from urllib.parse import quote

from django.conf import settings
from django.urls import reverse

from .telephone import normaliser_telephone


def lien_whatsapp(telephone, message=''):
    """Lien wa.me vers un numéro sénégalais (9 chiffres → préfixe 221)."""
    numero = normaliser_telephone(telephone)
    if len(numero) == 9:
        numero = '221' + numero
    if not numero:
        return ''
    lien = f"https://wa.me/{numero}"
    if message:
        lien += '?text=' + quote(message)
    return lien


def _montant(valeur):
    return f"{int(valeur or 0):,}".replace(',', ' ') + ' FCFA'


def message_identifiants_livreur(request, nom, telephone, mot_de_passe, provisoire=False):
    connexion = request.build_absolute_uri(reverse('livreur:connexion'))
    lignes = [
        f"Bonjour {nom},",
        "",
        "Votre compte livreur YeesNaa Connect est prêt." if not provisoire
        else "Voici votre nouveau mot de passe provisoire YeesNaa Connect.",
        "",
        f"Identifiant : {telephone}",
        f"Mot de passe{' provisoire' if provisoire else ''} : {mot_de_passe}",
        "",
        f"Connexion : {connexion}",
    ]
    if provisoire:
        lignes.append("Vous devrez choisir votre propre mot de passe à la connexion.")
    return "\n".join(lignes)


def message_livraison_assignee(request, commande, livreur):
    client = commande.client
    lien_livraison = request.build_absolute_uri(reverse('livreur:dashboard'))
    lignes = [
        f"Bonjour {livreur.prenom},",
        "",
        f"Une nouvelle livraison vous est assignée : commande #{commande.numero}.",
        "",
        f"Client : {client.prenom} {client.nom}".rstrip(),
        f"Téléphone : {client.telephone}",
        f"Adresse : {commande.adresse_livraison}",
    ]
    if commande.maps_url:
        lignes.append(f"Itinéraire : {commande.maps_url}")
    lignes += [
        f"Produits : {commande.produits_resume}",
        f"Montant : {_montant(commande.total)}"
        + (" (à encaisser à la livraison)" if commande.mode_paiement == 'livraison' else ""),
        "",
        f"Vos livraisons : {lien_livraison}",
    ]
    return "\n".join(lignes)


def message_nouvelle_commande(request, commande):
    client = commande.client
    paiement = "Paiement à la livraison" if commande.mode_paiement == 'livraison' else "Paiement en ligne"
    lignes = [
        "Bonjour YeesNaa Connect,",
        "",
        f"Je viens de passer la commande #{commande.numero}.",
        "",
        f"Nom : {client.prenom} {client.nom}".rstrip(),
        f"Téléphone : {client.telephone}",
        f"Adresse : {commande.adresse_livraison}",
        f"Produits : {commande.produits_resume}",
        f"Total : {_montant(commande.total)} ({paiement})",
    ]
    return "\n".join(lignes)


def lien_whatsapp_support(message=''):
    return lien_whatsapp(settings.CONTACT_SUPPORT_TELEPHONE, message)
