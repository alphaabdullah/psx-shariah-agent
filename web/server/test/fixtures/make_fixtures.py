# Generates small realistic PDFs for the tests (run once: python3 make_fixtures.py).
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

def kmi(path):
    c = canvas.Canvas(path, pagesize=landscape(A4))
    W, H = landscape(A4)
    c.setFont("Helvetica", 9)
    c.drawString(40, H-40, "NOTICE No. PSX/N-1483  KMI All Share Index re-composition, effect from Tuesday December 1, 2026")
    c.drawString(40, H-54, "based on accounts as of June 30, 2026 (D/A < 33%). KMI All Share shall comprise 2 constituent companies")
    c.drawString(40, H-68, "Share Price as of November 20, 2026")
    c.drawString(40, H-90, "No. Ticker Company Objective D/A Inv Inc Illiquid NLA Price Final Rating")
    rows = [
        "1 EFERT Engro Fertilizers Ltd Compliant 5.62% 0.83% 0.96% 79.30% (98.51) 0.00 Compliant ★★★★",
        "2 MEBL Meezan Bank Ltd ** Compliant 4.00% 1.00% 2.50% 50.00% 10.00 300.00 Compliant ★★★",
        "3 HUBC Hub Power Company Ltd * Compliant 40.00% 2.00% 1.00% 60.00% 5.00 200.00 Compliant ★★",
        "4 CONV Convential Bank Ltd Non-Compliant 60.00% 30.00% 20.00% 10.00% 1.00 50.00 Non-Compliant",
        "5 NOFIN Newco Pakistan Ltd Compliant",
    ]
    y = H-105
    for r in rows:
        c.drawString(40, y, r); y -= 14
    # wrapped name: name continues on the next line, numbers sit vertically between the two name lines
    c.drawString(40, y+0, "6 WRAP Very Long Company Name Of Pakistan"); c.drawString(300, y-4, "Compliant 10.00% 1.00% 1.00% 20.00% 2.00 80.00 Compliant ★★★")
    y -= 10
    c.drawString(60, y-4, "Limited")
    c.showPage()
    c.save()

def page(c, W, H, heading, unit, lines):
    c.setFont("Helvetica-Bold", 12); c.drawString(50, H-60, heading)
    c.setFont("Helvetica", 9); c.drawString(50, H-76, unit)
    y = H-100
    for label, a, b in lines:
        c.drawString(50, y, label); c.drawRightString(430, y, a); c.drawRightString(520, y, b); y -= 15
    c.showPage()

def annual(path):
    c = canvas.Canvas(path, pagesize=A4); W, H = A4
    c.setFont("Helvetica", 10)
    c.drawString(50, H-60, "Directors' report"); c.drawString(50, H-76, "The Board recommended a final cash dividend of Rs 5.50 per share for the year.")
    c.showPage()
    page(c, W, H, "Unconsolidated Statement of Profit or Loss", "(Rupees in thousand)", [
        ("Net sales", "22 195,310", "160,000"), ("Gross profit", "60,000", "50,000"),
        ("Finance cost", "(5,000)", "(6,000)"), ("Profit before tax", "50,000", "40,000"),
        ("Profit after tax", "35,000", "28,000"), ("Earnings per share - basic and diluted", "10.50", "8.40")])
    page(c, W, H, "Unconsolidated Statement of Financial Position", "(Rupees in thousand)", [
        ("Total assets", "500,000", "450,000"), ("Total equity", "300,000", "260,000"),
        ("Total liabilities", "200,000", "190,000"), ("Long term financing", "40,000", "45,000"),
        ("Short term borrowings", "10,000", "12,000"), ("Cash and bank balances", "25,000", "20,000")])
    page(c, W, H, "Statement of Cash Flows", "(Rupees in thousand)", [
        ("Net cash generated from operating activities", "48,000", "40,000")])
    page(c, W, H, "Consolidated Statement of Profit or Loss", "(Rupees in thousand)", [
        ("Net sales", "999,999", "888,888"), ("Profit after tax", "77,000", "66,000")])
    c.save()

kmi("kmi_notice.pdf"); annual("annual_report.pdf"); print("ok")
