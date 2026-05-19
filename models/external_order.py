# -*- coding: utf-8 -*-
import json
import logging
from datetime import datetime

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


# Estados del procesamiento.
# Los manejo aquí como constante para no repetir strings sueltos por el código.
STATE_RECEIVED = 'received'
STATE_PROCESSING = 'processing'
STATE_DONE = 'done'
STATE_ERROR = 'error'
STATE_DUPLICATED = 'duplicated'


class ExternalOrder(models.Model):
    _name = 'prueba_cun.external.order'
    _description = "Orden externa recibida por API"
    _order = 'create_date desc'
    _rec_name = 'external_id'

    external_id = fields.Char(
        string="ID externo",
        required=True,
        index=True,
        copy=False,
        help="Identificador único de la orden en el sistema origen. "
             "Es la llave para evitar duplicados.",
    )

    partner_payload = fields.Text(
        string="Payload del cliente",
        help="JSON crudo con los datos del cliente tal como llegaron.",
    )
    lines_payload = fields.Text(
        string="Payload de líneas",
        help="JSON crudo con la lista de líneas (producto, cantidad, precio).",
    )
    raw_payload = fields.Text(
        string="Payload completo",
        help="Body completo recibido por la API. Útil para depurar.",
    )

    state = fields.Selection(
        [
            (STATE_RECEIVED, "Recibida"),
            (STATE_PROCESSING, "Procesando"),
            (STATE_DONE, "Procesada"),
            (STATE_ERROR, "Error"),
            (STATE_DUPLICATED, "Duplicada"),
        ],
        string="Estado",
        default=STATE_RECEIVED,
        required=True,
        tracking=True,
        index=True,
    )

    sale_order_id = fields.Many2one(
        'sale.order',
        string="Orden de venta",
        readonly=True,
        ondelete='set null',
        help="Sale order creada a partir de esta orden externa.",
    )
    partner_id = fields.Many2one(
        'res.partner',
        string="Cliente",
        readonly=True,
        ondelete='set null',
        help="Cliente al que se asoció la orden (existente o creado en el proceso).",
    )

    error_message = fields.Text(
        string="Mensaje de error",
        help="Detalle del error si el procesamiento falló.",
    )

    processed_date = fields.Datetime(
        string="Fecha de procesamiento",
        readonly=True,
    )

    log_ids = fields.One2many(
        'prueba_cun.integration.log',
        'external_order_id',
        string="Bitácora",
    )
    log_count = fields.Integer(
        string="Eventos en bitácora",
        compute='_compute_log_count',
    )

    _sql_constraints = [
        # El índice único a nivel BD es la garantía dura de no duplicar.
        # No me fío solo de validaciones en Python: si dos requests llegan
        # exactamente a la vez, solo una pasa esta constraint.
        ('external_id_uniq',
         'unique(external_id)',
         "Ya existe una orden externa con este ID."),
    ]

    @api.depends('log_ids')
    def _compute_log_count(self):
        for rec in self:
            rec.log_count = len(rec.log_ids)

    def action_view_sale_order(self):
        """Abre la SO asociada desde el botón inteligente."""
        self.ensure_one()
        if not self.sale_order_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _("Orden de venta"),
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }

    def action_reprocess(self):
        self.ensure_one()
        if self.state == STATE_DONE:
            raise ValidationError(_("Esta orden ya fue procesada con éxito."))
        if not self.raw_payload:
            raise ValidationError(_("No hay payload original para reprocesar."))
        try:
            payload = json.loads(self.raw_payload)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_("Payload original corrupto: %s") % exc)
        # process_payload sabe manejar el caso de re-ejecución porque la lógica
        # busca primero por external_id.
        self.env['prueba_cun.external.order'].process_payload(payload)
        return True

    @api.model
    def process_payload(self, payload):

        Log = self.env['prueba_cun.integration.log']
        external_id = (payload or {}).get('external_id')

        # 1) Validación mínima: sin external_id no se puede ni rastrear.
        if not external_id:
            Log.log_event(
                external_id=None,
                level='error',
                message="Payload sin external_id; se rechaza.",
                request_payload=payload,
            )
            return {
                'status': 'validation_error',
                'external_id': None,
                'sale_order_id': None,
                'errors': ["Falta el campo 'external_id' en el payload."],
            }

        # 2) Idempotencia: si ya existe y está OK, devuelvo el resultado anterior.
        existing = self.search([('external_id', '=', external_id)], limit=1)
        if existing and existing.state == STATE_DONE:
            Log.log_event(
                external_id=external_id,
                level='info',
                message="Orden duplicada ignorada (ya procesada con éxito).",
                request_payload=payload,
                external_order_id=existing.id,
            )
            return {
                'status': 'duplicated',
                'external_id': external_id,
                'sale_order_id': existing.sale_order_id.id if existing.sale_order_id else None,
                'errors': [],
            }

        # 3) Crear o reutilizar el registro de staging.
        if existing:
            # Reproceso: limpio error anterior pero conservo histórico.
            order = existing
            order.write({
                'state': STATE_PROCESSING,
                'error_message': False,
                'raw_payload': json.dumps(payload, ensure_ascii=False, default=str),
            })
        else:
            order = self.create({
                'external_id': external_id,
                'state': STATE_PROCESSING,
                'raw_payload': json.dumps(payload, ensure_ascii=False, default=str),
                'partner_payload': json.dumps(payload.get('partner', {}), ensure_ascii=False, default=str),
                'lines_payload': json.dumps(payload.get('lines', []), ensure_ascii=False, default=str),
            })

        Log.log_event(
            external_id=external_id,
            level='info',
            message="Orden recibida, iniciando procesamiento.",
            request_payload=payload,
            external_order_id=order.id,
        )

        # 4) Validaciones y creación. Atrapo cualquier error para dejar trazabilidad.
        try:
            errors = order._validate_payload(payload)
            if errors:
                order._mark_error("\n".join(errors))
                Log.log_event(
                    external_id=external_id,
                    level='warning',
                    message="Validación falló: " + "; ".join(errors),
                    request_payload=payload,
                    external_order_id=order.id,
                )
                return {
                    'status': 'validation_error',
                    'external_id': external_id,
                    'sale_order_id': None,
                    'errors': errors,
                }

            partner = order._find_or_create_partner(payload['partner'])
            sale_order = order._create_sale_order(partner, payload['lines'])

            order.write({
                'state': STATE_DONE,
                'partner_id': partner.id,
                'sale_order_id': sale_order.id,
                'processed_date': fields.Datetime.now(),
                'error_message': False,
            })

            Log.log_event(
                external_id=external_id,
                level='info',
                message="Orden procesada con éxito. SO: %s" % sale_order.name,
                request_payload=payload,
                response_payload={
                    'sale_order_id': sale_order.id,
                    'sale_order_name': sale_order.name,
                },
                external_order_id=order.id,
            )
            return {
                'status': 'ok',
                'external_id': external_id,
                'sale_order_id': sale_order.id,
                'sale_order_name': sale_order.name,
                'errors': [],
            }

        except Exception as exc:
            # Cualquier excepción no prevista cae aquí. No quiero que un error
            # rompa la API entera; lo registro y devuelvo respuesta controlada.
            _logger.exception("Error procesando orden externa %s", external_id)
            order._mark_error(str(exc))
            Log.log_event(
                external_id=external_id,
                level='error',
                message="Error inesperado: %s" % exc,
                request_payload=payload,
                external_order_id=order.id,
            )
            return {
                'status': 'error',
                'external_id': external_id,
                'sale_order_id': None,
                'errors': [str(exc)],
            }

    def _mark_error(self, message):
        self.ensure_one()
        self.write({
            'state': STATE_ERROR,
            'error_message': message,
            'processed_date': fields.Datetime.now(),
        })

    def _validate_payload(self, payload):

        errors = []

        # --- Cliente ---
        partner = payload.get('partner') or {}
        if not partner.get('vat'):
            errors.append("Falta el VAT (NIT) del cliente.")
        if not partner.get('name'):
            errors.append("Falta el nombre del cliente.")

        # --- Líneas ---
        lines = payload.get('lines') or []
        if not lines:
            errors.append("La orden no tiene líneas de producto.")
            return errors  # Sin líneas, no tiene sentido validar nada más.

        Product = self.env['product.product']
        for i, line in enumerate(lines, start=1):
            code = line.get('product_code')
            if not code:
                errors.append("Línea %d: falta el código de producto." % i)
                continue

            product = Product.search([('default_code', '=', code)], limit=1)
            if not product:
                errors.append(
                    "Línea %d: producto con código '%s' no existe en Odoo."
                    % (i, code)
                )

            qty = line.get('quantity')
            if qty is None:
                errors.append("Línea %d: falta la cantidad." % i)
            else:
                try:
                    qty_f = float(qty)
                    if qty_f <= 0:
                        errors.append(
                            "Línea %d: cantidad debe ser mayor que cero (recibido: %s)."
                            % (i, qty)
                        )
                except (TypeError, ValueError):
                    errors.append("Línea %d: cantidad inválida (%s)." % (i, qty))

            # El precio es opcional; si no viene, uso el de la lista de precios.
            # Si viene, debe ser >= 0.
            price = line.get('price_unit')
            if price is not None:
                try:
                    price_f = float(price)
                    if price_f < 0:
                        errors.append(
                            "Línea %d: precio no puede ser negativo (recibido: %s)."
                            % (i, price)
                        )
                except (TypeError, ValueError):
                    errors.append("Línea %d: precio inválido (%s)." % (i, price))

        return errors

    def _find_or_create_partner(self, partner_data):
        """Busca el cliente por VAT. Si no existe, lo crea con los datos mínimos.

        Decisión confirmada con el negocio: el VAT (NIT) es la llave del cliente
        en B2B Colombia. Es lo más confiable contra duplicados.
        """
        self.ensure_one()
        Partner = self.env['res.partner']
        vat = partner_data['vat']

        partner = Partner.search([('vat', '=', vat)], limit=1)
        if partner:
            return partner

        # Crear con campos mínimos. El payload puede traer más cosas; las paso si están.
        vals = {
            'name': partner_data['name'],
            'vat': vat,
            'company_type': partner_data.get('company_type', 'company'),
            'is_company': partner_data.get('company_type', 'company') == 'company',
        }
        for field in ('email', 'phone', 'street', 'city'):
            if partner_data.get(field):
                vals[field] = partner_data[field]

        return Partner.create(vals)

    def _create_sale_order(self, partner, lines):
        """Crea la sale.order con sus líneas. Asume que las validaciones pasaron."""
        self.ensure_one()
        SaleOrder = self.env['sale.order']
        Product = self.env['product.product']

        order_lines = []
        for line in lines:
            product = Product.search(
                [('default_code', '=', line['product_code'])], limit=1
            )
            # En este punto el producto debe existir (validado arriba), pero por seguridad:
            if not product:
                raise ValidationError(
                    _("Producto '%s' no encontrado al crear la SO.") % line['product_code']
                )

            line_vals = {
                'product_id': product.id,
                'product_uom_qty': float(line['quantity']),
                'name': line.get('description') or product.display_name,
            }
            # Si viene precio, lo uso. Si no, dejo que Odoo aplique la pricelist.
            if line.get('price_unit') is not None:
                line_vals['price_unit'] = float(line['price_unit'])

            order_lines.append((0, 0, line_vals))

        # client_order_ref permite ver el ID externo desde la SO en Odoo.
        # No es estrictamente necesario, pero ayuda a operaciones.
        sale_order = SaleOrder.create({
            'partner_id': partner.id,
            'client_order_ref': self.external_id,
            'order_line': order_lines,
        })

        return sale_order
