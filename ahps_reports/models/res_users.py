from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    ahps_signature = fields.Image(
        string="Document Signature", max_width=600, max_height=300, user_writeable=True,
        help="Printed on quotations and pro forma invoices you approve, and on your own quotations that "
             "need no approval (draw it or upload a scan with a transparent or white background).",
    )
