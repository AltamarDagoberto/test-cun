# -*- coding: utf-8 -*-
"""Tests del modelo external.order y su lógica de procesamiento.

Estos tests NO usan HTTP. Llaman directamente al método process_payload
del modelo, que es donde vive la lógica. Esto los hace rápidos y aislados
de problemas de red/auth.
"""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'prueba_cun')
class TestExternalOrder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ExternalOrder = cls.env['prueba_cun.external.order']
        cls.Partner = cls.env['res.partner']
        cls.Product = cls.env['product.product']

        # Producto de prueba con código fijo. default_code es el lookup.
        cls.product = cls.Product.create({
            'name': "Producto Prueba CUN",
            'default_code': 'CUN-001',
            'list_price': 100.0,
            'type': 'consu',
        })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _payload(self, **overrides):
        """Genera un payload base válido. Acepta overrides para casos negativos."""
        base = {
            'external_id': 'EXT-TEST-001',
            'partner': {
                'name': "Cliente Test SAS",
                'vat': '900123456',
                'email': 'cliente@test.com',
            },
            'lines': [
                {'product_code': 'CUN-001', 'quantity': 2, 'price_unit': 95.0},
            ],
        }
        base.update(overrides)
        return base

    # ------------------------------------------------------------------
    # Casos felices
    # ------------------------------------------------------------------
    def test_create_order_happy_path(self):
        """Payload válido -> SO creada y external_order en estado done."""
        result = self.ExternalOrder.process_payload(self._payload())

        self.assertEqual(result['status'], 'ok')
        self.assertTrue(result['sale_order_id'])
        self.assertFalse(result['errors'])

        order = self.ExternalOrder.search([('external_id', '=', 'EXT-TEST-001')])
        self.assertEqual(len(order), 1)
        self.assertEqual(order.state, 'done')
        self.assertTrue(order.sale_order_id)
        self.assertEqual(order.sale_order_id.client_order_ref, 'EXT-TEST-001')
        self.assertEqual(len(order.sale_order_id.order_line), 1)
        self.assertEqual(order.sale_order_id.order_line.product_uom_qty, 2.0)
        self.assertEqual(order.sale_order_id.order_line.price_unit, 95.0)

    def test_partner_is_created_when_not_exists(self):
        """Si el VAT no existe en res.partner, el cliente se crea."""
        # Aseguro que no existe previamente.
        self.assertFalse(self.Partner.search([('vat', '=', '900999888')]))

        payload = self._payload()
        payload['external_id'] = 'EXT-PARTNER-NEW'
        payload['partner']['vat'] = '900999888'
        payload['partner']['name'] = "Cliente Nuevo SAS"

        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'ok')

        partner = self.Partner.search([('vat', '=', '900999888')])
        self.assertEqual(len(partner), 1)
        self.assertEqual(partner.name, "Cliente Nuevo SAS")

    def test_partner_is_reused_when_exists(self):
        """Si el VAT ya existe, se asocia el cliente existente, NO se duplica."""
        existing = self.Partner.create({
            'name': "Cliente Ya Existe SA",
            'vat': '900777666',
        })

        payload = self._payload()
        payload['external_id'] = 'EXT-PARTNER-EXIST'
        payload['partner']['vat'] = '900777666'
        # Cambio el nombre a propósito para verificar que NO se actualiza.
        payload['partner']['name'] = "Nombre Distinto"

        self.ExternalOrder.process_payload(payload)

        partners = self.Partner.search([('vat', '=', '900777666')])
        self.assertEqual(len(partners), 1, "No debe duplicar el cliente.")
        self.assertEqual(partners.name, "Cliente Ya Existe SA",
                         "No debe modificar el cliente existente.")

    # ------------------------------------------------------------------
    # Idempotencia
    # ------------------------------------------------------------------
    def test_duplicate_external_id_returns_duplicated(self):
        """Mismo external_id procesado dos veces -> el segundo es 'duplicated'."""
        payload = self._payload()
        payload['external_id'] = 'EXT-DUP-001'

        first = self.ExternalOrder.process_payload(payload)
        self.assertEqual(first['status'], 'ok')

        second = self.ExternalOrder.process_payload(payload)
        self.assertEqual(second['status'], 'duplicated')
        self.assertEqual(second['sale_order_id'], first['sale_order_id'])

        # Verifico que solo hay UNA orden externa y UNA SO.
        orders = self.ExternalOrder.search([('external_id', '=', 'EXT-DUP-001')])
        self.assertEqual(len(orders), 1)

    # ------------------------------------------------------------------
    # Validaciones
    # ------------------------------------------------------------------
    def test_missing_external_id(self):
        payload = self._payload()
        del payload['external_id']
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')

    def test_missing_partner_vat(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-NO-VAT'
        del payload['partner']['vat']
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')
        self.assertTrue(any('VAT' in e or 'NIT' in e for e in result['errors']))

    def test_product_not_found(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-PROD-MISSING'
        payload['lines'] = [{'product_code': 'NOEXISTE-999', 'quantity': 1}]
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')
        self.assertTrue(any('NOEXISTE-999' in e for e in result['errors']))

    def test_negative_quantity(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-NEG-QTY'
        payload['lines'][0]['quantity'] = -5
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')

    def test_zero_quantity(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-ZERO-QTY'
        payload['lines'][0]['quantity'] = 0
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')

    def test_negative_price(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-NEG-PRICE'
        payload['lines'][0]['price_unit'] = -10
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')

    def test_no_lines(self):
        payload = self._payload()
        payload['external_id'] = 'EXT-NO-LINES'
        payload['lines'] = []
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')

    def test_validation_collects_all_errors(self):
        """Múltiples errores en el mismo payload se reportan todos juntos."""
        payload = {
            'external_id': 'EXT-MULTI-ERR',
            'partner': {},  # sin name ni vat
            'lines': [
                {'product_code': 'NOEXISTE', 'quantity': -1},
            ],
        }
        result = self.ExternalOrder.process_payload(payload)
        self.assertEqual(result['status'], 'validation_error')
        # Esperamos al menos 4 errores: name, vat, product, qty.
        self.assertGreaterEqual(len(result['errors']), 4)

    # ------------------------------------------------------------------
    # Trazabilidad
    # ------------------------------------------------------------------
    def test_logs_are_created(self):
        """Cada procesamiento deja eventos en la bitácora."""
        Log = self.env['prueba_cun.integration.log']
        before = Log.search_count([])

        self.ExternalOrder.process_payload(self._payload(external_id='EXT-LOG-1'))

        after = Log.search_count([])
        self.assertGreater(after, before, "Debe haber al menos un log nuevo.")

    def test_error_keeps_payload_for_reprocess(self):
        """Una orden con error guarda su raw_payload para poder reprocesarla."""
        payload = self._payload()
        payload['external_id'] = 'EXT-WILL-FAIL'
        payload['lines'] = [{'product_code': 'NOEXISTE-X', 'quantity': 1}]

        self.ExternalOrder.process_payload(payload)
        order = self.ExternalOrder.search([('external_id', '=', 'EXT-WILL-FAIL')])
        self.assertEqual(order.state, 'error')
        self.assertTrue(order.raw_payload, "Debe conservar el payload original.")
        self.assertTrue(order.error_message)

    def test_reprocess_after_fixing_product(self):
        """Si una orden falló por producto faltante y luego se crea el producto,
        el reproceso debe funcionar."""
        payload = self._payload()
        payload['external_id'] = 'EXT-FIX-AND-RETRY'
        payload['lines'] = [{'product_code': 'CUN-NEW-002', 'quantity': 1}]

        first = self.ExternalOrder.process_payload(payload)
        self.assertEqual(first['status'], 'validation_error')

        # Creo el producto que faltaba.
        self.Product.create({
            'name': "Producto creado después",
            'default_code': 'CUN-NEW-002',
            'list_price': 50.0,
            'type': 'consu',
        })

        # Reprocesa (vía botón action_reprocess o llamando otra vez).
        second = self.ExternalOrder.process_payload(payload)
        self.assertEqual(second['status'], 'ok')

        order = self.ExternalOrder.search([('external_id', '=', 'EXT-FIX-AND-RETRY')])
        self.assertEqual(order.state, 'done')
