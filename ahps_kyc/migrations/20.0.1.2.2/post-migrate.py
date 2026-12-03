from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """'Required' on KYC document types is split into Required for Customers / for Suppliers.
    Suppliers: only the certificate of incorporation and the tax (TIN) certificate are required.
    Customers: only the tax (TIN) certificate is required."""
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'ahps_kyc_document_type' AND column_name = 'required'
    """)
    if cr.fetchone():
        # types added by users keep their old setting for whoever they are asked from
        cr.execute("""
            UPDATE ahps_kyc_document_type
               SET required_customer = COALESCE(required, FALSE) AND applies_to IN ('customer', 'both'),
                   required_supplier = COALESCE(required, FALSE) AND applies_to IN ('supplier', 'both')
        """)
    env = api.Environment(cr, SUPERUSER_ID, {})
    rules = {
        "kyc_doc_type_incorporation": (False, True),
        "kyc_doc_type_tax": (True, True),
        "kyc_doc_type_tax_compliance": (False, False),
        "kyc_doc_type_business_license": (False, False),
        "kyc_doc_type_bank_letter": (False, False),
        "kyc_doc_type_audited_accounts": (False, False),
        "kyc_doc_type_kyc_form": (False, False),
        "kyc_doc_type_other": (False, False),
    }
    for xmlid, (customer, supplier) in rules.items():
        doc_type = env.ref(f"ahps_kyc.{xmlid}", raise_if_not_found=False)
        if doc_type:
            doc_type.with_context(active_test=False).write(
                {"required_customer": customer, "required_supplier": supplier})
