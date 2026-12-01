from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # the approval limit is now always compared in EUR: recheck the open quotations
    env = api.Environment(cr, SUPERUSER_ID, {})
    orders = env["sale.order"].search([("state", "in", ("draft", "sent"))])
    env.add_to_compute(orders._fields["ahps_approval_state"], orders)
    env.add_to_compute(orders._fields["ahps_approval_reason"], orders)
    orders._recompute_recordset(["ahps_approval_state", "ahps_approval_reason"])
