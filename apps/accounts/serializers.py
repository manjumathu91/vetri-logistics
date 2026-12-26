from django.contrib.auth.password_validation import validate_password as run_password_validators
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from . import services
from apps.core.constants import Role
from .models import CustomRole, User


class UserSerializer(serializers.ModelSerializer):
    """Read-only representation returned by every user endpoint."""

    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name", "full_name",
            "phone", "role", "custom_role", "custom_role_name", "is_active", "date_joined", "last_login",
        ]
        read_only_fields = fields

    custom_role_name = serializers.CharField(source="custom_role.name", read_only=True, default="")

    def get_full_name(self, obj) -> str:
        return obj.get_full_name()


class LoginSerializer(TokenObtainPairSerializer):
    """Sign in.

    * Driver and Trip Supervisor: ``{"phone": "<10 digits | +91 + 10 digits | 91 + 10 digits>", "password": "..."}``.
      No username or email needed. The phone is normalized before the account is looked up.
    * Admin and Manager (web): ``{"username": "<username or email>", "password": "..."}`` exactly as before.
    * Optional ``"role": "DRIVER" | "SUPERVISOR"``: the sign-in fails unless the account has that role, so a Driver can
      never sign in through a Supervisor screen or vice versa.

    A malformed phone number is a 400 (nothing about any account is revealed). A well-formed number that is unknown,
    inactive, belongs to the wrong role, or has the wrong password gets the SAME 401 ``no_active_account`` error.
    """

    phone = serializers.CharField(required=False, write_only=True, allow_blank=True, max_length=32)
    role = serializers.ChoiceField(required=False, write_only=True, choices=services.PHONE_LOGIN_ROLES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields[self.username_field].required = False
        self.fields[self.username_field].allow_blank = True

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["username"] = user.username
        return token

    def validate(self, attrs):
        phone = (attrs.pop("phone", "") or "").strip()
        wanted_role = attrs.pop("role", None)
        identifier = (attrs.get(self.username_field) or "").strip()
        if not phone and not identifier:
            raise serializers.ValidationError({"phone": "Enter your registered phone number."})
        if phone:
            if services.indian_national_number(phone) is None:
                raise serializers.ValidationError(
                    {"phone": "Enter a valid 10-digit Indian mobile number (with or without +91 / 91)."}
                )
            match = services.find_login_user_by_phone(phone)
            if match is not None and wanted_role and match.role != wanted_role:
                match = None
            # Unknown / wrong role / inactive / shared number: an impossible username, so the normal
            # "no active account" error is raised (identical to a wrong password).
            attrs[self.username_field] = match.get_username() if match else "__no_such_phone__"
        elif "@" in identifier:
            match = User.objects.filter(email__iexact=identifier).first()
            attrs[self.username_field] = match.get_username() if match else identifier
        else:
            attrs[self.username_field] = identifier
        data = super().validate(attrs)
        if wanted_role and self.user.role != wanted_role:  # also covers the username/email path
            raise AuthenticationFailed(self.error_messages["no_active_account"], "no_active_account")
        data["user"] = UserSerializer(self.user).data
        return data


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class PhoneValidationMixin:
    """Stores Indian mobile numbers as +91XXXXXXXXXX and refuses a number that already belongs to another Driver or
    Supervisor (they sign in with it, so it must identify exactly one account). Non-Indian numbers are kept as typed."""

    def to_internal_value(self, data):
        # Field validators (the model's phone regex) run before validate_phone, so a number typed as
        # "98765 43210" or "91 9876543210" must be normalized first or it is rejected for its spaces.
        phone = data.get("phone") if hasattr(data, "get") else None
        if isinstance(phone, str) and phone.strip():
            normalized = services.normalize_phone(phone)
            if normalized and normalized != phone:
                data = data.copy()
                data["phone"] = normalized
        return super().to_internal_value(data)

    def validate_phone(self, value):
        value = (value or "").strip()
        if not value:
            return value
        value = services.normalize_phone(value) or value
        exclude = self.instance.pk if getattr(self, "instance", None) is not None else None
        if services.phone_in_use(value, exclude_pk=exclude):
            raise serializers.ValidationError("This phone number is already registered to another Driver or Supervisor.")
        return value


def _apply_custom_role(attrs, instance=None):
    """A custom role decides the base role (access level); without one a base role must be given."""
    cr = attrs.get("custom_role")
    if cr is not None:
        if not cr.is_active:
            raise serializers.ValidationError({"custom_role": "This role is switched off."})
        attrs["role"] = cr.base_role
    elif instance is None and not attrs.get("role"):
        raise serializers.ValidationError({"role": "Choose a role."})
    elif "role" in attrs and instance is not None and attrs["role"] != instance.role and "custom_role" not in attrs:
        attrs["custom_role"] = None  # moved to another base role: the old custom title no longer applies


class CustomRoleSerializer(serializers.ModelSerializer):
    user_count = serializers.SerializerMethodField()

    class Meta:
        model = CustomRole
        fields = ["id", "name", "base_role", "description", "is_active", "user_count"]

    def get_user_count(self, obj) -> int:
        return obj.users.count()

    def validate_name(self, value):
        value = value.strip()
        if value.upper() in {r.value for r in Role} or value.lower() in {r.label.lower() for r in Role}:
            raise serializers.ValidationError("This name is already a built-in role.")
        return value

    def validate(self, attrs):
        if self.instance and "base_role" in attrs and attrs["base_role"] != self.instance.base_role and self.instance.users.exists():
            raise serializers.ValidationError({"base_role": "Users already have this role. Move them first, then change its access level."})
        return attrs


class UserCreateSerializer(PhoneValidationMixin, serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = ["username", "email", "first_name", "last_name", "phone", "role", "custom_role", "password"]
        extra_kwargs = {"role": {"required": False}, "custom_role": {"required": False, "allow_null": True}}

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate(self, attrs):
        if "role" in self.fields:  # subclasses that fix the role themselves (e.g. new Driver) have no role field
            _apply_custom_role(attrs)
        probe = User(
            username=attrs.get("username", ""),
            email=attrs.get("email", ""),
            first_name=attrs.get("first_name", ""),
            last_name=attrs.get("last_name", ""),
        )
        try:
            run_password_validators(attrs["password"], user=probe)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs

    def create(self, validated_data):
        return services.create_user(**validated_data)


class UserUpdateSerializer(PhoneValidationMixin, serializers.ModelSerializer):
    """Admin update. Username and password are not changed here."""

    class Meta:
        model = User
        fields = ["email", "first_name", "last_name", "phone", "role", "custom_role", "is_active"]
        extra_kwargs = {"role": {"required": False}, "custom_role": {"required": False, "allow_null": True}}

    def validate_email(self, value):
        value = value.lower()
        qs = User.objects.filter(email__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate(self, attrs):
        _apply_custom_role(attrs, self.instance)
        request = self.context.get("request")
        if request and self.instance and self.instance.pk == request.user.pk:
            if "role" in attrs and attrs["role"] != self.instance.role:
                raise serializers.ValidationError({"role": "You cannot change your own role."})
            if attrs.get("is_active") is False:
                raise serializers.ValidationError({"is_active": "You cannot deactivate yourself."})
        return attrs


class MeUpdateSerializer(PhoneValidationMixin, serializers.ModelSerializer):
    """Fields a user may change on their own profile (never role or status)."""

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "phone"]

    def validate_username(self, value):
        if value == self.instance.username:
            return value
        if self.instance.role not in (Role.ADMIN, Role.MANAGER):
            raise serializers.ValidationError("Ask your manager to change your username.")
        if User.objects.filter(username__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value


def _check_new_password(value, user):
    try:
        run_password_validators(value, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return value


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Old password is incorrect.")
        return value

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        if attrs["new_password"] == attrs["old_password"]:
            raise serializers.ValidationError(
                {"new_password": "New password must differ from the old password."}
            )
        _check_new_password(attrs["new_password"], self.context["request"].user)
        return attrs


class AdminResetPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        return _check_new_password(value, self.context.get("target_user"))
