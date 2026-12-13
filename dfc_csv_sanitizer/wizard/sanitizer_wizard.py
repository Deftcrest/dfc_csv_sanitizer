from odoo import api, fields, models
from odoo.tools.translate import LazyTranslate
from odoo.exceptions import UserError

from odoo.addons.dfc_core.lib import cell_repair, sanitize, sheet_reader
from odoo.addons.dfc_core.tools import binary_to_bytes, bytes_to_binary

ERROR_ISSUES = {cell_repair.SCIENTIFIC, cell_repair.BAD_CHECK_DIGIT}
WARNING_ISSUES = {cell_repair.DUPLICATE, cell_repair.LEADING_ZERO_SUSPECT}
INFO_ISSUES = {"exists_in_odoo"}
_lt = LazyTranslate(__name__)
ISSUE_LABELS = {
    "scientific_notation": _lt("Scientific notation (not recoverable)"),
    "leading_zero_restored": _lt("Leading zero restored"),
    "leading_zero_suspect": _lt("Possible missing leading zero"),
    "float_suffix_removed": _lt("Removed .0"),
    "whitespace_cleaned": _lt("Spaces removed"),
    "invalid_check_digit": _lt("Invalid check digit"),
    "duplicate_in_file": _lt("Duplicate in file"),
    "exists_in_odoo": _lt("Already in Odoo"),
}


def issues_label(env, codes):
    return ", ".join(env._(ISSUE_LABELS[c]) if c in ISSUE_LABELS else c for c in codes)  # normal for update files: informational only
DB_CHUNK = 1000


class DfcSanitizerWizard(models.TransientModel):
    """Read-only check of a product file. Never writes to product records."""

    _name = "dfc.sanitizer.wizard"
    _description = "Excel / CSV barcode sanitizer"

    state = fields.Selection([("upload", "Upload"), ("report", "Report")], default="upload")
    file = fields.Binary(attachment=False)
    filename = fields.Char()
    barcode_column = fields.Char(help="Header of the barcode column. Detected automatically when empty.")
    sku_column = fields.Char(string="SKU column", help="Header of the SKU / internal reference column. Detected automatically when empty.")
    line_ids = fields.One2many("dfc.sanitizer.line", "wizard_id")
    row_count = fields.Integer(readonly=True)
    fixed_count = fields.Integer(readonly=True)
    warning_count = fields.Integer(readonly=True)
    error_count = fields.Integer(readonly=True)
    result_file = fields.Binary(readonly=True, attachment=False)
    result_filename = fields.Char(readonly=True)

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    @api.model
    def _resolve_column(self, header, wanted, detected):
        if wanted:
            names = [str(h or "").strip().lower() for h in header]
            if wanted.strip().lower() not in names:
                raise UserError(self.env._("Column '%s' not found in the file header.", wanted))
            return [names.index(wanted.strip().lower())]
        return detected

    def _existing_barcodes(self, values):
        """Barcodes in the file that already exist in Odoo (any company, archived included)."""
        Product = self.env["product.product"].with_context(active_test=False)
        found = set()
        values = sorted({v for v in values if v})
        for i in range(0, len(values), DB_CHUNK):
            chunk = values[i:i + DB_CHUNK]
            found.update(r["barcode"] for r in Product.search_read([("barcode", "in", chunk)], ["barcode"]))
        return found

    def action_analyze(self):
        self.ensure_one()
        data = binary_to_bytes(self.file)
        if not data or not self.filename:
            raise UserError(self.env._("Please upload an .xlsx or .csv file."))
        try:
            rows = sheet_reader.read_table(self.filename, data)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        if len(rows) < 2:
            raise UserError(self.env._("The file has no data rows."))
        header = rows[0]
        det_barcode, det_sku = sanitize.detect_columns(header)
        barcode_cols = self._resolve_column(header, self.barcode_column, det_barcode)
        sku_cols = self._resolve_column(header, self.sku_column, det_sku)
        if not barcode_cols and not sku_cols:
            raise UserError(self.env._("No barcode or SKU column found. Enter the column header manually."))

        known = self._existing_barcodes(
            cell_repair.normalize(row[col])[0] for row in rows[1:] for col in barcode_cols if col < len(row))
        clean, results = sanitize.sanitize_rows(rows, barcode_cols, sku_cols, known=known)
        existing = set()
        for col in barcode_cols:
            existing |= self._existing_barcodes([r.value for r in results[col]])

        lines, report, review = [], [], {}
        for col, col_results in results.items():
            col_name = str(header[col])
            for res in col_results:
                issues = [i for i in res.issues if i != cell_repair.EMPTY]
                if col in barcode_cols and res.value in existing:
                    issues.append("exists_in_odoo")
                if not issues:
                    continue
                severity = ("error" if ERROR_ISSUES & set(issues)
                            else "warning" if WARNING_ISSUES & set(issues)
                            else "fixed" if set(issues) - INFO_ISSUES
                            else "info")
                original = "" if res.original is None else str(res.original)
                label = issues_label(self.env, issues)
                if severity in ("error", "warning"):
                    review.setdefault(res.row, []).append(f"{col_name}: {label}")
                lines.append(fields.Command.create({
                    "row": res.row, "column": col_name, "original": original,
                    "value": res.value or "", "issues": ", ".join(issues), "issues_label": label, "severity": severity,
                }))
                report.append([res.row, col_name, original, res.value, label])

        try:
            workbook = sanitize.build_clean_xlsx(clean, barcode_cols + sku_cols, report, review)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        base = self.filename.rsplit(".", 1)[0]
        self.line_ids.unlink()
        self.write({
            "state": "report",
            "line_ids": lines,
            "row_count": len(rows) - 1,
            "fixed_count": sum(1 for line in lines if line[2]["severity"] == "fixed"),
            "warning_count": sum(1 for line in lines if line[2]["severity"] == "warning"),
            "error_count": sum(1 for line in lines if line[2]["severity"] == "error"),
            "result_file": bytes_to_binary(workbook),
            "result_filename": f"{base}_clean.xlsx",
        })
        return self._reopen()

    def action_restart(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.write({"state": "upload", "file": False, "filename": False, "result_file": False})
        return self._reopen()


class DfcSanitizerLine(models.TransientModel):
    _name = "dfc.sanitizer.line"
    _description = "Sanitizer finding"
    _order = "severity_order, row, id"

    wizard_id = fields.Many2one("dfc.sanitizer.wizard", required=True, ondelete="cascade")
    row = fields.Integer()
    column = fields.Char()
    original = fields.Char()
    value = fields.Char(string="Clean value")
    issues = fields.Char(string="Issue codes")
    issues_label = fields.Char(string="Issues")
    severity = fields.Selection([("error", "Error"), ("warning", "Warning"), ("fixed", "Fixed"), ("info", "Info")])
    severity_order = fields.Integer(compute="_compute_severity_order", store=True)

    @api.depends("severity")
    def _compute_severity_order(self):
        order = {"error": 0, "warning": 1, "fixed": 2, "info": 3}
        for line in self:
            line.severity_order = order.get(line.severity, 3)
