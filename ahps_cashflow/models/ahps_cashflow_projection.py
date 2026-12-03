from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .cash_accounts import ahps_cash_accounts

MANAGER_GROUP = "account.group_account_manager"
EDITABLE_LINE_FIELDS = {"collection_adjust", "payment_adjust", "other_in", "other_out"}
SETUP_FIELDS = {"date_start", "period_type", "periods", "include_overdue"}


def _percent(variance, base):
    return round(variance / abs(base) * 100.0, 1) if base else 0.0


class AhpsCashflowProjection(models.Model):
    """Cash projection (FRD 6.1 / CD-07), saved as a scenario.

    opening cash (bank, cash and outstanding accounts before the start date)
    + collections: open customer invoices by due date      (+ your adjustment)
    - payments: open supplier bills by due date             (+ your adjustment)
    + other in / - other out: manual inputs, editable per period
    = closing cash of every period, recalculated while you type.

    draft: compute and edit; approved: the projection is frozen as the baseline and the actuals
    from accounting are added every day; closed: the actuals are frozen too.
    """

    _name = "ahps.cashflow.projection"
    _description = "aHPS Cash Projection"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_start desc, id desc"

    name = fields.Char(string="Scenario", required=True, tracking=True, default=lambda self: self.env._("Base case"))
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company,
                                 readonly=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_start = fields.Date(string="From", required=True, tracking=True,
                             default=lambda self: fields.Date.context_today(self) + relativedelta(day=1))
    period_type = fields.Selection([("week", "Weeks"), ("month", "Months")], default="month", required=True,
                                   tracking=True)
    periods = fields.Integer(string="Horizon", default=12, required=True, tracking=True,
                             help="Number of weeks or months to project.")
    include_overdue = fields.Boolean(
        string="Overdue in First Period", default=True,
        help="Count invoices and bills already past their due date in the first period.")
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved"), ("closed", "Closed")],
                             default="draft", required=True, tracking=True, copy=False)
    active = fields.Boolean(default=True, tracking=True)
    note = fields.Html(string="Assumptions")

    line_ids = fields.One2many("ahps.cashflow.projection.line", "projection_id", string="Periods", copy=True)
    detail_ids = fields.One2many("ahps.cashflow.projection.detail", "projection_id", string="Details")
    computed_date = fields.Datetime(string="Computed On", readonly=True, copy=False)

    opening_balance = fields.Monetary(string="Opening Cash", readonly=True)
    overdue_receivable = fields.Monetary(string="Overdue Receivables", readonly=True)
    overdue_payable = fields.Monetary(string="Overdue Payables", readonly=True)
    total_in = fields.Monetary(string="Cash In", compute="_compute_totals", store=True)
    total_out = fields.Monetary(string="Cash Out", compute="_compute_totals", store=True)
    total_net = fields.Monetary(string="Net Flow", compute="_compute_totals", store=True)
    closing_balance = fields.Monetary(string="Closing Cash", compute="_compute_totals", store=True)
    lowest_balance = fields.Monetary(string="Lowest Cash", compute="_compute_totals", store=True)
    lowest_period = fields.Char(string="Lowest In", compute="_compute_totals", store=True)

    approved_by_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False)
    approved_date = fields.Datetime(string="Approved On", readonly=True, copy=False)
    closed_by_id = fields.Many2one("res.users", string="Closed By", readonly=True, copy=False)
    closed_date = fields.Datetime(string="Closed On", readonly=True, copy=False)
    actuals_date = fields.Datetime(string="Actuals Updated On", readonly=True, copy=False)
    actual_move_line_ids = fields.Many2many(
        "account.move.line", "ahps_cashflow_projection_aml_rel", "projection_id", "move_line_id",
        string="Cash Movements", readonly=True, copy=False)
    actual_payment_ids = fields.Many2many(
        "account.payment", "ahps_cashflow_projection_payment_rel", "projection_id", "payment_id",
        string="Payments Not in Bank Yet", readonly=True, copy=False,
        help="Confirmed payments without a journal entry yet (not matched with a bank statement).")
    cash_movement_count = fields.Integer(compute="_compute_cash_movement_count")
    actual_in = fields.Monetary(compute="_compute_totals", store=True)
    actual_out = fields.Monetary(compute="_compute_totals", store=True)
    actual_net = fields.Monetary(compute="_compute_totals", store=True)
    actual_closing = fields.Monetary(string="Actual Closing Cash", compute="_compute_totals", store=True)
    net_variance = fields.Monetary(compute="_compute_totals", store=True)
    variance_percent = fields.Float(string="Variance (%)", compute="_compute_totals", store=True, digits=(16, 1))

    chart = fields.Html(compute="_compute_chart", sanitize=False)

    @api.constrains("periods")
    def _check_periods(self):
        for projection in self:
            if not 1 <= projection.periods <= 104:
                raise ValidationError(self.env._("The horizon must be between 1 and 104 periods."))

    # ---- computes ------------------------------------------------------------
    @api.depends("opening_balance", "line_ids.cash_in", "line_ids.cash_out", "line_ids.closing",
                 "line_ids.actual_in", "line_ids.actual_out", "line_ids.actual_closing")
    def _compute_totals(self):
        for projection in self:
            lines = projection.line_ids.sorted("date_start")
            vals = {
                "total_in": sum(lines.mapped("cash_in")),
                "total_out": sum(lines.mapped("cash_out")),
                "actual_in": sum(lines.mapped("actual_in")),
                "actual_out": sum(lines.mapped("actual_out")),
                "closing_balance": lines[-1:].closing if lines else projection.opening_balance,
                "actual_closing": lines[-1:].actual_closing if lines else projection.opening_balance,
                "lowest_balance": projection.opening_balance,
                "lowest_period": False,
            }
            for line in lines:
                if line.closing < vals["lowest_balance"]:
                    vals["lowest_balance"], vals["lowest_period"] = line.closing, line.name
            vals["total_net"] = vals["total_in"] - vals["total_out"]
            vals["actual_net"] = vals["actual_in"] - vals["actual_out"]
            vals["net_variance"] = vals["actual_net"] - vals["total_net"]
            vals["variance_percent"] = _percent(vals["net_variance"], vals["total_net"])
            projection.update(vals)

    def _compute_cash_movement_count(self):
        for projection in self:
            projection.cash_movement_count = len(projection.actual_move_line_ids)

    @api.depends("state", "opening_balance", "line_ids.cash_in", "line_ids.cash_out", "line_ids.closing",
                 "line_ids.actual_closing", "line_ids.name")
    def _compute_chart(self):
        for projection in self:
            projection.chart = projection._ahps_chart_svg()

    # ---- ORM -----------------------------------------------------------------
    def write(self, vals):
        if SETUP_FIELDS & set(vals) and self.filtered(lambda p: p.state != "draft"):
            raise UserError(self.env._("Reset the projection to draft to change its period."))
        if vals.get("active") is False and self.filtered(lambda p: p.state == "approved"):
            raise UserError(self.env._("Close the projection with actuals before archiving it."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if self.filtered(lambda p: p.state != "draft"):
            raise UserError(self.env._("Only draft projections can be deleted; archive closed ones."))

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if not (default or {}).get("name"):
            for projection, vals in zip(self, vals_list):
                vals["name"] = self.env._("%s (copy)", projection.name)
        return vals_list

    # ---- periods -------------------------------------------------------------
    def _ahps_periods(self):
        """[(start, end, label)] of the projection."""
        self.ensure_one()
        result = []
        start = self.date_start
        for index in range(max(self.periods, 1)):
            if self.period_type == "week":
                end = start + timedelta(days=6)
                label = self.env._("W%(n)s %(start)s – %(end)s", n=index + 1,
                                   start=start.strftime("%d %b"), end=end.strftime("%d %b %y"))
            else:
                end = start + relativedelta(day=31)
                label = start.strftime("%b %Y") if start.day == 1 else "%s – %s" % (
                    start.strftime("%d %b"), end.strftime("%d %b %Y"))
            result.append((start, end, label))
            start = end + timedelta(days=1)
        return result

    # ---- accounting sources --------------------------------------------------
    def _ahps_opening_balance(self):
        self.ensure_one()
        accounts = ahps_cash_accounts(self.env, self.company_id)
        if not accounts:
            return 0.0
        groups = self.env["account.move.line"]._read_group(
            [("account_id", "in", accounts.ids), ("parent_state", "=", "posted"),
             ("company_id", "=", self.company_id.id), ("date", "<", self.date_start)],
            aggregates=["balance:sum"])
        return groups[0][0] if groups and groups[0][0] else 0.0

    def _ahps_open_items(self, date_to):
        self.ensure_one()
        return self.env["account.move.line"].search([
            ("company_id", "=", self.company_id.id),
            ("parent_state", "=", "posted"),
            ("account_id.account_type", "in", ("asset_receivable", "liability_payable")),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0.0),
            "|", ("date_maturity", "<=", date_to), "&", ("date_maturity", "=", False), ("date", "<=", date_to),
        ])

    def _ahps_manual_amounts(self, periods):
        """{period index: (other in, other out)} from the cash-flow manual inputs."""
        self.ensure_one()
        result = defaultdict(lambda: [0.0, 0.0])
        entries = self.env["ahps.cashflow.manual"].search([("company_id", "=", self.company_id.id)])
        for entry in entries:
            for date, amount in entry._occurrences(periods[0][0], periods[-1][1]):
                for index, (start, end, _label) in enumerate(periods):
                    if start <= date <= end:
                        result[index][0 if amount > 0 else 1] += abs(amount)
                        break
        return result

    # ---- actions: compute ----------------------------------------------------
    def action_compute(self):
        """(Re)build the periods and fill the opening cash, collections and payments from accounting.

        Your adjustments and other in / out of periods that stay are kept; new periods get the
        manual inputs.
        """
        for projection in self:
            if projection.state != "draft":
                raise UserError(self.env._("Only draft projections can be recomputed."))
            projection._ahps_compute()
        return True

    def _ahps_compute(self):
        self.ensure_one()
        cur = self.currency_id
        periods = self._ahps_periods()
        first_start, last_end = periods[0][0], periods[-1][1]
        Line = self.env["ahps.cashflow.projection.line"]

        existing = {(l.date_start, l.date_end): l for l in self.line_ids}
        manual = self._ahps_manual_amounts(periods)
        keep = Line
        lines_by_index = []
        for index, (start, end, label) in enumerate(periods):
            line = existing.get((start, end))
            if line:
                line.write({"sequence": index, "name": label})
            else:
                line = Line.create({
                    "projection_id": self.id, "sequence": index, "name": label,
                    "date_start": start, "date_end": end,
                    "other_in": cur.round(manual[index][0]), "other_out": cur.round(manual[index][1]),
                })
            keep |= line
            lines_by_index.append(line)
        (self.line_ids - keep).unlink()

        def period_index(date):
            if date < first_start:
                return 0 if self.include_overdue else None
            for i, (start, end, _label) in enumerate(periods):
                if start <= date <= end:
                    return i
            return None

        collections = [0.0] * len(periods)
        payments = [0.0] * len(periods)
        overdue_receivable = overdue_payable = 0.0
        details = []
        for aml in self._ahps_open_items(last_end):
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
            if index is not None:
                if receivable:
                    collections[index] += amount
                else:
                    payments[index] -= amount
            details.append({
                "projection_id": self.id,
                "line_id": lines_by_index[index].id if index is not None else False,
                "date": due,
                "source": "receivable" if receivable else "payable",
                "overdue": overdue,
                "partner_id": aml.partner_id.id,
                "move_id": aml.move_id.id,
                "name": aml.move_id.name or aml.name,
                "amount": amount,
            })
        self.detail_ids.unlink()
        self.env["ahps.cashflow.projection.detail"].create(details)
        for index, line in enumerate(lines_by_index):
            line.write({"collections": cur.round(collections[index]), "bill_payments": cur.round(payments[index])})
        self.write({
            "opening_balance": cur.round(self._ahps_opening_balance()),
            "overdue_receivable": cur.round(overdue_receivable),
            "overdue_payable": cur.round(-overdue_payable),
            "computed_date": fields.Datetime.now(),
        })

    def action_reload_manual_inputs(self):
        """Replace Other In / Other Out of every period with the cash-flow manual inputs."""
        for projection in self:
            if projection.state != "draft":
                raise UserError(self.env._("Only draft projections can be changed."))
            if not projection.line_ids:
                projection._ahps_compute()
                continue
            lines = projection.line_ids.sorted("date_start")
            periods = [(l.date_start, l.date_end, l.name) for l in lines]
            manual = projection._ahps_manual_amounts(periods)
            for index, line in enumerate(lines):
                line.write({"other_in": projection.currency_id.round(manual[index][0]),
                            "other_out": projection.currency_id.round(manual[index][1])})
        return True

    # ---- workflow ------------------------------------------------------------
    def _ahps_check_manager(self):
        if not self.env.user.has_group(MANAGER_GROUP):
            raise UserError(self.env._("Only an accounting administrator can approve, reset or close a projection."))

    def action_approve(self):
        self._ahps_check_manager()
        for projection in self:
            if projection.state != "draft":
                raise UserError(self.env._("Only draft projections can be approved."))
            if not projection.line_ids:
                raise UserError(self.env._("Compute the projection before approving it."))
        self.write({"state": "approved", "approved_by_id": self.env.user.id, "approved_date": fields.Datetime.now()})
        self.action_refresh_actuals()
        return True

    def action_reset_draft(self):
        self._ahps_check_manager()
        if self.filtered(lambda p: p.state != "approved"):
            raise UserError(self.env._("Only approved projections can be reset to draft."))
        self.write({"state": "draft", "approved_by_id": False, "approved_date": False})
        return True

    def action_close(self):
        """Compute the actuals one last time, freeze them and post the projection versus actual summary."""
        self._ahps_check_manager()
        if self.filtered(lambda p: p.state != "approved"):
            raise UserError(self.env._("Only approved projections can be closed."))
        self.action_refresh_actuals()
        self.write({"state": "closed", "closed_by_id": self.env.user.id, "closed_date": fields.Datetime.now()})
        for projection in self:
            projection.message_post(body=projection._ahps_summary_html())
        return True

    # ---- actuals -------------------------------------------------------------
    def action_refresh_actuals(self):
        for projection in self:
            if projection.state != "approved":
                raise UserError(self.env._("Actuals are refreshed on approved projections only "
                                           "(closed ones are frozen)."))
            projection._ahps_refresh_actuals()
        return True

    @api.model
    def _cron_refresh_actuals(self):
        for projection in self.search([("state", "=", "approved")]):
            projection._ahps_refresh_actuals()
            self.env.cr.commit()

    def _ahps_refresh_actuals(self):
        self.ensure_one()
        cur = self.currency_id
        lines = self.line_ids.sorted("date_start")
        if not lines:
            return
        movements, aml_ids, payment_ids = self._ahps_actual_cash(lines[0].date_start, lines[-1].date_end)
        for line in lines:
            cash_in = cash_out = 0.0
            for date, amount in movements:
                if line.date_start <= date <= line.date_end:
                    if amount > 0:
                        cash_in += amount
                    else:
                        cash_out -= amount
            line.write({"actual_in": cur.round(cash_in), "actual_out": cur.round(cash_out)})
        self.write({
            "actual_move_line_ids": [fields.Command.set(aml_ids)],
            "actual_payment_ids": [fields.Command.set(payment_ids)],
            "actuals_date": fields.Datetime.now(),
        })

    def _ahps_actual_cash(self, date_from, date_to):
        """([(date, signed amount)], journal item ids, payment ids) of the cash that came in or went out.

        * Posted journal items on the bank, cash and outstanding receipts / payments accounts, netted per
          journal entry: a bank statement line matched with a payment moves the amount from the outstanding
          account to the bank account (net 0), so the payment is counted once.
        * Internal transfers are left out: paired internal-transfer payments and entries whose only
          other account is the company's internal transfer account.
        * Confirmed payments without a journal entry (not yet matched with the bank) are added at their date.
        """
        self.ensure_one()
        company = self.company_id
        cur = self.currency_id
        accounts = ahps_cash_accounts(self.env, company)
        transfer_account = company.transfer_account_id
        amls = self.env["account.move.line"].search([
            ("account_id", "in", accounts.ids),
            ("parent_state", "=", "posted"),
            ("company_id", "=", company.id),
            ("date", ">=", date_from),
            ("date", "<=", date_to),
        ])
        by_move = defaultdict(lambda: self.env["account.move.line"])
        for aml in amls:
            by_move[aml.move_id] |= aml
        movements, aml_ids = [], []
        for move, cash_lines in by_move.items():
            net = sum(cash_lines.mapped("balance"))
            if cur.is_zero(net):
                continue
            if move.origin_payment_id.paired_internal_transfer_payment_id:
                continue
            others = move.line_ids - cash_lines
            if transfer_account and others and all(l.account_id == transfer_account for l in others):
                continue
            movements.append((move.date, net))
            aml_ids += cash_lines.ids
        payments = self.env["account.payment"].search([
            ("company_id", "=", company.id),
            ("move_id", "=", False),
            ("state", "=", "paid"),
            ("paired_internal_transfer_payment_id", "=", False),
            ("date", ">=", date_from),
            ("date", "<=", date_to),
        ])
        for payment in payments:
            movements.append((payment.date, payment.amount_company_currency_signed))
        return movements, aml_ids, payments.ids

    # ---- navigation ----------------------------------------------------------
    def action_view_cash_movements(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Cash Movements: %s", self.name),
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "views": [(self.env.ref("account.view_move_line_tree").id, "list"), (False, "form")],
            "domain": [("id", "in", self.actual_move_line_ids.ids)],
            "context": {"search_default_group_by_account": 1, "create": False},
        }

    def action_view_payments_without_entry(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Payments Not in Bank Yet"),
            "res_model": "account.payment",
            "view_mode": "list,form",
            "domain": [("id", "in", self.actual_payment_ids.ids)],
            "context": {"create": False},
        }

    def action_view_details(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Invoices and Bills: %s", self.name),
            "res_model": "ahps.cashflow.projection.detail",
            "view_mode": "list,pivot",
            "domain": [("projection_id", "=", self.id)],
            "context": {"search_default_group_line": 1},
        }

    def action_view_analysis(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("ahps_cashflow.action_ahps_cashflow_projection_line")
        action["domain"] = [("projection_id", "=", self.id)]
        action["context"] = {}
        action["display_name"] = self.name
        return action

    # ---- chart ---------------------------------------------------------------
    def _ahps_chart_svg(self):
        """Bars: cash in / cash out per period; line: projected closing cash (and actual closing cash)."""
        self.ensure_one()
        lines = self.line_ids.sorted(lambda l: (l.date_start or fields.Date.today(), l.sequence))
        if not lines:
            return False
        show_actual = self.state != "draft"
        today = fields.Date.context_today(self)
        width, height = 960, 300
        left, right, top, bottom = 70, 20, 20, 60
        plot_w, plot_h = width - left - right, height - top - bottom
        n = len(lines)
        values = [0.0, self.opening_balance]
        for line in lines:
            values += [line.cash_in, -line.cash_out, line.closing]
            if show_actual:
                values.append(line.actual_closing)
        vmax, vmin = max(values), min(values)
        if vmax == vmin:
            vmax += 1.0
        span = vmax - vmin

        def y(value):
            return top + (vmax - value) / span * plot_h

        step = plot_w / n
        bar = max(min(step * 0.3, 28), 2)
        parts = [
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %d %d' width='100%%' "
            "style='max-width:%dpx;font:11px sans-serif;color:inherit' role='img'>" % (width, height, width)
        ]
        # grid and axis labels
        for i in range(5):
            value = vmin + span * i / 4
            gy = y(value)
            parts.append("<line x1='%d' x2='%d' y1='%.1f' y2='%.1f' stroke='currentColor' stroke-opacity='0.12'/>"
                         % (left, width - right, gy, gy))
            parts.append("<text x='%d' y='%.1f' text-anchor='end' fill='currentColor' fill-opacity='0.7'>%s</text>"
                         % (left - 6, gy + 4, escape(_short(value))))
        zero = y(0.0)
        parts.append("<line x1='%d' x2='%d' y1='%.1f' y2='%.1f' stroke='currentColor' stroke-opacity='0.5'/>"
                     % (left, width - right, zero, zero))
        if vmin < 0:
            parts.append("<rect x='%d' y='%.1f' width='%d' height='%.1f' fill='#e5484d' fill-opacity='0.08'/>"
                         % (left, zero, plot_w, y(vmin) - zero))
        # bars
        label_every = max(1, (n + 11) // 12)
        for i, line in enumerate(lines):
            cx = left + step * (i + 0.5)
            parts.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='#30a46c' fill-opacity='0.75'>"
                         "<title>%s – in %s</title></rect>"
                         % (cx - bar, y(line.cash_in), bar, max(zero - y(line.cash_in), 0),
                            escape(line.name or ""), escape(_money(line.cash_in))))
            parts.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='#e5484d' fill-opacity='0.75'>"
                         "<title>%s – out %s</title></rect>"
                         % (cx, zero, bar, max(y(-line.cash_out) - zero, 0),
                            escape(line.name or ""), escape(_money(line.cash_out))))
            if i % label_every == 0:
                parts.append("<text x='%.1f' y='%d' text-anchor='middle' fill='currentColor' fill-opacity='0.7'>%s</text>"
                             % (cx, height - bottom + 16, escape(_axis_label(line))))
        # projected closing line (starts at the opening cash)
        points = ["%.1f,%.1f" % (left, y(self.opening_balance))]
        points += ["%.1f,%.1f" % (left + step * (i + 0.5), y(l.closing)) for i, l in enumerate(lines)]
        parts.append("<polyline points='%s' fill='none' stroke='#3e63dd' stroke-width='2.5'/>" % " ".join(points))
        for i, line in enumerate(lines):
            color = "#e5484d" if line.closing < 0 else "#3e63dd"
            parts.append("<circle cx='%.1f' cy='%.1f' r='3.5' fill='%s'><title>%s – closing %s</title></circle>"
                         % (left + step * (i + 0.5), y(line.closing), color,
                            escape(line.name or ""), escape(_money(line.closing))))
        # actual closing line (started periods only)
        if show_actual:
            started = [(i, l) for i, l in enumerate(lines) if l.date_start and l.date_start <= today]
            if started:
                points = ["%.1f,%.1f" % (left, y(self.opening_balance))]
                points += ["%.1f,%.1f" % (left + step * (i + 0.5), y(l.actual_closing)) for i, l in started]
                parts.append("<polyline points='%s' fill='none' stroke='currentColor' stroke-width='2' "
                             "stroke-dasharray='6 4'/>" % " ".join(points))
        # legend
        legend = [("#30a46c", self.env._("Cash in")), ("#e5484d", self.env._("Cash out")),
                  ("#3e63dd", self.env._("Projected closing cash"))]
        if show_actual:
            legend.append(("currentColor", self.env._("Actual closing cash")))
        lx = left
        for color, text in legend:
            parts.append("<rect x='%d' y='%d' width='12' height='12' fill='%s'/>" % (lx, height - 22, color))
            parts.append("<text x='%d' y='%d' fill='currentColor'>%s</text>" % (lx + 17, height - 12, escape(text)))
            lx += 30 + 7 * len(text)
        parts.append("</svg>")
        return Markup("".join(parts))

    # ---- summary -------------------------------------------------------------
    def _ahps_summary_html(self):
        self.ensure_one()
        th = "<th style='padding:2px 8px;text-align:right'>%s</th>"
        td = "<td style='padding:2px 8px;text-align:right'>%s</td>"
        head = "<tr><th style='padding:2px 8px'>%s</th>" % escape(self.env._("Period")) + "".join(
            th % escape(label) for label in (
                self.env._("Projected Net"), self.env._("Actual Net"), self.env._("Variance"),
                self.env._("Projected Closing"), self.env._("Actual Closing"))) + "</tr>"
        rows = []
        for line in self.line_ids.sorted("date_start"):
            rows.append("<tr><td style='padding:2px 8px'>%s</td>" % escape(line.name or "") + "".join(
                td % escape(_money(v)) for v in (line.net, line.actual_net, line.net_variance,
                                                 line.closing, line.actual_closing)) + "</tr>")
        rows.append("<tr><td style='padding:2px 8px'><b>%s</b></td>" % escape(self.env._("Total")) + "".join(
            td % ("<b>%s</b>" % escape(_money(v))) for v in (
                self.total_net, self.actual_net, self.net_variance, self.closing_balance, self.actual_closing))
            + "</tr>")
        title = self.env._("Projection closed with actuals (%(cur)s). Net variance %(var)s (%(pct)s%%).",
                           cur=self.currency_id.name, var=_money(self.net_variance), pct=self.variance_percent)
        return Markup("<p><b>%s</b></p><table>%s%s</table>" % (escape(title), head, "".join(rows)))


class AhpsCashflowProjectionLine(models.Model):
    _name = "ahps.cashflow.projection.line"
    _description = "aHPS Cash Projection Period"
    _order = "projection_id, sequence, date_start"

    projection_id = fields.Many2one("ahps.cashflow.projection", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    name = fields.Char(string="Period")
    date_start = fields.Date(string="From")
    date_end = fields.Date(string="To")
    company_id = fields.Many2one(related="projection_id.company_id", store=True)
    currency_id = fields.Many2one(related="projection_id.currency_id")
    state = fields.Selection(related="projection_id.state", store=True, string="Status")

    # projection
    collections = fields.Monetary(string="Collections", readonly=True,
                                  help="Open customer invoices due in this period.")
    collection_adjust = fields.Monetary(string="Collections Adj.",
                                        help="Your change to the collections, e.g. -20,000 if a customer pays late.")
    bill_payments = fields.Monetary(string="Bill Payments", readonly=True,
                                    help="Open supplier bills due in this period (positive amount).")
    payment_adjust = fields.Monetary(string="Payments Adj.",
                                     help="Your change to the bill payments, e.g. -15,000 if a supplier payment is delayed.")
    other_in = fields.Monetary(string="Other In", help="Filled from the manual inputs; change it as you like.")
    other_out = fields.Monetary(string="Other Out", help="Payroll, withdrawals, taxes ... (positive amount).")
    cash_in = fields.Monetary(compute="_compute_projection", store=True)
    cash_out = fields.Monetary(compute="_compute_projection", store=True)
    net = fields.Monetary(string="Net Flow", compute="_compute_projection", store=True)
    opening = fields.Monetary(compute="_compute_projection", store=True)
    closing = fields.Monetary(compute="_compute_projection", store=True)

    # actuals
    actual_in = fields.Monetary(readonly=True, copy=False)
    actual_out = fields.Monetary(readonly=True, copy=False)
    actual_net = fields.Monetary(compute="_compute_actual", store=True)
    actual_closing = fields.Monetary(compute="_compute_actual", store=True)
    in_variance = fields.Monetary(string="Cash In Variance", compute="_compute_actual", store=True)
    out_variance = fields.Monetary(string="Cash Out Variance", compute="_compute_actual", store=True)
    net_variance = fields.Monetary(compute="_compute_actual", store=True)
    closing_variance = fields.Monetary(compute="_compute_actual", store=True)
    variance_percent = fields.Float(string="Variance (%)", compute="_compute_actual", store=True, digits=(16, 1),
                                    aggregator=None)
    behind = fields.Boolean(string="Behind Forecast", compute="_compute_actual", store=True,
                            help="The period has started and the actual cash is below the projected cash.")

    @api.depends("collections", "collection_adjust", "bill_payments", "payment_adjust", "other_in", "other_out",
                 "projection_id.opening_balance",
                 "projection_id.line_ids.collections", "projection_id.line_ids.collection_adjust",
                 "projection_id.line_ids.bill_payments", "projection_id.line_ids.payment_adjust",
                 "projection_id.line_ids.other_in", "projection_id.line_ids.other_out",
                 "projection_id.line_ids.date_start")
    def _compute_projection(self):
        for line in self:
            line.cash_in = line.collections + line.collection_adjust + line.other_in
            line.cash_out = line.bill_payments + line.payment_adjust + line.other_out
            line.net = line.cash_in - line.cash_out
            balance = line.projection_id.opening_balance
            for other in line.projection_id.line_ids.sorted(lambda l: (l.date_start or fields.Date.today(), l.sequence)):
                if other == line or (other.date_start and line.date_start and other.date_start >= line.date_start):
                    break
                balance += (other.collections + other.collection_adjust + other.other_in
                            - other.bill_payments - other.payment_adjust - other.other_out)
            line.opening = balance
            line.closing = balance + line.net

    @api.depends("actual_in", "actual_out", "cash_in", "cash_out", "closing", "state",
                 "projection_id.opening_balance", "projection_id.line_ids.actual_in",
                 "projection_id.line_ids.actual_out")
    def _compute_actual(self):
        today = fields.Date.context_today(self)
        for line in self:
            line.actual_net = line.actual_in - line.actual_out
            balance = line.projection_id.opening_balance
            for other in line.projection_id.line_ids:
                if other.date_start and line.date_start and other.date_start <= line.date_start:
                    balance += other.actual_in - other.actual_out
            line.actual_closing = balance
            line.in_variance = line.actual_in - line.cash_in
            line.out_variance = line.actual_out - line.cash_out
            line.net_variance = line.actual_net - line.net
            line.closing_variance = line.actual_closing - line.closing
            line.variance_percent = _percent(line.net_variance, line.net)
            line.behind = bool(
                line.state in ("approved", "closed") and line.date_start and line.date_start <= today
                and line.currency_id and line.currency_id.compare_amounts(line.actual_closing, line.closing) < 0)

    def write(self, vals):
        if EDITABLE_LINE_FIELDS & set(vals) and self.filtered(lambda l: l.projection_id.state != "draft"):
            raise UserError(self.env._("The projection is frozen once approved: reset it to draft to change it."))
        return super().write(vals)

    def action_view_details(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "ahps.cashflow.projection.detail",
            "view_mode": "list",
            "domain": [("line_id", "=", self.id)],
        }

    def action_view_cash_movements(self):
        self.ensure_one()
        action = self.projection_id.action_view_cash_movements()
        action["name"] = self.env._("Cash Movements: %s", self.name)
        action["domain"] = [("id", "in", self.projection_id.actual_move_line_ids.ids),
                            ("date", ">=", self.date_start), ("date", "<=", self.date_end)]
        return action


class AhpsCashflowProjectionDetail(models.Model):
    _name = "ahps.cashflow.projection.detail"
    _description = "aHPS Cash Projection Invoice / Bill"
    _order = "date, id"

    projection_id = fields.Many2one("ahps.cashflow.projection", required=True, ondelete="cascade", index=True)
    line_id = fields.Many2one("ahps.cashflow.projection.line", string="Period", ondelete="cascade", index=True)
    currency_id = fields.Many2one(related="projection_id.currency_id")
    date = fields.Date(string="Due Date")
    source = fields.Selection([("receivable", "Customer Invoice"), ("payable", "Supplier Bill")])
    overdue = fields.Boolean()
    partner_id = fields.Many2one("res.partner")
    move_id = fields.Many2one("account.move", string="Document")
    name = fields.Char(string="Reference")
    amount = fields.Monetary()


def _money(value):
    return "{:,.2f}".format(value or 0.0)


def _short(value):
    magnitude = abs(value)
    if magnitude >= 1e6:
        return "%.1fM" % (value / 1e6)
    if magnitude >= 1e3:
        return "%.0fk" % (value / 1e3)
    return "%.0f" % value


def _axis_label(line):
    if not line.date_start:
        return line.name or ""
    if line.date_end and (line.date_end - line.date_start).days <= 7:
        return line.date_start.strftime("%d %b")
    return line.date_start.strftime("%b %y")
