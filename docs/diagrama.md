# Diagrama lógico y de relación de datos

Dos diagramas: el **flujo de la integración** (qué pasa cuando llega un pedido) y el **modelo de datos** (qué tablas se tocan).

Ambos están en Mermaid para que GitHub los renderice solo. Para la entrevista los voy a exportar también a PNG con draw.io para tener una versión más vistosa.

---

## 1) Flujo de la integración

```mermaid
flowchart TD
    A[Sistema externo<br/>Plataforma B2B] -->|POST /api/v1/orders<br/>JSON + X-API-Key| B[Controlador<br/>controllers/api.py]

    B --> C{API key<br/>válida?}
    C -->|No| C1[HTTP 401<br/>+ log error]
    C -->|Sí| D{JSON<br/>válido?}
    D -->|No| D1[HTTP 400<br/>+ log error]
    D -->|Sí| E[external.order.<br/>process_payload]

    E --> F{external_id<br/>existe ya?}
    F -->|Sí, state=done| F1[HTTP 200<br/>status=duplicated<br/>+ log info]
    F -->|No, o en error| G[Crear/actualizar<br/>external.order<br/>state=processing]

    G --> H[Validar payload<br/>VAT, productos, qty, price]
    H -->|Errores| H1[HTTP 400<br/>state=error<br/>+ log warning]
    H -->|OK| I[Buscar partner<br/>por VAT]

    I --> J{Existe?}
    J -->|Sí| K[Reusar partner]
    J -->|No| L[Crear partner]
    K --> M[Buscar productos<br/>por default_code]
    L --> M
    M --> N[Crear sale.order<br/>con sus líneas]

    N --> O[external.order:<br/>state=done<br/>sale_order_id=X]
    O --> P[HTTP 201<br/>+ log info]

    style C1 fill:#ffe0e0
    style D1 fill:#ffe0e0
    style H1 fill:#fff0d0
    style F1 fill:#e0e0ff
    style P fill:#d0ffd0
```

**Notas del flujo:**

- **Idempotencia**: el primer chequeo después de pasar auth es buscar el `external_id`. Si ya existe procesada, no se ejecuta nada — se devuelve el resultado anterior.
- **Trazabilidad**: cada nodo de decisión escribe en `integration.log`. Incluso los rechazos por auth quedan registrados.
- **Atomicidad**: si la creación de la SO falla a mitad, la transacción de Odoo hace rollback. La `external.order` queda con `state=error` y el `error_message`.

---

## 2) Modelo de datos

```mermaid
erDiagram
    EXTERNAL_ORDER ||--o{ INTEGRATION_LOG : "genera eventos"
    EXTERNAL_ORDER }o--|| RES_PARTNER : "asocia/crea"
    EXTERNAL_ORDER }o--|| SALE_ORDER : "produce"
    SALE_ORDER }o--|| RES_PARTNER : "factura a"
    SALE_ORDER ||--o{ SALE_ORDER_LINE : "tiene"
    SALE_ORDER_LINE }o--|| PRODUCT_PRODUCT : "vende"

    EXTERNAL_ORDER {
        int id PK
        varchar external_id UK "índice único"
        varchar state "received/done/error/duplicated"
        int sale_order_id FK "nullable"
        int partner_id FK "nullable"
        text raw_payload "JSON original"
        text partner_payload
        text lines_payload
        text error_message
        datetime create_date
        datetime processed_date
    }

    INTEGRATION_LOG {
        int id PK
        varchar external_id "indexado"
        int external_order_id FK "nullable"
        varchar endpoint
        varchar level "info/warning/error"
        text message
        text request_payload
        text response_payload
        int http_status
        datetime create_date
    }

    RES_PARTNER {
        int id PK
        varchar name
        varchar vat "llave de lookup"
        varchar email
    }

    SALE_ORDER {
        int id PK
        varchar name
        int partner_id FK
        varchar client_order_ref "= external_id"
        varchar state
    }

    SALE_ORDER_LINE {
        int id PK
        int order_id FK
        int product_id FK
        numeric product_uom_qty
        numeric price_unit
    }

    PRODUCT_PRODUCT {
        int id PK
        varchar default_code "llave de lookup"
        varchar name
        numeric list_price
    }
```

**Notas del modelo:**

- **Tablas nuevas (del módulo prueba_cun):**
  - `external_order` — staging append + estado.
  - `integration_log` — bitácora append-only.
- **Tablas reutilizadas de Odoo:**
  - `res.partner` — clientes.
  - `sale.order` + `sale.order.line` — órdenes de venta.
  - `product.product` — productos (no se crean, solo lookup).
- **Convención Odoo:** los puntos en los nombres de modelo (`prueba_cun.external.order`) se vuelven guiones bajos en PostgreSQL (`prueba_cun_external_order`).

---

## 3) Decisión clave del modelo: por qué `external.order` separado de `sale.order`

Podría haber metido todo en `sale.order` con campos custom (`x_external_id`, `x_raw_payload`). No lo hice por estas razones:

1. **Auditabilidad independiente.** Si un usuario cancela o borra la SO desde Odoo, quiero conservar la traza de que llegó la orden externa, qué se intentó y cuándo. Una tabla separada me lo garantiza.

2. **Reproceso limpio.** Si la primera vez el procesamiento falla (ej. producto faltante), puedo reintentar sin tocar el ciclo de vida de `sale.order`.

3. **Bajo acoplamiento.** El día que el negocio decida que cierto tipo de orden externa **no** debe crear una SO sino una `purchase.order` (por ejemplo), la lógica vive en mi modelo y `external.order` queda intacta.

4. **Trazabilidad multi-intento.** Múltiples logs apuntan a la misma `external.order` (one-to-many). Si guardara todo en `sale.order` no podría representar limpiamente "esta SO existe pero el primer intento de crearla falló por X".

El trade-off: una tabla más, un poco más de joins. A cambio: separación de concerns y reusabilidad.
