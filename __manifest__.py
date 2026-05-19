# -*- coding: utf-8 -*-
{
    'name': "Prueba CUN — Integración de Pedidos B2B",
    'version': '15.0.1.0.0',
    'summary': "Recibe pedidos desde un sistema externo vía API y crea órdenes de venta en Odoo",
    'description': """
        Módulo para la prueba técnica.
        Expone un endpoint REST que recibe órdenes de un sistema externo,
        valida cliente y productos, crea la SO en Odoo y deja trazabilidad.

        Ver README.md y docs/api.md para el detalle.
    """,
    'author': "Dagoberto",
    'category': 'Sales/Sales',
    'license': 'LGPL-3',

    # Sale para sale.order, contacts para res.partner, product para los productos
    'depends': ['base', 'sale_management', 'contacts', 'product'],

    'data': [
        'security/ir.model.access.csv',
        'data/ir_config_parameter.xml',
        'views/external_order_views.xml',
        'views/integration_log_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],

    'installable': True,
    'application': True,
    'auto_install': False,
}
