from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class AhpsCashflowManual(models.Model):
    """Amounts the accounting does not know yet: payroll run outside Odoo, planned withdrawals, etc."""

    _name = "ahps.cashflow.manual"
    _description = "aHPS Cash-Flow Manual Input"
    _order = "date, id"

    name = fields.Char(required=True)
    category = fields.Selection(
        [("payroll", "Payroll"), ("withdrawal", "Planned Withdrawal"), ("tax", "Taxes"),
         ("investment", "Investment / Asset"), ("other", "Other")],
        default="other", required=True,
    )
    direction = fields.Selection([("in", "Cash In"), ("out", "Cash Out")], default="out", required=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    amount = fields.Monetary(required=True, help="Positive amount in the company currency.")
    recurrence = fields.Selection([("none", "Once"), ("monthly", "Monthly")], default="none", required=True)
    end_date = fields.Date(string="Repeat Until", help="Last date of a monthly amount. Empty = no end.")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    note = fields.Text()
    active = fields.Boolean(default=True)

    @api.constrains("amount")
    def _check_amount(self):
        for entry in self:
            if entry.amount <= 0:
                raise ValidationError(self.env._("Enter a positive amount and choose Cash In or Cash Out."))

    def _occurrences(self, date_from, date_to):
        """[(date, signed amount)] of this entry between the two dates (inclusive)."""
        self.ensure_one()
        sign = 1.0 if self.direction == "in" else -1.0
        result = []
        current = self.date
        step = 0
        while current <= date_to:
            if self.end_date and current > self.end_date:
                break
            if current >= date_from:
                result.append((current, sign * self.amount))
            if self.recurrence != "monthly":
                break
            step += 1
            current = self.date + relativedelta(months=step)
        return result
