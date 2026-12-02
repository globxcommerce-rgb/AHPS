from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    ahps_payment_term_detail = fields.Char(string="Payment Term Detail",
                                           help="e.g. Letter of Credit – confirmed, at sight.")
    ahps_po_warning = fields.Text(string="Customer PO Check", compute="_compute_ahps_po_warning")

    @api.depends("state", "move_type", "currency_id", "amount_total", "partner_id",
                 "invoice_line_ids.quantity", "invoice_line_ids.price_unit", "invoice_line_ids.discount",
                 "invoice_line_ids.sale_line_ids")
    def _compute_ahps_po_warning(self):
        for move in self:
            move.ahps_po_warning = "\n".join("• " + w for w in move._ahps_po_warnings()) \
                if move.move_type == "out_invoice" and move.state == "draft" else False

    def _ahps_po_warnings(self):
        """Differences between this customer invoice and its sales order / customer PO (FRD 2.2)."""
        self.ensure_one()
        warnings = []
        orders = self.invoice_line_ids.sale_line_ids.order_id
        for order in orders:
            if order.partner_id.commercial_partner_id != self.partner_id.commercial_partner_id:
                warnings.append(self.env._("%s is for another customer (%s).", order.name, order.partner_id.display_name))
            if order.currency_id != self.currency_id:
                warnings.append(self.env._("%(order)s is in %(so)s, the invoice in %(inv)s.",
                                           order=order.name, so=order.currency_id.name, inv=self.currency_id.name))
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == "product" and l.sale_line_ids):
            so_line = line.sale_line_ids[:1]
            if so_line.is_downpayment:
                continue
            cur = self.currency_id
            if so_line.order_id.currency_id == cur and cur.compare_amounts(line.price_unit, so_line.price_unit):
                warnings.append(self.env._("%(product)s: unit price %(inv)s, ordered at %(so)s.",
                                           product=line.product_id.display_name or line.name,
                                           inv="{:,.2f}".format(line.price_unit), so="{:,.2f}".format(so_line.price_unit)))
            if abs((line.discount or 0.0) - (so_line.discount or 0.0)) > 1e-6:
                warnings.append(self.env._("%(product)s: discount %(inv)s%%, ordered with %(so)s%%.",
                                           product=line.product_id.display_name or line.name,
                                           inv="{:g}".format(line.discount or 0.0), so="{:g}".format(so_line.discount or 0.0)))
            invoiced = sum(
                l.product_uom_id._compute_quantity(l.quantity, so_line.product_uom_id)
                if l.product_uom_id and so_line.product_uom_id else l.quantity
                for l in so_line.invoice_lines.filtered(
                    lambda l: l.move_id.state != "cancel" and l.move_id.move_type == "out_invoice"))
            if invoiced - so_line.product_uom_qty > 1e-6:
                warnings.append(self.env._("%(product)s: %(inv)s invoiced in total, %(so)s ordered.",
                                           product=line.product_id.display_name or line.name,
                                           inv="{:g}".format(invoiced), so="{:g}".format(so_line.product_uom_qty)))
        for order in orders.filtered("ahps_customer_po_amount"):
            invoices = order.invoice_ids.filtered(lambda m: m.move_type == "out_invoice" and m.state != "cancel")
            total = sum(invoices.mapped("amount_total"))
            if order.currency_id.compare_amounts(total, order.ahps_customer_po_amount) > 0:
                warnings.append(self.env._(
                    "Invoices for %(order)s total %(total)s %(cur)s, above the customer PO (%(po)s %(cur)s).",
                    order=order.name, total="{:,.2f}".format(total), cur=order.currency_id.name,
                    po="{:,.2f}".format(order.ahps_customer_po_amount)))
        return warnings
