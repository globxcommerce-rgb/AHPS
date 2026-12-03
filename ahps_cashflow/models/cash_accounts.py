def ahps_cash_accounts(env, company):
    """Accounts that hold the company's cash: bank and cash accounts, the outstanding receipts / payments
    accounts of the payment methods and of the chart template."""
    accounts = env["account.account"].search([
        ("account_type", "=", "asset_cash"), ("company_ids", "in", company.root_id.ids + company.ids)])
    method_lines = env["account.payment.method.line"].search([("journal_id.company_id", "=", company.id)])
    accounts |= method_lines.payment_account_id
    for ref in ("account_journal_payment_debit_account_id", "account_journal_payment_credit_account_id"):
        account = env["account.chart.template"].with_company(company).ref(ref, raise_if_not_found=False)
        if account:
            accounts |= account
    return accounts
