# Prueba CUN — Integración de Pedidos B2B (Odoo 15)

Módulo de Odoo 15 que expone una API REST para recibir órdenes de un sistema externo, validarlas, crear `sale.order` y dejar trazabilidad completa.

Entrega para la prueba técnica de la CUN.

## Tabla de contenido

- [Qué resuelve](#qué-resuelve)
- [Instalación rápida](#instalación-rápida)
- [Configuración](#configuración)
- [Cómo se prueba](#cómo-se-prueba)
- [Estructura del módulo](#estructura-del-módulo)
- [Decisiones técnicas](#decisiones-técnicas)
- [Tests](#tests)
- [SQL analítico](#sql-analítico)
- [Documentación adicional](#documentación-adicional)

## Qué resuelve

Una empresa de distribución B2B necesita que los pedidos generados en una plataforma externa lleguen como `sale.order` a su Odoo, sin intervención manual, sin duplicados y con trazabilidad de cada intento.

El módulo expone tres endpoints:

| Método | Ruta | Propósito |
|--------|------|-----------|
| `GET`  | `/api/v1/health` | Ping (sin auth). |
| `POST` | `/api/v1/orders` | Recibir una orden y procesarla. |
| `GET`  | `/api/v1/orders/<external_id>` | Consultar estado de procesamiento. |

Detalles completos en [`docs/api.md`](docs/api.md).

## Instalación rápida

**Requisitos:** Odoo 15, Python 3.8+, PostgreSQL.

1. Coloca la carpeta `prueba_cun` en tu `addons_path` (en este proyecto está en `D:\nivus\nivuserp\prueba_cun`).
2. Crea una base de datos con datos demo (necesaria para tener productos de prueba):
   - Abre `http://localhost:8069/web/database/manager`.
   - "Create Database" → marca **Load demonstration data**.
   - En este proyecto la BD se llama `prueba_tecnica_cun`.
3. Reinicia Odoo y, en **Apps**, actualiza la lista y busca **"Prueba CUN"** → Install.

## Configuración

La API se autentica con una **API key** que viaja en el header `X-API-Key`.

Para cambiarla:

1. **Ajustes → General Settings → pestaña "Prueba CUN"** → campo *API Key*.
2. O bien desde **Técnico → Parámetros del sistema** buscando la clave `prueba_cun.api_key`.

El módulo se instala con una key de ejemplo (`cambiame-en-ajustes-prueba-cun-2026`) que debes cambiar antes de cualquier uso real.

## Cómo se prueba

### 1) Con Postman

Importa `docs/postman_collection.json` (en este repo). La colección trae 6 requests listos:

- Health check.
- Crear orden válida.
- Crear orden duplicada (verifica idempotencia).
- Crear orden con producto inexistente (verifica validación).
- Consultar estado.
- Auth fallida.

Configura la variable de colección `base_url` (por defecto `http://localhost:8069`) y `api_key`.

### 2) Con `curl`

```bash
# Health
curl http://localhost:8069/api/v1/health

# Crear orden (necesitas un producto con default_code='CONSU-001'; los demo data de Odoo traen varios)
curl -X POST http://localhost:8069/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-API-Key: cambiame-en-ajustes-prueba-cun-2026" \
  -d '{
    "external_id": "DEMO-001",
    "partner": {
      "name": "Distribuidora Demo SAS",
      "vat": "900111222",
      "email": "compras@demo.com"
    },
    "lines": [
      {"product_code": "CONSU-001", "quantity": 5, "price_unit": 95.0}
    ]
  }'

# Consultar estado
curl http://localhost:8069/api/v1/orders/DEMO-001 \
  -H "X-API-Key: cambiame-en-ajustes-prueba-cun-2026"
```

### 3) Desde la UI de Odoo

En el menú **Prueba CUN → Órdenes externas** verás cada orden recibida con su estado, payload original, SO generada y bitácora completa.

## Estructura del módulo

```
prueba_cun/
├── __manifest__.py
├── __init__.py
├── controllers/
│   └── api.py                          ← endpoints REST
├── models/
│   ├── external_order.py               ← modelo principal + flujo de negocio
│   ├── integration_log.py              ← bitácora append-only
│   └── res_config_settings.py          ← UI para la API key
├── views/                              ← vistas, menús, settings
├── security/
│   └── ir.model.access.csv
├── data/
│   └── ir_config_parameter.xml         ← API key por defecto
├── tests/
│   ├── test_external_order.py          ← tests del modelo (unitarios)
│   └── test_api.py                     ← tests del controlador (HTTP)
├── sql/
│   └── analytics.sql                   ← queries analíticas + nota Oracle↔PG
├── docs/
│   ├── api.md                          ← especificación de la API
│   ├── postman_collection.json         ← colección lista para importar
│   └── diagrama.png                    ← diagrama de la solución
├── AGENTS.md                           ← guía para que una IA entienda el código
├── SKILLS.md                           ← documentación del uso de IA en este proyecto
└── README.md                           ← este archivo
```

## Decisiones técnicas

Resumen rápido. La justificación detallada está en [`AGENTS.md`](AGENTS.md).

| Decisión | Por qué |
|---------|---------|
| Modelo `external.order` separado de `sale.order` | Quiero conservar el payload externo aunque la SO se cancele o se borre. La integración debe ser auditable independientemente del estado de Odoo. |
| `external_id` con índice único en BD | La garantía dura contra duplicados. No me fío solo de checks en Python. |
| API key en header, no OAuth/JWT | Para una integración server-to-server entre sistemas internos, una API key rotable es suficiente y simple. JWT sería overkill aquí. |
| `type='http'` con `Response()` manual | Quería devolver JSON plano (no el envoltorio jsonrpc de Odoo) con control total de los HTTP status codes. |
| Lookup de cliente por VAT, lookup de producto por `default_code` | En B2B Colombia, el NIT es la llave del cliente. El `default_code` es lo más estable para productos. |
| Producto inexistente → error de validación | El PDF dice "validar la existencia". Crear productos en runtime sería peligroso (datos sucios, precios sin auditoría). |
| Bitácora en tabla aparte | Permite loggear eventos que no producen orden (auth fallida, JSON inválido). Y mantiene `external.order` limpia. |
| Tests del modelo separados de tests HTTP | `TransactionCase` (rápido) para la lógica de negocio. `HttpCase` (más lento, levanta servidor) solo para verificar el plumbing de la API. |

## Tests

```bash
# Desde la raíz de Odoo, con tu config:
python odoo-bin -c D:\nivus\nivus-config.conf \
  -d prueba_tecnica_cun \
  -i prueba_cun \
  --test-enable \
  --test-tags prueba_cun \
  --stop-after-init
```

Cobertura: happy paths, idempotencia, validaciones (faltantes/inválidas), reproceso después de crear el producto, auth, mapeo HTTP de estados.

## SQL analítico

Ver [`sql/analytics.sql`](sql/analytics.sql). Incluye:

1. Resumen general por estado.
2. Volumen diario últimos 30 días.
3. Top 10 productos pedidos vía integración.
4. Top clientes B2B.
5. Análisis de errores agrupados.
6. Tiempo promedio de procesamiento.
7. Drill-down de eventos de error.
8. Órdenes "colgadas" (pendientes hace más de 5 min).

Además, una nota sobre **cómo adaptaría el análisis a un escenario Oracle ↔ PostgreSQL** (al final del archivo).

## Documentación adicional

- [`docs/api.md`](docs/api.md) — Especificación de los endpoints (requests, responses, códigos).
- [`docs/postman_collection.json`](docs/postman_collection.json) — Colección Postman para probar la API.
- [`docs/diagrama.png`](docs/diagrama.png) — Diagrama lógico y de relación de datos.
- [`AGENTS.md`](AGENTS.md) — Documentación para que una IA pueda entender, mantener y extender el módulo.
- [`SKILLS.md`](SKILLS.md) — Cómo usé IA durante el desarrollo.

---

**Autor:** Dagoberto · Prueba técnica CUN · Odoo 15
