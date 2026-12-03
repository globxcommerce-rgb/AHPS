def migrate(cr, version):
    """Revenue categories are removed: drop the product form view that showed the field first,
    so it is not checked against the removed field during the upgrade. The model, its data,
    menu and fields are removed by the upgrade itself."""
    cr.execute("""
        DELETE FROM ir_ui_view
         WHERE id IN (SELECT res_id FROM ir_model_data
                       WHERE module = 'ahps_sales' AND model = 'ir.ui.view'
                         AND name = 'product_template_form_view_ahps_sales')
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'ahps_sales' AND model = 'ir.ui.view' AND name = 'product_template_form_view_ahps_sales'
    """)
