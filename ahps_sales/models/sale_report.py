from odoo import fields, models


class SaleReport(models.Model):
    _inherit = "sale.report"

    ahps_revenue_category_id = fields.Many2one("ahps.revenue.category", string="Revenue Category", readonly=True)
    ahps_supplier_id = fields.Many2one("res.partner", string="Supplier", readonly=True)

    def _select_dict(self, table):
        return super()._select_dict(table) | {
            "ahps_revenue_category_id": table.order_id.ahps_revenue_category_id,
            "ahps_supplier_id": table.order_id.ahps_supplier_id,
        }
