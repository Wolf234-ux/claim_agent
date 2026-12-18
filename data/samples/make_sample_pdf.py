"""Builds data/samples/sample_claim_form.pdf, a demo claim form for testing the PDF upload."""
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).with_name("sample_claim_form.pdf")
incident = (date.today() - timedelta(days=10)).strftime("%d/%m/%Y")

c = canvas.Canvas(str(OUT), pagesize=A4)
w, h = A4
c.setFont("Helvetica-Bold", 16)
c.drawString(50, h - 60, "Health Insurance Claim Form (Demo)")
c.setFont("Helvetica", 11)
lines = [
    "Claim Number: CLM-101",
    "Policy Number: POL-1001",
    "Name of Insured: Rohan Mehta",
    "Type of Claim: Hospitalisation",
    f"Date of Admission: {incident}",
    "Total Amount Claimed: Rs. 62,500",
    "",
    "Documents attached: Discharge Summary, Hospital Bills, Aadhaar card (ID proof)",
    "",
    "Description: Admitted to Sterling Hospital, Ahmedabad for 2 days with typhoid fever.",
    "Treated and discharged. Requesting reimbursement of hospital bills.",
]
y = h - 100
for line in lines:
    c.drawString(50, y, line)
    y -= 20
c.setFont("Helvetica-Oblique", 9)
c.drawString(50, 60, "Sample document for testing only. Not a real claim.")
c.save()
print(OUT)
