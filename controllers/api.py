# -*- coding: utf-8 -*-

import json
import logging

from odoo import http
from odoo.http import request, Response

_logger = logging.getLogger(__name__)


# Códigos HTTP que uso. Los defino arriba como constantes para que sea fácil
# auditarlos y cambiarlos en un solo sitio si hace falta.
HTTP_OK = 200
HTTP_CREATED = 201
HTTP_BAD_REQUEST = 400
HTTP_UNAUTHORIZED = 401
HTTP_CONFLICT = 409
HTTP_INTERNAL_ERROR = 500


def _json_response(payload, status=HTTP_OK):
    """Helper para devolver siempre JSON plano (no jsonrpc-envuelto)."""
    return Response(
        json.dumps(payload, ensure_ascii=False, default=str),
        status=status,
        content_type='application/json; charset=utf-8',
    )


def _check_api_key():
    """Verifica el header X-API-Key contra el parámetro guardado.

    Devuelve None si la auth es OK, o un Response 401 si falla.
    """
    expected = request.env['ir.config_parameter'].sudo().get_param('prueba_cun.api_key')
    if not expected:
        # Si no hay API key configurada, no quiero exponer la API por defecto.
        # Mejor responder error explícito que silenciar el problema.
        return _json_response(
            {'status': 'error', 'errors': ["API key no configurada en Odoo."]},
            status=HTTP_INTERNAL_ERROR,
        )

    received = request.httprequest.headers.get('X-API-Key')
    if not received or received != expected:
        return _json_response(
            {'status': 'error', 'errors': ["API key inválida o ausente."]},
            status=HTTP_UNAUTHORIZED,
        )
    return None


class PruebaCunAPI(http.Controller):

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------
    @http.route('/api/v1/health', type='http', auth='none', methods=['GET'], csrf=False)
    def health(self, **kwargs):
        """Endpoint de cortesía para verificar que la API responde.

        No requiere autenticación a propósito: sirve para que un balanceador
        o monitor externo pueda hacer ping sin necesidad de tener la key.
        """
        return _json_response({'status': 'ok', 'service': 'prueba_cun'})

    # ------------------------------------------------------------------
    # POST /api/v1/orders — recibir orden externa
    # ------------------------------------------------------------------
    @http.route('/api/v1/orders', type='http', auth='none', methods=['POST'], csrf=False)
    def create_order(self, **kwargs):
        """Recibe una orden del sistema externo, la valida y crea la SO."""
        # 1) Auth
        auth_error = _check_api_key()
        if auth_error:
            return auth_error

        # 2) Parsear el body. Lo hago manual con json.loads porque uso
        # type='http' en vez de type='json' (quiero control total de la
        # respuesta, no el envoltorio jsonrpc de Odoo).
        try:
            raw = request.httprequest.get_data(as_text=True)
            payload = json.loads(raw) if raw else {}
        except (TypeError, ValueError) as exc:
            request.env['prueba_cun.integration.log'].sudo().log_event(
                endpoint='/api/v1/orders',
                level='error',
                message="Body no es JSON válido: %s" % exc,
                http_status=HTTP_BAD_REQUEST,
            )
            return _json_response(
                {'status': 'error', 'errors': ["Body no es JSON válido."]},
                status=HTTP_BAD_REQUEST,
            )

        # 3) Procesar. El modelo devuelve un dict normalizado y nunca lanza
        # excepciones no controladas hacia este nivel.
        result = request.env['prueba_cun.external.order'].sudo().process_payload(payload)

        # 4) Mapear el status de negocio a HTTP status.
        # 'ok' -> 201 (creado), 'duplicated' -> 200 (idempotente),
        # 'validation_error' -> 400, 'error' -> 500.
        status_map = {
            'ok': HTTP_CREATED,
            'duplicated': HTTP_OK,
            'validation_error': HTTP_BAD_REQUEST,
            'error': HTTP_INTERNAL_ERROR,
        }
        http_status = status_map.get(result.get('status'), HTTP_INTERNAL_ERROR)

        # Loggeo de la respuesta para cerrar el ciclo en la bitácora.
        request.env['prueba_cun.integration.log'].sudo().log_event(
            external_id=result.get('external_id'),
            endpoint='/api/v1/orders',
            level='info' if http_status < 400 else 'warning',
            message="Respuesta enviada: %s" % result.get('status'),
            response_payload=result,
            http_status=http_status,
        )

        return _json_response(result, status=http_status)

    # ------------------------------------------------------------------
    # GET /api/v1/orders/<external_id> — consultar estado
    # ------------------------------------------------------------------
    @http.route(
        '/api/v1/orders/<string:external_id>',
        type='http', auth='none', methods=['GET'], csrf=False,
    )
    def get_order_status(self, external_id, **kwargs):
        """Devuelve el estado de procesamiento de una orden externa."""
        auth_error = _check_api_key()
        if auth_error:
            return auth_error

        order = request.env['prueba_cun.external.order'].sudo().search(
            [('external_id', '=', external_id)], limit=1,
        )
        if not order:
            return _json_response(
                {
                    'status': 'not_found',
                    'external_id': external_id,
                    'errors': ["No existe una orden con este external_id."],
                },
                status=404,
            )

        return _json_response({
            'status': 'ok',
            'external_id': order.external_id,
            'state': order.state,
            'sale_order_id': order.sale_order_id.id if order.sale_order_id else None,
            'sale_order_name': order.sale_order_id.name if order.sale_order_id else None,
            'partner_id': order.partner_id.id if order.partner_id else None,
            'error_message': order.error_message,
            'processed_date': order.processed_date,
            'create_date': order.create_date,
        })
