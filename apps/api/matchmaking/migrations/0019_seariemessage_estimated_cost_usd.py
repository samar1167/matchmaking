from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('matchmaking', '0018_searieconversation_context_summary_and_message_usage'),
    ]

    operations = [
        migrations.AddField(
            model_name='seariemessage',
            name='estimated_cost_usd',
            field=models.DecimalField(blank=True, decimal_places=8, max_digits=12, null=True),
        ),
    ]
