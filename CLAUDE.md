# Reglas de trabajo del proyecto

ERP de escritorio para una tapicería: Python 3.11+, PySide6 y MariaDB. Código libre y sin costes de licencia.
El repositorio es **público**: nunca se suben contraseñas, datos de clientes ni datos fiscales reales.

Antes de empezar una tarea, lea:
- `docs/proyecto/ESTADO.md`: fase actual, tareas y decisiones.
- `docs/proyecto/REQUISITOS.md`: criterios de aceptación. Cada tarea cita los suyos (por ejemplo, FAC-02).
- `docs/ARQUITECTURA.md`: capas, contratos y reglas de datos.

## Reglas de código
- La interfaz no contiene SQL ni reglas de negocio. Los servicios abren una transacción (`with uow:`) y comprueban
  permisos. El dominio es Python puro. Los repositorios solo tienen SQL parametrizado.
- El dinero se calcula con `Decimal`, nunca con `float`, y se redondea con `domain/tax.py`.
- Solo `apply_movement` cambia las existencias.
- Una factura emitida no se modifica ni se borra: se rectifica.
- Los importes, porcentajes y umbrales fiscales llevan fecha de vigencia y no se escriben fijos en el código.
- El esquema solo cambia con una migración numerada. Una migración publicada no se edita.
  Cada una actualiza también `db/schema.sql` y `db/seed.sql`, y no puede impedir iniciar sesión antes de aplicarla.
- Los mensajes al usuario van en español y dicen cómo resolver el problema.

## Cómo se hace una tarea
1. Elija la siguiente tarea de `ESTADO.md` y compruebe que no hay otra rama ni PR abiertos sobre la misma parte.
2. Cree una rama corta desde `main`: `feature/<tema>`. Solo una rama a la vez puede cambiar el esquema.
3. Escriba primero la prueba del criterio de aceptación. Los cálculos de dinero se comparan con importes resueltos a mano.
4. Programe en este orden: dominio, repositorio, servicio e interfaz.
5. Actualice la documentación afectada y `ESTADO.md` en el mismo PR.
6. Abra el PR hacia `main`. Lo integra la persona responsable del proyecto.

## Pruebas
```
pytest                                          # unitarias, sin base de datos
TAPICERIA_TEST_PASSWORD=... pytest              # añade las de integración; VACÍA la base tapiceria_test
```
Las pruebas de integración solo se ejecutan contra una base cuyo nombre acabe en `_test`.

## Lista de revisión de un PR
- [ ] Cumple los criterios que cita, y cada uno tiene su prueba.
- [ ] Pasan todas las pruebas, unitarias y de integración.
- [ ] Las operaciones con varios pasos van en una sola transacción y se deshacen enteras si fallan.
- [ ] Los permisos se comprueban en el servicio, no solo en la pantalla.
- [ ] Si cambia el esquema: hay migración, se ha probado sobre una base de la versión anterior con datos, y
      `db/schema.sql` da el mismo resultado que aplicar todas las migraciones.
- [ ] Si toca facturas: la numeración sigue sin huecos y lo ya emitido no cambia.
- [ ] No hay contraseñas ni datos reales.
- [ ] Las dependencias nuevas son libres y están en `docs/LICENCIAS.md`.
