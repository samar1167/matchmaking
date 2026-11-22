# Generated for the SEARIE server-side conversation feature.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('matchmaking', '0016_userprofile_picture_variants'),
    ]

    operations = [
        migrations.AddField(
            model_name='privateperson',
            name='gender',
            field=models.CharField(blank=True, choices=[('male', 'Male'), ('female', 'Female')], max_length=10),
        ),
        migrations.CreateModel(
            name='SearieConversation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('relationship_context', models.CharField(choices=[('dating', 'Dating'), ('committed', 'Committed'), ('married', 'Married'), ('past', 'Past'), ('prospective', 'Prospective')], default='prospective', max_length=20)),
                ('relationship_notes', models.TextField(blank=True)),
                ('payload_snapshot', models.JSONField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('compatibility_score', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='searie_conversations', to='matchmaking.compatibilityscore')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='searie_conversations', to='matchmaking.userprofile')),
            ],
            options={'ordering': ['-updated_at', '-id']},
        ),
        migrations.CreateModel(
            name='SearieMessage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[('user', 'User'), ('assistant', 'Assistant')], max_length=10)),
                ('content', models.TextField()),
                ('is_internal', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('conversation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='messages', to='matchmaking.searieconversation')),
            ],
            options={'ordering': ['created_at', 'id']},
        ),
        migrations.AddIndex(
            model_name='searieconversation',
            index=models.Index(fields=['owner', '-updated_at'], name='searie_owner_updated_idx'),
        ),
        migrations.AddIndex(
            model_name='seariemessage',
            index=models.Index(fields=['conversation', 'created_at'], name='searie_message_created_idx'),
        ),
    ]
