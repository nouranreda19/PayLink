from app.integrations.billers.electroco import ElectroCoAdapter
from app.shared.ports.biller_port import BillerPayStatus

adapter = ElectroCoAdapter()

result = adapter.query_status(
    biller_code="ELECTRO_CO",
    payment_ref="PAY-TEST-002",
)

print("STATUS CHECK RESULT")
print("Status:", result.status)
print("Biller reference:", result.biller_ref)
print("Raw response:", result.raw_response)

assert result.status == BillerPayStatus.CONFIRMED

print("\nStatus check passed!")
