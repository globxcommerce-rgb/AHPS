from odoo import models


class StockPicking(models.Model):
    _name = "stock.picking"
    _inherit = ["stock.picking", "ahps.report.mixin"]

    _AHPS_DELIVERY_ROWS = 34

    # ---- linked documents --------------------------------------------------
    def _ahps_invoice(self):
        """Posted customer invoice of the delivery's sales order (latest first)."""
        self.ensure_one()
        invoices = self.sale_id.invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")
        return invoices.sorted("id", reverse=True)[:1]

    def _ahps_delivery_note_number(self):
        """DN2026087 for invoice INV2026087 (as the packing list), else the delivery's own reference."""
        self.ensure_one()
        inv = self._ahps_invoice()
        name = inv.name if inv and inv.name != "/" else ""
        if name.upper().startswith("INV"):
            return "DN" + name[3:]
        return self.name

    def _ahps_packing_info(self):
        """Packing details and gross weight: from the invoice, else from the sales order."""
        self.ensure_one()
        inv = self._ahps_invoice()
        so = self.sale_id
        details = (inv.ahps_packing_details if inv else False) or (so.ahps_packing_details if so else False) or ""
        gross = (inv.ahps_gross_weight if inv else False) or (so.ahps_gross_weight if so else False) or ""
        return {"details": details, "gross": gross}

    def _ahps_delivery_terms(self):
        self.ensure_one()
        so = self.sale_id
        if not so or not so.incoterm:
            return ""
        return " ".join(p for p in (so.incoterm.code, so.incoterm_location) if p)

    def _ahps_contact_person(self):
        self.ensure_one()
        return self.user_id or self.sale_id.user_id

    # ---- lines -----------------------------------------------------------------
    def _ahps_delivery_rows(self, min_rows=0):
        """POS / QTY / Art No. / description / net weight of each delivered product."""
        self.ensure_one()
        inv = self._ahps_invoice()
        weights = {}
        for line in inv.invoice_line_ids if inv else []:
            for sol in line.sale_line_ids:
                if line.ahps_net_weight:
                    weights[sol.id] = line.ahps_net_weight
        moves = self.move_ids.filtered(lambda m: m.state != "cancel")
        moves = moves.sorted(lambda m: (m.sale_line_id.sequence if m.sale_line_id else 0, m.id))
        done = self.state == "done"
        rows = []
        for pos, move in enumerate(moves, 1):
            product = move.product_id
            text = (move.sale_line_id.name if move.sale_line_id else "") or move.description_picking or product.display_name
            desc = self._ahps_clean_description(text, product)
            if pos > 1:
                rows.append({})
            rows.append({
                "pos": "%02d" % pos,
                "qty": self._ahps_fmt_qty(move.quantity if done or move.quantity else move.product_uom_qty),
                "code": product.default_code or "",
                "desc": desc[0],
                "weight": weights.get(move.sale_line_id.id, "") if move.sale_line_id else "",
                "style": "product",
            })
            for extra in desc[1:]:
                rows.append({"desc": extra, "style": "extra"})
        while len(rows) < min_rows:
            rows.append({})
        return rows

    def action_ahps_preview_delivery_note(self):
        return self._ahps_preview_pdf("stock.report_deliveryslip")
