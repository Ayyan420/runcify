"""Invoice and receipt PDFs, drawn with reportlab (BSD licensed, no external service)."""

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def invoice_number(invoice) -> str:
    return f"INV-{invoice.created_at:%Y%m}-{str(invoice.id).split('-')[0].upper()}"


def receipt_number(invoice) -> str:
    return invoice_number(invoice).replace("INV-", "RCT-", 1)


def _build(invoice, *, receipt: bool) -> bytes:
    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    product = brand.product_name if brand else "Runcify"
    support = brand.support_email if brand else ""
    sub = invoice.subscription
    project = sub.project
    owner = project.workspace.owner

    styles = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=styles["Title"], alignment=0, fontSize=22, spaceAfter=2)
    muted = ParagraphStyle("m", parent=styles["Normal"], textColor=colors.HexColor("#6b7280"), fontSize=9)
    body = styles["Normal"]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm,
                            title=("Receipt " if receipt else "Invoice ") + invoice_number(invoice), author=product)
    amount = f"${invoice.amount_cents / 100:,.2f}"
    number = receipt_number(invoice) if receipt else invoice_number(invoice)
    paid = invoice.status == "paid"

    story = [
        Paragraph(product, muted),
        Paragraph("Receipt" if receipt else "Invoice", title),
        Paragraph(f"No. {number}", muted),
        Paragraph(f"Date: {invoice.created_at:%d %b %Y}", muted),
        Spacer(1, 10 * mm),
        Paragraph("<b>Billed to</b>", body),
        Paragraph(owner.email, body),
        Paragraph(f"Project: {project.name}", body),
        Spacer(1, 8 * mm),
    ]
    rows = [
        ["Description", "Amount"],
        [f"{sub.plan.name} plan, {sub.billing_period} billing", amount],
        ["Total", amount],
    ]
    table = Table(rows, colWidths=[120 * mm, 40 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f4f6")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#d1d5db")),
        ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.black),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [table, Spacer(1, 8 * mm), Paragraph(f"Status: <b>{'PAID' if paid else invoice.status.upper()}</b>", body)]
    if support:
        story += [Spacer(1, 12 * mm), Paragraph(f"Questions? {support}", muted)]
    doc.build(story)
    return buf.getvalue()


def invoice_pdf(invoice) -> bytes:
    return _build(invoice, receipt=False)


def receipt_pdf(invoice) -> bytes:
    return _build(invoice, receipt=True)


def custom_invoice_pdf(inv, *, receipt: bool = False) -> bytes:
    """A staff-written invoice (billing.models.CustomInvoice) or, when paid, its receipt."""
    from billing.custom_invoices import money
    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    product = brand.product_name if brand else "Runcify"
    support = brand.support_email if brand else ""
    styles = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=styles["Title"], alignment=0, fontSize=22, spaceAfter=2)
    muted = ParagraphStyle("m", parent=styles["Normal"], textColor=colors.HexColor("#6b7280"), fontSize=9)
    body = styles["Normal"]
    number = inv.number.replace("CINV-", "RCT-", 1) if receipt else inv.number
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm,
                            title=("Receipt " if receipt else "Invoice ") + number, author=product)
    story = [Paragraph(product, muted), Paragraph("Receipt" if receipt else "Invoice", title), Paragraph(f"No. {number}", muted),
             Paragraph(f"Date: {inv.created_at:%d %b %Y}", muted)]
    if inv.due_date and not receipt:
        story.append(Paragraph(f"Due: {inv.due_date:%d %b %Y}", muted))
    story += [Spacer(1, 10 * mm), Paragraph("<b>Billed to</b>", body), Paragraph(inv.workspace.owner.email, body)]
    if inv.project_id:
        story.append(Paragraph(f"Project: {inv.project.name}", body))
    story += [Spacer(1, 4 * mm), Paragraph(f"<b>{_esc(inv.title)}</b>", body), Spacer(1, 4 * mm)]
    rows = [["Description", "Qty", "Unit price", "Amount"]]
    for line in inv.lines.all():
        qty = f"{line.quantity.normalize():f}"
        rows.append([Paragraph(_esc(line.description), body), qty, f"{line.unit_price:,.2f}", f"{line.amount_cents / 100:,.2f}"])
    rows.append(["Total", "", "", money(inv.amount_cents, inv.currency)])
    table = Table(rows, colWidths=[85 * mm, 20 * mm, 30 * mm, 35 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f4f6")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#d1d5db")), ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.black),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    status = {"paid": "PAID", "void": "CANCELLED"}.get(inv.status, "WAITING FOR PAYMENT")
    story += [table, Spacer(1, 8 * mm), Paragraph(f"Status: <b>{status}</b>", body)]
    if inv.note:
        story += [Spacer(1, 6 * mm), Paragraph(_esc(inv.note).replace("\n", "<br/>"), body)]
    if support:
        story += [Spacer(1, 12 * mm), Paragraph(f"Questions? {support}", muted)]
    doc.build(story)
    return buf.getvalue()


def _esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
