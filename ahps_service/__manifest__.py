{
    "name": "aHPS Service Documents",
    "version": "20.0.1.3.0",
    "summary": "Service Completion Form and Service Time Sheet on project tasks, sent for signature with Sign",
    "description": """
Service documents for projects created from a sales order (project templates):

* Tick a task of the project template as the *Service Completion Form* task and one as the
  *Service Time Sheet* task (travel and execution: timesheets are logged on it)
* Service Completion Form: customer details and customer PO from the sales order, the instrument list
  (Instruments tab of the task, filled from the note under the service line and editable,
  e.g. "Form Stability Tester Nibem-TPH sn. 3368"),
  service start / end and technician from the timesheets, technician and customer sign-off
* Service Time Sheet (AHPS/SERV/2026.001): client details, the timesheet lines (date, day, description,
  hours), client and service provider declarations and sign-off
* When the Service Completion Form task is done (Done status or a closing stage), the users of the
  Service Completion Notification group get a to-do on the sales order to invoice the service
* Both documents follow the company's "Use aHPS Document Design" switch: aHPS design or Odoo standard
  design with the same contents
* Preview either PDF, or upload it to Sign to place the signature fields and send it for signing;
  signature requests stay linked to the task
""",
    "author": "Globx",
    "website": "https://www.globx.group",
    "category": "Services/Project",
    "license": "LGPL-3",
    "depends": ["ahps_reports", "sale_timesheet", "sign"],
    "data": [
        "security/ahps_service_security.xml",
        "data/ir_sequence_data.xml",
        "report/ahps_service_templates.xml",
        "views/project_task_views.xml",
    ],
    "installable": True,
    "application": False,
}
