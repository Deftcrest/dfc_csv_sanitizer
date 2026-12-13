import io

from odoo.tests import TransactionCase, tagged

from odoo.addons.dfc_core.lib.gtin import check_digit
from odoo.addons.dfc_core.tools import bytes_to_binary


def ean13(n):
    body = f"{n:012d}"
    return body + str(check_digit(body))


def xlsx(rows):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@tagged("post_install", "-at_install")
class TestSanitizer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.good = [ean13(400638133390 + i) for i in range(6)]
        cls.zero = ean13(12345678900)              # starts with "0"
        cls.existing = cls.env["product.product"].create({"name": "Already here", "barcode": cls.good[0]})

    def run_wizard(self, rows, filename="products.xlsx"):
        data = xlsx(rows) if filename.endswith(".xlsx") else rows
        wiz = self.env["dfc.sanitizer.wizard"].create({"file": bytes_to_binary(data), "filename": filename})
        wiz.action_analyze()
        return wiz

    def test_leading_zero_restored_and_existing_barcode_flagged(self):
        rows = [["Internal Reference", "Barcode"]] + [[f"00{i}", b] for i, b in enumerate(self.good)]
        rows.append(["0099", int(self.zero)])
        wiz = self.run_wizard(rows)
        fixed = wiz.line_ids.filtered(lambda l: l.severity == "fixed")
        self.assertEqual(fixed.mapped("value"), [self.zero])
        existing = wiz.line_ids.filtered(lambda l: l.value == self.good[0])
        self.assertIn("exists_in_odoo", existing.issues)
        self.assertEqual(existing.severity, "info")
        self.assertEqual(existing.issues_label, "Already in Odoo")
        self.assertEqual(wiz.warning_count, 0)
        self.assertEqual(wiz.row_count, 7)
        self.assertTrue(wiz.result_file)

    def test_scientific_notation_is_error(self):
        data = ("sku;barcode\nA1;%s\nA2;1.23457E+12\n" % self.good[1]).encode()
        wiz = self.run_wizard(data, filename="products.csv")
        self.assertEqual(wiz.error_count, 1)
        self.assertEqual(wiz.line_ids.filtered(lambda l: l.severity == "error").row, 3)

    def test_read_only(self):
        """AC0.2: the sanitizer never creates or modifies products."""
        count = self.env["product.product"].search_count([])
        before = self.existing.write_date
        rows = [["barcode"]] + [[b] for b in self.good] + [[int(self.zero)]]
        self.run_wizard(rows)
        self.assertEqual(self.env["product.product"].search_count([]), count)
        self.assertEqual(self.existing.write_date, before)

    def test_broken_excel(self):
        from odoo.exceptions import UserError

        wizard = self.env["dfc.sanitizer.wizard"].create({
            "filename": "bad.xlsx", "file": bytes_to_binary(b"broken")})
        with self.assertRaisesRegex(UserError, "Excel"):
            wizard.action_analyze()

    def test_review_workbook(self):
        from openpyxl import load_workbook
        from odoo.addons.dfc_core.tools import binary_to_bytes

        wizard = self.run_wizard(b"sku;barcode\n001;4006381333931\n002;1.23457E+12\n", filename="sku.csv")
        workbook = load_workbook(io.BytesIO(binary_to_bytes(wizard.result_file)))
        self.assertEqual(workbook["Review"].max_row, 2)
        self.assertEqual(workbook["Review"]["A2"].value, 3)
        self.assertEqual(workbook["Review"]["C2"].value, "002")
        self.assertIn("Scientific notation", workbook["Review"]["B2"].value)

    def test_mixed_width_exact_match_and_checksum(self):
        for code in ("036000291452", "96385074"):
            self.env["product.product"].create({"name": code, "barcode": code})
        rows = [["barcode"]] + [[code] for code in self.good[1:4]]
        wiz = self.run_wizard(rows + [["036000291452"], [96385074], ["036000291453"]])
        for code in ("036000291452", "96385074"):
            self.assertIn("exists_in_odoo", wiz.line_ids.filtered(lambda r: r.value == code).issues)
        self.assertEqual(wiz.line_ids.filtered(lambda r: r.severity == "error").value, "036000291453")
