from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

# Вне models пользователя модель берут через get_user_model(): она читает AUTH_USER_MODEL,
# и код не привязан к конкретному классу.
User = get_user_model()

# admin.site.register(User) не годится: пароль стал бы обычным текстовым полем и сохранился
# бы без хеширования. UserAdmin даёт форму пароля с хешированием; поля перечисляем свои,
# потому что у стандартного UserAdmin в списках username и date_joined, а у нас их нет.


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    list_filter = ("is_staff", "is_superuser", "is_active", "groups")
    search_fields = ("email", "first_name", "last_name")
    readonly_fields = ("last_login", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Личные данные", {"fields": ("first_name", "last_name")}),
        ("Права", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Проверка владельца", {"fields": ("landlord_verified_at",)}),
        ("Даты", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    # форма «Добавить пользователя»
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "password1", "password2")}),
    )