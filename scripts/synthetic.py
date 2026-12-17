"""Shareable, independently authored demo sources."""

from pymupdf import open as open_pdf


def pdf_pages(*pages):
    with open_pdf() as doc:
        for rows in pages:
            page = doc.new_page(width=595, height=842)
            for y, text in enumerate(rows, 1):
                page.insert_text((44, 45 + 19 * y), text, fontsize=11)
        return doc.tobytes(no_new_id=True, garbage=4, deflate=True)


def invoice(vendor='Alder Copper Supply', number='AC-8231', buyer='Harbour Design', item='Copper couplers'):
    with open_pdf() as doc:
        page = doc.new_page(width=595, height=842)
        page.draw_rect((35, 31, 560, 87), color=None, fill=(0.07, 0.16, 0.22))
        page.insert_text((48, 66), 'Tax invoice', fontsize=22, color=(1, 1, 1))
        page.insert_text((48, 125), f'Invoice number: {number}', fontsize=12)
        for y, value in [(151, 'Invoice date: 2026-09-18   Currency: INR'), (176, f'Vendor: {vendor}'),
                         (202, 'GSTIN: 29TESTA0012B1ZQ'), (227, f'Bill to: {buyer}')]:
            page.insert_text((48, y), value, fontsize=12)
        for row, values in enumerate([
            ('Description', 'Quantity', 'Unit price', 'Amount'),
            (item, '4', '125.00', '500.00'),
            ('Compression seals', '3', '0.00', '0.00'),
        ]):
            y = 280 + row * 25
            page.draw_rect((42, y - 15, 557, y + 8), color=(0.76, 0.81, 0.82), width=0.5)
            for x, value in zip((48, 280, 375, 479), values, strict=True):
                page.insert_text((x, y), value, fontsize=11)
        for y, text in [(376, 'Subtotal: INR 500.00'), (402, 'IGST 18%: INR 90.00'),
                        (429, 'Displayed total: INR 590.00')]:
            page.insert_text((375, y), text, fontsize=11)
        return doc.tobytes(no_new_id=True, garbage=4, deflate=True)


def agreement():
    pages = [
        ['1. Standard lead times', 'Report ordinary packing delays within 21 calendar days of collection.'],
        ['2. Liability', 'A report should identify the job and the relevant handling category.'],
        ['3. Equipment inspections', 'Attach a dated inspection log with the return receipt.'],
        ['4. Special handling', '4.1 Refrigerated transport claims',
         'For a late refrigerated delivery, the claim must arrive within 9 calendar days',
         'after the scheduled delivery date. This rule overrides the standard deadline in Section 1.'],
    ]
    return pdf_pages(*pages)
