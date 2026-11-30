# Operaciones de cerraduras

Módulo nuevo y aislado para monitorizar TTLock por proyecto. En esta primera
versión solo consulta TTLock: nunca abre cerraduras, crea permisos ni modifica
credenciales.

## Activación del piloto Lanis

1. Aplicar la migración:

   `python manage.py migrate lock_operations`

2. Habilitar Lanis. Este comando crea la configuración, registra el menú
   **Operaciones de cerraduras** en el catálogo de menús y lo asigna a los
   usuarios del proyecto:

   `python manage.py enable_lock_operations --project-uuid <UUID_DE_LANIS>`

3. El proyecto debe tener un `ProjectLockUser` con token TTLock válido. El
   módulo lo lee y no lo actualiza.

4. Ejecutar una primera consulta, sin efectos sobre los dispositivos:

   `python manage.py sync_lock_operations --project-uuid <UUID_DE_LANIS>`

Después, `django-crontab` ejecuta la consulta cada quince minutos. Cada
proyecto usa su propio intervalo configurado y solo se consulta si está
habilitado. El panel queda disponible en `/lock-operations/` para usuarios del
proyecto y en el menú de los usuarios que ya tienen acceso a cerraduras.
