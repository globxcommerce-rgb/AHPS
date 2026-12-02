from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    ahps_approval_on_topup = fields.Boolean(
        string="Approval for Top-up Margin", default=True,
        help="Quotations with a top-up margin on any line need the Managing Director's approval "
             "before they can be sent or confirmed.",
    )
    ahps_price_change_approval = fields.Boolean(
        string="Price Changes Need Approval", default=True,
        help="Price list prices and product sales prices can only be changed by a Quotation Approver. "
             "Other users send a Price Change Request.",
    )
    ahps_overdue_block_days = fields.Integer(
        string="Block Orders When Overdue More Than (days)", default=90,
        help="New sales orders cannot be confirmed for a customer with an invoice overdue by more "
             "than this number of days. 0 = no block.",
    )
    ahps_expiry_reminder_days = fields.Integer(
        string="Expiry Reminder (days before)", default=7,
        help="The salesperson gets a to-do this many days before a quotation expires, "
             "and another one the day after it expired.",
    )
