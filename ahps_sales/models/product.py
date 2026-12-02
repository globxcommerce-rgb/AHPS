from odoo import api, fields, models
from odoo.exceptions import UserError

APPROVER_GROUP = "ahps_reports.group_ahps_quote_approver"


def _ahps_price_change_allowed(env, company=None):
    """Price changes are free for superuser code, approvers, or when the company does not require approval."""
    company = company or env.company
    return env.su or not company.ahps_price_change_approval or env.user.has_group(APPROVER_GROUP)


def _ahps_raise_price_change(env):
    raise UserError(env._(
        "Price changes need management approval. Create a Price Change Request instead "
        "(Sales > Products > Price Change Requests); a Quotation Approver will approve it."))


class ProductTemplate(models.Model):
    _inherit = "product.template"

    ahps_revenue_category_id = fields.Many2one(
        "ahps.revenue.category", string="Revenue Category",
        help="Category used to analyse quotations and revenue (e.g. Haffmans Instruments, Sudmo Parts).",
    )

    def write(self, vals):
        if "list_price" in vals and not _ahps_price_change_allowed(self.env):
            changed = self.filtered(lambda t: t.currency_id.compare_amounts(t.list_price, vals["list_price"] or 0.0))
            if changed:
                _ahps_raise_price_change(self.env)
        return super().write(vals)


class ProductPricelist(models.Model):
    _inherit = "product.pricelist"

    ahps_changes_need_approval = fields.Boolean(
        string="Changes Need Approval", default=True,
        help="Only Quotation Approvers can change the prices of this price list; other users send a "
             "Price Change Request (when 'Price Changes Need Approval' is ticked on the company).",
    )


class ProductPricelistItem(models.Model):
    _inherit = "product.pricelist.item"

    ahps_comment = fields.Text(string="Comment", help="Note on this article's price (e.g. valid until, supplier info).")

    # fields that do not change a price: editing them needs no approval
    _AHPS_FREE_FIELDS = {"ahps_comment", "sequence"}

    def _ahps_needs_approval(self, pricelists):
        return any(pl.ahps_changes_need_approval for pl in pricelists) and \
            not _ahps_price_change_allowed(self.env, pricelists[:1].company_id or None)

    @api.model_create_multi
    def create(self, vals_list):
        pricelist_ids = [vals.get("pricelist_id") for vals in vals_list if vals.get("pricelist_id")]
        if pricelist_ids and self._ahps_needs_approval(self.env["product.pricelist"].browse(pricelist_ids)):
            _ahps_raise_price_change(self.env)
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) - self._AHPS_FREE_FIELDS and self._ahps_needs_approval(self.pricelist_id):
            _ahps_raise_price_change(self.env)
        return super().write(vals)

    def unlink(self):
        if self._ahps_needs_approval(self.pricelist_id):
            _ahps_raise_price_change(self.env)
        return super().unlink()
