-- ============================================================================
-- Consultas SQL analíticas sobre la integración prueba_cun
-- ============================================================================
-- Estas consultas corren directo contra PostgreSQL (la BD de Odoo).
-- Pensadas para correrlas desde la opción "Tech > Query" del backend,
-- desde pgAdmin, o desde el shell de Odoo con env.cr.execute(...).
--
-- Convención de nombres en la BD (Odoo 15):
--   prueba_cun_external_order   <- prueba_cun.external.order
--   prueba_cun_integration_log  <- prueba_cun.integration.log
-- ============================================================================


-- ----------------------------------------------------------------------------
-- 1) Resumen general de procesamiento
-- ----------------------------------------------------------------------------
-- KPI rápido: cuántas órdenes hay en cada estado y su % del total.
-- Útil como primera mirada al pedir "¿cómo va la integración?".
SELECT
    state,
    COUNT(*)                                          AS total,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS porcentaje
FROM prueba_cun_external_order
GROUP BY state
ORDER BY total DESC;


-- ----------------------------------------------------------------------------
-- 2) Volumen diario de la integración (últimos 30 días)
-- ----------------------------------------------------------------------------
-- Tendencia: cuántas órdenes recibidas, exitosas, con error y duplicadas por día.
-- Sirve para detectar picos, caídas o regresiones tras un deploy.
SELECT
    DATE(create_date)                                          AS dia,
    COUNT(*)                                                   AS recibidas,
    COUNT(*) FILTER (WHERE state = 'done')                     AS exitosas,
    COUNT(*) FILTER (WHERE state = 'error')                    AS con_error,
    COUNT(*) FILTER (WHERE state = 'duplicated')               AS duplicadas,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE state = 'done')
        / NULLIF(COUNT(*), 0),
        2
    )                                                          AS tasa_exito_pct
FROM prueba_cun_external_order
WHERE create_date >= NOW() - INTERVAL '30 days'
GROUP BY DATE(create_date)
ORDER BY dia DESC;


-- ----------------------------------------------------------------------------
-- 3) Top 10 productos más pedidos vía integración
-- ----------------------------------------------------------------------------
-- Cruzamos contra sale.order_line para ver qué productos llegan más por la API.
-- Solo cuento las SO que vinieron por la integración (las que tienen client_order_ref).
SELECT
    pt.default_code                       AS codigo,
    pt.name->>'es_CO'                     AS producto,   -- 'name' es jsonb (i18n) en v15+
    SUM(sol.product_uom_qty)              AS unidades_totales,
    COUNT(DISTINCT so.id)                 AS ordenes,
    ROUND(SUM(sol.price_total)::numeric, 2) AS ventas_totales
FROM sale_order so
JOIN sale_order_line sol  ON sol.order_id = so.id
JOIN product_product pp   ON pp.id = sol.product_id
JOIN product_template pt  ON pt.id = pp.product_tmpl_id
JOIN prueba_cun_external_order eo ON eo.sale_order_id = so.id
WHERE eo.state = 'done'
GROUP BY pt.default_code, pt.name
ORDER BY unidades_totales DESC
LIMIT 10;


-- ----------------------------------------------------------------------------
-- 4) Top clientes B2B por volumen de integración
-- ----------------------------------------------------------------------------
-- Quiénes nos están enviando más órdenes desde la plataforma externa.
SELECT
    rp.vat                                  AS nit,
    rp.name                                 AS cliente,
    COUNT(*)                                AS total_ordenes,
    COUNT(*) FILTER (WHERE eo.state='done') AS ordenes_exitosas,
    SUM(so.amount_total) FILTER (WHERE eo.state='done') AS monto_total
FROM prueba_cun_external_order eo
JOIN res_partner rp ON rp.id = eo.partner_id
LEFT JOIN sale_order so ON so.id = eo.sale_order_id
GROUP BY rp.vat, rp.name
ORDER BY total_ordenes DESC
LIMIT 20;


-- ----------------------------------------------------------------------------
-- 5) Análisis de errores por tipo
-- ----------------------------------------------------------------------------
-- Agrupa órdenes con error por la primera línea del error_message.
-- Permite ver patrones: "¿es siempre el mismo producto que falla?
-- ¿es siempre el mismo VAT mal formado?".
SELECT
    SPLIT_PART(error_message, E'\n', 1)  AS error_principal,
    COUNT(*)                              AS ocurrencias,
    MIN(create_date)                      AS primera_vez,
    MAX(create_date)                      AS ultima_vez
FROM prueba_cun_external_order
WHERE state = 'error'
GROUP BY SPLIT_PART(error_message, E'\n', 1)
ORDER BY ocurrencias DESC
LIMIT 20;


-- ----------------------------------------------------------------------------
-- 6) Tiempo promedio de procesamiento
-- ----------------------------------------------------------------------------
-- Cuánto tarda en promedio una orden desde que se recibe hasta que se procesa.
-- Mide salud del pipeline: si crece mucho, hay cuellos de botella.
SELECT
    DATE_TRUNC('day', create_date)                                AS dia,
    COUNT(*)                                                      AS procesadas,
    ROUND(AVG(EXTRACT(EPOCH FROM (processed_date - create_date)))::numeric, 2)
                                                                  AS segundos_promedio,
    ROUND(MAX(EXTRACT(EPOCH FROM (processed_date - create_date)))::numeric, 2)
                                                                  AS segundos_max
FROM prueba_cun_external_order
WHERE state = 'done'
  AND processed_date IS NOT NULL
  AND create_date >= NOW() - INTERVAL '30 days'
GROUP BY DATE_TRUNC('day', create_date)
ORDER BY dia DESC;


-- ----------------------------------------------------------------------------
-- 7) Eventos de error recientes (drill-down a la bitácora)
-- ----------------------------------------------------------------------------
-- Los últimos 50 eventos a nivel error para auditar problemas en vivo.
SELECT
    log.create_date,
    log.external_id,
    log.endpoint,
    log.http_status,
    log.message
FROM prueba_cun_integration_log log
WHERE log.level = 'error'
ORDER BY log.create_date DESC
LIMIT 50;


-- ----------------------------------------------------------------------------
-- 8) Órdenes pendientes (recibidas pero no procesadas)
-- ----------------------------------------------------------------------------
-- Si por alguna razón quedan órdenes en 'received' o 'processing' por mucho tiempo,
-- algo se quedó colgado. Esta query es candidato a un cron de alerta.
SELECT
    external_id,
    state,
    create_date,
    NOW() - create_date AS antiguedad
FROM prueba_cun_external_order
WHERE state IN ('received', 'processing')
  AND create_date < NOW() - INTERVAL '5 minutes'
ORDER BY create_date ASC;


-- ============================================================================
-- NOTA: Adaptación Oracle <-> PostgreSQL
-- ============================================================================
--
-- Si las órdenes externas vinieran originalmente de un Oracle (escenario típico
-- en empresas con ERP legado) y necesitáramos compararlas o sincronizarlas con
-- nuestra base PostgreSQL de Odoo, hay tres caminos según el caso:
--
-- 1) Oracle Foreign Data Wrapper (oracle_fdw)
--    -----------------------------------------
--    Extensión de PostgreSQL que monta tablas de Oracle como "foreign tables".
--    Se consultan con SQL normal desde PG.
--
--    CREATE EXTENSION oracle_fdw;
--    CREATE SERVER ora_legacy
--        FOREIGN DATA WRAPPER oracle_fdw
--        OPTIONS (dbserver '//host:1521/ORCL');
--    CREATE USER MAPPING FOR odoo
--        SERVER ora_legacy
--        OPTIONS (user 'lectura', password '***');
--    CREATE FOREIGN TABLE ext_orders_ora (
--        external_id  VARCHAR2(64),
--        partner_vat  VARCHAR2(20),
--        status       VARCHAR2(20),
--        created_at   TIMESTAMP
--    ) SERVER ora_legacy OPTIONS (schema 'INTEG', table 'ORDERS');
--
--    Ventaja: consultas ad-hoc cruzando ambas BDs sin ETL.
--    Desventaja: latencia (cada query golpea Oracle).
--    Recomendado para: comparaciones puntuales, reconciliación manual.
--
--
-- 2) ETL programado (mi recomendación para producción)
--    -------------------------------------------------
--    Un job (Airflow, cron + Python con cx_Oracle/oracledb + psycopg2, o un servicio
--    de mensajería tipo Kafka Connect) que cada N minutos lee de Oracle y empuja a
--    nuestra API /api/v1/orders. Reusa exactamente la misma puerta de entrada que
--    cualquier otro sistema externo: no hay código especial.
--
--    Ventaja: aprovecha la idempotencia que ya implementamos (external_id único).
--    Desacopla Oracle de Odoo: si Oracle cae, Odoo sigue funcionando.
--    Desventaja: latencia de minutos, no tiempo real.
--    Recomendado para: integración estable y mantenible a largo plazo.
--
--
-- 3) Diferencias de sintaxis a tener en cuenta al adaptar las queries de arriba:
--    --------------------------------------------------------------------------
--      PostgreSQL                       Oracle equivalente
--      ----------------                 ---------------------------
--      NOW()                            SYSDATE  /  CURRENT_TIMESTAMP
--      DATE(col)                        TRUNC(col)
--      DATE_TRUNC('day', col)           TRUNC(col, 'DD')
--      INTERVAL '30 days'               INTERVAL '30' DAY
--      COUNT(*) FILTER (WHERE ...)      COUNT(CASE WHEN ... THEN 1 END)
--      LIMIT n                          FETCH FIRST n ROWS ONLY (12c+)  /  ROWNUM <= n
--      jsonb operators (->, ->>)        JSON_VALUE(col, '$.path')
--      SPLIT_PART(s, sep, n)            REGEXP_SUBSTR(s, '[^X]+', 1, n)
--      EXTRACT(EPOCH FROM ts)           (ts - DATE '1970-01-01') * 86400
--      ::numeric                        CAST(... AS NUMBER)
--
--    Las queries 2, 5, 6 y 8 usan features específicas de PostgreSQL
--    (FILTER clause, jsonb ->>, INTERVAL literal). Migrarlas a Oracle requiere
--    los reemplazos de la tabla.
-- ============================================================================
