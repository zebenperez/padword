"""Request serializers used only to describe custom REST API endpoints."""

from rest_framework import serializers


class EmptySerializer(serializers.Serializer):
    pass


class GuestCreateRequestSerializer(serializers.Serializer):
    name = serializers.CharField()
    surname = serializers.CharField(required=False, allow_blank=True)
    language = serializers.CharField(required=False, allow_blank=True)
    mobile = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    room = serializers.CharField(required=False, allow_blank=True)
    ext_id = serializers.CharField(required=False, allow_blank=True)
    check_in = serializers.CharField(help_text="Formato: YYYY-MM-DD HH:MM")
    check_out = serializers.CharField(help_text="Formato: YYYY-MM-DD HH:MM")
    lock_code = serializers.CharField(required=False, allow_blank=True)
    plates = serializers.CharField(required=False, allow_blank=True, help_text="Matrículas separadas por comas.")
    plate = serializers.CharField(required=False, allow_blank=True, help_text="Alias individual de plates.")
    plate_type = serializers.CharField(required=False, allow_blank=True, default="01", help_text="Código de tipo; por defecto 01.")
    regime = serializers.CharField(required=False, allow_blank=True)


class GuestCarCreateRequestSerializer(serializers.Serializer):
    ext_id = serializers.CharField()
    plate = serializers.CharField()
    plate_type = serializers.UUIDField(required=False, allow_null=True)
