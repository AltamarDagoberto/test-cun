# API — Prueba CUN

REST + JSON. Base URL típica: `http://localhost:8069` (sin trailing slash).

## Autenticación

Todas las rutas excepto `/api/v1/health` requieren el header:

```
X-API-Key: <tu-api-key>
```

La key se configura en **Ajustes → Prueba CUN → API Key**.

Respuestas de error de autenticación:

| Caso | HTTP | Body |
|------|------|------|
| Header ausente | 401 | `{"status":"error","errors":["API key inválida o ausente."]}` |
| Header con valor incorrecto | 401 | igual que arriba |
| Sin API key configurada en Odoo | 500 | `{"status":"error","errors":["API key no configurada en Odoo."]}` |

---

## `GET /api/v1/health`

Verifica que el servicio responde. No requiere autenticación a propósito (lo usan monitores externos).

**Response 200:**

```json
{ "status": "ok", "service": "prueba_cun" }
```

---

## `POST /api/v1/orders`

Recibe una orden del sistema externo. Valida, crea/asocia cliente y productos, y genera la `sale.order` en Odoo.

### Request

**Headers:**

```
Content-Type: application/json
X-API-Key: <api-key>
```

**Body:**

```json
{
  "external_id": "EXT-2026-00123",
  "partner": {
    "name": "Distribuidora Andina SAS",
    "vat": "900123456",
    "email": "compras@andina.com",
    "phone": "+57 3001234567",
    "street": "Cra 7 # 12-34",
    "city": "Bogotá",
    "company_type": "company"
  },
  "lines": [
    {
      "product_code": "CONSU-001",
      "quantity": 10,
      "price_unit": 95.50,
      "description": "Caja x 6 unidades"
    },
    {
      "product_code": "CONSU-002",
      "quantity": 3
    }
  ]
}
```

### Campos

| Campo | Tipo | Obligatorio | Notas |
|-------|------|:-----------:|-------|
| `external_id` | string | ✅ | Llave única. Idempotente: mismo `external_id` no se reprocesa. |
| `partner.name` | string | ✅ | Razón social. |
| `partner.vat` | string | ✅ | NIT. Es la llave para buscar al cliente en Odoo. Si no existe, se crea. |
| `partner.email` | string | ❌ | Se guarda si viene. |
| `partner.phone` | string | ❌ | |
| `partner.street` | string | ❌ | |
| `partner.city` | string | ❌ | |
| `partner.company_type` | `company` \| `person` | ❌ | Default `company`. |
| `lines[].product_code` | string | ✅ | Se busca por `product.default_code`. Si no existe, error 400. |
| `lines[].quantity` | number | ✅ | Debe ser > 0. |
| `lines[].price_unit` | number | ❌ | Si no viene, se usa la lista de precios de Odoo. Si viene, debe ser ≥ 0. |
| `lines[].description` | string | ❌ | Si no viene, se usa el nombre del producto. |

### Responses

#### 201 Created — Orden creada correctamente

```json
{
  "status": "ok",
  "external_id": "EXT-2026-00123",
  "sale_order_id": 42,
  "sale_order_name": "S00042",
  "errors": []
}
```

#### 200 OK — Orden duplicada (idempotencia)

Se devolvió 200 (no 201) porque NO se creó nada nuevo; se devuelve el resultado anterior.

```json
{
  "status": "duplicated",
  "external_id": "EXT-2026-00123",
  "sale_order_id": 42,
  "errors": []
}
```

#### 400 Bad Request — Validación falló

Todos los errores del payload van juntos en el array `errors` para que el cliente los corrija en una sola pasada.

```json
{
  "status": "validation_error",
  "external_id": "EXT-2026-00999",
  "sale_order_id": null,
  "errors": [
    "Falta el VAT (NIT) del cliente.",
    "Línea 1: producto con código 'NOEXISTE-X' no existe en Odoo.",
    "Línea 2: cantidad debe ser mayor que cero (recibido: 0)."
  ]
}
```

#### 401 Unauthorized

```json
{ "status": "error", "errors": ["API key inválida o ausente."] }
```

#### 500 Internal Server Error

Error inesperado del servidor. El detalle queda registrado en la bitácora (`Prueba CUN → Bitácora`) para auditoría.

```json
{
  "status": "error",
  "external_id": "EXT-2026-00123",
  "sale_order_id": null,
  "errors": ["<descripción del error>"]
}
```

---

## `GET /api/v1/orders/<external_id>`

Consulta el estado de procesamiento de una orden previamente enviada.

### Request

```
GET /api/v1/orders/EXT-2026-00123
X-API-Key: <api-key>
```

### Response 200

```json
{
  "status": "ok",
  "external_id": "EXT-2026-00123",
  "state": "done",
  "sale_order_id": 42,
  "sale_order_name": "S00042",
  "partner_id": 87,
  "error_message": null,
  "processed_date": "2026-05-14 13:25:00",
  "create_date": "2026-05-14 13:24:58"
}
```

Posibles valores de `state`:

| Estado | Significado |
|--------|-------------|
| `received` | Llegó pero no se ha empezado a procesar. (Estado transitorio.) |
| `processing` | En proceso. (Transitorio.) |
| `done` | Procesada con éxito, hay SO creada. |
| `error` | Falló. Ver `error_message`. Puede reprocesarse desde la UI. |
| `duplicated` | Llegó un duplicado y se ignoró. |

### Response 404

```json
{
  "status": "not_found",
  "external_id": "NO-EXISTE",
  "errors": ["No existe una orden con este external_id."]
}
```

---

## Tabla resumen de códigos HTTP

| HTTP | Cuándo |
|------|--------|
| 200  | Health, GET status existente, duplicada idempotente. |
| 201  | Orden creada con éxito. |
| 400  | Validación fallida o JSON malformado. |
| 401  | API key inválida o ausente. |
| 404  | external_id no encontrado en GET. |
| 500  | Error inesperado o API key no configurada en Odoo. |

## Garantías

- **Idempotencia.** Reenviar la misma orden (mismo `external_id`) no produce duplicados ni efectos secundarios. La segunda vez se responde 200 con `status:"duplicated"` y la SO original.
- **Trazabilidad.** Cada request — exitoso o fallido — queda en `prueba_cun.integration.log` con request y response serializados.
- **Atomicidad.** Si la creación de la SO falla a mitad de transacción, Odoo hace rollback. La `external.order` queda en estado `error` con el mensaje, sin SO ni partner huérfanos por el lado de la integración.
