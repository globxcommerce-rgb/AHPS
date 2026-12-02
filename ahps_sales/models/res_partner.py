from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResPartner(models.Model):
    _inherit = "res.partner"

    ahps_payment_type = fields.Selection(
        [("advance", "Advance"), ("credit", "Credit")],
        string="Payment Type", tracking=True,
        help="Advance: a deposit must be received before the sales order can be confirmed "
             "(Managing Director exception possible). Credit: the customer's credit limit applies.",
    )
    ahps_deposit_percent = fields.Float(
        string="Deposit (%)", digits=(5, 2), default=100.0, tracking=True,
        help="Share of the order total to be received before confirmation (advance customers), e.g. 50.",
    )
    ahps_payment_term_detail = fields.Char(
        string="Payment Term Detail",
        help="Clarifies the payment term, e.g. 'Letter of Credit – confirmed, at sight' or "
             "'Cash Against Documents – Bill of Lading'. Copied to new sales orders.",
    )

    @api.constrains("ahps_payment_type", "ahps_deposit_percent")
    def _check_ahps_deposit_percent(self):
        for partner in self:
            if partner.ahps_payment_type == "advance" and not 0 < partner.ahps_deposit_percent <= 100:
                raise ValidationError(self.env._(
                    "The deposit of an advance customer must be between 0 and 100%% (%s).", partner.display_name))

    @api.model
    def _commercial_fields(self):
        return super()._commercial_fields() + ["ahps_payment_type", "ahps_deposit_percent", "ahps_payment_term_detail"]
