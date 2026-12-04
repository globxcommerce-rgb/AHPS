import math
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

COMPLETION_GROUP = "ahps_service.group_ahps_service_completion"
COMPLETION_REPORT = "ahps_service.report_service_completion"
TIMESHEET_REPORT = "ahps_service.report_service_timesheet"

# "1.  Form Stability Tester Nibem-TPH sn. 3368" -> ("Form Stability Tester Nibem-TPH", "3368")
BULLET_RE = re.compile(r"^\s*(?:[-\u2013\u2022*\u00b7]+|\d+\s*[.)])\s*")
SERIAL_RE = re.compile(r"\b(?:s/n|sn|serial(?:\s+no)?)\b\.?\s*[:#]?\s*", re.IGNORECASE)


class ProjectTask(models.Model):
    _name = "project.task"
    _inherit = ["project.task", "ahps.report.mixin"]

    ahps_is_completion_form = fields.Boolean(
        string="Service Completion Form",
        help="Tick on the task of the project template that holds the Service Completion Form. Projects "
             "created from the template get the task ticked, with buttons to preview the form and send it "
             "for signature.",
    )
    ahps_is_service_timesheet = fields.Boolean(
        string="Service Time Sheet",
        help="Tick on the travel and execution task of the project template, where the technicians log "
             "their timesheets. Its timesheets fill the Service Time Sheet and the service dates of the "
             "Service Completion Form.",
    )
    ahps_instruments_text = fields.Text(
        string="Instruments", compute="_compute_ahps_instruments_text", store=True, readonly=False,
        help="One instrument per line, e.g. 'Form Stability Tester Nibem-TPH sn. 3368' (the serial number "
             "after 'sn.'). Filled from the note under the service line of the sales order: remove the lines "
             "that are not instruments. Printed on the Service Completion Form.")
    ahps_service_ref = fields.Char(
        string="Service Time Sheet No.", copy=False, readonly=True,
        help="AHPS/SERV/2026.001, given the first time the Service Time Sheet is printed.")
    ahps_sign_request_count = fields.Integer(compute="_compute_ahps_sign_request_count")
    ahps_completion_notified = fields.Boolean(
        copy=False, readonly=True,
        help="Technical: the Service Completion Notification group got its to-do for this task.")

    def _compute_ahps_sign_request_count(self):
        SignRequest = self.env["sign.request"].sudo()
        for task in self:
            task.ahps_sign_request_count = SignRequest.search_count(
                [("reference_doc", "=", "project.task,%s" % task.id)]) if task.id else 0

    # ------------------------------------------------------------------
    # Data for the documents
    # ------------------------------------------------------------------
    def _ahps_service_line(self):
        self.ensure_one()
        return self.sale_line_id or self.project_id.sale_line_id

    def _ahps_service_order(self):
        self.ensure_one()
        return self.sale_order_id or self.project_id.sale_order_id or self._ahps_service_line().order_id

    def _ahps_customer(self):
        """(company, contact person) of the service."""
        self.ensure_one()
        order = self._ahps_service_order()
        partner = order.partner_id or self.partner_id
        return partner.commercial_partner_id, self._ahps_attention(partner) if partner else partner

    def _ahps_instrument_text_lines(self):
        """Text under the service line: its description after the product name, then the notes
        that follow it on the sales order (up to the next product line)."""
        self.ensure_one()
        line = self._ahps_service_line()
        if not line:
            return []
        texts = (line.name or "").split("\n")[1:]
        after = False
        for sol in line.order_id.order_line.sorted(lambda l: (l.sequence, l.id)):
            if sol == line:
                after = True
            elif after:
                if sol.display_type != "line_note":
                    break
                texts += (sol.name or "").split("\n")
        return [t.strip() for t in texts if t.strip()]

    @staticmethod
    def _ahps_strip_bullet(text):
        bullet = BULLET_RE.match(text)
        return (text[bullet.end():] if bullet else text).strip()

    @api.depends("sale_line_id", "ahps_is_completion_form")
    def _compute_ahps_instruments_text(self):
        for task in self:
            # keep what was typed; fill it only while it is empty
            task.ahps_instruments_text = task.ahps_instruments_text or (
                task._ahps_instruments_from_order() if task.ahps_is_completion_form else False)

    def _ahps_instruments_from_order(self):
        self.ensure_one()
        lines = [self._ahps_strip_bullet(t) for t in self._ahps_instrument_text_lines()]
        return "\n".join(l for l in lines if l) or False

    def action_ahps_reload_instruments(self):
        for task in self:
            task.ahps_instruments_text = task._ahps_instruments_from_order()
        return True

    def _ahps_instruments(self):
        """[(instrument name, serial number)], one per line of the Instruments list."""
        self.ensure_one()
        rows = []
        for text in (self.ahps_instruments_text or "").split("\n"):
            text = self._ahps_strip_bullet(text)
            if not text:
                continue
            serial = SERIAL_RE.search(text)
            if serial:
                rows.append((text[:serial.start()].strip(" ,-:"), text[serial.end():].strip()))
            else:
                rows.append((text, ""))
        return rows

    def _ahps_instrument_rows(self, min_rows=10):
        """Instruments in two columns side by side: [((name, serial), (name, serial))]."""
        items = self._ahps_instruments()
        count = max(math.ceil(len(items) / 2), min_rows)
        left, right = items[:count], items[count:]
        blank = ("", "")
        return [(left[i] if i < len(left) else blank, right[i] if i < len(right) else blank)
                for i in range(count)]

    def _ahps_execution_task(self):
        """Task with the timesheets: this one if ticked, else the project's Service Time Sheet task."""
        self.ensure_one()
        if self.ahps_is_service_timesheet:
            return self
        return self.project_id.task_ids.filtered("ahps_is_service_timesheet")[:1]

    def _ahps_timesheets(self):
        self.ensure_one()
        task = self._ahps_execution_task()
        if task:
            lines = task.sudo().timesheet_ids
        else:
            lines = self.env["account.analytic.line"].sudo().search(
                [("project_id", "=", self.project_id.id), ("project_id", "!=", False)])
        return lines.sorted(lambda l: (l.date, l.id))

    def _ahps_service_dates(self):
        dates = self._ahps_timesheets().mapped("date")
        return (min(dates), max(dates)) if dates else (False, False)

    def _ahps_technicians(self):
        self.ensure_one()
        names = []
        for name in self._ahps_timesheets().employee_id.mapped("name") or \
                (self._ahps_execution_task() or self).user_ids.mapped("name"):
            if name not in names:
                names.append(name)
        return ", ".join(names)

    def _ahps_blank_rows(self, lines, min_rows):
        return max(0, min_rows - len(lines))

    def _ahps_total_hours(self, lines):
        return sum(lines.mapped("unit_amount"))

    def _ahps_fmt_hours(self, hours):
        return ("%.2f" % (hours or 0.0)).rstrip("0").rstrip(".")

    def _ahps_fmt_long_date(self, value):
        return "%d %s" % (value.day, value.strftime("%B %Y")) if value else ""

    def _ahps_ensure_service_ref(self):
        for task in self.filtered(lambda t: not t.ahps_service_ref):
            task.sudo().write({"ahps_service_ref": self.env["ir.sequence"].next_by_code("ahps.service.timesheet")})

    # ------------------------------------------------------------------
    # Service completed: to-do for the Service Completion Notification group
    # ------------------------------------------------------------------
    def _ahps_is_done(self):
        self.ensure_one()
        return self.state == "1_done" or bool(self.stage_id.fold)

    def write(self, vals):
        watch = "state" in vals or "stage_id" in vals
        was_done = {task.id: task._ahps_is_done() for task in self} if watch else {}
        res = super().write(vals)
        if watch:
            self.filtered(
                lambda t: t.ahps_is_completion_form and not t.is_template and not t.ahps_completion_notified
                and not was_done.get(t.id) and t._ahps_is_done()
            )._ahps_notify_service_completed()
        return res

    def _ahps_notify_service_completed(self):
        users = self.env.ref(COMPLETION_GROUP, raise_if_not_found=False)
        users = users.sudo().all_user_ids.filtered(lambda u: u.active and not u.share) if users else self.env["res.users"]
        for task in self:
            order = task._ahps_service_order().sudo()
            target = order or task.sudo()
            customer = task._ahps_customer()[0]
            summary = self.env._("Service completed for %(order)s (%(customer)s): invoice the service",
                                 order=order.name or task.name, customer=customer.name or "")
            note = self.env._("Service Completion Form %(task)s was marked as done by %(user)s.",
                              task=task._get_html_link(), user=self.env.user.name)
            for user in users:
                target.activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                         summary=summary, note=note)
            if users:
                target.message_post(body=self.env._("Service completed: invoicing to-do sent to %s.",
                                                    ", ".join(users.mapped("name"))))
            else:
                target.message_post(body=self.env._(
                    "Service completed, but nobody is in the 'Service Completion Notification' group "
                    "(Settings > Users) to get the invoicing to-do."))
            task.sudo().ahps_completion_notified = True

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_ahps_preview_completion_form(self):
        return self._ahps_preview_pdf(COMPLETION_REPORT)

    def action_ahps_preview_service_timesheet(self):
        return self._ahps_preview_pdf(TIMESHEET_REPORT)

    def action_ahps_sign_completion_form(self):
        return self._ahps_upload_to_sign(COMPLETION_REPORT, self.env._("Service Completion Form"))

    def action_ahps_sign_service_timesheet(self):
        if not self._ahps_timesheets():
            raise UserError(self.env._("Log the timesheets on this task before sending the Service Time Sheet."))
        return self._ahps_upload_to_sign(TIMESHEET_REPORT, self.env._("Service Time Sheet"))

    def _ahps_set_sign_folder(self, template):
        """File the signed documents in the project's Documents folder instead of the generic
        Sign folder. Does nothing without Documents (documents_sign / documents_project) or when
        the project has no folder."""
        if "folder_id" not in template._fields or "documents_folder_id" not in self.project_id._fields:
            return
        folder = self.project_id.sudo().documents_folder_id
        if folder:
            template.sudo().folder_id = folder

    def _ahps_upload_to_sign(self, report_name, label):
        """Attach the PDF to the task and open it in Sign, linked to the task, to place the
        signature fields and send it."""
        self.ensure_one()
        pdf, _type = self.env["ir.actions.report"]._render_qweb_pdf(report_name, self.ids)
        order = self._ahps_service_order()
        reference = self.ahps_service_ref if report_name == TIMESHEET_REPORT else (order.name or self.name)
        attachment = self.env["ir.attachment"].create({
            "name": "%s - %s.pdf" % (label, reference),
            "raw": pdf,
            "res_model": self._name,
            "res_id": self.id,
        })
        template_id, template_name = self.env["sign.template"].create_sign_template_from_ir_attachment_data(
            attachment.id, self.id, self._name)
        self._ahps_set_sign_folder(self.env["sign.template"].browse(template_id))
        self.message_post(body=self.env._("%s uploaded to Sign.", label), attachment_ids=attachment.ids)
        return {
            "type": "ir.actions.client",
            "tag": "sign.Template",
            "name": self.env._("Template %s", template_name),
            "params": {"id": template_id, "sign_directly_without_mail": False},
            "context": {"default_reference_doc": "%s,%s" % (self._name, self.id)},
        }

    def action_ahps_view_sign_requests(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Signature Requests"),
            "res_model": "sign.request",
            "view_mode": "list,form",
            "domain": [("reference_doc", "=", "%s,%s" % (self._name, self.id))],
            "context": {"create": False},
        }
