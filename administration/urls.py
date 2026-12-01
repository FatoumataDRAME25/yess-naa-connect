from django.urls import path
from django.views.generic import RedirectView
from . import views

app_name = 'admin_transformatrice'

urlpatterns = [
    # Racine → redirige vers connexion
    path('', RedirectView.as_view(pattern_name='admin_transformatrice:admin_login'), name='index'),

    # Authentification
    path('connexion/', views.admin_login, name='admin_login'),
    path('deconnexion/', views.admin_logout, name='admin_logout'),

    # Tableau de bord
    path('dashboard/', views.admin_dashboard, name='admin_dashboard'),

    # Stocks producteurs
    path('stocks/', views.admin_stocks, name='admin_stocks'),
    path('stocks/commander/', views.admin_commander_paddy, name='admin_commander_paddy'),
    path('stocks/commandes-paddy/', views.admin_commandes_paddy, name='admin_commandes_paddy'),
    path('stocks/commandes-paddy/<int:pk>/recu/', views.admin_marquer_paddy_recu, name='admin_marquer_paddy_recu'),
    path('stocks/commandes-paddy/<int:pk>/statut/', views.admin_commande_paddy_statut, name='admin_commande_paddy_statut'),
    path('stocks/recap-producteurs/', views.admin_recap_producteurs, name='admin_recap_producteurs'),
    path('producteurs/<int:pk>/supprimer/', views.admin_producteur_delete, name='admin_producteur_delete'),
    path('utilisateurs/<int:pk>/reinitialiser-mot-de-passe/', views.admin_reinitialiser_mdp, name='admin_reinitialiser_mdp'),

    # Catalogue
    path('catalogue/', views.admin_catalogue, name='admin_catalogue'),
    path('catalogue/ajouter/', views.admin_produit_create, name='admin_produit_create'),
    path('catalogue/<int:pk>/modifier/', views.admin_produit_edit, name='admin_produit_edit'),
    path('catalogue/<int:pk>/supprimer/', views.admin_produit_delete, name='admin_produit_delete'),

    # Commandes clients
    path('commandes/', views.admin_commandes, name='admin_commandes'),
    path('commandes/<int:pk>/', views.admin_commande_detail, name='admin_commande_detail'),
    path('commandes/<int:pk>/supprimer/', views.admin_commande_supprimer, name='admin_commande_supprimer'),
    path('commandes/archives/', views.admin_commandes_archives, name='admin_commandes_archives'),
    path('commandes/archives/vider/', views.admin_commandes_archives_vider, name='admin_commandes_archives_vider'),
    path('commandes/archives/<int:pk>/restaurer/', views.admin_commande_restaurer, name='admin_commande_restaurer'),
    path('commandes/archives/<int:pk>/supprimer/', views.admin_commande_supprimer_definitivement, name='admin_commande_supprimer_definitivement'),

    # Gestion des livreurs
    path('livreurs/', views.admin_livreurs, name='admin_livreurs'),
    path('livreurs/<int:pk>/supprimer/', views.admin_livreur_supprimer, name='admin_livreur_supprimer'),
    path('livreurs/<int:pk>/restaurer/', views.admin_livreur_restaurer, name='admin_livreur_restaurer'),

    # QR code téléchargement (admin connecté)
    path('catalogue/<str:lot_code>/qr/', views.admin_qr_download, name='admin_qr_download'),

    # Traçabilité QR (public)
    path('tracabilite/<str:lot_code>/', views.tracabilite_produit, name='tracabilite_produit'),

    # Profil admin
    path('profil/', views.admin_profil, name='admin_profil'),

    # Remise volume
    path('remise/', views.admin_remise, name='admin_remise'),

    # Notifications (API JSON polling)
    path('api/notifications/', views.api_notifications, name='api_notifications'),
]
