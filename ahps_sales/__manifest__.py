{
    "name": "aHPS Sales Controls",
    "version": "20.0.1.3.0",
    "summary": "aHPS quotation controls: top-up margin, versions, hard blocks",
    "description": """
Sales controls from the aHPS Functional Requirement Document (FRD):

* Top-up margin per quotation or line, with Managing Director approval (FRD 2.1)
* Quotation versions Q2026.325.V1, .V2 ... with the earlier versions kept (FRD 2.1)
* Hard blocks on confirmation (CD-06): expired pricing, advance customers without the
  required deposit, credit limit exceeded, long-overdue customers; MD exception approval
* Quotations for customers without an approved KYC can be drafted, but sent or confirmed
  only with an approved exception
* Quotation expiry reminders to the salesperson
* Customer payment type (Advance / Credit), deposit %, payment term detail (LC / CAD)
* Customer PO number, date, amount and document on the sales order, and a warning on
  customer invoices that do not match the sales order / customer PO
* Revenue category and supplier per quotation, in the sales analysis
* Price list: comment per article and price changes through management approval
* Partial Invoice flag on the quotation: its products are invoiced on the delivered quantities
""",
    "author": "Globx",
    "website": "https://www.globx.group",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "depends": ["ahps_reports", "sale_management", "account"],
    "data": [
        "security/ir.access.csv",
        "data/ahps_revenue_category_data.xml",
        "data/ir_cron_data.xml",
        "views/res_company_views.xml",
        "views/res_partner_views.xml",
        "views/product_views.xml",
        "views/ahps_revenue_category_views.xml",
        "views/ahps_price_change_views.xml",
        "views/sale_order_views.xml",
        "views/account_payment_views.xml",
        "views/account_move_views.xml",
        "views/sale_report_views.xml",
        "views/ahps_sales_menus.xml",
    ],
    "installable": True,
    "application": False,
}
