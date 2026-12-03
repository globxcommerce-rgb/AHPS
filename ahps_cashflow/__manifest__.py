{
    "name": "aHPS Cash-Flow Forecast",
    "version": "20.0.1.1.0",
    "summary": "Cash projection with live what-if figures, chart, scenarios and actuals (CD-07)",
    "description": """
Cash projection for aHPS (FRD 6.1 / CD-07):

* Opening cash: bank, cash and outstanding receipts / payments accounts
* Collections and bill payments: open customer invoices and supplier bills by due date
* Other in / out per period, pre-filled from the manual inputs (payroll, withdrawals ...) and editable,
  with adjustments to collections and payments: closing cash recalculates while you type
* Chart of cash in / out and closing cash; scenarios compared side by side
* Approve a scenario as the baseline: actuals from accounting (refreshed daily), variance, cash
  movements, close with actuals, pivot and graph analysis with a Behind Forecast filter
""",
    "author": "Globx",
    "website": "https://www.globx.group",
    "category": "Accounting/Accounting",
    "license": "LGPL-3",
    "depends": ["account", "mail"],
    "data": [
        "security/ir.access.csv",
        "data/ir_cron_data.xml",
        "views/ahps_cashflow_projection_views.xml",
        "views/ahps_cashflow_views.xml",
    ],
    "installable": True,
    "application": False,
}
