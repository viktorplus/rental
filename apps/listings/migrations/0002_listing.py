import django.core.validators
import django.db.models.deletion
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('listings', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Listing',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='создано')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='изменено')),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('sort_order', models.PositiveIntegerField(default=0, verbose_name='порядок')),
                ('deleted_at', models.DateTimeField(blank=True, null=True, verbose_name='удалено')),
                ('title', models.CharField(max_length=200, verbose_name='заголовок')),
                ('description', models.TextField(verbose_name='описание')),
                ('price', models.DecimalField(decimal_places=2, max_digits=8, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='цена за ночь, EUR')),
                ('rooms', models.PositiveSmallIntegerField(validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(20)], verbose_name='комнат')),
                ('housing_type', models.CharField(choices=[('apartment', 'Квартира'), ('house', 'Дом'), ('studio', 'Студия'), ('room', 'Комната')], max_length=20, verbose_name='тип жилья')),
                ('is_active', models.BooleanField(default=True, verbose_name='активно')),
                ('address', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='listings', to='listings.address', verbose_name='адрес')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='listings', to=settings.AUTH_USER_MODEL, verbose_name='владелец')),
            ],
            options={
                'verbose_name': 'объявление',
                'verbose_name_plural': 'объявления',
                'db_table': 'listings',
                'ordering': ['sort_order', '-created_at'],
                'indexes': [models.Index(fields=['price', 'rooms'], name='listing_price_rooms_idx'), models.Index(fields=['housing_type', 'price'], name='listing_type_price_idx'), models.Index(fields=['-created_at'], name='listing_created_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('price__gt', 0)), name='listing_price_positive'), models.CheckConstraint(condition=models.Q(('rooms__gte', 1), ('rooms__lte', 20)), name='listing_rooms_range'), models.CheckConstraint(condition=models.Q(('housing_type__in', ['apartment', 'house', 'studio', 'room'])), name='listing_housing_type_valid'), models.UniqueConstraint(models.F('address'), models.Case(models.When(deleted_at__isnull=True, then=models.Value(1))), name='unique_live_listing_address', violation_error_message='A live listing at this address already exists')],
            },
        ),
    ]
