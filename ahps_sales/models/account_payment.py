from odoo import api, fields, models
from odoo.exceptions import ValidationError


class AccountPayment(models.Model):
    _inherit = "account.payment"

    ahps_sale_order_id = fields.Many2one(
        "sale.order", string="Deposit For Sales Order", index="btree_not_null", copy=False,
        domain="[('partner_id.commercial_partner_id', '=', partner_id), ('state', 'in', ('draft', 'sent', 'sale'))]",
        help="Advance payment received for this sales order / pro forma invoice. Counts as the order's deposit, "
             "so the order can be confirmed. The payment is then matched with the final invoice as usual.",
    )

    @api.constrains("ahps_sale_order_id", "partner_id")
    def _check_ahps_sale_order_partner(self):
        for payment in self.filtered("ahps_sale_order_id"):
            if payment.ahps_sale_order_id.partner_id.commercial_partner_id != payment.partner_id.commercial_partner_id:
                raise ValidationError(self.env._("The sales order %s belongs to another customer.",
                                                 payment.ahps_sale_order_id.name))
