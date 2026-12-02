from odoo import fields, models
from odoo.exceptions import UserError


class AhpsPriceSnapshot(models.Model):
    """Auditable record of how each quotation price was built (FRD 2.1 / CD-03).

    Taken when the quotation is sent, re-validated and confirmed (and on demand), so that a
    PO arriving after expiry can be checked against today's price list and exchange rate.
    """

    _name = "ahps.price.snapshot"
    _description = "aHPS Quotation Price Snapshot"
    _order = "order_id, batch desc, sequence, id"

    order_id = fields.Many2one("sale.order", required=True, ondelete="cascade", index=True)
    line_id = fields.Many2one("sale.order.line", string="Order Line", ondelete="set null")
    batch = fields.Integer(string="Snapshot No.", required=True, index=True)
    sequence = fields.Integer()
    kind = fields.Selection(
        [("sent", "Quotation Sent"), ("revalidated", "Pricing Re-validated"),
         ("confirmed", "Order Confirmed"), ("manual", "Manual")],
        required=True, string="Taken At",
    )
    date = fields.Datetime(required=True, default=fields.Datetime.now)
    user_id = fields.Many2one("res.users", string="By", default=lambda self: self.env.user)
    product_id = fields.Many2one("product.product", string="Product")
    name = fields.Char(string="Description")
    quantity = fields.Float(digits="Product Unit")
    currency_id = fields.Many2one("res.currency", string="Quote Currency", required=True)
    base_currency_id = fields.Many2one("res.currency", string="Base Currency", required=True)
    base_price = fields.Monetary(string="Base Price", currency_field="base_currency_id",
                                 help="Unit price on the base (EUR) price list at that date.")
    system_rate = fields.Float(string="Day's Rate", digits=(12, 6),
                               help="Exchange rate in Accounting at that date (1 base currency = x quote currency).")
    risk_factor = fields.Float(string="FX Risk (%)", digits=(5, 2))
    quote_rate = fields.Float(string="Quote Rate", digits=(12, 6),
                              help="Rate used on the quotation (day's rate x (1 + risk factor), or typed by hand).")
    topup_percent = fields.Float(string="Top-up (%)", digits=(5, 2))
    discount = fields.Float(string="Discount (%)", digits="Discount")
    quoted_price = fields.Monetary(string="Quoted Unit Price", help="Unit price on the quotation, before discount.")

    # ---- re-check against today (not stored) ---------------------------------
    current_base_price = fields.Monetary(string="Base Price Today", currency_field="base_currency_id",
                                         compute="_compute_current")
    current_rate = fields.Float(string="Quote Rate Today", digits=(12, 6), compute="_compute_current")
    current_price = fields.Monetary(string="Price Today", compute="_compute_current",
                                    help="What this line would be quoted at today: base price today x today's "
                                         "rate with the quotation's risk factor, plus the top-up.")
    difference_percent = fields.Float(string="Difference (%)", digits=(6, 2), compute="_compute_current")
    exposed = fields.Boolean(string="Exposed", compute="_compute_current",
                             help="Today's price is higher than the quoted price: aHPS would lose margin.")

    def _compute_current(self):
        today = fields.Date.context_today(self)
        for snap in self:
            order = snap.order_id
            snap.current_base_price = snap.current_rate = snap.current_price = snap.difference_percent = 0.0
            snap.exposed = False
            if not snap.product_id or not order:
                continue
            base_pricelist = order._ahps_snapshot_pricelist()
            base_price = base_pricelist._get_product_price(
                snap.product_id, snap.quantity or 1.0,
                uom=snap.line_id.product_uom_id or snap.product_id.uom_id, date=today,
            ) if base_pricelist else snap.base_price
            rate = 1.0
            if snap.currency_id != snap.base_currency_id:
                try:
                    rate = snap.base_currency_id._convert(1.0, snap.currency_id, order.company_id, today, round=False)
                except UserError:
                    rate = snap.system_rate
                rate *= 1.0 + (order.ahps_fx_risk_factor or 0.0) / 100.0
            price = base_price * rate * (1.0 + (snap.topup_percent or 0.0) / 100.0)
            snap.current_base_price = base_price
            snap.current_rate = rate
            snap.current_price = snap.currency_id.round(price)
            if snap.quoted_price:
                snap.difference_percent = (snap.current_price / snap.quoted_price - 1.0) * 100.0
                snap.exposed = snap.currency_id.compare_amounts(snap.current_price, snap.quoted_price) > 0
