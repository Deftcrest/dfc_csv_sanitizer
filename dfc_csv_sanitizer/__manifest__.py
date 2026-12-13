{
    "name": "Excel Barcode Sanitizer",
    "summary": "Check Excel and CSV product files for duplicate SKUs, lost barcode zeros and invalid GTINs. Export flagged rows for review.",
    "version": "18.0.0.1.5",  # rewritten per Odoo version by tools/build_release.py
    "category": "Warehouse",
    "author": "Deftcrest",
    "website": "https://deftcrest.com",
    "license": "LGPL-3",
    "depends": ["dfc_core", "stock"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "wizard/sanitizer_wizard_views.xml",
    ],
    "images": ["static/description/banner.gif", "static/description/banner.png"],
}
