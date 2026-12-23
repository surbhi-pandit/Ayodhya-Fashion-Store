from pathlib import Path
import zlib

from django.conf import settings
from PIL import Image


def _pdf_escape(text: str) -> str:
    """Escape PDF string literal characters and coerce non-ASCII safely."""
    ascii_text = text.replace('₹', 'Rs.').encode('latin-1', errors='replace').decode('latin-1')
    return ascii_text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


def _load_logo_pdf_xobject() -> tuple[bytes, int, int] | None:
    """Load the Ayodhya Fashion PNG logo and return FlateDecode RGB bytes with dimensions."""
    logo_path = Path(settings.BASE_DIR) / 'static' / 'pwa' / 'icons' / 'icon-512.png'
    if not logo_path.is_file():
        return None

    with Image.open(logo_path) as raw:
        rgba = raw.convert('RGBA')
        # Composite transparent rounded corners onto crisp white background for universal PDF rendering
        bg = Image.new('RGB', rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        # Resize to 256x256 (355 DPI at 52pt square) preserving exact 1:1 aspect ratio
        resized = bg.resize((256, 256), Image.Resampling.LANCZOS)
        compressed = zlib.compress(resized.tobytes(), level=6)
        return compressed, resized.width, resized.height


def generate_order_invoice_pdf(order) -> bytes:
    """Generate a clean, standards-compliant PDF 1.4 tax invoice for an Order with embedded logo."""
    logo_data = _load_logo_pdf_xobject()

    lines = []
    if logo_data:
        # Place 52x52pt logo at top-left (x=50, y=738) preserving 1:1 aspect ratio
        lines.append("q 52 0 0 52 50 738 cm /Im1 Do Q")
        text_x = 114
    else:
        text_x = 50

    lines.extend([
        f"BT /F1 17 Tf {text_x} 771 Td (AYODHYA FASHION - TAX INVOICE) Tj ET",
        f"BT /F2 9.5 Tf {text_x} 754 Td (Ayodhya Fashion Marketplace | Demo Store) Tj ET",
        f"BT /F2 9.5 Tf {text_x} 741 Td (GSTIN: 27AABCA1234F1Z5) Tj ET",
        "1.0 w 0.761 0.427 0.290 RG 50 726 m 560 726 l S 0 0 0 RG",
        f"BT /F2 10 Tf 50 706 Td (Order Number: {_pdf_escape(order.order_number)}   |   Date: {order.created_at.strftime('%d %b %Y')}) Tj ET",
        f"BT /F2 10 Tf 50 691 Td (Order Status: {_pdf_escape(order.get_status_display())}   |   Payment: {_pdf_escape(order.get_payment_method_display())} [{_pdf_escape(order.get_payment_status_display())}]) Tj ET",
        f"BT /F2 10 Tf 50 666 Td (Billed & Shipped To: {_pdf_escape(order.full_name)}) Tj ET",
        f"BT /F2 10 Tf 50 651 Td ({_pdf_escape(order.address_line)}, {_pdf_escape(order.city)} - {_pdf_escape(order.postal_code)}, {_pdf_escape(order.country)}) Tj ET",
        f"BT /F2 10 Tf 50 636 Td (Email: {_pdf_escape(order.email)}   |   Phone: {_pdf_escape(order.phone)}) Tj ET",
        "0.7 w 50 622 m 560 622 l S",
        "BT /F1 10 Tf 50 604 Td (Item Description) Tj ET",
        "BT /F1 10 Tf 360 604 Td (Qty) Tj ET",
        "BT /F1 10 Tf 420 604 Td (Unit Price) Tj ET",
        "BT /F1 10 Tf 500 604 Td (Total) Tj ET",
        "0.4 w 50 596 m 560 596 l S",
    ])

    y = 578
    for item in order.items.all():
        name = _pdf_escape(item.product_name[:46])
        lines.append(f"BT /F2 10 Tf 50 {y} Td ({name}) Tj ET")
        lines.append(f"BT /F2 10 Tf 365 {y} Td ({item.quantity}) Tj ET")
        lines.append(f"BT /F2 10 Tf 420 {y} Td (Rs.{item.unit_price:.2f}) Tj ET")
        lines.append(f"BT /F2 10 Tf 500 {y} Td (Rs.{item.line_total:.2f}) Tj ET")
        y -= 18
        if y < 140:
            break

    y -= 10
    lines.append(f"0.4 w 350 {y} m 560 {y} l S")
    y -= 18
    lines.append(f"BT /F2 10 Tf 360 {y} Td (Subtotal:) Tj ET")
    lines.append(f"BT /F2 10 Tf 500 {y} Td (Rs.{order.subtotal:.2f}) Tj ET")
    y -= 16
    if order.discount_amount > 0:
        lines.append(f"BT /F2 10 Tf 360 {y} Td (Discount ({_pdf_escape(order.promo_code)}):) Tj ET")
        lines.append(f"BT /F2 10 Tf 500 {y} Td (-Rs.{order.discount_amount:.2f}) Tj ET")
        y -= 16
    lines.append(f"BT /F2 10 Tf 360 {y} Td (Shipping:) Tj ET")
    lines.append(f"BT /F2 10 Tf 500 {y} Td (Rs.{order.shipping_cost:.2f}) Tj ET")
    y -= 20
    lines.append(f"BT /F1 12 Tf 360 {y} Td (Grand Total:) Tj ET")
    lines.append(f"BT /F1 12 Tf 500 {y} Td (Rs.{order.total:.2f}) Tj ET")
    lines.append("BT /F2 9 Tf 50 60 Td (Thank you for shopping with Ayodhya Fashion. Computer-generated invoice.) Tj ET")

    stream_data = "\n".join(lines).encode('latin-1', errors='replace')

    if logo_data:
        resources = b"<< /Font << /F1 5 0 R /F2 6 0 R >> /XObject << /Im1 7 0 R >> >>"
    else:
        resources = b"<< /Font << /F1 5 0 R /F2 6 0 R >> >>"

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R /Resources " + resources + b" >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(stream_data)).encode('ascii') + b" >>\nstream\n" + stream_data + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        b"6 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    if logo_data:
        img_bytes, img_w, img_h = logo_data
        img_header = (
            f"7 0 obj\n<< /Type /XObject /Subtype /Image /Width {img_w} /Height {img_h} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(img_bytes)} >>\nstream\n"
        ).encode('ascii')
        objects.append(img_header + img_bytes + b"\nendstream\nendobj\n")

    # Standard 4-byte high-bit comment signals binary stream content per PDF 1.4 spec
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode('ascii'))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode('ascii'))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode('ascii')
    )
    return bytes(pdf)
