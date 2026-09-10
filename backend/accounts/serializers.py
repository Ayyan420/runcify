from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from accounts.models import SSHPublicKey, User
from accounts.ssh_keys import InvalidSSHPublicKey, parse_public_key


class SignupSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ["email", "password"]

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value):
        validate_password(value, user=self.context["request"].user)
        return value

    def save(self):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


class SSHPublicKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = SSHPublicKey
        fields = ["id", "label", "public_key", "fingerprint", "created_at", "last_used_at"]
        read_only_fields = ["id", "fingerprint", "created_at", "last_used_at"]

    def validate_public_key(self, value):
        try:
            canonical, fingerprint = parse_public_key(value)
        except InvalidSSHPublicKey as exc:
            raise serializers.ValidationError(str(exc)) from exc
        if SSHPublicKey.objects.filter(fingerprint=fingerprint).exists():
            raise serializers.ValidationError("This key is already registered.")
        self._canonical = canonical
        self._fingerprint = fingerprint
        return value

    def create(self, validated_data):
        validated_data["public_key"] = self._canonical
        validated_data["fingerprint"] = self._fingerprint
        validated_data["user"] = self.context["request"].user
        return SSHPublicKey.objects.create(**validated_data)
