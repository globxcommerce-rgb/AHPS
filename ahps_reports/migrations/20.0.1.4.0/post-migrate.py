def migrate(cr, version):
    # "Approve & Sign" printed signature + stamp; now Approve = signature, Approve & Stamp = signature + stamp
    cr.execute("""
        UPDATE sale_order
           SET ahps_print_stamp = COALESCE(ahps_print_signature, FALSE),
               ahps_print_signature = (ahps_approved_by_id IS NOT NULL)
         WHERE state IN ('draft', 'sent')
    """)
