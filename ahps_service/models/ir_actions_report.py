from odoo import models

TIMESHEET_REPORT = "ahps_service.report_service_timesheet"


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        report = self._get_report(report_ref)
        if report.report_name == TIMESHEET_REPORT and res_ids:
            self.env["project.task"].browse(res_ids).exists()._ahps_ensure_service_ref()
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
