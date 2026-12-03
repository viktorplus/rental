"""Creates the table of AI summaries: one row per rating and language."""

import uuid

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reviews', '0003_listingrating'),
    ]

    operations = [
        migrations.CreateModel(
            name='ListingRatingSummary',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='created at')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='updated at')),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('language', models.CharField(choices=[('ru', 'Russian'), ('en', 'English'), ('de', 'German')], max_length=2, verbose_name='language')),
                ('text', models.TextField(max_length=300, validators=[django.core.validators.MaxLengthValidator(300)], verbose_name='AI summary')),
                ('rating', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='summaries', to='reviews.listingrating', verbose_name='AI rating')),
            ],
            options={
                'verbose_name': 'AI summary',
                'verbose_name_plural': 'AI summaries',
                'db_table': 'listing_rating_summaries',
                'ordering': ['language'],
                'constraints': [models.UniqueConstraint(fields=('rating', 'language'), name='unique_listing_rating_summary'), models.CheckConstraint(condition=models.Q(('language__in', ['ru', 'en', 'de'])), name='listing_rating_summary_language_valid')],
            },
        ),
    ]
