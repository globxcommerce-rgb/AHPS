"""The packing list moved from the invoice to the sales order: carry over what was typed on invoices
(packing details, gross weight, net weight per line) to their sales orders where those are still empty."""


def _has_column(cr, table, column):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, column))
    return bool(cr.fetchone())


def migrate(cr, version):
    if _has_column(cr, "account_move_line", "ahps_net_weight"):
        cr.execute("""
            UPDATE sale_order_line sol
               SET ahps_net_weight = aml.ahps_net_weight
              FROM sale_order_line_invoice_rel rel
              JOIN account_move_line aml ON aml.id = rel.invoice_line_id
             WHERE rel.order_line_id = sol.id
               AND COALESCE(aml.ahps_net_weight, '') != ''
               AND COALESCE(sol.ahps_net_weight, '') = ''
        """)
    for column in ("ahps_packing_details", "ahps_gross_weight"):
        if _has_column(cr, "account_move", column):
            cr.execute(f"""
                UPDATE sale_order so
                   SET {column} = am.{column}
                  FROM sale_order_line sol
                  JOIN sale_order_line_invoice_rel rel ON rel.order_line_id = sol.id
                  JOIN account_move_line aml ON aml.id = rel.invoice_line_id
                  JOIN account_move am ON am.id = aml.move_id
                 WHERE sol.order_id = so.id
                   AND COALESCE(am.{column}, '') != ''
                   AND COALESCE(so.{column}, '') = ''
            """)
