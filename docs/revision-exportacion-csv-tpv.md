# Segunda revisión de la exportación CSV de TPV

La exportación de **Orders TPV → Tickets** conserva los permisos, los filtros y el comportamiento actuales en el primer parche del incidente de diciembre. El botón llama a `/bookings/orders/project/export/csv/`.

- Identificar en los registros de PRO qué cuentas y procesos usan la ruta. Incluir un cierre de mes y revisar los rangos, el volumen y la duración de las exportaciones legítimas.
- Revisar si hace falta un permiso de exportación explícito y a qué cuentas o grupos se concedería. Confirmar el acceso al proyecto en las pruebas.
- Validar con esos datos los límites propuestos de 31 días y 1.000 tickets por descarga y una espera de 30 segundos por usuario y por proyecto. Medir el coste de las consultas y la ocupación de los hilos con exportaciones representativas.
