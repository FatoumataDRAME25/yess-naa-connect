import base64
import io
import re

import qrcode
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, Http404, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_POST
from pathlib import Path

from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.contrib import messages
from django.db import transaction
from weasyprint import HTML as WeasyHTML
from administration.models import Produit, RegleRemise
from administration.whatsapp import lien_whatsapp_support, message_nouvelle_commande
from .models import Client, CommandeClient, LigneCommande
from .stock import StockInsuffisant, reserver_stock
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce


# ---------------------------------------------------------------------------
# Helpers session panier
# ---------------------------------------------------------------------------

def get_panier(request):
    """Retourne le panier stocké en session."""
    return request.session.get('panier', {})


def save_panier(request, panier):
    """Sauvegarde le panier dans la session."""
    request.session['panier'] = panier
    request.session.modified = True


def nb_articles_panier(request):
    """Retourne le nombre de produits DIFFÉRENTS dans le panier."""
    panier = get_panier(request)
    return len(panier)


def total_panier(request):
    """Calcule le total du panier."""
    panier = get_panier(request)
    return sum(item['prix'] * item['quantite'] for item in panier.values())


def _normaliser_telephone(numero):
    """Garde uniquement les chiffres et compare sur les 9 derniers (format sénégalais)."""
    chiffres = re.sub(r'\D', '', numero or '')
    return chiffres[-9:] if len(chiffres) >= 9 else chiffres


def calculer_remise(panier_session):
    """
    Calcule le poids total du panier et applique la RegleRemise active
    si le seuil est atteint. Les règles sont relues en base à chaque appel :
    toute modification faite dans l'espace admin s'applique immédiatement.
    Retourne (poids_total_kg, montant_remise, taux_remise, description_remise).
    """
    poids_total = sum(
        item['quantite'] * item.get('poids', 0)
        for item in panier_session.values()
    )
    sous_total = sum(item['prix'] * item['quantite'] for item in panier_session.values())

    # Meilleure règle atteinte : le seuil le plus élevé inférieur ou égal au poids
    regle = RegleRemise.objects.filter(
        est_active=True, seuil_kg__lte=poids_total
    ).order_by('-seuil_kg').first()
    if regle:
        montant_remise = int(sous_total * regle.taux_remise / 100)
        return poids_total, montant_remise, regle.taux_remise, regle.description or str(regle)
    return poids_total, 0, 0, ''


def recap_panier(panier_session):
    """Totaux du panier + infos de remise, pour la page panier et les mises à jour AJAX."""
    sous_total = sum(item['prix'] * item['quantite'] for item in panier_session.values())
    poids_total, montant_remise, taux_remise, desc_remise = calculer_remise(panier_session)

    # Prochaine remise non encore atteinte (pour encourager le client)
    prochaine = RegleRemise.objects.filter(
        est_active=True, seuil_kg__gt=poids_total
    ).order_by('seuil_kg').first()

    return {
        'sous_total':      sous_total,
        'poids_total':     poids_total,
        'montant_remise':  montant_remise,
        'taux_remise':     float(taux_remise),
        'desc_remise':     desc_remise,
        'total':           sous_total - montant_remise,
        'prochain_seuil_kg':   prochaine.seuil_kg if prochaine else None,
        'prochain_taux':       float(prochaine.taux_remise) if prochaine else None,
        'kg_manquants':        (prochaine.seuil_kg - poids_total) if prochaine else None,
    }


def regle_remise_affichee():
    """Règle active affichée dans les textes (CGV…) : celle au seuil le plus bas."""
    return RegleRemise.objects.filter(est_active=True).order_by('seuil_kg').first()


# ---------------------------------------------------------------------------
# Pages principales
# ---------------------------------------------------------------------------

def a_propos(request):
    context = {
        'nb_panier': nb_articles_panier(request),
    }
    return render(request, "client/a_propos.html", context)


def accueil(request):
    produits = Produit.objects.filter(est_actif=True)[:4]
    context = {
        'produits': produits,
        'nb_panier': nb_articles_panier(request),
    }
    return render(request, "client/accueil.html", context)


def catalogue(request):
    q        = request.GET.get('q', '').strip()
    type_riz = request.GET.get('type_riz', '')
    poids    = request.GET.get('poids', '')

    produits = Produit.objects.filter(est_actif=True)

    if q:
        produits = produits.filter(nom__icontains=q)
    if type_riz:
        produits = produits.filter(type_riz=type_riz)
    if poids:
        produits = produits.filter(poids_kg=poids)

    # Tri : popularité = sacs vendus (commandes non annulées et non archivées)
    tri = request.GET.get('tri', 'popularite')
    if tri == 'prix_asc':
        produits = produits.order_by('prix', 'nom')
    elif tri == 'prix_desc':
        produits = produits.order_by('-prix', 'nom')
    else:
        tri = 'popularite'
        produits = produits.annotate(
            sacs_vendus=Coalesce(Sum('lignes_commande__quantite', filter=(
                Q(lignes_commande__commande__archivee_le__isnull=True)
                & ~Q(lignes_commande__commande__statut=CommandeClient.Statut.ANNULEE)
            )), 0)
        ).order_by('-sacs_vendus', '-cree_le')
    paginator = Paginator(produits, 8)
    page_num  = request.GET.get('page', 1)
    page_obj  = paginator.get_page(page_num)

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string(
            'client/partials/cards_produits.html',
            {'produits': page_obj, 'nb_panier': nb_articles_panier(request)},
            request=request
        )
        return JsonResponse({
            'html': html,
            'has_next': page_obj.has_next(),
            'next_page': page_obj.next_page_number() if page_obj.has_next() else None,
        })

    # Filtres : uniquement les types ayant au moins un produit en ligne
    types_en_ligne = set(
        Produit.objects.filter(est_actif=True).values_list('type_riz', flat=True)
    )
    types_riz_disponibles = [
        (val, label) for val, label in Produit.TypeRiz.choices if val in types_en_ligne
    ]

    context = {
        'produits':       page_obj,
        'nb_panier':      nb_articles_panier(request),
        'has_next':       page_obj.has_next(),
        'next_page':      page_obj.next_page_number() if page_obj.has_next() else None,
        'q':              q,
        'type_riz_actif': type_riz,
        'poids_actif':    poids,
        'tri_actif':      tri,
        'types_riz':      types_riz_disponibles,
    }
    return render(request, "client/catalogue.html", context)


def produit_detail(request, produit_id):
    produit = get_object_or_404(Produit, id=produit_id, est_actif=True)
    panier = get_panier(request)
    qte_dans_panier = panier.get(str(produit_id), {}).get('quantite', 0)

    tracabilite_url = request.build_absolute_uri(
        reverse('admin_transformatrice:tracabilite_produit', args=[produit.code_lot])
    )
    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(tracabilite_url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#1a5c32", back_color="white")
    buf = io.BytesIO()
    qr_img.save(buf, format='PNG')
    qr_code_base64 = base64.b64encode(buf.getvalue()).decode()

    context = {
        'produit': produit,
        'nb_panier': nb_articles_panier(request),
        'qte_dans_panier': qte_dans_panier,
        'qr_code_base64': qr_code_base64,
    }
    return render(request, "client/detailProduit.html", context)


def panier(request):
    panier_session = get_panier(request)
    stocks = dict(Produit.objects.filter(
        id__in=[int(k) for k in panier_session if k.isdigit()]
    ).values_list('id', 'stock_sacs'))

    articles = []
    for produit_id, item in panier_session.items():
        articles.append({
            'id': produit_id,
            'nom': item['nom'],
            'prix': item['prix'],
            'image': item.get('image', ''),
            'quantite': item['quantite'],
            'poids': item.get('poids', ''),
            'ligne_total': item['prix'] * item['quantite'],
            'stock_max': stocks.get(int(produit_id)) if produit_id.isdigit() else None,
        })

    context = {
        'articles': articles,
        **recap_panier(panier_session),
        'nb_panier': nb_articles_panier(request),
        'panier_vide': len(articles) == 0,
    }
    return render(request, "client/panier.html", context)


# ---------------------------------------------------------------------------
# Actions panier (POST)
# ---------------------------------------------------------------------------

def _lire_quantite(valeur, defaut=1):
    """Quantité saisie par le client : entier >= 1, sinon la valeur par défaut."""
    try:
        q = int(str(valeur).strip())
    except (TypeError, ValueError):
        return defaut
    return q if q >= 1 else defaut


@require_POST
def ajouter_au_panier(request, produit_id):
    produit  = get_object_or_404(Produit, id=produit_id, est_actif=True)
    panier   = get_panier(request)
    quantite = _lire_quantite(request.POST.get('quantite', 1))
    cle      = str(produit_id)

    if produit.stock_sacs <= 0:
        return JsonResponse({
            'success': False,
            'error': 'Rupture de stock',
            'nb_panier': nb_articles_panier(request),
        })

    deja     = panier[cle]['quantite'] if cle in panier else 0
    nouvelle = deja + quantite
    limite   = False
    if nouvelle > produit.stock_sacs:
        nouvelle = max(produit.stock_sacs, min(deja, produit.stock_sacs))
        limite = True

    if cle in panier:
        panier[cle]['quantite'] = nouvelle
    else:
        panier[cle] = {
            'nom':      produit.nom,
            'prix':     int(produit.prix),
            'image':    produit.photo_url,
            'quantite': nouvelle,
            'poids':    produit.poids_kg,
        }

    save_panier(request, panier)
    return JsonResponse({
        'success':      True,
        'nb_panier':    nb_articles_panier(request),
        'quantite':     nouvelle,
        'limite_stock': limite,
        'stock_max':    produit.stock_sacs,
    })


@require_POST
def modifier_quantite(request, produit_id):
    """
    action=increment | decrement | set (avec quantite=N saisi par le client).
    Renvoie la quantité retenue (bornée au stock) et le récapitulatif complet,
    remise comprise, pour mettre la page à jour sans rechargement.
    """
    panier = get_panier(request)
    cle    = str(produit_id)
    action = request.POST.get('action')
    limite = False
    stock  = Produit.objects.filter(id=produit_id).values_list('stock_sacs', flat=True).first()

    if cle in panier:
        actuelle = panier[cle]['quantite']
        if action == 'increment':
            voulue = actuelle + 1
        elif action == 'decrement':
            voulue = actuelle - 1
        elif action == 'set':
            voulue = _lire_quantite(request.POST.get('quantite'), defaut=actuelle)
        else:
            voulue = actuelle

        if voulue <= 0:
            del panier[cle]
        else:
            if stock is not None and voulue > stock:
                voulue = stock
                limite = True
            if voulue <= 0:
                del panier[cle]
            else:
                panier[cle]['quantite'] = voulue
        save_panier(request, panier)

    item     = panier.get(cle)
    quantite = item['quantite'] if item else 0
    return JsonResponse({
        'success':      True,
        'nb_panier':    nb_articles_panier(request),
        'quantite':     quantite,
        'ligne_total':  item['prix'] * quantite if item else 0,
        'limite_stock': limite,
        'stock_max':    stock,
        **recap_panier(panier),
    })


@require_POST
def supprimer_du_panier(request, produit_id):
    panier = get_panier(request)
    cle    = str(produit_id)
    if cle in panier:
        del panier[cle]
        save_panier(request, panier)
    return JsonResponse({
        'success': True,
        'nb_panier': nb_articles_panier(request),
        **recap_panier(panier),
    })


@require_POST
def vider_panier(request):
    save_panier(request, {})
    return JsonResponse({'success': True, 'nb_panier': 0})



# ---------------------------------------------------------------------------
# Pages principales
# ---------------------------------------------------------------------------


def finaliser_commande(request):
    panier_session = get_panier(request)

    if not panier_session:
        return redirect('panier')

    articles = []
    sous_total = 0
    for produit_id, item in panier_session.items():
        ligne_total = item['prix'] * item['quantite']
        sous_total += ligne_total
        articles.append({
            'id': produit_id,
            'nom': item['nom'],
            'prix': item['prix'],
            'image': item.get('image', ''),
            'quantite': item['quantite'],
            'poids': item.get('poids', ''),
            'ligne_total': ligne_total,
        })

    poids_total, montant_remise, taux_remise, desc_remise = calculer_remise(panier_session)
    total = sous_total - montant_remise

    if request.method == 'POST':
        nom            = request.POST.get('nom', '').strip()
        telephone      = request.POST.get('telephone', '').strip()
        adresse        = request.POST.get('adresse', '').strip()
        ville          = request.POST.get('ville', 'dakar').strip()
        mode_paiement  = request.POST.get('paiement', 'livraison').strip()
        # Paiement en ligne pas encore activé : seul le paiement à la livraison est accepté
        if mode_paiement != 'livraison':
            mode_paiement = 'livraison'
        latitude       = request.POST.get('latitude', '').strip()
        longitude      = request.POST.get('longitude', '').strip()

        erreurs = {}
        if not nom:
            erreurs['nom'] = "Le nom est obligatoire."
        if not telephone:
            erreurs['telephone'] = "Le téléphone est obligatoire."
        elif len(telephone) < 9:
            erreurs['telephone'] = "Numéro de téléphone invalide."
        if not adresse:
            erreurs['adresse'] = "L'adresse de livraison est obligatoire."

        if erreurs:
            context = {
                'nb_panier': nb_articles_panier(request),
                'articles': articles,
                'sous_total': sous_total,
                'montant_remise': montant_remise,
                'taux_remise': taux_remise,
                'desc_remise': desc_remise,
                'total': total,
                'form_nom': nom,
                'form_telephone': telephone,
                'form_adresse': adresse,
                'form_ville': ville,
                'form_paiement': mode_paiement,
                'form_latitude': latitude,
                'form_longitude': longitude,
                'erreurs': erreurs,
            }
            return render(request, "client/finalisercommande.html", context)

        # --- Contrôles avant enregistrement (produits, prix, stock) ---
        produits = {
            str(p.pk): p for p in Produit.objects.filter(pk__in=[int(k) for k in panier_session if k.isdigit()])
        }
        retires, prix_modifies = [], []
        for produit_id, item in list(panier_session.items()):
            produit = produits.get(produit_id)
            if produit is None or not produit.est_actif:
                retires.append(item['nom'])
                del panier_session[produit_id]
            elif int(produit.prix) != item['prix']:
                prix_modifies.append(produit.nom)
                item['prix'] = int(produit.prix)
        if retires or prix_modifies:
            save_panier(request, panier_session)
            if retires:
                messages.error(request, "Ces produits ne sont plus disponibles et ont été retirés de votre panier : "
                               + ", ".join(retires) + ".")
            if prix_modifies:
                messages.warning(request, "Le prix a changé pour : " + ", ".join(prix_modifies)
                                 + ". Vérifiez votre panier avant de valider.")
            return redirect('panier')

        # --- Aucune erreur : on enregistre la commande (tout ou rien) ---
        parts = nom.split(' ', 1)
        prenom = parts[0]
        nom_famille = parts[1] if len(parts) > 1 else ''

        try:
            lat = float(latitude) if latitude else None
            lng = float(longitude) if longitude else None
        except ValueError:
            lat = lng = None

        try:
            with transaction.atomic():
                client = Client.objects.create(
                    prenom=prenom,
                    nom=nom_famille,
                    telephone=telephone,
                    adresse=f"{adresse}, {ville}",
                )
                commande = CommandeClient.objects.create(
                    client=client,
                    mode_paiement=mode_paiement,
                    adresse_livraison=f"{adresse}, {ville}",
                    latitude=lat,
                    longitude=lng,
                    montant_remise=montant_remise,
                    remise_pct=taux_remise,
                    gestion_stock=True,
                )
                for produit_id, item in panier_session.items():
                    LigneCommande.objects.create(
                        commande=commande,
                        produit=produits[produit_id],
                        quantite=item['quantite'],
                        prix_unitaire=item['prix'],
                    )
                # Retire les sacs du stock ; annule tout si un produit manque
                reserver_stock(commande)
        except StockInsuffisant as e:
            for produit, _demande, dispo in e.manques:
                cle = str(produit.pk)
                if dispo > 0:
                    panier_session[cle]['quantite'] = dispo
                else:
                    panier_session.pop(cle, None)
            save_panier(request, panier_session)
            messages.error(request, "Stock insuffisant — " + e.message()
                           + ". Votre panier a été ajusté au stock disponible.")
            return redirect('panier')

        save_panier(request, {})
        request.session['derniere_commande_numero'] = commande.numero

        context = {
            'commande': commande,
            'whatsapp_commande': lien_whatsapp_support(message_nouvelle_commande(request, commande)),
            'articles': articles,
            'sous_total': sous_total,
            'montant_remise': montant_remise,
            'taux_remise': taux_remise,
            'desc_remise': desc_remise,
            'total': total,
            'nb_panier': 0,
        }
        return render(request, "client/confirmation_commande.html", context)

    return redirect('confirmationCommande')


def confirmer_commande(request):
    panier_session = get_panier(request)

    articles = []
    sous_total = 0
    for produit_id, item in panier_session.items():
        ligne_total = item['prix'] * item['quantite']
        sous_total += ligne_total
        articles.append({
            'id': produit_id,
            'nom': item['nom'],
            'prix': item['prix'],
            'image': item.get('image', ''),
            'quantite': item['quantite'],
            'poids': item.get('poids', ''),
            'ligne_total': ligne_total,
        })

    poids_total, montant_remise, taux_remise, desc_remise = calculer_remise(panier_session)
    total = sous_total - montant_remise

    context = {
        'nb_panier': nb_articles_panier(request),
        'articles': articles,
        'sous_total': sous_total,
        'montant_remise': montant_remise,
        'taux_remise': taux_remise,
        'desc_remise': desc_remise,
        'total': total,
        'form_nom': '',
        'form_telephone': '',
        'form_adresse': '',
        'form_ville': 'dakar',
        'form_paiement': 'livraison',
        'erreurs': {},
    }
    return render(request, "client/finalisercommande.html", context)


def suivre_commande(request):
    numero = request.GET.get('numero', '').strip()
    telephone = request.GET.get('telephone', '').strip()

    commande = None
    erreur = None
    a_recherche = bool(numero or telephone)

    if a_recherche:
        if not numero or not telephone:
            erreur = "Veuillez renseigner le numéro de commande et le numéro de téléphone."
        else:
            candidate = (
                CommandeClient.objects
                .select_related('client')
                .prefetch_related('lignes__produit')
                .filter(numero__iexact=numero)
                .first()
            )
            if candidate and _normaliser_telephone(candidate.client.telephone) == _normaliser_telephone(telephone):
                commande = candidate
            else:
                erreur = "Aucune commande trouvée avec ces informations. Vérifiez le numéro de commande et le téléphone."

    etapes = None
    if commande and commande.statut != CommandeClient.Statut.ANNULEE:
        ordre = [
            CommandeClient.Statut.ATTENTE,
            CommandeClient.Statut.PREPARATION,
            CommandeClient.Statut.EN_LIVRAISON,
            CommandeClient.Statut.LIVREE,
        ]
        index_actuel = ordre.index(commande.statut)
        definitions = [
            ("Commande confirmée", "Votre commande a été validée et enregistrée avec succès."),
            ("En préparation", "Notre équipe sélectionne les meilleurs produits de nos producteurs locaux pour votre colis."),
            ("En livraison", "Votre colis a été confié à notre livreur pour la remise en main propre."),
            ("Livrée", "Le colis est arrivé à destination. Bon appétit !"),
        ]
        etapes = []
        for i, (titre, description) in enumerate(definitions):
            if i < index_actuel:
                statut_etape = 'complete'
            elif i == index_actuel:
                statut_etape = 'en_cours'
            else:
                statut_etape = 'attente'
            etapes.append({'titre': titre, 'description': description, 'statut': statut_etape})

    context = {
        'nb_panier': nb_articles_panier(request),
        'a_recherche': a_recherche,
        'numero_recherche': numero,
        'telephone_recherche': telephone,
        'commande': commande,
        'erreur': erreur,
        'etapes': etapes,
    }
    return render(request, "client/suivre_commande.html", context)


def recu_commande(request, numero):
    """Reçu / bon de commande imprimable — accessible sans compte.

    Autorisé si la session est celle qui vient de créer la commande, ou si
    le téléphone du client est fourni en paramètre (retour depuis le suivi).
    """
    commande = get_object_or_404(
        CommandeClient.objects.select_related('client').prefetch_related('lignes__produit'),
        numero__iexact=numero,
    )

    telephone = request.GET.get('telephone', '').strip()
    autorise = request.session.get('derniere_commande_numero') == commande.numero or (
        telephone and _normaliser_telephone(telephone) == _normaliser_telephone(commande.client.telephone)
    )
    if not autorise:
        raise Http404("Reçu introuvable.")

    context = {
        'commande': commande,
        'lignes': commande.lignes.select_related('produit').all(),
    }
    return render(request, "client/recu_commande.html", context)


def recu_commande_pdf(request, numero):
    """Génère et télécharge le reçu en PDF via WeasyPrint."""
    commande = get_object_or_404(
        CommandeClient.objects.select_related('client').prefetch_related('lignes__produit'),
        numero__iexact=numero,
    )

    telephone = request.GET.get('telephone', '').strip()
    autorise = request.session.get('derniere_commande_numero') == commande.numero or (
        telephone and _normaliser_telephone(telephone) == _normaliser_telephone(commande.client.telephone)
    )
    if not autorise:
        raise Http404("Reçu introuvable.")

    context = {
        'commande': commande,
        'lignes': commande.lignes.select_related('produit').all(),
    }
    logo_path = finders.find('images/logo.png')
    if logo_path:
        context['logo_src'] = Path(logo_path).as_uri()
    html_string = render_to_string('client/recu_commande.html', context, request=request)
    pdf_file = WeasyHTML(string=html_string, base_url=request.build_absolute_uri('/')).write_pdf()

    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="recu-{commande.numero}.pdf"'
    return response


def verification_qrcode(request):
    """Vérification de l'authenticité d'un produit via son code de lot réel."""
    code = request.GET.get('code', '').strip().upper()
    erreur = None

    if code:
        produit = Produit.objects.filter(code_lot__iexact=code).first()
        if produit:
            return redirect('admin_transformatrice:tracabilite_produit', lot_code=produit.code_lot)
        erreur = "Aucun produit trouvé avec ce code. Vérifiez le code inscrit sur le sceau de votre emballage."

    context = {
        'nb_panier': nb_articles_panier(request),
        'code_recherche': code,
        'erreur': erreur,
    }
    return render(request, "client/verification_qrcode.html", context)


def page_404(request, exception=None):
    context = {'nb_panier': nb_articles_panier(request)}
    return render(request, '404.html', context, status=404)


def mentions_legales(request):
    return render(request, 'client/mentions_legales.html', {'nb_panier': nb_articles_panier(request)})


def politique_confidentialite(request):
    return render(request, 'client/politique_confidentialite.html', {'nb_panier': nb_articles_panier(request)})


def cgv(request):
    return render(request, 'client/cgv.html', {
        'nb_panier': nb_articles_panier(request),
        'regle_remise': regle_remise_affichee(),
    })