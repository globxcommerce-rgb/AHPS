from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    ahps_kyc_state = fields.Selection(
        related="partner_id.commercial_partner_id.ahps_kyc_state", string="Customer KYC",
    )
    ahps_customer_number = fields.Char(
        related="partner_id.commercial_partner_id.ahps_customer_number", string="Customer ID",
    )

    def _ahps_check_kyc(self, action_label):
        """Raise if the customer's KYC is not approved (ahps_sales lets an approved exception through)."""
        for order in self:
            order.partner_id._ahps_check_kyc_approved(action_label)

    def action_quotation_send(self):
        self._ahps_check_kyc(self.env._("send a quotation"))
        return super().action_quotation_send()

    def action_quotation_sent(self):
        self._ahps_check_kyc(self.env._("send a quotation"))
        return super().action_quotation_sent()

    def action_confirm(self):
        self._ahps_check_kyc(self.env._("confirm an order"))
        return super().action_confirm()
