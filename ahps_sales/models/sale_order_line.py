from odoo import api, fields, models
from odoo.tools import float_compare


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
        """Shipping / other charge lines (product 'Document Charge Type' set): no top-up."""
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

    # ---- partial invoicing (invoice on delivered quantities) ----------------
    def _ahps_invoice_on_delivery(self):
        """Product line of a 'Partial Invoice' order: invoiced on the delivered quantity
        even though its product is set to invoice on the ordered quantity."""
        self.ensure_one()
        return (
            bool(self.order_id.ahps_partial_invoice)
            and not self.display_type
            and not self.is_downpayment
            and self.product_id.type == "consu"
            and self.product_id.invoice_policy != "delivery"
            and not self._ahps_is_charge_line()
        )

    @api.depends("order_id.ahps_partial_invoice")
    def _compute_invoice_policy(self):
        super()._compute_invoice_policy()
        for line in self:
            if line._ahps_invoice_on_delivery():
                line.invoice_policy = "delivery"

    @api.depends("order_id.ahps_partial_invoice")
    def _compute_qty_to_invoice(self):
        # the standard compute reads line.invoice_policy, set above
        super()._compute_qty_to_invoice()

    @api.depends("order_id.ahps_partial_invoice")
    def _compute_invoice_status(self):
        super()._compute_invoice_status()
        precision = self.env["decimal.precision"].precision_get("Product Unit")
        for line in self:
            if line.state != "sale" or not line._ahps_invoice_on_delivery():
                continue
            # The standard status reads the product's policy (ordered quantities) directly.
            if line.invoice_status == "upselling":
                # nothing left to invoice and more delivered than ordered: all of it is invoiced
                line.invoice_status = "invoiced"
            elif (
                line.invoice_status == "no"
                and line.move_ids
                and all(m.state in ("done", "cancel") for m in line.move_ids)
                and any(m.state == "done" for m in line.move_ids)
                and float_compare(line.qty_delivered, 0.0, precision_digits=precision) != 0
            ):
                # delivery finished below the ordered quantity (rest cancelled) and all delivered is invoiced
                line.invoice_status = "invoiced"

    @api.depends("order_id.ahps_partial_invoice")
    def _compute_untaxed_amount_to_invoice(self):
        super()._compute_untaxed_amount_to_invoice()
        # The standard amount reads the product's policy directly: redo it on the delivered quantity.
        for line in self:
            if line.state != "sale" or not line._ahps_invoice_on_delivery():
                continue
            qty = line.qty_delivered
            price_reduce = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            subtotal = price_reduce * qty
            if line.tax_ids.filtered("price_include"):
                subtotal = line.tax_ids.compute_all(
                    price_reduce, currency=line.currency_id, quantity=qty, product=line.product_id,
                    partner=line.order_id.partner_shipping_id,
                )["total_excluded"]
            inv_lines = line._get_invoice_lines()
            if any(inv_lines.mapped(lambda aml: aml.discount != line.discount)):
                # re-invoiced with another discount: take the invoiced amounts line by line
                invoiced = 0.0
                for aml in inv_lines:
                    price = aml.currency_id._convert(
                        aml.price_unit, line.currency_id, line.company_id, aml.date, round=False) * aml.quantity
                    if aml.tax_ids.filtered("price_include"):
                        price = aml.tax_ids.compute_all(price)["total_excluded"]
                    invoiced += price
                line.untaxed_amount_to_invoice = max(subtotal - invoiced, 0)
            else:
                line.untaxed_amount_to_invoice = subtotal - line.untaxed_amount_invoiced
