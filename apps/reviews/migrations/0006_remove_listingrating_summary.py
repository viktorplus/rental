"""Removes the old summary column: its text is in the table of summaries."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reviews', '0005_move_summaries'),
    ]

    operations = [
        # The default is for the rollback: the column comes back into a table that has rows.
        migrations.AlterField(
            model_name='listingrating',
            name='summary',
            field=models.TextField(default='', max_length=300, verbose_name='AI summary'),
        ),
        migrations.RemoveField(
            model_name='listingrating',
            name='summary',
        ),
    ]
