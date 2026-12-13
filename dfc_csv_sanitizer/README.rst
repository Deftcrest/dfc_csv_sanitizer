=======================
Excel Barcode Sanitizer
=======================

Checks a product spreadsheet before import: restores lost leading zeros (xlsx), flags scientific-notation barcodes (csv), validates EAN/UPC check digits, finds duplicates in the file and in Odoo, and exports a clean xlsx.

Usage: Inventory > Products > Sanitize Product File.

Reading the exported workbook
------------------------------

**Clean** retains all source rows, including those that need manual correction.
**Report** lists individual findings. When a row has an error or warning, **Review**
groups its findings beside the source row number and the cleaned values.
Check these rows against the original data before importing. Rounded barcodes in
scientific notation cannot be reliably reconstructed.

Supported versions: Odoo 18.0, 19.0, 20.0 (Community and Enterprise). Not available on Odoo Online.
