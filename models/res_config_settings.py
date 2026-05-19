# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    prueba_cun_api_key = fields.Char(
        string="API Key de la integración",
        config_parameter='prueba_cun.api_key',
        help="Token que el sistema externo debe enviar en el header X-API-Key. "
             "Cambiarla aquí actualiza ir.config_parameter automáticamente.",
    )
