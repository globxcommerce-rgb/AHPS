from odoo import api, fields, models
from odoo.exceptions import UserError

from .product import APPROVER_GROUP


class AhpsPriceChange(models.Model):
    _name = "ahps.price.change"
    _description = "aHPS Price Change Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(compute="_compute_name", store=True)
    state = fields.Selection(
        [("draft", "Draft"), ("to_approve", "To Approve"), ("approved", "Approved"), ("rejected", "Rejected")],
        default="draft", required=True, tracking=True, copy=False,
    )
    target = fields.Selection(
        [("pricelist", "Price List"), ("product", "Product Sales Price")],
        default="pricelist", required=True,
        help="Price List: sets a fixed price for the product on the price list. "
             "Product Sales Price: changes the sales price on the product form.",
    )
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    pricelist_id = fields.Many2one(
        "product.pricelist", string="Price List",
        default=lambda self: self.env.company.ahps_base_pricelist_id,
    )
    product_tmpl_id = fields.Many2one("product.template", string="Product", required=True)
    min_quantity = fields.Float(string="Min. Quantity", default=0.0,
                                help="Volume discount: the price applies from this quantity.")
    currency_id = fields.Many2one("res.currency", compute="_compute_currency_id")
    current_price = fields.Monetary(string="Current Price", compute="_compute_current_price", store=True,
                                    help="Price when the request was made.")
    new_price = fields.Monetary(string="New Price", required=True, tracking=True)
    change_percent = fields.Float(string="Change (%)", compute="_compute_change_percent", digits=(6, 2))
    comment = fields.Text(string="Price List Comment", help="Saved as the comment of the price list line.")
    reason = fields.Text(string="Reason", required=True, tracking=True)
    requested_by_id = fields.Many2one("res.users", string="Requested By", default=lambda self: self.env.user, readonly=True)
    approved_by_id = fields.Many2one("res.users", string="Decided By", readonly=True, copy=False)
    approved_date = fields.Datetime(string="Decided On", readonly=True, copy=False)
    item_id = fields.Many2one("product.pricelist.item", string="Price List Line", readonly=True, copy=False)

    @api.depends("product_tmpl_id")
    def _compute_name(self):
        for request in self:
            request.name = "PCR-%05d %s" % (request._origin.id or 0, request.product_tmpl_id.display_name or "")

    @api.depends("target", "pricelist_id", "product_tmpl_id")
    def _compute_currency_id(self):
        for request in self:
            if request.target == "pricelist" and request.pricelist_id:
                request.currency_id = request.pricelist_id.currency_id
            else:
                request.currency_id = request.product_tmpl_id.currency_id or request.company_id.currency_id

    @api.depends("target", "pricelist_id", "product_tmpl_id", "min_quantity")
    def _compute_current_price(self):
        for request in self:
            if request.state not in (False, "draft") and request.current_price:
                continue
            tmpl = request.product_tmpl_id
            if not tmpl:
                request.current_price = 0.0
            elif request.target == "pricelist" and request.pricelist_id:
                request.current_price = request.pricelist_id._get_product_price(tmpl, request.min_quantity or 1.0)
            else:
                request.current_price = tmpl.list_price

    @api.depends("current_price", "new_price")
    def _compute_change_percent(self):
        for request in self:
            request.change_percent = (request.new_price / request.current_price - 1.0) * 100.0 if request.current_price else 0.0

    @api.constrains("target", "pricelist_id")
    def _check_pricelist(self):
        for request in self:
            if request.target == "pricelist" and not request.pricelist_id:
                raise UserError(self.env._("Choose the price list to change."))

    def _ahps_approvers(self):
        group = self.env.ref(APPROVER_GROUP, raise_if_not_found=False)
        return group.sudo().user_ids.filtered(lambda u: u.active and not u.share) if group else self.env["res.users"]

    def action_submit(self):
        approvers = self._ahps_approvers()
        if not approvers:
            raise UserError(self.env._("Nobody can approve price changes yet: add the Managing Director to the "
                                       "'Quotation Approver' group (Settings > Users)."))
        for request in self.filtered(lambda r: r.state == "draft"):
            request.state = "to_approve"
            for user in approvers:
                request.activity_schedule(
                    "mail.mail_activity_data_todo", user_id=user.id,
                    summary=self.env._("Approve price change: %s", request.product_tmpl_id.display_name),
                    note=request.reason,
                )
        return True

    def _check_approver(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(self.env._("Only a Quotation Approver (management) can approve or reject price changes."))

    def action_approve(self):
        self._check_approver()
        for request in self:
            if request.state != "to_approve":
                raise UserError(self.env._("Only submitted requests can be approved."))
            request._apply_price()
            request.write({"state": "approved", "approved_by_id": self.env.user.id,
                           "approved_date": fields.Datetime.now()})
            request.activity_feedback(["mail.mail_activity_data_todo"], feedback=self.env._("Approved"))
            request.message_post(body=self.env._("Price change approved and applied."))
        return True

    def _apply_price(self):
        self.ensure_one()
        tmpl = self.product_tmpl_id.sudo()
        if self.target == "product":
            tmpl.list_price = self.new_price
            return
        Item = self.env["product.pricelist.item"].sudo()
        item = Item.search([
            ("pricelist_id", "=", self.pricelist_id.id),
            ("applied_on", "=", "1_product"),
            ("product_tmpl_id", "=", tmpl.id),
            ("min_quantity", "=", self.min_quantity),
        ], limit=1)
        vals = {"compute_price": "fixed", "fixed_price": self.new_price}
        if self.comment:
            vals["ahps_comment"] = self.comment
        if item:
            item.write(vals)
        else:
            item = Item.create(dict(vals, pricelist_id=self.pricelist_id.id, applied_on="1_product",
                                    product_tmpl_id=tmpl.id, min_quantity=self.min_quantity))
        self.item_id = item

    def action_reject(self):
        self._check_approver()
        for request in self.filtered(lambda r: r.state == "to_approve"):
            request.write({"state": "rejected", "approved_by_id": self.env.user.id,
                           "approved_date": fields.Datetime.now()})
            request.activity_feedback(["mail.mail_activity_data_todo"], feedback=self.env._("Rejected"))
        return True

    def action_reset_draft(self):
        self.filtered(lambda r: r.state == "rejected").write({"state": "draft"})
        return True
