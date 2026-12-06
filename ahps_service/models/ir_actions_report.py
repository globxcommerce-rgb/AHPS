from odoo import models

TIMESHEET_REPORT = "ahps_service.report_service_timesheet"
SERVICE_REPORTS = {"ahps_service.report_service_completion", TIMESHEET_REPORT}


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def get_paperformat(self):
        # Odoo standard design: the company's paper format instead of the aHPS one
        if self.report_name in SERVICE_REPORTS and not self.env.company.ahps_use_document_design:
            ahps_format = self.env.ref("ahps_reports.paperformat_ahps_a4", raise_if_not_found=False)
            if ahps_format and self.paperformat_id == ahps_format:
                return self.env.company.paperformat_id or self.env.ref("base.paperformat_euro")
        return super().get_paperformat()

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        report = self._get_report(report_ref)
        if report.report_name == TIMESHEET_REPORT and res_ids:
            self.env["project.task"].browse(res_ids).exists()._ahps_ensure_service_ref()
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
