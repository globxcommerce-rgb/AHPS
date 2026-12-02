{
    "name": "aHPS Cash-Flow Forecast",
    "version": "20.0.1.0.0",
    "summary": "Cash position forecast from bank balances, receivables, payables and manual inputs (CD-07)",
    "description": """
Cash-flow forecast for aHPS (FRD 6.1 / CD-07):

* Opening position: balances of the bank and cash accounts (and outstanding receipts / payments)
* Expected collections: open customer invoices by due date (receivables ageing)
* Expected payments: open supplier bills by due date (payables ageing)
* Manual inputs: payroll, planned withdrawals, other one-off or monthly amounts
* Selectable horizon in weeks or months, with a detail of every amount
""",
    "author": "Globx",
    "website": "https://www.globx.group",
    "category": "Accounting/Accounting",
    "license": "LGPL-3",
    "depends": ["account"],
    "data": [
        "security/ir.access.csv",
        "views/ahps_cashflow_views.xml",
    ],
    "installable": True,
    "application": False,
}
