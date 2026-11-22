from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('matchmaking', '0017_privateperson_gender_searieconversation_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='searieconversation',
            name='context_summary',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='searieconversation',
            name='summary_through_message_id',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='seariemessage',
            name='cache_creation_input_tokens',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='seariemessage',
            name='cache_read_input_tokens',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='seariemessage',
            name='input_tokens',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='seariemessage',
            name='output_tokens',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
