
from decimal import Decimal

from app.integrations.billers.electroco import ElectroCoAdapter
from app.shared.ports.biller_port import BillerPayStatus

adapter = ElectroCoAdapter()

# Test 1: Inquire about an electricity bill
inquiry = adapter.inquire(
    biller_code="ELECTRO_CO",
    service_code="POSTPAID",
    input_fields={"meter_number": "123456"},
)

print("INQUIRY RESULT")
print("Bill amount:", inquiry.bill_amount)
print("Raw response:", inquiry.raw_response)

# Test 2: Pay the electricity bill
payment = adapter.pay(
    biller_code="ELECTRO_CO",
    service_code="POSTPAID",
    payment_ref="PAY-TEST-001",
    amount=Decimal("250.00"),
    input_fields={"meter_number": "123456"},
)

print("\nPAYMENT RESULT")
print("Status:", payment.status)
print("Biller reference:", payment.biller_ref)
print("Raw response:", payment.raw_response)

assert inquiry.bill_amount == Decimal("250.00")
assert payment.status == BillerPayStatus.CONFIRMED

print("\nBoth tests passed!")
