from django.db import migrations, models


def update_parameters(apps, schema_editor):
    parameters = apps.get_model('matchmaking', 'CompatibilityParameter').objects.using(
        schema_editor.connection.alias,
    )
    parameters.filter(key='compatibility').update(label='Core Connection')
    parameters.filter(key='friendship').update(label='Habits & Schedules')
    parameters.get_or_create(
        key='obstacles',
        defaults={'label': 'Obstacles', 'order': 8, 'is_free': False, 'is_active': True},
    )


def restore_parameters(apps, schema_editor):
    parameters = apps.get_model('matchmaking', 'CompatibilityParameter').objects.using(
        schema_editor.connection.alias,
    )
    parameters.filter(key='compatibility', label='Core Connection').update(label='Understanding')
    parameters.filter(key='friendship', label='Habits & Schedules').update(label='Friendship')
    parameters.filter(key='obstacles').delete()


class Migration(migrations.Migration):
    dependencies = [
        ('matchmaking', '0019_seariemessage_estimated_cost_usd'),
    ]

    operations = [
        migrations.AddField(
            model_name='compatibilityscore',
            name='obstacles',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(update_parameters, restore_parameters),
    ]
