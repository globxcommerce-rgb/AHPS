import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .product import APPROVER_GROUP

VERSION_RE = re.compile(r"^(?P<base>.+?)\.V(?P<num>\d+)$")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # ---- top-up margin ------------------------------------------------------
    ahps_topup_percent = fields.Float(
        string="Top-up (%)", digits=(5, 2), copy=True,
        help="Extra margin on all lines of this quotation (e.g. 2 or 3) for risky deals: long decision time, "
             "shipping or FX risk. Changing it sets the top-up of every line; lines can still be changed one "
             "by one. Needs the Managing Director's approval.",
    )

    # ---- partial invoicing --------------------------------------------------
    ahps_partial_invoice = fields.Boolean(
        string="Partial Invoice", tracking=True,
        help="Invoice the products on the quantities delivered instead of the quantities ordered, so each "
             "delivery can be invoiced on its own. Services and charges (e.g. shipping) are still invoiced on "
             "the ordered quantity. Cannot be changed once the order has an invoice.",
    )

    # ---- versions -----------------------------------------------------------
    ahps_root_quote_id = fields.Many2one("sale.order", string="Original Quotation", copy=False, index="btree_not_null")
    ahps_version = fields.Integer(string="Version", copy=False, default=0)
    ahps_superseded_by_id = fields.Many2one("sale.order", string="Replaced By", copy=False, readonly=True)
    ahps_version_count = fields.Integer(compute="_compute_ahps_version_count")

    # ---- validity -----------------------------------------------------------
    ahps_pricing_expired = fields.Boolean(compute="_compute_ahps_pricing_expired")

    # ---- payment type, deposit, exceptions ----------------------------------
    ahps_payment_type = fields.Selection(related="partner_id.commercial_partner_id.ahps_payment_type",
                                         string="Payment Type")
    ahps_deposit_percent = fields.Float(related="partner_id.commercial_partner_id.ahps_deposit_percent",
                                        string="Deposit (%)")
    ahps_payment_term_detail = fields.Char(
        string="Payment Term Detail", compute="_compute_ahps_payment_term_detail", store=True, readonly=False,
        precompute=True, help="e.g. Letter of Credit – confirmed, at sight / Cash Against Documents – Bill of Lading.",
    )
    ahps_deposit_required = fields.Monetary(string="Deposit Required", compute="_compute_ahps_deposit")
    ahps_deposit_payment_ids = fields.One2many("account.payment", "ahps_sale_order_id", string="Deposit Payments")
    ahps_deposit_received = fields.Monetary(string="Deposit Received", compute="_compute_ahps_deposit")
    ahps_exception_approved_by_id = fields.Many2one("res.users", string="Exception Approved By", readonly=True, copy=False)
    ahps_exception_date = fields.Datetime(string="Exception Approved On", readonly=True, copy=False)
    ahps_exception_amount = fields.Monetary(readonly=True, copy=False)
    ahps_block_message = fields.Text(string="Confirmation Blocks", compute="_compute_ahps_block_message")
    ahps_block_overridable = fields.Boolean(compute="_compute_ahps_block_message")

    # ---- customer PO --------------------------------------------------------
    ahps_customer_po_date = fields.Date(string="Customer PO Date", copy=False)
    ahps_customer_po_amount = fields.Monetary(
        string="Customer PO Total", copy=False,
        help="Total of the customer's purchase order (tax included). Invoices above it get a warning.")
    ahps_customer_po_file = fields.Binary(string="Customer PO Document", attachment=True, copy=False)
    ahps_customer_po_filename = fields.Char(copy=False)

    # ---- revenue category / supplier ---------------------------------------
    ahps_revenue_category_id = fields.Many2one(
        "ahps.revenue.category", string="Revenue Category", compute="_compute_ahps_revenue_category",
        store=True, readonly=False, index=True,
        help="Filled from the products (largest line); can be changed. Used in the sales analysis.",
    )
    ahps_supplier_id = fields.Many2one(
        "res.partner", string="Supplier", compute="_compute_ahps_revenue_category",
        store=True, readonly=False, index=True,
        help="Main supplier of the quoted products (first vendor of the largest line); can be changed.",
    )

    # =========================================================================
    # Computes
    # =========================================================================
    def _compute_ahps_version_count(self):
        for order in self:
            root = order.ahps_root_quote_id or order
            order.ahps_version_count = self.search_count(
                ["|", ("id", "=", root.id), ("ahps_root_quote_id", "=", root.id)]) if root.id else 0

    @api.depends("validity_date", "state")
    def _compute_ahps_pricing_expired(self):
        today = fields.Date.context_today(self)
        for order in self:
            order.ahps_pricing_expired = bool(
                order.state in ("draft", "sent") and order.validity_date and order.validity_date < today)

    @api.depends("partner_id")
    def _compute_ahps_payment_term_detail(self):
        for order in self:
            order.ahps_payment_term_detail = (
                order.partner_id.commercial_partner_id.ahps_payment_term_detail or order.ahps_payment_term_detail)

    @api.depends("amount_total", "partner_id", "ahps_deposit_payment_ids.state",
                 "ahps_deposit_payment_ids.amount", "ahps_deposit_payment_ids.currency_id")
    def _compute_ahps_deposit(self):
        for order in self:
            partner = order.partner_id.commercial_partner_id
            order.ahps_deposit_required = order.currency_id.round(
                order.amount_total * (partner.ahps_deposit_percent or 0.0) / 100.0
            ) if partner.ahps_payment_type == "advance" else 0.0
            received = 0.0
            # sudo: salespeople see the deposit without access to Accounting
            for payment in order.sudo().ahps_deposit_payment_ids.filtered(
                    lambda p: p.state in ("paid", "reconciled") and p.payment_type == "inbound"):
                received += payment.currency_id._convert(
                    payment.amount, order.currency_id, order.company_id, payment.date or fields.Date.context_today(order))
            order.ahps_deposit_received = received

    @api.depends("order_line.product_id", "order_line.price_subtotal")
    def _compute_ahps_revenue_category(self):
        for order in self:
            category = order.ahps_revenue_category_id
            supplier = order.ahps_supplier_id
            goods = order.order_line.filtered(
                lambda l: not l.display_type and l.product_id and not l.product_id.product_tmpl_id.ahps_charge_type)
            if goods:
                main = goods.sorted(lambda l: l.price_subtotal, reverse=True)[0]
                if not category:
                    category = main.product_id.product_tmpl_id.ahps_revenue_category_id
                if not supplier:
                    seller = main.product_id.seller_ids.filtered(
                        lambda s: not s.product_id or s.product_id == main.product_id)[:1]
                    supplier = seller.partner_id.commercial_partner_id
            order.ahps_revenue_category_id = category
            order.ahps_supplier_id = supplier

    @api.depends("state", "validity_date", "partner_id", "amount_total", "ahps_deposit_received",
                 "ahps_exception_approved_by_id", "partner_id.commercial_partner_id.ahps_kyc_state")
    def _compute_ahps_block_message(self):
        for order in self:
            blocks = order._ahps_confirmation_blocks() if order.state in ("draft", "sent") else []
            order.ahps_block_message = "\n".join("• " + message for message, _overridable in blocks)
            order.ahps_block_overridable = bool(blocks) and all(overridable for _m, overridable in blocks)

    # =========================================================================
    # Approval: top-up margin
    # =========================================================================
    @api.depends("amount_total", "currency_id", "order_line.discount", "order_line.ahps_topup_percent",
                 "ahps_approved_by_id", "state", "company_id")
    def _compute_ahps_approval(self):
        return super()._compute_ahps_approval()

    def _ahps_approval_reasons(self):
        reasons = super()._ahps_approval_reasons()
        company = self.company_id or self.env.company
        if company.ahps_approval_on_topup and any(
                l.ahps_topup_percent > 0 for l in self.order_line if not l.display_type):
            reasons.append(self.env._("top-up margin"))
        return reasons

    @api.onchange("ahps_topup_percent")
    def _onchange_ahps_topup_percent(self):
        for order in self:
            for line in order.order_line.filtered(lambda l: not l.display_type and not l._ahps_is_charge_line()):
                line.ahps_topup_percent = order.ahps_topup_percent
                line.update(line._ahps_topup_values())

    # =========================================================================
    # Hard blocks (CD-06)
    # =========================================================================
    def _ahps_overdue_invoices(self):
        self.ensure_one()
        days = self.company_id.ahps_overdue_block_days
        if not days or not self.partner_id:
            return self.env["account.move"]
        limit = fields.Date.context_today(self) - timedelta(days=days)
        return self.env["account.move"].sudo().search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("commercial_partner_id", "=", self.partner_id.commercial_partner_id.id),
            ("company_id", "=", self.company_id.id),
            ("invoice_date_due", "<", limit),
        ])

    def _ahps_exception_valid(self):
        self.ensure_one()
        return bool(self.ahps_exception_approved_by_id) and float_compare(
            self.amount_total, self.ahps_exception_amount, precision_rounding=self.currency_id.rounding) <= 0

    def _ahps_confirmation_blocks(self):
        """[(message, overridable by an MD exception)] that stop this quotation from being confirmed."""
        self.ensure_one()
        blocks = []
        if self.ahps_pricing_expired:
            blocks.append((self.env._(
                "Pricing expired on %(date)s: create a new version of the quotation.", date=self.validity_date), False))
        overdue = self._ahps_overdue_invoices()
        if overdue:
            blocks.append((self.env._(
                "The customer has invoices overdue by more than %(days)s days (%(invoices)s): "
                "collect the payment first.",
                days=self.company_id.ahps_overdue_block_days,
                invoices=", ".join(overdue[:5].mapped("name"))), False))
        exception = self._ahps_exception_valid()
        partner = self.partner_id.commercial_partner_id
        if self._ahps_kyc_blocks() and not exception:
            state = dict(self._fields["ahps_kyc_state"]._description_selection(self.env)).get(partner.ahps_kyc_state)
            blocks.append((self.env._(
                "Customer KYC not approved (%(state)s): the quotation cannot be sent or confirmed. "
                "Complete and approve the KYC, or request an exception.", state=state), True))
        if partner.ahps_payment_type == "advance" and not exception and float_compare(
                self.ahps_deposit_received, self.ahps_deposit_required,
                precision_rounding=self.currency_id.rounding) < 0:
            blocks.append((self.env._(
                "Advance customer: deposit of %(required)s %(cur)s (%(pct)s%%) not received yet "
                "(received %(received)s). Record the payment with this sales order on it, or ask the "
                "Managing Director for an exception.",
                required="{:,.2f}".format(self.ahps_deposit_required), cur=self.currency_id.name,
                pct="{:g}".format(partner.ahps_deposit_percent),
                received="{:,.2f}".format(self.ahps_deposit_received)), True))
        if self.company_id.account_use_credit_limit and not exception:
            warning = self.sudo().partner_credit_warning
            if warning:
                blocks.append((self.env._(
                    "Credit limit exceeded: %(warning)s. Needs the Managing Director's approval.",
                    warning=warning.replace("\n", " ")), True))
        return blocks

    def _ahps_kyc_blocks(self):
        """The customer's KYC is required and not approved."""
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id
        return bool(partner) and self.company_id.ahps_kyc_required and partner.ahps_kyc_state != "approved"

    def _ahps_check_kyc(self, action_label):
        # an approved exception (Request / Approve Exception) lets the quotation go out without an approved KYC
        try:
            return super(SaleOrder, self.filtered(lambda o: not o._ahps_exception_valid()))._ahps_check_kyc(
                action_label)
        except UserError as error:
            raise UserError("%s\n%s" % (error.args[0], self.env._(
                "If it cannot wait, use Request Exception on the quotation: a Quotation Approver can approve it."
            ))) from None

    def _ahps_check_confirmation_blocks(self):
        for order in self:
            blocks = order._ahps_confirmation_blocks()
            if blocks:
                raise UserError(self.env._("%(name)s cannot be confirmed:\n%(blocks)s",
                                           name=order.name, blocks="\n".join("• " + m for m, _o in blocks)))

    def action_confirm(self):
        orders = self.filtered(lambda o: o.state in ("draft", "sent"))
        orders._ahps_check_approved()
        orders._ahps_check_confirmation_blocks()
        return super().action_confirm()

    def action_ahps_request_exception(self):
        approvers = self._ahps_approvers()
        if not approvers:
            raise UserError(self.env._("Nobody can approve exceptions yet: add the Managing Director to the "
                                       "'Quotation Approver' group (Settings > Users)."))
        for order in self:
            for user in approvers:
                order.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=user.id,
                    summary=self.env._("Approve exception for %s", order.name),
                    note=order.ahps_block_message or "",
                )
            order.message_post(body=self.env._("Exception requested from %s.",
                                               ", ".join(approvers.mapped("name"))))
        return True

    def action_ahps_approve_exception(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(self.env._("Only a Quotation Approver (Managing Director) can approve exceptions."))
        for order in self:
            if order.state not in ("draft", "sent"):
                raise UserError(self.env._("Only quotations can get an exception."))
            message = order.ahps_block_message
            order.write({
                "ahps_exception_approved_by_id": self.env.user.id,
                "ahps_exception_date": fields.Datetime.now(),
                "ahps_exception_amount": order.amount_total,
            })
            order.activity_feedback(["mail.mail_activity_data_todo"], feedback=self.env._("Exception approved"))
            order.message_post(body=self.env._("Exception (KYC / deposit / credit limit) approved by %(user)s "
                                               "up to %(amount)s %(cur)s.\n%(blocks)s",
                                               user=self.env.user.name, amount="{:,.2f}".format(order.amount_total),
                                               cur=order.currency_id.name, blocks=message or ""))
        return True

    # =========================================================================
    # Versions (FRD 2.1: QYYYY.NNN.V1, V2 ...)
    # =========================================================================
    def _ahps_base_name(self):
        self.ensure_one()
        root = self.ahps_root_quote_id or self
        match = VERSION_RE.match(root.name or "")
        return match.group("base") if match else root.name

    def action_ahps_new_version(self):
        self.ensure_one()
        if self.state not in ("draft", "sent"):
            raise UserError(self.env._("Only quotations (not confirmed or cancelled orders) can get a new version."))
        root = self.ahps_root_quote_id or self
        family = self.search(["|", ("id", "=", root.id), ("ahps_root_quote_id", "=", root.id)])
        version = max(family.mapped("ahps_version") or [0]) + 1
        new_order = self.copy({
            "name": "%s.V%d" % (self._ahps_base_name(), version),
            "ahps_root_quote_id": root.id,
            "ahps_version": version,
            "origin": self.name,
            "client_order_ref": self.client_order_ref,
        })
        self.write({"ahps_superseded_by_id": new_order.id})
        self._action_cancel()
        self.message_post(body=self.env._("Replaced by version %s.", new_order._get_html_link()))
        new_order.message_post(body=self.env._("New version of %s.", self._get_html_link()))
        return {
            "type": "ir.actions.act_window",
            "res_model": "sale.order",
            "res_id": new_order.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_ahps_view_versions(self):
        self.ensure_one()
        root = self.ahps_root_quote_id or self
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Versions of %s", root.name),
            "res_model": "sale.order",
            "view_mode": "list,form",
            "domain": ["|", ("id", "=", root.id), ("ahps_root_quote_id", "=", root.id)],
            "context": {"create": False},
        }

    # =========================================================================
    # Expiry reminders
    # =========================================================================
    @api.model
    def _cron_ahps_quotation_expiry_reminders(self):
        today = fields.Date.context_today(self)
        for company in self.env["res.company"].search([]):
            days = company.ahps_expiry_reminder_days
            targets = [(today - timedelta(days=1), "expired")]
            if days:
                targets.append((today + timedelta(days=days), "expiring"))
            for due, what in targets:
                orders = self.search([("company_id", "=", company.id), ("state", "in", ("draft", "sent")),
                                      ("validity_date", "=", due)])
                for order in orders:
                    if what == "expired":
                        summary = self.env._("Quotation %s expired: follow up", order.name)
                    else:
                        summary = self.env._("Quotation %(name)s expires in %(days)s days", name=order.name, days=days)
                    if order.activity_ids.filtered(lambda a: a.summary == summary):
                        continue
                    order.activity_schedule(
                        "mail.mail_activity_data_todo", user_id=(order.user_id or self.env.user).id,
                        summary=summary, date_deadline=today,
                    )

    # =========================================================================
    # ORM
    # =========================================================================
    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders.filtered("ahps_topup_percent"):
            order.order_line.filtered(
                lambda l: not l.display_type and not l._ahps_is_charge_line() and not l.ahps_topup_percent
            ).write({"ahps_topup_percent": order.ahps_topup_percent})
        return orders

    def write(self, vals):
        if "ahps_partial_invoice" in vals:
            invoiced = self.filtered(
                lambda o: o.ahps_partial_invoice != bool(vals["ahps_partial_invoice"]) and o.invoice_ids)
            if invoiced:
                raise UserError(self.env._(
                    "Partial Invoice cannot be changed on %(orders)s: the order already has an invoice.",
                    orders=", ".join(invoiced.mapped("name"))))
        res = super().write(vals)
        if "ahps_topup_percent" in vals:
            for order in self.filtered(lambda o: o.state in ("draft", "sent")):
                lines = order.order_line.filtered(lambda l: not l.display_type and not l._ahps_is_charge_line()
                                                  and l.ahps_topup_percent != order.ahps_topup_percent)
                lines.write({"ahps_topup_percent": order.ahps_topup_percent})
        if "ahps_exception_amount" not in vals:
            for order in self.filtered(lambda o: o.ahps_exception_approved_by_id and o.state in ("draft", "sent")):
                if not order._ahps_exception_valid():
                    super(SaleOrder, order).write({"ahps_exception_approved_by_id": False,
                                                   "ahps_exception_date": False, "ahps_exception_amount": 0.0})
                    order.message_post(body=self.env._("Exception removed: the order total went up after approval."))
        return res

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals["ahps_payment_term_detail"] = self.ahps_payment_term_detail
        return vals
