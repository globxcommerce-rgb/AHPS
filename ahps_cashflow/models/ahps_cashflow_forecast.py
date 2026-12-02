from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models


class AhpsCashflowForecast(models.TransientModel):
    """Cash position for the coming weeks or months (FRD 6.1 / CD-07).

    opening = bank, cash and outstanding receipt/payment accounts today
    + open receivables by due date (expected collections)
    - open payables by due date (expected payments)
    +/- manual inputs (payroll, planned withdrawals ...)
    """

    _name = "ahps.cashflow.forecast"
    _description = "aHPS Cash-Flow Forecast"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_start = fields.Date(string="From", required=True, default=fields.Date.context_today)
    period_type = fields.Selection([("week", "Weeks"), ("month", "Months")], default="week", required=True)
    periods = fields.Integer(string="Horizon", default=12, required=True,
                             help="Number of weeks or months to forecast.")
    include_overdue = fields.Boolean(
        string="Overdue in First Period", default=True,
        help="Count receivables and payables already past their due date in the first period. "
             "Untick to leave them out of the forecast (they are still listed in the details).",
    )
    opening_balance = fields.Monetary(readonly=True)
    overdue_receivable = fields.Monetary(string="Overdue Receivables", readonly=True)
    overdue_payable = fields.Monetary(string="Overdue Payables", readonly=True)
    closing_balance = fields.Monetary(readonly=True)
    lowest_balance = fields.Monetary(readonly=True)
    line_ids = fields.One2many("ahps.cashflow.forecast.line", "forecast_id", readonly=True)
    detail_ids = fields.One2many("ahps.cashflow.forecast.detail", "forecast_id", readonly=True)

    @api.onchange("period_type")
    def _onchange_period_type(self):
        self.periods = 12 if self.period_type == "week" else 3

    # ---- periods -------------------------------------------------------------
    def _periods(self):
        self.ensure_one()
        periods = []
        start = self.date_start
        for index in range(max(self.periods, 1)):
            if self.period_type == "week":
                end = start + timedelta(days=6)
                label = self.env._("Week %(n)s (%(start)s – %(end)s)", n=index + 1,
                                   start=start.strftime("%d %b"), end=end.strftime("%d %b"))
            else:
                end = start + relativedelta(day=31)
                label = start.strftime("%B %Y")
            periods.append((start, end, label))
            start = end + timedelta(days=1)
        return periods

    # ---- sources -------------------------------------------------------------
    def _cash_accounts(self):
        self.ensure_one()
        company = self.company_id
        accounts = self.env["account.account"].search([
            ("account_type", "=", "asset_cash"), ("company_ids", "in", company.root_id.ids + company.ids)])
        method_lines = self.env["account.payment.method.line"].search([("journal_id.company_id", "=", company.id)])
        accounts |= method_lines.payment_account_id
        for ref in ("account_journal_payment_debit_account_id", "account_journal_payment_credit_account_id"):
            account = self.env["account.chart.template"].with_company(company).ref(ref, raise_if_not_found=False)
            if account:
                accounts |= account
        return accounts

    def _opening_balance(self):
        accounts = self._cash_accounts()
        if not accounts:
            return 0.0
        groups = self.env["account.move.line"]._read_group(
            [("account_id", "in", accounts.ids), ("parent_state", "=", "posted"),
             ("company_id", "=", self.company_id.id), ("date", "<=", self.date_start)],
            aggregates=["balance:sum"],
        )
        return groups[0][0] if groups and groups[0][0] else 0.0

    def _open_items(self, date_to):
        return self.env["account.move.line"].search([
            ("company_id", "=", self.company_id.id),
            ("parent_state", "=", "posted"),
            ("account_id.account_type", "in", ("asset_receivable", "liability_payable")),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0.0),
            "|", ("date_maturity", "<=", date_to), "&", ("date_maturity", "=", False), ("date", "<=", date_to),
        ])

    # ---- compute -------------------------------------------------------------
    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.detail_ids.unlink()
        periods = self._periods()
        first_start, last_end = periods[0][0], periods[-1][1]
        cur = self.currency_id

        def period_index(date):
            if date < first_start:
                return 0 if self.include_overdue else None
            for i, (start, end, _label) in enumerate(periods):
                if start <= date <= end:
                    return i
            return None

        totals = [{"receipts": 0.0, "payments": 0.0, "manual_in": 0.0, "manual_out": 0.0} for _p in periods]
        details = []
        overdue_receivable = overdue_payable = 0.0

        for aml in self._open_items(last_end):
            due = aml.date_maturity or aml.date
            amount = aml.amount_residual
            receivable = aml.account_id.account_type == "asset_receivable"
            overdue = due < first_start
            if overdue:
                if receivable:
                    overdue_receivable += amount
                else:
                    overdue_payable += amount
            index = period_index(due)
            details.append({
                "period_index": index,
                "date": due,
                "source": "receivable" if receivable else "payable",
                "overdue": overdue,
                "partner_id": aml.partner_id.id,
                "move_id": aml.move_id.id,
                "name": aml.move_id.name or aml.name,
                "amount": amount,
            })
            if index is not None:
                totals[index]["receipts" if receivable else "payments"] += amount

        manual_entries = self.env["ahps.cashflow.manual"].search([("company_id", "=", self.company_id.id)])
        for entry in manual_entries:
            for date, amount in entry._occurrences(first_start, last_end):
                index = period_index(date)
                if index is None:
                    continue
                totals[index]["manual_in" if amount > 0 else "manual_out"] += amount
                details.append({
                    "period_index": index,
                    "date": date,
                    "source": "manual",
                    "overdue": False,
                    "manual_id": entry.id,
                    "name": entry.name,
                    "amount": amount,
                })

        opening = self._opening_balance()
        balance = opening
        lowest = opening
        line_vals = []
        for i, (start, end, label) in enumerate(periods):
            t = totals[i]
            net = t["receipts"] + t["payments"] + t["manual_in"] + t["manual_out"]
            line_vals.append({
                "forecast_id": self.id,
                "sequence": i,
                "name": label,
                "date_start": start,
                "date_end": end,
                "opening": cur.round(balance),
                "receipts": cur.round(t["receipts"]),
                "payments": cur.round(t["payments"]),
                "manual_in": cur.round(t["manual_in"]),
                "manual_out": cur.round(t["manual_out"]),
                "net": cur.round(net),
                "closing": cur.round(balance + net),
            })
            balance += net
            lowest = min(lowest, balance)
        lines = self.env["ahps.cashflow.forecast.line"].create(line_vals)

        for vals in details:
            index = vals.pop("period_index")
            vals["forecast_id"] = self.id
            vals["line_id"] = lines[index].id if index is not None else False
        self.env["ahps.cashflow.forecast.detail"].create(details)

        self.write({
            "opening_balance": cur.round(opening),
            "closing_balance": cur.round(balance),
            "lowest_balance": cur.round(lowest),
            "overdue_receivable": cur.round(overdue_receivable),
            "overdue_payable": cur.round(overdue_payable),
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_view_details(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Cash-Flow Details"),
            "res_model": "ahps.cashflow.forecast.detail",
            "view_mode": "list,pivot",
            "domain": [("forecast_id", "=", self.id)],
            "context": {"search_default_group_line": 1},
        }


class AhpsCashflowForecastLine(models.TransientModel):
    _name = "ahps.cashflow.forecast.line"
    _description = "aHPS Cash-Flow Forecast Period"
    _order = "sequence"

    forecast_id = fields.Many2one("ahps.cashflow.forecast", required=True, ondelete="cascade")
    currency_id = fields.Many2one(related="forecast_id.currency_id")
    sequence = fields.Integer()
    name = fields.Char(string="Period")
    date_start = fields.Date()
    date_end = fields.Date()
    opening = fields.Monetary()
    receipts = fields.Monetary(string="Expected Collections")
    payments = fields.Monetary(string="Expected Payments")
    manual_in = fields.Monetary(string="Other In")
    manual_out = fields.Monetary(string="Other Out")
    net = fields.Monetary(string="Net Flow")
    closing = fields.Monetary()

    def action_view_details(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "ahps.cashflow.forecast.detail",
            "view_mode": "list",
            "domain": [("line_id", "=", self.id)],
        }


class AhpsCashflowForecastDetail(models.TransientModel):
    _name = "ahps.cashflow.forecast.detail"
    _description = "aHPS Cash-Flow Forecast Detail"
    _order = "date, id"

    forecast_id = fields.Many2one("ahps.cashflow.forecast", required=True, ondelete="cascade")
    line_id = fields.Many2one("ahps.cashflow.forecast.line", string="Period", ondelete="cascade")
    currency_id = fields.Many2one(related="forecast_id.currency_id")
    date = fields.Date(string="Due / Planned Date")
    source = fields.Selection(
        [("receivable", "Customer Invoice"), ("payable", "Supplier Bill"), ("manual", "Manual Input")])
    overdue = fields.Boolean()
    partner_id = fields.Many2one("res.partner")
    move_id = fields.Many2one("account.move", string="Document")
    manual_id = fields.Many2one("ahps.cashflow.manual", string="Manual Input")
    name = fields.Char(string="Reference")
    amount = fields.Monetary()
