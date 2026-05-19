# -*- coding: utf-8 -*-
import json
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class IntegrationLog(models.Model):
    """Bitácora de cada interacción con la API.

    Funciona como tabla append-only: cada intento, cada validación, cada
    respuesta queda registrada.

    """
    _name = 'prueba_cun.integration.log'
    _description = "Bitácora de integración API"
    _order = 'create_date desc'
    _rec_name = 'message'

    external_id = fields.Char(
        string="ID externo",
        index=True,
        help="Puede estar vacío si el payload llegó sin él.",
    )
    external_order_id = fields.Many2one(
        'prueba_cun.external.order',
        string="Orden externa",
        ondelete='set null',
        index=True,
    )
    endpoint = fields.Char(
        string="Endpoint",
        help="Ruta API que disparó este evento.",
    )
    level = fields.Selection(
        [
            ('info', "Info"),
            ('warning', "Advertencia"),
            ('error', "Error"),
        ],
        string="Nivel",
        default='info',
        required=True,
        index=True,
    )
    message = fields.Text(
        string="Mensaje",
        required=True,
    )
    request_payload = fields.Text(
        string="Request",
        help="Body recibido (JSON serializado).",
    )
    response_payload = fields.Text(
        string="Response",
        help="Body devuelto (JSON serializado).",
    )
    http_status = fields.Integer(string="HTTP Status")

    @api.model
    def log_event(self, external_id=None, level='info', message='',
                  endpoint=None, request_payload=None, response_payload=None,
                  http_status=None, external_order_id=None):

        vals = {
            'external_id': external_id,
            'level': level,
            'message': message or '',
            'endpoint': endpoint,
            'http_status': http_status,
            'external_order_id': external_order_id,
        }
        if request_payload is not None:
            vals['request_payload'] = self._serialize(request_payload)
        if response_payload is not None:
            vals['response_payload'] = self._serialize(response_payload)

        # Log a archivo también, además de la BD. Útil cuando se está depurando
        # en vivo y no se quiere entrar a la UI de Odoo cada vez.
        log_fn = getattr(_logger, level if level in ('info', 'warning', 'error') else 'info')
        log_fn("[prueba_cun] %s | %s | %s", external_id or '-', endpoint or '-', message)

        return self.sudo().create(vals)

    @staticmethod
    def _serialize(data):
        """Serializa el payload a string. Tolerante: si ya es string, lo devuelve igual."""
        if isinstance(data, str):
            return data
        try:
            return json.dumps(data, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            # Como último recurso, str(). No quiero que un fallo de serialización
            # tumbe el log entero — el log es justamente para entender qué pasó.
            return str(data)
