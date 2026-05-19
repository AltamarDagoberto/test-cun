# -*- coding: utf-8 -*-
"""Tests del controlador HTTP.

Usan HttpCase, que levanta un servidor real durante el test. Verifico:
  - Auth: sin/con API key.
  - Idempotencia HTTP-level.
  - Mapeo de estados de negocio -> HTTP status codes.
"""
import json

from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'prueba_cun')
class TestAPI(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.api_key = 'test-key-prueba-cun-xyz'
        cls.env['ir.config_parameter'].sudo().set_param(
            'prueba_cun.api_key', cls.api_key,
        )
        # Producto base para los tests HTTP.
        cls.env['product.product'].create({
            'name': "Producto API Test",
            'default_code': 'API-TEST-001',
            'list_price': 200.0,
            'type': 'consu',
        })

    def _post(self, body, key=None):
        """Helper para hacer POST a /api/v1/orders.

        Uso url_open de HttpCase, que respeta la sesión y maneja el host base.
        """
        headers = {'Content-Type': 'application/json'}
        if key is not None:
            headers['X-API-Key'] = key
        return self.url_open(
            '/api/v1/orders',
            data=json.dumps(body),
            headers=headers,
        )

    def _payload(self, external_id='API-EXT-1'):
        return {
            'external_id': external_id,
            'partner': {
                'name': "Cliente API",
                'vat': '901111222',
            },
            'lines': [
                {'product_code': 'API-TEST-001', 'quantity': 3},
            ],
        }

    def test_health_endpoint(self):
        resp = self.url_open('/api/v1/health')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['status'], 'ok')

    def test_missing_api_key_returns_401(self):
        resp = self._post(self._payload(), key=None)
        self.assertEqual(resp.status_code, 401)

    def test_wrong_api_key_returns_401(self):
        resp = self._post(self._payload(), key='WRONG-KEY')
        self.assertEqual(resp.status_code, 401)

    def test_valid_payload_returns_201(self):
        resp = self._post(self._payload('API-EXT-OK'), key=self.api_key)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data['status'], 'ok')
        self.assertTrue(data['sale_order_id'])

    def test_duplicate_returns_200_not_201(self):
        payload = self._payload('API-EXT-DUP')
        first = self._post(payload, key=self.api_key)
        self.assertEqual(first.status_code, 201)

        second = self._post(payload, key=self.api_key)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()['status'], 'duplicated')

    def test_validation_error_returns_400(self):
        payload = self._payload('API-EXT-BAD')
        payload['lines'] = []  # Sin líneas -> error de validación.
        resp = self._post(payload, key=self.api_key)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['status'], 'validation_error')

    def test_get_status_existing(self):
        # Primero creo una.
        self._post(self._payload('API-EXT-STATUS'), key=self.api_key)
        # Ahora consulto.
        resp = self.url_open(
            '/api/v1/orders/API-EXT-STATUS',
            headers={'X-API-Key': self.api_key},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['external_id'], 'API-EXT-STATUS')
        self.assertEqual(data['state'], 'done')

    def test_get_status_not_found(self):
        resp = self.url_open(
            '/api/v1/orders/NO-EXISTE-EN-NINGUN-LADO',
            headers={'X-API-Key': self.api_key},
        )
        self.assertEqual(resp.status_code, 404)

    def test_invalid_json_returns_400(self):
        headers = {
            'Content-Type': 'application/json',
            'X-API-Key': self.api_key,
        }
        resp = self.url_open(
            '/api/v1/orders',
            data='esto no es json {{{',
            headers=headers,
        )
        self.assertEqual(resp.status_code, 400)
