from django.core.management import call_command
from django.db import migrations


def creer_table_cache(apps, schema_editor):
    # Table du cache partagé (compteurs de tentatives de connexion)
    call_command('createcachetable', database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):

    dependencies = [
        ('administration', '0006_user_doit_changer_mdp'),
    ]

    operations = [
        migrations.RunPython(creer_table_cache, migrations.RunPython.noop),
    ]
