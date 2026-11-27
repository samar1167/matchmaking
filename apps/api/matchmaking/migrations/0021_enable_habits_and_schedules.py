from django.db import migrations


def enable_habits_and_schedules(apps, schema_editor):
    parameters = apps.get_model('matchmaking', 'CompatibilityParameter').objects.using(
        schema_editor.connection.alias,
    )
    parameters.get_or_create(
        key='friendship',
        defaults={'label': 'Habits & Schedules', 'order': 6, 'is_free': False, 'is_active': True},
    )
    parameters.filter(key='friendship').update(label='Habits & Schedules', is_active=True)


class Migration(migrations.Migration):
    dependencies = [
        ('matchmaking', '0020_compatibilityscore_obstacles'),
    ]

    operations = [
        migrations.RunPython(enable_habits_and_schedules, migrations.RunPython.noop),
    ]
