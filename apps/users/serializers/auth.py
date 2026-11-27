from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

User = get_user_model()


class RegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)
    # пробелы в пароле значимы, поэтому trim_whitespace=False
    password = serializers.CharField(write_only=True, trim_whitespace=False, style={"input_type": "password"})
    is_landlord = serializers.BooleanField(default=False)

    def validate_email(self, email):
        return User.objects.normalize_email(email)

    def validate(self, attrs):
        # «похожесть на имя и email» проверяется по несохранённому пользователю
        user = User(email=attrs["email"], first_name=attrs["first_name"])
        try:
            validate_password(attrs["password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs


class UserSerializer(serializers.ModelSerializer):
    groups = serializers.SlugRelatedField(slug_field="name", many=True, read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name", "groups")
        read_only_fields = ("id", "email")
