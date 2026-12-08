from odoo import _, api, fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    is_internal_transfer = fields.Boolean(
        string="Internal Transfer",
        default=False,
    )
    destination_journal_id = fields.Many2one(
        'account.journal',
        string='Destination Journal',
        domain="[('type', 'in', ('bank', 'cash')), ('id', '!=', journal_id)]",
        check_company=True,
    )
    # Defined by account in Odoo 20: only made read-only here.
    paired_internal_transfer_payment_id = fields.Many2one(readonly=True)

    @api.onchange('is_internal_transfer')
    def _onchange_is_internal_transfer(self):
        for rec in self:
            if rec.is_internal_transfer:
                rec.partner_id = rec.company_id.partner_id
            else:
                rec.destination_journal_id = False

    @api.depends('is_internal_transfer')
    def _compute_destination_account_id(self):
        """Internal transfers use the Liquidity Transfer Account (Accounting > Configuration >
        Settings > Default Accounts) instead of the partner's receivable / payable account.
        If it is not configured, the account set by super() stays, so the user sees it is wrong."""
        super()._compute_destination_account_id()
        for pay in self:
            if pay.is_internal_transfer and pay.company_id.transfer_account_id:
                pay.destination_account_id = pay.company_id.transfer_account_id

    def action_post(self):
        res = super().action_post()
        for pay in self:
            if (
                pay.is_internal_transfer
                and pay.destination_journal_id
                and not pay.paired_internal_transfer_payment_id
            ):
                paired_pay = self.create({
                    'date': pay.date,
                    'amount': pay.amount,
                    'currency_id': pay.currency_id.id,
                    'payment_type': 'inbound' if pay.payment_type == 'outbound' else 'outbound',
                    'partner_type': pay.partner_type,
                    'memo': pay.memo or _('Internal Transfer from %s', pay.journal_id.name),
                    'journal_id': pay.destination_journal_id.id,
                    'destination_journal_id': pay.journal_id.id,
                    'partner_id': pay.partner_id.id,
                    'is_internal_transfer': True,
                    'paired_internal_transfer_payment_id': pay.id,
                })
                paired_pay.action_post()
                pay.paired_internal_transfer_payment_id = paired_pay.id
        return res
