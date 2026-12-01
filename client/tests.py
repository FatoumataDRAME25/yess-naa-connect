import re

from django.test import Client as NavigateurTest, TestCase
from django.urls import reverse

from administration.models import Produit
from client.models import CommandeClient


class PanierNouveauVisiteurTests(TestCase):
    """Un visiteur qui arrive pour la première fois (téléphone neuf, navigation
    privée) doit pouvoir ajouter au panier et commander, avec la protection
    CSRF active comme en production."""

    def setUp(self):
        self.navigateur = NavigateurTest(enforce_csrf_checks=True)
        self.produit = Produit.objects.create(nom='Riz blanc', type_riz='blanc', poids_kg=25,
                                              prix=15000, stock_sacs=10, statut='en_ligne')

    def _jeton(self, html):
        jeton = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
        self.assertIsNotNone(jeton, "Le jeton de sécurité doit être présent dans la page")
        return jeton.group(1)

    def _badges(self, html):
        return re.findall(r'<span[^>]*data-badge-panier[^>]*>(\d+)</span>', html)

    def _ajouter(self, page, quantite=1):
        html = self.navigateur.get(page).content.decode()
        return self.navigateur.post(
            reverse('ajouter_au_panier', args=[self.produit.pk]), {'quantite': quantite},
            HTTP_X_CSRFTOKEN=self._jeton(html))

    def test_premiere_visite_ajout_depuis_chaque_page(self):
        pages = [reverse('accueil'), reverse('catalogue'),
                 reverse('produit_detail', args=[self.produit.pk])]
        for nb, page in enumerate(pages, start=1):
            reponse = self._ajouter(page)
            self.assertEqual(reponse.status_code, 200, page)
            self.assertTrue(reponse.json()['success'], page)
            self.assertEqual(self.navigateur.session['panier'][str(self.produit.pk)]['quantite'], nb)

    def test_badges_ordinateur_et_mobile(self):
        html = self.navigateur.get(reverse('accueil')).content.decode()
        self.assertEqual(self._badges(html), ['0', '0'])  # présents mais masqués

        self._ajouter(reverse('accueil'), quantite=3)
        for page in ['accueil', 'catalogue', 'a_propos', 'suivre_commande', 'panier']:
            html = self.navigateur.get(reverse(page)).content.decode()
            self.assertEqual(self._badges(html), ['1', '1'], page)

    def test_commande_complete(self):
        self._ajouter(reverse('produit_detail', args=[self.produit.pk]), quantite=2)
        html = self.navigateur.get(reverse('confirmationCommande')).content.decode()
        jeton = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
        reponse = self.navigateur.post(reverse('finaliser_commande'), {
            'csrfmiddlewaretoken': jeton, 'nom': 'Awa Diallo', 'telephone': '771234567',
            'adresse': 'Quartier Escale', 'ville': 'Mbour', 'paiement': 'livraison',
        })
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, 'Commande confirmée')
        commande = CommandeClient.objects.get()
        self.assertEqual(commande.lignes.get().quantite, 2)
        self.produit.refresh_from_db()
        self.assertEqual(self.produit.stock_sacs, 8)
        self.assertEqual(self._badges(reponse.content.decode()), ['0', '0'])


class PaiementEnLigneDesactiveTests(TestCase):
    def test_option_bientot_disponible_et_forcee_a_la_livraison(self):
        produit = Produit.objects.create(nom='Riz', type_riz='blanc', poids_kg=25, prix=10000,
                                         stock_sacs=5, statut='en_ligne')
        self.client.post(reverse('ajouter_au_panier', args=[produit.pk]), {'quantite': 1})
        html = self.client.get(reverse('confirmationCommande')).content.decode()
        self.assertIn('Bientôt disponible', html)
        self.assertNotIn('value="enligne"', html)
        self.client.post(reverse('finaliser_commande'), {
            'nom': 'Test Client', 'telephone': '771234567', 'adresse': 'Mbour',
            'ville': 'Mbour', 'paiement': 'enligne'})
        self.assertEqual(CommandeClient.objects.get().mode_paiement, 'livraison')


class TriCatalogueTests(TestCase):
    def setUp(self):
        self.a = Produit.objects.create(nom='A cher', type_riz='blanc', poids_kg=25, prix=20000, stock_sacs=50, statut='en_ligne')
        self.b = Produit.objects.create(nom='B pas cher', type_riz='blanc', poids_kg=25, prix=8000, stock_sacs=50, statut='en_ligne')
        self.c = Produit.objects.create(nom='C populaire', type_riz='blanc', poids_kg=25, prix=12000, stock_sacs=50, statut='en_ligne')
        self.client.post(reverse('ajouter_au_panier', args=[self.c.pk]), {'quantite': 5})
        self.client.post(reverse('finaliser_commande'), {'nom': 'X Y', 'telephone': '771234567',
                                                         'adresse': 'Mbour', 'paiement': 'livraison'})

    def _ordre(self, tri):
        html = self.client.get(reverse('catalogue'), {'tri': tri}).content.decode()
        return sorted(['A cher', 'B pas cher', 'C populaire'], key=html.index)

    def test_tris(self):
        self.assertEqual(self._ordre('prix_asc'), ['B pas cher', 'C populaire', 'A cher'])
        self.assertEqual(self._ordre('prix_desc'), ['A cher', 'C populaire', 'B pas cher'])
        self.assertEqual(self._ordre('popularite')[0], 'C populaire')
        self.assertEqual(self._ordre('nimporte')[0], 'C populaire')
