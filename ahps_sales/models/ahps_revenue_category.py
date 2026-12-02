from odoo import fields, models


class AhpsRevenueCategory(models.Model):
    _name = "ahps.revenue.category"
    _description = "aHPS Revenue Category"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
