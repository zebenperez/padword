"""Serializers for REST API validation and documentation."""

from rest_framework import serializers


class EmptySerializer(serializers.Serializer):
    pass


class LockTasksResultSerializer(serializers.Serializer):
    processed = serializers.IntegerField(min_value=0, help_text="Tareas procesadas, incluidas las fallidas.")
    failed = serializers.IntegerField(min_value=0, help_text="Tareas con al menos un fallo de ejecución.")
    report = serializers.CharField(required=False, help_text="Informe de las tareas y cerraduras con fallos.")


class LockTasksAcceptedSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()


class RoomCreateRequestSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=255)
    alias = serializers.CharField(max_length=255, allow_blank=True, default="")
    order = serializers.IntegerField(default=0)

    def validate_number(self, number):
        if number == "*":
            raise serializers.ValidationError("El número está reservado para accesos comunes.")
        return number


class GuestByLockQuerySerializer(serializers.Serializer):
    lock_id = serializers.CharField(
        max_length=255, help_text="ID de la cerradura (lockId de TTLock)."
    )


class GuestNotFoundSerializer(serializers.Serializer):
    error = serializers.BooleanField()
    msg = serializers.CharField()


class GuestListQuerySerializer(serializers.Serializer):
    check_in_from = serializers.DateField(
        required=False, help_text="Fecha mínima de entrada, inclusive."
    )
    check_in_to = serializers.DateField(
        required=False, help_text="Fecha máxima de entrada, inclusive."
    )
    check_out_from = serializers.DateField(
        required=False, help_text="Fecha mínima de salida, inclusive."
    )
    check_out_to = serializers.DateField(
        required=False, help_text="Fecha máxima de salida, inclusive."
    )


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
    plate_type = serializers.CharField(required=False, allow_blank=True, help_text="Código del tipo definido para el proyecto.")
    regime = serializers.CharField(required=False, allow_blank=True)


class GuestCarCreateRequestSerializer(serializers.Serializer):
    ext_id = serializers.CharField()
    plate = serializers.CharField()
    plate_type_code = serializers.CharField(required=False, allow_blank=True)
