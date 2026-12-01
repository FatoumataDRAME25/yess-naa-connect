from urllib.parse import unquote

from django.test import TestCase
from django.urls import reverse

from administration.models import Produit, User
from administration.whatsapp import lien_whatsapp
from client.models import CommandeClient
from livreur.models import Livraison


class LienWhatsappTests(TestCase):
    def test_numero_senegalais_prefixe_221(self):
        self.assertEqual(lien_whatsapp('77 545 15 99'), 'https://wa.me/221775451599')
        self.assertEqual(lien_whatsapp('+221 77 545 15 99'), 'https://wa.me/221775451599')

    def test_message_encode(self):
        lien = lien_whatsapp('771234567', 'Bonjour à vous\nCommande #1')
        self.assertTrue(lien.startswith('https://wa.me/221771234567?text='))
        self.assertEqual(unquote(lien.split('?text=')[1]), 'Bonjour à vous\nCommande #1')

    def test_numero_vide(self):
        self.assertEqual(lien_whatsapp(''), '')


class BoutonsWhatsappTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_admin_role('700000000', 'motdepasse', prenom='Ada', nom='Min',
                                                    telephone='700000000')
        self.client.force_login(self.admin)
        self.produit = Produit.objects.create(nom='Riz blanc', type_riz='blanc', poids_kg=25,
                                              prix=15000, stock_sacs=10, statut='en_ligne')

    def _texte_whatsapp(self, html, numero):
        debut = html.index(f'https://wa.me/{numero}?text=')
        fin = html.index('"', debut)
        return unquote(html[debut:fin].split('?text=')[1].replace('&amp;', '&'))

    def test_creation_livreur_propose_envoi_identifiants(self):
        reponse = self.client.post(reverse('admin_transformatrice:admin_livreurs'), {
            'prenom': 'Moussa', 'nom': 'Diop', 'telephone': '77 123 45 67', 'mot_de_passe': 'secret123',
        }, follow=True)
        html = reponse.content.decode()
        texte = self._texte_whatsapp(html, '221771234567')
        self.assertIn('Identifiant : 771234567', texte)
        self.assertIn('Mot de passe : secret123', texte)
        self.assertIn('/livreur/connexion/', texte)

        # Le mot de passe n'est montré qu'une fois
        html2 = self.client.get(reverse('admin_transformatrice:admin_livreurs')).content.decode()
        self.assertNotIn('secret123', html2)

    def test_reinitialisation_livreur_propose_whatsapp(self):
        livreur = User.objects.create_livreur('771112233', 'ancien', prenom='Awa', nom='Fall',
                                              telephone='771112233')
        reponse = self.client.post(
            reverse('admin_transformatrice:admin_reinitialiser_mdp', args=[livreur.pk]),
            {'next': reverse('admin_transformatrice:admin_livreurs')}, follow=True)
        texte = self._texte_whatsapp(reponse.content.decode(), '221771112233')
        self.assertIn('Mot de passe provisoire :', texte)

    def test_commande_et_assignation(self):
        # Le client commande : la confirmation propose l'envoi au numéro du support
        self.client.post(reverse('ajouter_au_panier', args=[self.produit.pk]), {'quantite': 2})
        reponse = self.client.post(reverse('finaliser_commande'), {
            'nom': 'Fatou Ndiaye', 'telephone': '781234567', 'adresse': 'Rue 10, Mbour',
            'ville': 'Mbour', 'paiement': 'livraison',
        })
        self.assertEqual(reponse.status_code, 200)
        commande = CommandeClient.objects.get()
        texte = self._texte_whatsapp(reponse.content.decode(), '221775451599')
        self.assertIn(f'#{commande.numero}', texte)
        self.assertIn('Fatou Ndiaye', texte)
        self.assertIn('2× Riz blanc', texte)

        # L'admin assigne un livreur : bouton pour le prévenir avec le détail
        livreur = User.objects.create_livreur('765554433', 'secret123', prenom='Ibou', nom='Sarr',
                                              telephone='765554433')
        url = reverse('admin_transformatrice:admin_commande_detail', args=[commande.pk])
        reponse = self.client.post(url, {'livreur_id': livreur.pk}, follow=True)
        texte = self._texte_whatsapp(reponse.content.decode(), '221765554433')
        self.assertIn(f'commande #{commande.numero}', texte)
        self.assertIn('Téléphone : 781234567', texte)
        self.assertIn('Rue 10, Mbour', texte)
        self.assertIn('à encaisser à la livraison', texte)

        # Livraison confirmée : plus de bouton
        Livraison.objects.filter(commande=commande).update(confirme_le='2026-12-01T10:00:00Z')
        self.assertNotIn('https://wa.me/221765554433', self.client.get(url).content.decode())


class SuppressionLivreurTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_admin_role('700000000', 'motdepasse', prenom='Ada', nom='Min',
                                                    telephone='700000000')
        self.client.force_login(self.admin)
        self.livreur = User.objects.create_livreur('771112233', 'secret123', prenom='Awa', nom='Fall',
                                                   telephone='771112233')

    def _post(self, nom_url, pk):
        return self.client.post(reverse(f'admin_transformatrice:{nom_url}', args=[pk]), follow=True)

    def test_supprimer_puis_restaurer(self):
        self._post('admin_livreur_supprimer', self.livreur.pk)
        self.livreur.refresh_from_db()
        self.assertFalse(self.livreur.is_active)
        html = self.client.get(reverse('admin_transformatrice:admin_livreurs')).content.decode()
        self.assertIn('Livreurs supprimés (1)', html)

        # Il ne peut plus se connecter, avec un message clair
        from django.test import Client as Navigateur
        nav = Navigateur()
        reponse = nav.post(reverse('livreur:connexion'), {'telephone': '77 111 22 33', 'password': 'secret123'})
        self.assertContains(reponse, 'a été désactivé')
        # ... et ne peut plus être assigné
        commande = self._commande()
        self.client.post(reverse('admin_transformatrice:admin_commande_detail', args=[commande.pk]),
                         {'livreur_id': self.livreur.pk})
        self.assertFalse(Livraison.objects.filter(commande=commande).exists())

        self._post('admin_livreur_restaurer', self.livreur.pk)
        self.livreur.refresh_from_db()
        self.assertTrue(self.livreur.is_active)
        reponse = nav.post(reverse('livreur:connexion'), {'telephone': '771112233', 'password': 'secret123'})
        self.assertEqual(reponse.status_code, 302)

    def test_refus_si_livraison_en_cours(self):
        Livraison.objects.create(commande=self._commande(), livreur=self.livreur)
        reponse = self._post('admin_livreur_supprimer', self.livreur.pk)
        self.assertContains(reponse, 'livraison(s) en cours')
        self.livreur.refresh_from_db()
        self.assertTrue(self.livreur.is_active)

    def test_numero_d_un_livreur_supprime(self):
        self._post('admin_livreur_supprimer', self.livreur.pk)
        reponse = self.client.post(reverse('admin_transformatrice:admin_livreurs'), {
            'prenom': 'X', 'nom': 'Y', 'telephone': '771112233', 'mot_de_passe': 'secret123'})
        self.assertContains(reponse, 'restaurez-le')

    def _commande(self):
        from client.models import Client
        client = Client.objects.create(prenom='A', nom='B', telephone='780000000', adresse='Mbour')
        return CommandeClient.objects.create(client=client, mode_paiement='livraison',
                                             adresse_livraison='Mbour')


class LimiteTentativesTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.livreur = User.objects.create_livreur('771112233', 'bonmotdepasse', prenom='Awa', nom='Fall',
                                                   telephone='771112233')
        self.url = reverse('livreur:connexion')

    def _essai(self, mdp, ip='41.82.1.1', tel='771112233'):
        return self.client.post(self.url, {'telephone': tel, 'password': mdp}, HTTP_X_REAL_IP=ip)

    def test_blocage_apres_5_echecs(self):
        for _ in range(5):
            self.assertEqual(self._essai('mauvais').status_code, 200)
        # Même le bon mot de passe est refusé pendant le blocage
        self.assertEqual(self._essai('bonmotdepasse').status_code, 429)
        # Un autre utilisateur derrière la même IP (opérateur mobile) n'est pas bloqué
        User.objects.create_livreur('772223344', 'autre123', prenom='B', nom='C', telephone='772223344')
        self.assertEqual(self._essai('autre123', tel='772223344').status_code, 302)

    def test_succes_remet_le_compteur_a_zero(self):
        for _ in range(4):
            self._essai('mauvais')
        self.assertEqual(self._essai('bonmotdepasse').status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.assertEqual(self._essai('mauvais').status_code, 200)

    def test_limite_par_ip(self):
        for i in range(30):
            self._essai('mauvais', tel=f'77000{i:04d}')
        self.assertEqual(self._essai('bonmotdepasse').status_code, 429)
        self.assertEqual(self._essai('bonmotdepasse', ip='41.82.9.9').status_code, 302)

    def test_admin_django_protege(self):
        for _ in range(5):
            self.client.post('/admin/login/', {'username': 'x', 'password': 'y'}, HTTP_X_REAL_IP='1.2.3.4')
        reponse = self.client.post('/admin/login/', {'username': 'x', 'password': 'y'}, HTTP_X_REAL_IP='1.2.3.4')
        self.assertEqual(reponse.status_code, 429)
