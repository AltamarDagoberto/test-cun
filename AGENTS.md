# AGENTS.md

Notas para el que venga a tocar este módulo después de mí (sea humano o IA). La idea es que con este archivo te ahorres media hora de leer código antes de poder hacer un cambio chiquito.

## Lo que hace el módulo, en una frase

Recibe pedidos B2B desde una plataforma externa por una API REST, los valida, crea la `sale.order` correspondiente en Odoo, y deja registrado todo lo que pasó (bueno o malo) para poder auditar después.

## Cómo está organizado

Hay dos modelos propios y un controlador. El resto son vistas, seguridad y data.

`prueba_cun.external.order` es el centro. Cada vez que entra un pedido por la API, se crea (o se reusa) una fila acá. Guarda el payload original, el estado en que está, y la `sale.order` que terminó generando si todo salió bien. Cuando algo falla, el motivo queda en `error_message` y el payload original sigue ahí intacto para reintentarlo más tarde.

`prueba_cun.integration.log` es la bitácora. Cada cosa que pasa — el request entró, falló la validación, se creó la SO, lo que sea — se guarda como una fila en este modelo. Append-only, nunca se modifica nada. Si mañana viene alguien a preguntar "¿qué pasó el martes con el pedido X?", la respuesta está acá.

El controlador (`controllers/api.py`) es liviano a propósito. Lo único que hace es: chequear la API key, parsear el JSON, llamar al método `process_payload` del modelo, y mapear el resultado a un HTTP status code razonable. Cero lógica de negocio. Si vienes a agregar una validación, no la pongas acá — va en el modelo.

## El flujo, paso a paso

Entra un POST a `/api/v1/orders`. Lo primero es validar la API key contra `ir.config_parameter`. Si está mal, 401 y chao (igual queda log del intento).

Si la auth pasa, se parsea el JSON. Si el body no es JSON válido, 400.

Ahora viene la parte interesante: se llama a `external_order.process_payload(data)`. Este método es el corazón de todo. Primero busca si el `external_id` ya existe en la BD. Si existe y está en estado `done`, devuelve el resultado de la vez anterior con `status: duplicated` y no procesa nada — esa es la garantía de idempotencia. Si existe pero está en `error`, se reprocesa (perfecto para esos casos donde el primer intento falló porque faltaba un producto que ahora ya está creado).

Si no existía, se crea el registro de staging con estado `processing` y se arranca a validar. Las validaciones están en `_validate_payload` y revisan: que venga el NIT y el nombre del cliente, que haya al menos una línea, que cada línea tenga un producto que exista en Odoo (lookup por `default_code`), que las cantidades sean positivas, que los precios no sean negativos. Si hay errores, se devuelven **todos juntos**, no uno por uno. Así el cliente arregla todo de una sin tener que hacer 5 intentos.

Si la validación pasa, se busca el cliente por VAT. Si existe, se reusa. Si no, se crea con los datos del payload. Después se crea la `sale.order` con sus líneas y se conecta todo: la `external.order` queda en `done`, con el `sale_order_id` y el `partner_id` rellenos.

Si en cualquier punto se cae con una excepción no prevista, hay un `try/except` general que la captura, marca el registro como `error`, deja el motivo escrito y devuelve un 500 controlado. La API nunca tira un 500 sin loggear.

## Reglas que no deberías romper

El `UNIQUE` en `external_id` es a nivel de base de datos, no solo de Python. Es a propósito: si llegan dos requests con el mismo ID exactamente al mismo tiempo, solo uno pasa la constraint y el otro choca. Si vienes a "optimizar" quitando esa unique, vas a permitir duplicados bajo concurrencia.

El `raw_payload` se guarda siempre, aunque la orden se procese con éxito. La tentación de "limpiarlo cuando ya no hace falta" es mala — sin el payload original no puedes reprocesar ni auditar más adelante. Déjalo.

`process_payload` no levanta excepciones hacia arriba. Si algo se rompe adentro, lo agarra el `try/except` final y devuelve un dict con `status: error`. Esto es lo que mantiene la API estable. Si modificas este método, respeta el contrato: siempre devolver un dict, nunca propagar.

El controlador no debe tener lógica. Si te dan ganas de poner una validación rápida ahí "porque es más fácil", resístete. Va en el modelo. La razón es que el modelo es testeable con `TransactionCase` (rápido), pero el controlador necesita `HttpCase` (lento, levanta servidor). Si la lógica está en el modelo, los tests corren rápido.

## Cómo agregar cosas

**Una validación nueva** (ejemplo: que la cantidad no pase de 10000): te vas a `models/external_order.py`, dentro de `_validate_payload`, en el loop de líneas, y agregas el `if`. Después un test en `test_external_order.py` que confirme que el payload con qty 99999 devuelve `validation_error`. Y mencionas la validación en `docs/api.md` en la tabla de campos.

**Un endpoint nuevo** (ejemplo: DELETE para cancelar una orden externa): en `controllers/api.py` agregas el método con su `@http.route`. **No olvides llamar a `_check_api_key()` al principio** salvo que el endpoint sea público a propósito. Le sigues el patrón de los otros: llamar al modelo, mapear el resultado a HTTP status, loggear. Tests en `test_api.py`, doc en `docs/api.md` y actualizar la colección de Postman.

**Un campo nuevo en el payload** (ejemplo: aceptar `currency`): validás que la moneda exista en `res.currency`, la usás al crear la SO, documentás en `api.md`. Si el campo es opcional, definí el default — yo prefiero documentar el default explícito en lugar de dejar que el lector adivine.

## Cómo correr los tests

```cmd
python C:\Odoo_15\server\odoo-bin -c D:\nivus\nivus-config.conf -d prueba_tecnica_cun -i prueba_cun --test-enable --test-tags prueba_cun --stop-after-init
```

Los tags están en cada clase de test (`@tagged('prueba_cun')`). Si querés correr solo un test específico mientras debugueás, podés filtrar más fino con `--test-tags prueba_cun.TestExternalOrder.test_create_order_happy_path` (Odoo soporta esa sintaxis).

## Cosas que conscientemente no hace este módulo

No hay rate limiting. Si un cliente se vuelve loco y manda 10.000 requests por segundo, no hay nada que lo frene. En producción real esto sería un nginx adelante o un módulo OCA tipo `auth_brute_force`.

La API key viaja en el header en claro. Asumimos que el transporte es HTTPS. Si en algún momento se piensa en exponer esto a internet sin TLS, hay que repensar a un esquema HMAC con timestamp para evitar replay.

No hay paginación porque no hay listado — solo se consultan órdenes una a una por `external_id`. El día que se quiera un `GET /api/v1/orders` que liste todas, hay que pensar en `limit/offset` o paginación por cursor.

El reproceso es manual desde la UI (botón "Reprocesar" en la orden). Sería lindo un cron que reintente automáticamente las que quedaron en error después de N minutos, pero eso es trabajo para una segunda versión.

Multi-moneda no está soportado. Todo asume la moneda de la compañía. Si el sistema externo manda pedidos en USD pero Odoo está en COP, el monto va a quedar mal interpretado. Para arreglarlo hay que aceptar `currency_code` en el payload y resolverlo contra `res.currency`.

## Glosario

`external_id`: identificador de la orden en el sistema externo. Es la llave única acá adentro.

`default_code`: campo "Referencia interna" del producto en Odoo. Lo usamos como llave para buscar productos. Es más estable que el nombre y permite que el sistema externo no necesite conocer los IDs internos de Odoo.

`VAT`: en Odoo es `res.partner.vat`. En contexto colombiano es el NIT.

`Staging`: patrón de integración donde guardás el dato externo tal como llegó, antes de transformarlo. Permite reprocesar y auditar sin depender de que la transformación haya sido perfecta.
