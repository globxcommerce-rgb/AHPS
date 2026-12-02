from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    ahps_topup_percent = fields.Float(
        string="Top-up (%)", digits=(5, 2), default=0.0,
        help="Extra margin on top of the standard price for risky deals (long decision time, shipping or "
             "FX risk), e.g. 2 or 3. Needs the Managing Director's approval.",
    )
    ahps_topup_applied = fields.Float(
        digits=(5, 2), default=0.0, copy=True,
        help="Technical: top-up already included in the unit price.",
    )
    ahps_country_of_origin_id = fields.Many2one(
        related="product_id.product_tmpl_id.ahps_country_of_origin_id", string="Origin")
    ahps_hs_code = fields.Char(related="product_id.product_tmpl_id.ahps_hs_code", string="HS Code")

    def _ahps_is_charge_line(self):
        """Shipping / other charge lines (product 'Document Charge Type' set): no top-up, not in snapshots' exposure."""
        self.ensure_one()
        return bool(self.product_id.product_tmpl_id.ahps_charge_type)

    # ---- top-up margin ------------------------------------------------------
    @staticmethod
    def _ahps_topup_factor(new, old):
        return (1.0 + (new or 0.0) / 100.0) / (1.0 + (old or 0.0) / 100.0)

    def _ahps_topup_values(self):
        """Price values after bringing the included top-up in line with the top-up field."""
        self.ensure_one()
        factor = self._ahps_topup_factor(self.ahps_topup_percent, self.ahps_topup_applied)
        return {
            "price_unit": self.price_unit * factor,
            "technical_price_unit": self.technical_price_unit * factor,
            "ahps_topup_applied": self.ahps_topup_percent,
        }

    def _ahps_topup_pending(self):
        return self.filtered(
            lambda l: not l.display_type and not l._ahps_is_charge_line()
            and abs((l.ahps_topup_percent or 0.0) - (l.ahps_topup_applied or 0.0)) > 1e-9
        )

    @api.onchange("ahps_topup_percent")
    def _onchange_ahps_topup_percent(self):
        for line in self._ahps_topup_pending():
            line.update(line._ahps_topup_values())

    def _reset_price_unit(self):
        """Prices taken from the price list get the line's top-up on top."""
        super()._reset_price_unit()
        if self.display_type or self._ahps_is_charge_line():
            return
        topup = self.ahps_topup_percent or 0.0
        price = self.price_unit * (1.0 + topup / 100.0)
        self.update({"price_unit": price, "technical_price_unit": price, "ahps_topup_applied": topup})

    def _add_precomputed_values(self, vals_list):
        super()._add_precomputed_values(vals_list)
        # the price computed at creation already includes the top-up (see _reset_price_unit)
        for vals in vals_list:
            if "price_unit" in vals and "ahps_topup_applied" not in vals:
                vals["ahps_topup_applied"] = vals.get("ahps_topup_percent") or 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "ahps_topup_percent" not in vals and vals.get("order_id") and not vals.get("display_type"):
                order = self.env["sale.order"].browse(vals["order_id"])
                product = self.env["product.product"].browse(vals.get("product_id"))
                if order.ahps_topup_percent and not product.product_tmpl_id.ahps_charge_type:
                    vals["ahps_topup_percent"] = order.ahps_topup_percent
        lines = super().create(vals_list)
        for line in lines._ahps_topup_pending():
            line.write(line._ahps_topup_values())
        return lines

    def write(self, vals):
        res = super().write(vals)
        if "ahps_topup_percent" in vals and "ahps_topup_applied" not in vals:
            for line in self._ahps_topup_pending():
                super(SaleOrderLine, line).write(line._ahps_topup_values())
        return res
